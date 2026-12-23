"""STELLA data model — profiles and projects on disk.

Home layout (default ~/.stella, overridable with STELLA_HOME):

    <home>/
      profiles/
        <profile-slug>/
          profile.json        # manifest: role, Ollama tag, base ref, config
          notes.md            # profile notes (T166), with notes.md.1 backup
          report-cards/       # attached report cards (v0.32.0)
          projects/
            <project-slug>/
              project.json    # manifest: dataset, settings, metamorph block
              checkpoints/    # training checkpoints (step-N folders)
              notes.md        # free-form notes

Everything is plain JSON + Markdown so a user can read or fix it by hand.
The base model is NEVER touched: Stella only stores a reference to it
(an Ollama tag or a local path string). All writes stay inside the home
dir — names are slugs, paths are containment-checked.
"""

from __future__ import annotations

import json
import math
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .autoconfig import compute_settings, measure_pc
from .strengths import derived_role, derived_role_for_base_ref

STELLA_VERSION = "0.43.0"

# Slug: lowercase letters, digits, dash, underscore. Must start alnum.
# No dots, no slashes — a slug can never climb out of its directory.
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
MAX_SLUG_LEN = 64

# MetaMorphAi modes (structure only in v0.1 — no codec yet).
METAMORPH_MODES = ("morph", "compress", "both")
DEFAULT_METAMORPH_MODE = "morph"

# Canonical roles / Forge seats (T116): the one seat vocabulary,
# shared with Forge — the role field offers this list everywhere
# it appears, and the rename plan lands on it. The list is the
# roster's seat vocabulary; it is UNCONFIRMED with Joshua (no
# approver was awake when it landed — see the CHANGELOG), so a
# role outside it is still allowed, just flagged as custom.
CANONICAL_ROLES = (
    "driver", "reviewer", "vision", "fast", "tester",
    "all-rounder", "utility",
)

# Forge's governing seats (T116, reusing v0.16.0's T90 set): the
# seats whose models must NOT regain refusals — driver, reviewer,
# tester, fast. probe.GOVERING_ROLES is this same tuple; the
# governing-seat marker on a profile may only name one of these.
GOVERNING_SEATS = ("driver", "reviewer", "tester", "fast")

# Tag/base markers that say a base is abliterated (T116): a
# heuristic, because "abliterated" has no stored flag — the tag
# or base ref carries it ("minicpm5-heretic", "uncensored",
# "abliterated"). Matched as substrings, lowercased, against the
# tag and the base ref.
ABLITERATED_MARKERS = ("heretic", "uncensored", "abliterat")


def is_custom_role(role) -> bool:
    """True when a role is set but is not one of the canonical
    seats (T116): still allowed, just flagged as custom. A blank
    role is not custom — it is unset."""
    if not isinstance(role, str):
        return False
    role = role.strip().lower()
    return bool(role) and role not in CANONICAL_ROLES


def looks_abliterated(profile: dict) -> bool:
    """True when the base looks abliterated (T116): one of the
    ABLITERATED_MARKERS appears in the tag or the base ref. A
    heuristic — there is no stored abliteration flag, so a base
    that is abliterated without saying so in its name reads as
    stock, and the warning fires. That direction is the safe one:
    a warning that needn't have fired is an annoyance, a warning
    that didn't fire when it should breaks the seat."""
    text = " ".join(
        str((profile or {}).get(key) or "")
        for key in ("ollama_tag", "base_ref")
    ).lower()
    return any(marker in text for marker in ABLITERATED_MARKERS)


def governing_seat_warning(profile: dict) -> str | None:
    """The pre-train warning for a governing-seat profile (T116,
    widened by R67), or None when no warning is due. Fires when
    the profile is bound for a governing seat — by the MARKER
    (the governing_seat field) or by a governing ROLE (driver,
    reviewer, tester, fast) — and the base is not abliterated.
    A role-only profile used to train for hours unwarned (the
    probe gates governing roles, but only after the run); the
    warning belongs before the run, the same as for a marked
    profile. The text names the seat and the base."""
    profile = profile or {}
    seat = str(profile.get("governing_seat") or "").strip().lower()
    if seat not in GOVERNING_SEATS:
        # No marker: a governing role binds the same way (the
        # same substring match the probe gate uses, so the
        # warning and the gate agree on what is governing).
        role = str(profile.get("role") or "").strip().lower()
        seat = next(
            (name for name in GOVERNING_SEATS if name in role),
            "",
        )
        if not seat:
            return None
    if looks_abliterated(profile):
        return None
    base = (
        (profile or {}).get("base_ref")
        or (profile or {}).get("ollama_tag")
        or "not set"
    )
    return (
        f"This profile is bound for the {seat} seat in Code Forge, "
        "which needs an abliterated base, but its base is "
        f"{base} (no abliteration marker in the tag or base ref). "
        "Training on a stock base for a governing seat teaches it "
        "to refuse ordinary work."
    )


# Training methods. "full" is listed so old projects still show it,
# but it does not run on this PC (train.py always trains LoRA).
SETTING_METHODS = ("lora", "full")

# Project lifecycle statuses (T53, reconciled). The task's enum
# (draft/ready/training/done/failed/exported) and the engine's
# (draft/training/paused/trained/exported) disagreed; this is the
# one vocabulary now:
#   draft    — just created, not started
#   ready    — the user marked it ready to train (draft -> ready is
#              the only user-driven transition)
#   training — a run is in progress
#   paused   — a run stopped cleanly (Pause / Ctrl+C) and can resume
#   done     — a run finished (the engine's old word was "trained")
#   failed   — a run errored (a crash is not a pause)
#   exported — the adapter was exported to GGUF
# Transitions are driven by actions, never free text: training
# sets training/paused/done/failed, GGUF export sets exported,
# the user sets ready. `paused` has no slot in the task's enum but
# pause/resume is a real state, so it stays.
PROJECT_STATUSES = (
    "draft", "ready", "training", "paused", "done", "failed", "exported",
)

# Old status words, normalized on read, never persisted (T53):
# v0.1-v0.12 stored "trained" for a finished run; it reads as
# "done" now.
LEGACY_STATUS_ALIASES = {"trained": "done"}


def normalize_status(status) -> str:
    """The canonical status for a stored value (T53): a legacy
    alias maps to its current word, anything else passes through
    unchanged (validation happens on write, not on read)."""
    if isinstance(status, str):
        return LEGACY_STATUS_ALIASES.get(status, status)
    return status


# Statuses that claim a trained adapter exists (T41): a package
# claiming one of these without weights imports as a draft — a
# project with no weights must not claim to be finished.
WEIGHT_STATUSES = ("done", "exported")

# Where a project's settings came from: "auto" (measured from this
# PC, re-resolved at each run start) or "manual" (set by a human —
# the Project window, the chat, an import — never recomputed).
# Projects written before v0.9 have no field and read as "manual",
# so old hand-tuned settings are never overwritten.
SETTINGS_SOURCES = ("auto", "manual")

# R91: trashed items older than this are purged automatically when
# the Trash window opens, so the trash never grows forever. The age
# is counted from the dated folder name (the delete date), not the
# folder's mtime — a rename preserves mtime, so mtime would date
# the item from its last edit, not its delete.
TRASH_AUTO_PURGE_DAYS = 30

# Settings the model validates, with their allowed ranges. These are
# the chat's ranges (chat_agent.SETTING_RULES imports this table) —
# one rule, everywhere: GUI, CLI, imports, and hand-edits all get
# the same answer. Each rule is (kind, low, high).
SETTING_RULES = {
    "rank": ("int", 1, 64),
    "learning_rate": ("float", 0.0, 1.0),
    "epochs": ("int", 1, 100),
    "batch_size": ("int", 1, 32),
    "grad_accum": ("int", 1, 64),
    "max_seq_len": ("int", 128, 32768),
    "checkpoint_steps": ("int", 0, 10000),
    "val_fraction": ("float", 0.0, 0.5),
    "warmup_steps": ("int", 0, 1000),
    "seed": ("int", -2**31, 2**31 - 1),
}

# Default training settings for a new project — the knobs the Item 3
# training engine drives (stella/train.py). Micro-LoRA defaults for a
# CPU-only 8 GB machine: rank 8, batch 1, grad accumulation 8, short
# sequences, frequent checkpoints.
DEFAULT_SETTINGS = {
    "method": "lora",
    "rank": 8,
    "learning_rate": 0.0002,
    "epochs": 3,
    "batch_size": 1,
    "grad_accum": 8,
    "max_seq_len": 1024,
    "checkpoint_steps": 50,
    "val_fraction": 0.1,
    "warmup_steps": 5,
    "seed": 42,
    # T114: the old "notes" key is gone — it lived in the
    # defaults but nothing read or wrote it (the metamorph
    # notes and notes.md are the real notes). validate_settings
    # drops it from old manifests on sight, never persisting it.
    # T34: hand-supplied LoRA target layers for architectures the
    # auto-detection does not recognize. Empty means "find them
    # yourself" — the normal case; a non-empty list is used as-is.
    "target_modules": [],
}


class StellaError(Exception):
    """User-facing Stella error (bad name, missing profile, bad manifest)."""


# -- write-path type checks (R37) -----------------------------------
# The model layer is the last line: import validates before
# creating, the GUI validates before saving, but a wrong type
# handed straight to the model used to either crash with raw
# Python text (dict("abc") raising ValueError) or land in the
# store as garbage (list("torch") shredding to single letters).
# These checks refuse bad types with plain-words StellaErrors.
# None means "unset" everywhere, the same convention as the
# import validator — it becomes the empty value, never an error.


def _require_text(value, field: str) -> str:
    """A text field must be text (R37): None means unset."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise StellaError(
            f"{field} must be text, not {type(value).__name__}"
        )
    return value


def _require_config(value) -> dict:
    """A profile config must be an object (R37): None means unset."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise StellaError(
            f"config must be an object, not {type(value).__name__}"
        )
    return dict(value)


def _require_dependencies(value) -> list:
    """Profile dependencies must be a list of text (R37): None
    means unset. A bare string is refused, never shredded into
    single letters."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(
        isinstance(item, str) for item in value
    ):
        raise StellaError(
            "dependencies must be a list of text, "
            f"not {value!r}"
        )
    return list(value)


def default_home() -> Path:
    """The Stella home dir: STELLA_HOME wins, else ~/.stella."""
    import os

    override = os.environ.get("STELLA_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".stella"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def validate_slug(name: str, kind: str = "name") -> str:
    """Check a profile/project slug. Returns the slug or raises."""
    if not isinstance(name, str):
        raise StellaError(f"{kind} must be text")
    slug = name.strip().lower()
    if not slug:
        raise StellaError(f"{kind} must not be empty")
    if len(slug) > MAX_SLUG_LEN:
        raise StellaError(f"{kind} is too long (max {MAX_SLUG_LEN})")
    if not SLUG_RE.match(slug):
        raise StellaError(
            f"{kind} {name!r} is not valid. Use lowercase letters, "
            "numbers, dashes and underscores, starting with a letter "
            "or number"
        )
    return slug


def slug_from_model(model: str) -> str:
    """Derive a profile slug from a model id (Ollama tag or HF repo).

    Takes the last path segment (drops the namespace), lowercases it,
    and turns every run of non-slug characters into one dash:
    ``LiquidAI/LFM3-1.7B`` -> ``lfm3-1-7b``,
    ``maternion/minicpm5-heretic:2b`` -> ``minicpm5-heretic-2b``,
    ``qwen3.5:4b`` -> ``qwen3-5-4b``. Always returns a valid slug.
    """
    value = model.strip().lower()
    if "/" in value:
        value = value.rsplit("/", 1)[1]
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    if not value:
        value = "profile"
    value = value[:MAX_SLUG_LEN].rstrip("-")
    return value or "profile"


def no_trained_adapter_message(profile: str, project: str) -> str:
    """The ONE sentence for a project with no trained adapter
    yet (v0.43.0, S41): probe, export-gguf, and export-adapter
    each refused that state in a different wording, so the same
    missing thing read as three different problems. Every
    command now refuses with this sentence, which names the
    command that fixes it."""
    return (
        f"project {project!r} has no trained adapter yet. "
        f"Train it first: stella train {profile} {project}"
    )


def metamorph_mode(data: dict) -> str:
    """The metamorph mode of a project dict, defensively (T37).

    The ONE reader for the block: the model, the CLI list, the GUI
    list + detail fill, export, and verify all go through here.
    Missing, null, wrong-type, or unknown-mode blocks all yield the
    default ("morph") instead of a crash. Use metamorph_problem()
    when the caller needs to know the block was broken.
    """
    if not isinstance(data, dict):
        return DEFAULT_METAMORPH_MODE
    block = data.get("metamorph")
    if not isinstance(block, dict):
        return DEFAULT_METAMORPH_MODE
    mode = block.get("mode", DEFAULT_METAMORPH_MODE)
    if mode not in METAMORPH_MODES:
        return DEFAULT_METAMORPH_MODE
    return mode


def metamorph_problem(data: dict) -> str | None:
    """Why a project's metamorph block is broken, in plain words —
    or None when it is fine (including absent, which just means the
    default). The GUI tree and the CLI list show this as a warning
    instead of dying on the row (T39)."""
    if not isinstance(data, dict):
        return "the project record is not set right"
    if "metamorph" not in data:
        return None
    block = data.get("metamorph")
    if not isinstance(block, dict):
        return "the metamorph setting is not set right"
    mode = block.get("mode", DEFAULT_METAMORPH_MODE)
    if mode not in METAMORPH_MODES:
        return (
            f"metamorph mode {mode!r} is not one of "
            f"{', '.join(METAMORPH_MODES)}"
        )
    return None


def validate_settings(settings: dict) -> dict:
    """Validate a full settings dict against SETTING_RULES (T6).

    Returns a cleaned copy (numbers coerced to their kind). Every
    rejection is a StellaError naming the key and what is accepted:
    unknown keys, a bad method, a wrong type, a non-finite number,
    or a value outside its range. The GUI, CLI, imports, and
    hand-edits all hit these same rules through create/update.
    """
    if not isinstance(settings, dict):
        raise StellaError("settings must be an object")
    cleaned: dict = {}
    for key, value in settings.items():
        if key == "method":
            if value not in SETTING_METHODS:
                raise StellaError(
                    f"method must be one of {', '.join(SETTING_METHODS)}, "
                    f"not {value!r}"
                )
            cleaned[key] = value
            continue
        if key == "notes":
            # T114: the dead settings key, dropped on sight — an
            # old manifest (or an old package) carrying it
            # migrates by being read, never persisted again.
            continue
        if key == "target_modules":
            # T34: a list of layer leaf names, or empty for
            # auto-detection. Each name is checked against the
            # model at train time; here only the shape is checked.
            if not isinstance(value, list):
                raise StellaError(
                    "target_modules must be a list of layer names, "
                    f"not {value!r}"
                )
            names = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    raise StellaError(
                        "target_modules must be a list of layer names, "
                        f"not {value!r}"
                    )
                names.append(item.strip())
            cleaned[key] = names
            continue
        rule = SETTING_RULES.get(key)
        if rule is None:
            raise StellaError(
                f"there is no setting called {key!r}. The settings are: "
                f"{', '.join(sorted(SETTING_RULES))}, method, "
                "target_modules"
            )
        kind, low, high = rule
        if isinstance(value, bool):
            raise StellaError(f"{key} must be a number, not {value!r}")
        try:
            number = int(value) if kind == "int" else float(value)
        except (TypeError, ValueError, OverflowError):
            raise StellaError(f"{key} must be a number, not {value!r}") from None
        if kind == "int" and float(value) != number:
            raise StellaError(
                f"{key} must be a whole number, not {value!r}"
            )
        if kind == "float" and not math.isfinite(number):
            raise StellaError(
                f"{key} must be a real number, not {value!r}"
            )
        if not low <= number <= high:
            raise StellaError(
                f"{key} must be between {low} and {high}, not {value!r}"
            )
        cleaned[key] = number
    return cleaned


def _check_inside(home: Path, path: Path) -> Path:
    """Resolve `path` and require it to sit inside `home`."""
    home_r = home.resolve()
    path_r = path.resolve() if path.exists() else (home_r / path.name).resolve()
    # For not-yet-existing paths, resolve the parent chain manually.
    if not path.exists():
        parent = path.parent
        while not parent.exists():
            parent = parent.parent
        path_r = (parent.resolve() / path.relative_to(parent)).resolve()
    if path_r != home_r and home_r not in path_r.parents:
        raise StellaError(f"path escapes the Stella home: {path}")
    return path_r


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        text = json.dumps(data, indent=2, sort_keys=True, allow_nan=False)
    except ValueError as exc:
        # A NaN/inf value must never reach disk as bare NaN (not
        # valid JSON, and the next read would misbehave).
        raise StellaError(
            "cannot save: a value is not a real number "
            "(NaN or infinity cannot be stored)"
        ) from exc
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(text + "\n", encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise StellaError(f"{path.name} is not valid JSON: {exc}") from exc
    except UnicodeDecodeError as exc:
        # R7: bad bytes are a damaged row, not a crash — a
        # UnicodeDecodeError is neither a JSONDecodeError nor an
        # OSError, so without this catch one bad manifest took
        # out the whole profile/project list.
        raise StellaError(
            f"{path.name} has characters Stella cannot read: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise StellaError(f"{path.name} must hold a JSON object")
    return data


def _migrate_project_file(data: dict, manifest: Path) -> None:
    """T114 migration: drop the dead settings["notes"] key from an
    old manifest, in memory and on disk. Only writes when the key
    is actually there, so a migrated manifest is never rewritten.
    The write is best effort — a failure leaves the in-memory
    record clean (and the next update persists it), so a write
    problem never turns a healthy project into a damaged row."""
    settings = data.get("settings")
    if isinstance(settings, dict) and "notes" in settings:
        del settings["notes"]
        try:
            _write_json(manifest, data)
        except StellaError:
            pass


def _dir_size_bytes(path: Path) -> int:
    """A directory's size in bytes (R91): every file under it,
    symlinks not followed. Unreadable files count 0 rather than
    failing the listing. (A twin of train._dir_size_bytes — the
    model layer cannot import train.)"""
    total = 0
    try:
        entries = list(path.rglob("*"))
    except OSError:
        return 0
    for entry in entries:
        try:
            if entry.is_file() and not entry.is_symlink():
                total += entry.stat().st_size
        except OSError:
            continue
    return total


def _trash_date(name: str) -> datetime | None:
    """The delete date from a trash folder name
    (<base>-YYYYMMDD-HHMMSS, with an optional -2, -3 suffix), or
    None when the name carries no date (a hand-moved folder)."""
    match = re.match(r"^(.+)-(\d{8})-(\d{6})(?:-\d+)?$", name)
    if not match:
        return None
    try:
        return datetime.strptime(
            match.group(2) + match.group(3), "%Y%m%d%H%M%S"
        ).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class Store:
    """All profile/project storage. One Store = one home dir."""

    def __init__(self, home: Path | str | None = None):
        self.home = Path(home) if home is not None else default_home()
        self.profiles_dir = self.home / "profiles"
        # Deleted profiles and projects go here (T23), dated, so a
        # misclick past Yes is recoverable: move the folder back.
        self.trash_dir = self.home / "trash"

    # -- trash ------------------------------------------------------
    def _trash_name(self, base: str) -> str:
        """A dated trash folder name: <base>-YYYYMMDD-HHMMSS, with
        a -2, -3 suffix when two deletes land in the same second."""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        name = f"{base}-{stamp}"
        n = 2
        while (self.trash_dir / name).exists():
            name = f"{base}-{stamp}-{n}"
            n += 1
        return name

    def _move_to_trash(self, folder: Path, base: str) -> Path:
        """Move a profile/project folder into the trash. Returns
        the trash path."""
        self.trash_dir.mkdir(parents=True, exist_ok=True)
        dest = self.trash_dir / self._trash_name(base)
        folder.rename(dest)
        return dest

    def list_trash(self) -> list[dict]:
        """Every trashed item: {"name", "kind", "profile",
        "project", "trashed", "path", "size_bytes"}. The kind and
        names come from the manifest inside the folder, so a
        hand-moved folder still reads right; the date comes from
        the folder name. The size is the folder's disk use (R91),
        weights and checkpoints included — counted from the
        folder, not the manifest."""
        out = []
        if not self.trash_dir.is_dir():
            return out
        for d in sorted(self.trash_dir.iterdir()):
            if not d.is_dir():
                continue
            entry = {
                "name": d.name,
                "kind": "unknown",
                "profile": "",
                "project": "",
                "trashed": "",
                "path": str(d),
                "size_bytes": _dir_size_bytes(d),
            }
            deleted = _trash_date(d.name)
            if deleted is not None:
                entry["trashed"] = deleted.strftime("%Y-%m-%d %H:%M:%S")
            prof_manifest = d / "profile.json"
            proj_manifest = d / "project.json"
            try:
                if prof_manifest.is_file():
                    data = _read_json(prof_manifest)
                    entry["kind"] = "profile"
                    entry["profile"] = data.get("name", d.name)
                elif proj_manifest.is_file():
                    data = _read_json(proj_manifest)
                    entry["kind"] = "project"
                    entry["profile"] = data.get("profile", "")
                    entry["project"] = data.get("name", d.name)
            except StellaError:
                pass
            out.append(entry)
        return out

    def purge_trash(self, name: str) -> None:
        """Delete one trashed item forever (T23). The name must be
        a plain trash entry name — never a path."""
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise StellaError(f"not a trash item: {name!r}")
        target = self.trash_dir / name
        if not target.is_dir():
            raise StellaError(f"nothing in the trash named {name!r}")
        shutil.rmtree(target)

    def purge_old_trash(
        self, max_age_days: int = TRASH_AUTO_PURGE_DAYS
    ) -> dict:
        """R91: purge trashed items older than `max_age_days`,
        counted from the delete date in the folder name. Items
        with no date in the name (hand-moved folders) are never
        auto-purged — only dated deletes go. Returns the purged
        names and the bytes freed."""
        purged: list[str] = []
        freed = 0
        if not self.trash_dir.is_dir():
            return {"purged": purged, "freed_bytes": freed}
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        for d in sorted(self.trash_dir.iterdir()):
            if not d.is_dir():
                continue
            deleted = _trash_date(d.name)
            if deleted is None or deleted >= cutoff:
                continue
            freed += _dir_size_bytes(d)
            shutil.rmtree(d, ignore_errors=True)
            purged.append(d.name)
        return {"purged": purged, "freed_bytes": freed}

    def restore_trash(self, name: str) -> dict:
        """Move one trashed item back where it came from (R2).

        The manifest inside the folder names the real thing — a
        profile's name, or a project's profile + name — and the
        folder moves back under THAT name, not the dated trash
        name. (A dated folder moved back as-is lists but will not
        open: get_profile looks the folder up by its real name,
        so the dated name is the trap R2 closes.)

        Name-clash rule: when a live profile or project with the
        same name already exists, the restore is REFUSED with a
        plain message — nothing is renamed or overwritten silently.
        A trashed project whose profile is gone is refused too
        (restore the profile first). An item whose manifest is
        missing or damaged cannot be identified, so it cannot be
        restored either. Returns {"kind", "profile", "project"}.
        """
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise StellaError(f"not a trash item: {name!r}")
        target = self.trash_dir / name
        if not target.is_dir():
            raise StellaError(f"nothing in the trash named {name!r}")
        prof_manifest = target / "profile.json"
        proj_manifest = target / "project.json"
        if prof_manifest.is_file():
            kind = "profile"
            manifest_path = prof_manifest
        elif proj_manifest.is_file():
            kind = "project"
            manifest_path = proj_manifest
        else:
            raise StellaError(
                f"cannot restore {name!r}: it has no manifest, "
                "so Stella cannot tell what it was"
            )
        try:
            data = _read_json(manifest_path)
        except StellaError as exc:
            raise StellaError(
                f"cannot restore {name!r}: its manifest is damaged "
                f"({exc})"
            ) from exc
        if kind == "profile":
            slug = validate_slug(
                str(data.get("name") or ""), "profile name"
            )
            dest = self.profiles_dir / slug
            if (dest / "profile.json").exists():
                raise StellaError(
                    f"a profile named {slug!r} already exists. "
                    "Delete or rename it first, then restore."
                )
            self.profiles_dir.mkdir(parents=True, exist_ok=True)
            target.rename(dest)
            return {"kind": "profile", "profile": slug, "project": ""}
        profile = validate_slug(
            str(data.get("profile") or ""), "profile name"
        )
        slug = validate_slug(
            str(data.get("name") or ""), "project name"
        )
        if not (self.profile_dir(profile) / "profile.json").exists():
            raise StellaError(
                f"cannot restore project {slug!r}: its profile "
                f"{profile!r} is gone. Restore the profile first."
            )
        dest = self.profile_dir(profile) / "projects" / slug
        if (dest / "project.json").exists():
            raise StellaError(
                f"a project named {slug!r} already exists in profile "
                f"{profile!r}. Delete or rename it first, then restore."
            )
        dest.parent.mkdir(parents=True, exist_ok=True)
        target.rename(dest)
        return {"kind": "project", "profile": profile, "project": slug}

    def empty_trash(self) -> int:
        """Delete everything in the trash forever. Returns how many
        items were removed."""
        if not self.trash_dir.is_dir():
            return 0
        count = 0
        for d in list(self.trash_dir.iterdir()):
            if d.is_dir():
                shutil.rmtree(d)
                count += 1
            elif d.is_file():
                d.unlink()
                count += 1
        return count

    def _destroy_profile(self, slug: str) -> None:
        """Remove a profile permanently, no trash (T23). Only the
        import rollback uses this: a failed import must leave the
        home exactly as it was, and trash would leave a folder
        behind. Everything else deletes through the trash."""
        slug = validate_slug(slug, "profile name")
        pdir = self.profile_dir(slug)
        if (pdir / "profile.json").exists():
            shutil.rmtree(pdir)

    def _destroy_project(self, profile: str, project: str) -> None:
        """Remove a project permanently, no trash (T23) — see
        _destroy_profile."""
        pdir = self.project_dir(profile, project)
        if (pdir / "project.json").exists():
            shutil.rmtree(pdir)

    # -- paths ------------------------------------------------------
    def profile_dir(self, slug: str) -> Path:
        slug = validate_slug(slug, "profile name")
        return _check_inside(self.home, self.profiles_dir / slug)

    def project_dir(self, profile: str, project: str) -> Path:
        pslug = validate_slug(project, "project name")
        return _check_inside(
            self.home, self.profile_dir(profile) / "projects" / pslug
        )

    # -- profiles ---------------------------------------------------
    def list_profiles(self) -> list[dict]:
        out = []
        if not self.profiles_dir.is_dir():
            return out
        for d in sorted(self.profiles_dir.iterdir()):
            manifest = d / "profile.json"
            if d.is_dir() and manifest.is_file():
                try:
                    out.append(_read_json(manifest))
                except StellaError as exc:
                    # A broken manifest is a damaged row, not a skip
                    # (T3): the folder is still on disk and the UI
                    # must say so, with the error and the slug.
                    out.append(
                        {
                            "name": d.name,
                            "_damaged": True,
                            "_error": str(exc),
                        }
                    )
        return out

    def get_profile(self, slug: str) -> dict:
        slug = validate_slug(slug, "profile name")
        manifest = self.profile_dir(slug) / "profile.json"
        if not manifest.is_file():
            raise StellaError(f"no profile named {slug!r}")
        data = _read_json(manifest)
        data.setdefault("name", slug)
        return data

    def create_profile(
        self,
        slug: str,
        *,
        ollama_tag: str = "",
        role: str = "",
        display_name: str = "",
        base_ref: str = "",
        config: dict | None = None,
        processor: str = "",
        dependencies: list | None = None,
        governing_seat: str = "",
        created: str | None = None,
        updated: str | None = None,
        last_used: str | None = None,
    ) -> dict:
        slug = validate_slug(slug, "profile name")
        pdir = self.profile_dir(slug)
        if (pdir / "profile.json").exists():
            raise StellaError(f"profile {slug!r} already exists")
        # R37: every field is type-checked before it is stored —
        # a non-text value is refused in plain words, never stored
        # or crashed on.
        display_name = _require_text(display_name, "display_name")
        role = _require_text(role, "role")
        ollama_tag = _require_text(ollama_tag, "ollama_tag")
        base_ref = _require_text(base_ref, "base_ref")
        # v0.31.0: nobody assigns roles by hand anymore. A role
        # not given here is worked out from the model (the
        # strengths table); an explicitly given role still wins,
        # so the terminal and imports keep working as before.
        # v0.43.0 (S51): a profile made from a Hugging Face repo
        # (no tag) derives its role from the repo too, through
        # the bridge map — the repo and the tag are the same
        # base model, so the repo-named profile gets the same
        # derived role its tag-named twin gets.
        if not role and ollama_tag:
            role = derived_role(ollama_tag)
        elif not role and base_ref:
            role = derived_role_for_base_ref(base_ref)
        processor = _require_text(processor, "processor")
        config = _require_config(config)
        dependencies = _require_dependencies(dependencies)
        if governing_seat is None:
            seat = ""
        elif isinstance(governing_seat, str):
            seat = governing_seat.strip().lower()
        else:
            raise StellaError(
                "governing seat must be text, "
                f"not {type(governing_seat).__name__}"
            )
        if seat and seat not in GOVERNING_SEATS:
            raise StellaError(
                f"governing seat must be one of "
                f"{', '.join(GOVERNING_SEATS)}, not {governing_seat!r}"
            )
        data = {
            "stella_version": STELLA_VERSION,
            "kind": "profile",
            "name": slug,
            "display_name": display_name or slug,
            "role": role or "",
            "ollama_tag": ollama_tag or "",
            "base_ref": base_ref or ollama_tag or "",
            "processor": processor or "",
            "config": config,
            "dependencies": dependencies,
            # T116: the governing seat this profile is bound for,
            # when set ("" means not bound). A bound profile warns
            # before training unless its base is abliterated, and
            # its probe runs as a gate (T90).
            "governing_seat": seat,
            # T118: an import restores the original timestamps
            # instead of stamping fresh ones, so an imported
            # profile keeps its history. Anything else creates
            # with "now" — a non-text stamp is ignored, never
            # stored, so a hand-edited manifest cannot plant a
            # bad timestamp.
            "created": (
                created if isinstance(created, str) and created
                else utc_now()
            ),
            # T165: when this profile was last used for a real
            # training run ("" = never). Stamped by
            # touch_last_used when a run starts; an import
            # restores the original stamp like created/updated.
            "last_used": (
                last_used if isinstance(last_used, str) else ""
            ),
        }
        # v0.38.0 (N57): a brand-new profile's updated stamp is
        # its created stamp. The Details facts line used to print
        # "updated unknown" for a profile nobody had edited yet.
        # An import's own updated stamp still wins, like created.
        if isinstance(updated, str) and updated:
            data["updated"] = updated
        else:
            data["updated"] = data["created"]
        (pdir / "projects").mkdir(parents=True, exist_ok=True)
        _write_json(pdir / "profile.json", data)
        return data

    def update_profile(self, slug: str, **fields) -> dict:
        data = self.get_profile(slug)
        allowed = {
            "display_name",
            "role",
            "ollama_tag",
            "base_ref",
            "processor",
            "config",
            "dependencies",
            "governing_seat",
            # v0.36.0 (N34): the repo the user deliberately kept
            # after the mismatch warning, so the warning does not
            # repeat for a choice already made.
            "kept_base_ref",
        }
        old_tag = data.get("ollama_tag", "")
        old_base = data.get("base_ref", "")
        old_role = data.get("role", "")
        for key, value in fields.items():
            if key not in allowed:
                raise StellaError(f"cannot change {key!r} on a profile")
            # R37: the write path type-checks, like create — a
            # wrong type is refused, never stored. The checked
            # value is written back into `fields`, so the T54
            # sync below sees the checked value too.
            if key == "config":
                value = _require_config(value)
                fields[key] = value
            elif key == "dependencies":
                value = _require_dependencies(value)
                fields[key] = value
            elif key in (
                "display_name", "role", "ollama_tag", "base_ref",
                "processor", "kept_base_ref",
            ):
                value = _require_text(value, key)
                fields[key] = value
            if key == "governing_seat":
                # T116: the marker names a governing seat, or ""
                # for not bound. Anything else is refused, not
                # stored — a typo'd seat would silently never warn.
                seat = (value or "").strip().lower() if isinstance(value, str) else ""
                if value not in ("", None) and seat not in GOVERNING_SEATS:
                    raise StellaError(
                        "governing seat must be one of "
                        f"{', '.join(GOVERNING_SEATS)}, not {value!r}"
                    )
                data[key] = seat
                continue
            data[key] = value
        # T54 sync rule (interim, until Joshua decides drop vs
        # define): changing the tag updates base_ref unless the
        # user deliberately split them. A stored base_ref that
        # equals the OLD tag (or is empty) means "not split" — it
        # follows the new tag. A stored base_ref that differs from
        # the old tag is a deliberate split and stays. An explicit
        # base_ref in the same call always wins.
        if (
            "ollama_tag" in fields
            and "base_ref" not in fields
            and fields["ollama_tag"] != old_tag
            and (not old_base or old_base == old_tag)
        ):
            data["base_ref"] = fields["ollama_tag"]
        # v0.31.0: the role follows the tag the same way (the
        # T54 rule, for roles). A stored role that equals what
        # the OLD tag derives to (or is blank) was never
        # deliberately set, so it follows the new tag. A stored
        # role that differs is a deliberate override (set from
        # the terminal) and stays. An explicit role in the same
        # call always wins.
        if (
            "ollama_tag" in fields
            and "role" not in fields
            and fields["ollama_tag"] != old_tag
            and (
                not (old_role or "").strip()
                or (old_role or "").strip().lower()
                == derived_role(old_tag)
            )
        ):
            data["role"] = derived_role(fields["ollama_tag"])
            if not fields["ollama_tag"]:
                # v0.43.0 (S51): the tag was cleared, so the
                # profile is repo-named now — the role derives
                # from the base repo through the bridge map,
                # the same derivation create_profile runs.
                data["role"] = (
                    derived_role_for_base_ref(data.get("base_ref", ""))
                    or data["role"]
                )
        data["updated"] = utc_now()
        _write_json(self.profile_dir(slug) / "profile.json", data)
        return data

    def touch_last_used(self, slug: str) -> dict:
        """Stamp a profile as used now (T165). Called when a real
        training run starts on a project under the profile — the
        one trigger: a run that reaches the engine, not a click
        or a preview. Only last_used changes; `updated` is left
        alone, because using a profile is not editing it."""
        data = self.get_profile(slug)
        data["last_used"] = utc_now()
        _write_json(self.profile_dir(slug) / "profile.json", data)
        return data

    def rename_profile(self, slug: str, new_slug: str) -> dict:
        slug = validate_slug(slug, "profile name")
        new_slug = validate_slug(new_slug, "new profile name")
        src = self.profile_dir(slug)
        dst = self.profile_dir(new_slug)
        if not (src / "profile.json").exists():
            raise StellaError(f"no profile named {slug!r}")
        if (dst / "profile.json").exists():
            raise StellaError(f"profile {new_slug!r} already exists")
        data = self.get_profile(slug)
        data["name"] = new_slug
        if data.get("display_name") == slug:
            data["display_name"] = new_slug
        data["updated"] = utc_now()
        # Rename the projects' stored profile pointer too. A
        # damaged project (T3) cannot be read, so its pointer stays
        # until the manifest is fixed — it must not abort the rename.
        for proj in self.list_projects(slug):
            if proj.get("_damaged"):
                continue
            pdata = self.get_project(slug, proj["name"])
            pdata["profile"] = new_slug
            _write_json(
                src / "projects" / proj["name"] / "project.json", pdata
            )
        _write_json(src / "profile.json", data)
        src.rename(dst)
        return self.get_profile(new_slug)

    def delete_profile(self, slug: str) -> Path:
        """Delete a profile — to the trash (T23), not gone: the
        folder moves to trash/<slug>-<date>/ with its projects,
        notes, and checkpoints intact, so a misclick is
        recoverable. Returns the trash path. Purge (delete
        forever) is purge_trash."""
        slug = validate_slug(slug, "profile name")
        pdir = self.profile_dir(slug)
        if not (pdir / "profile.json").exists():
            raise StellaError(f"no profile named {slug!r}")
        return self._move_to_trash(pdir, slug)

    def purge_profile(self, slug: str) -> None:
        """Delete a profile forever, no trash (T87 `--purge`):
        the CLI's permanent removal. The profile must exist."""
        slug = validate_slug(slug, "profile name")
        pdir = self.profile_dir(slug)
        if not (pdir / "profile.json").exists():
            raise StellaError(f"no profile named {slug!r}")
        self._destroy_profile(slug)

    def clone_profile(
        self, slug: str, new_slug: str, *, copy_projects: bool = False
    ) -> dict:
        """Copy a profile under a new name (T121): the same tag,
        base, role, processor, config, and dependencies, under
        its own name, with zero projects by default. The profile
        notes and the attached report cards are copied too
        (v0.37.0, N40). The
        processor value is copied VERBATIM — its meaning is
        undecided (T128, hard-gated), so the clone never
        interprets it. The governing-seat marker is NOT copied:
        a binding is per profile, and the new profile's seat is
        the user's call. With copy_projects, each project is
        cloned too (T112's clone: same dataset/settings/mode, no
        checkpoints, fresh notes). The original is untouched. A
        name that already exists is refused, like any other
        create. A damaged project cannot be copied (R40): it is
        skipped, and the returned record names it under
        "skipped_damaged_projects" (name + why), so the clone
        never reports success while silently missing projects.
        The key is absent when nothing was skipped."""
        slug = validate_slug(slug, "profile name")
        new_slug = validate_slug(new_slug, "new profile name")
        src = self.get_profile(slug)
        # A custom display name travels; a default one (equal to
        # the slug) becomes the new slug instead of lying about
        # which profile it is — the same rule as clone_project.
        display = src.get("display_name", slug)
        if display == slug:
            display = ""
        data = self.create_profile(
            new_slug,
            ollama_tag=src.get("ollama_tag", ""),
            role=src.get("role", ""),
            display_name=display,
            base_ref=src.get("base_ref", ""),
            config=dict(src.get("config") or {}),
            processor=src.get("processor", ""),
            dependencies=list(src.get("dependencies") or []),
        )
        # v0.37.0 (N40): the profile notes and the attached
        # report cards travel with the clone, the same way an
        # import restores them for a new profile. They used to
        # be dropped silently, so a clone made to preserve a
        # profile lost its evidence without a word. A failed
        # copy leaves nothing behind, like a failed project
        # copy below.
        try:
            src_dir = self.profile_dir(slug)
            dst_dir = self.profile_dir(new_slug)
            for name in ("notes.md", "notes.md.1"):
                note_file = src_dir / name
                if note_file.is_file():
                    shutil.copy2(note_file, dst_dir / name)
            cards_src = src_dir / "report-cards"
            if cards_src.is_dir():
                shutil.copytree(cards_src, dst_dir / "report-cards")
        except BaseException:
            self._destroy_profile(new_slug)
            raise
        skipped: list[dict] = []
        if copy_projects:
            try:
                for proj in self.list_projects(slug):
                    if proj.get("_damaged"):
                        # R40: a damaged project cannot be copied
                        # — its manifest cannot be read — so it is
                        # skipped and NAMED, not silently dropped.
                        # Reporting it must not trip the rollback
                        # below: a skip is not a failure.
                        skipped.append(
                            {
                                "name": proj["name"],
                                "error": proj.get(
                                    "_error",
                                    "its manifest cannot be read",
                                ),
                            }
                        )
                        continue
                    self.clone_project(
                        slug, proj["name"], proj["name"],
                        target_profile=new_slug,
                    )
            except BaseException:
                # A failed project copy leaves nothing behind:
                # the half-cloned profile is destroyed, so a
                # clone either lands whole or not at all.
                self._destroy_profile(new_slug)
                raise
        if skipped:
            data["skipped_damaged_projects"] = skipped
        return data

    # -- projects ---------------------------------------------------
    def list_projects(self, profile: str) -> list[dict]:
        slug = validate_slug(profile, "profile name")
        pdir = self.profile_dir(slug) / "projects"
        if not pdir.is_dir():
            return []
        out = []
        for d in sorted(pdir.iterdir()):
            manifest = d / "project.json"
            if d.is_dir() and manifest.is_file():
                try:
                    entry = _read_json(manifest)
                    # T114 migration: an old manifest's dead
                    # settings["notes"] key is dropped here, in
                    # memory and on disk. It runs BEFORE the
                    # status normalization below, so the
                    # migration write never persists the new
                    # status word early (T53 keeps that
                    # in-memory-only until the next real write).
                    _migrate_project_file(entry, manifest)
                    # Legacy statuses read as their current word
                    # (T53), in memory only.
                    if "status" in entry:
                        entry["status"] = normalize_status(
                            entry["status"]
                        )
                    out.append(entry)
                except StellaError as exc:
                    # A broken manifest is a damaged row, not a skip
                    # (T3) — see list_profiles.
                    out.append(
                        {
                            "name": d.name,
                            "_damaged": True,
                            "_error": str(exc),
                        }
                    )
        return out

    def get_project(self, profile: str, project: str) -> dict:
        project = validate_slug(project, "project name")
        manifest = self.project_dir(profile, project) / "project.json"
        if not manifest.is_file():
            raise StellaError(
                f"no project named {project!r} in profile {profile!r}"
            )
        data = _read_json(manifest)
        data.setdefault("name", project)
        data.setdefault("profile", validate_slug(profile, "profile name"))
        data.setdefault("status", "draft")
        # T114 migration: an old manifest's dead settings["notes"]
        # key is dropped here, in memory and on disk.
        _migrate_project_file(data, manifest)
        # A legacy status reads as its current word (T53): a
        # v0.1-v0.12 "trained" project is "done" now. The file on
        # disk is untouched — the next write persists the new word.
        data["status"] = normalize_status(data.get("status", "draft"))
        # Default the metamorph block in memory (T37): a missing,
        # null, or wrong-type block reads as the default instead of
        # crashing the next reader. The file on disk is untouched —
        # the lists still see the raw block and can warn about it.
        block = data.get("metamorph")
        if not isinstance(block, dict):
            data["metamorph"] = {"mode": DEFAULT_METAMORPH_MODE, "notes": ""}
        elif block.get("mode") not in METAMORPH_MODES:
            block["mode"] = DEFAULT_METAMORPH_MODE
        return data

    def create_project(
        self,
        profile: str,
        slug: str,
        *,
        display_name: str = "",
        dataset_ref: str = "",
        settings: dict | None = None,
        settings_source: str | None = None,
        metamorph_mode: str = "morph",
        metamorph_notes: str = "",
        created: str | None = None,
        updated: str | None = None,
    ) -> dict:
        profile = validate_slug(profile, "profile name")
        slug = validate_slug(slug, "project name")
        # The profile must exist first.
        self.get_profile(profile)
        # R37: the text fields and the settings are type-checked
        # before anything is stored — a non-text display name or a
        # non-object settings value is refused in plain words.
        display_name = _require_text(display_name, "display_name")
        dataset_ref = _require_text(dataset_ref, "dataset_ref")
        if settings is not None and not isinstance(settings, dict):
            raise StellaError(
                "settings must be an object, "
                f"not {type(settings).__name__}"
            )
        if metamorph_mode not in METAMORPH_MODES:
            raise StellaError(
                f"metamorph mode must be one of {', '.join(METAMORPH_MODES)}"
            )
        # T177: notes are text — a non-string (an int from a
        # hand-edited manifest, say) is refused here, not stored
        # for a future notes reader to trip over. None counts as
        # absent, the same convention as the import validator.
        if metamorph_notes is None:
            metamorph_notes = ""
        if not isinstance(metamorph_notes, str):
            raise StellaError(
                "notes must be text, not "
                f"{type(metamorph_notes).__name__}"
            )
        pdir = self.project_dir(profile, slug)
        if (pdir / "project.json").exists():
            raise StellaError(
                f"project {slug!r} already exists in profile {profile!r}"
            )
        # Settings: no explicit settings means this PC picks them
        # (auto-config, measured now); explicit settings are the
        # caller's and are validated but never recomputed. R88: an
        # explicit settings_source (an import restoring one) wins
        # over the inference — "auto" re-resolves for this PC
        # rather than freezing the source PC's values, and
        # "manual" keeps the passed values. None means "infer as
        # before" (no settings reads as auto, explicit ones as
        # manual), so old callers are untouched.
        if settings_source is not None and settings_source not in SETTINGS_SOURCES:
            raise StellaError(
                "settings source must be one of "
                f"{', '.join(SETTINGS_SOURCES)}"
            )
        if settings_source == "auto" or (
            settings is None and settings_source is None
        ):
            measurement = measure_pc(self.home)
            # R78: the disk and CPU readings shape the recipe too.
            # The model size is not resolved here (the base lives
            # on the profile, and reading its metadata could
            # fetch) — the run-start re-resolve supplies it before
            # any training happens.
            computed = compute_settings(
                measurement["ram_available_gb"],
                disk_free_gb=measurement["disk_free_gb"],
                cpu_count=measurement["cpu_count"],
            )
            merged = dict(DEFAULT_SETTINGS)
            merged.update(computed)
            settings_source = "auto"
        else:
            merged = dict(DEFAULT_SETTINGS)
            merged.update(settings or {})
            settings_source = "manual"
        merged = validate_settings(merged)
        data = {
            "stella_version": STELLA_VERSION,
            "kind": "project",
            "name": slug,
            "display_name": display_name or slug,
            "profile": profile,
            "dataset_ref": dataset_ref or "",
            "settings": merged,
            "settings_source": settings_source,
            "metamorph": {"mode": metamorph_mode, "notes": metamorph_notes or ""},
            "status": "draft",
            # T118: an import restores the original timestamps —
            # see create_profile.
            "created": (
                created if isinstance(created, str) and created
                else utc_now()
            ),
        }
        if isinstance(updated, str) and updated:
            data["updated"] = updated
        (pdir / "checkpoints").mkdir(parents=True, exist_ok=True)
        _write_json(pdir / "project.json", data)
        (pdir / "notes.md").write_text(
            f"# {display_name or slug}\n\nNotes for this fine-tune.\n",
            encoding="utf-8",
        )
        return data

    def update_project(self, profile: str, project: str, **fields) -> dict:
        data = self.get_project(profile, project)
        allowed = {
            "display_name",
            "dataset_ref",
            "settings",
            "settings_source",
            "metamorph",
            "status",
        }
        settings_changed = False
        for key, value in fields.items():
            if key not in allowed:
                raise StellaError(f"cannot change {key!r} on a project")
            # R37: the plain text fields are type-checked, like the
            # profile update — the settings/metamorph/status
            # branches below already validate their own shapes.
            if key in ("display_name", "dataset_ref"):
                value = _require_text(value, key)
                fields[key] = value
            if key == "metamorph":
                if not isinstance(value, dict):
                    raise StellaError("metamorph must be an object")
                # Read the stored block through the shared reader
                # (T37): a missing/null/wrong-type block defaults
                # instead of raising KeyError/TypeError.
                mode = value.get("mode", metamorph_mode(data))
                if mode not in METAMORPH_MODES:
                    raise StellaError(
                        f"metamorph mode must be one of "
                        f"{', '.join(METAMORPH_MODES)}"
                    )
                old_block = data.get("metamorph")
                old_notes = (
                    old_block.get("notes", "")
                    if isinstance(old_block, dict)
                    else ""
                )
                # T177: the same notes-type check as create — a
                # non-string is refused at both write points.
                # None counts as absent, as in create_project.
                # Only notes being WRITTEN are checked: stored
                # notes from an old bad manifest are normalized
                # to "" instead of failing an unrelated update.
                if "notes" in value:
                    new_notes = value["notes"]
                    if new_notes is None:
                        new_notes = ""
                    if not isinstance(new_notes, str):
                        raise StellaError(
                            "notes must be text, not "
                            f"{type(new_notes).__name__}"
                        )
                else:
                    new_notes = (
                        old_notes if isinstance(old_notes, str) else ""
                    )
                data["metamorph"] = {
                    "mode": mode,
                    "notes": new_notes,
                }
                continue
            if key == "settings":
                if not isinstance(value, dict):
                    raise StellaError("settings must be an object")
                old = data.get("settings")
                merged = dict(old) if isinstance(old, dict) else dict(DEFAULT_SETTINGS)
                merged.update(value)
                data["settings"] = validate_settings(merged)
                settings_changed = True
                continue
            if key == "settings_source":
                if value not in SETTINGS_SOURCES:
                    raise StellaError(
                        f"settings source must be one of "
                        f"{', '.join(SETTINGS_SOURCES)}"
                    )
                data[key] = value
                continue
            if key == "status":
                # T53: status is a validated enum — anything else
                # is rejected. A legacy alias ("trained") is
                # accepted and stored as its current word ("done"),
                # never persisted as the old word. Every real
                # transition stamps status_changed.
                value = normalize_status(value)
                if value not in PROJECT_STATUSES:
                    raise StellaError(
                        f"status must be one of "
                        f"{', '.join(PROJECT_STATUSES)}, not {value!r}"
                    )
                if normalize_status(data.get("status")) != value:
                    data["status_changed"] = utc_now()
                data["status"] = value
                continue
            data[key] = value
        # Explicit settings are a human choice: the project becomes
        # manual, unless the caller named the source itself (the
        # run-start re-resolve passes "auto" back in).
        if settings_changed and "settings_source" not in fields:
            data["settings_source"] = "manual"
        data["updated"] = utc_now()
        pdir = self.project_dir(profile, project)
        _write_json(pdir / "project.json", data)
        return data

    def rename_project(self, profile: str, project: str, new_slug: str) -> dict:
        profile = validate_slug(profile, "profile name")
        project = validate_slug(project, "project name")
        new_slug = validate_slug(new_slug, "new project name")
        src = self.project_dir(profile, project)
        dst = self.project_dir(profile, new_slug)
        if not (src / "project.json").exists():
            raise StellaError(f"no project named {project!r} in profile {profile!r}")
        if (dst / "project.json").exists():
            raise StellaError(f"project {new_slug!r} already exists")
        data = self.get_project(profile, project)
        data["name"] = new_slug
        if data.get("display_name") == project:
            data["display_name"] = new_slug
        data["updated"] = utc_now()
        _write_json(src / "project.json", data)
        src.rename(dst)
        return self.get_project(profile, new_slug)

    def delete_project(self, profile: str, project: str) -> Path:
        """Delete a project — to the trash (T23), not gone: the
        folder moves to trash/<profile>-<project>-<date>/ with its
        checkpoints and notes intact. Returns the trash path."""
        pdir = self.project_dir(profile, project)
        if not (pdir / "project.json").exists():
            raise StellaError(f"no project named {project!r} in profile {profile!r}")
        return self._move_to_trash(
            pdir,
            f"{validate_slug(profile, 'profile name')}-"
            f"{validate_slug(project, 'project name')}",
        )

    def purge_project(self, profile: str, project: str) -> None:
        """Delete a project forever, no trash (T87 `--purge`):
        the CLI's permanent removal. The project must exist."""
        pdir = self.project_dir(profile, project)
        if not (pdir / "project.json").exists():
            raise StellaError(f"no project named {project!r} in profile {profile!r}")
        self._destroy_project(profile, project)

    def clone_project(
        self, profile: str, project: str, new_slug: str,
        target_profile: str | None = None,
    ) -> dict:
        """Copy a project under a new name (T112): the same
        dataset, settings, and metamorph mode (notes included —
        they say why the mode was picked), zero checkpoints, no
        adapter, and fresh notes with a "cloned from X" header
        line. The original is untouched. A name that already
        exists is refused, like any other create. When the
        dataset file lives inside the source project (a bundled
        import), the file is copied into the clone too, so the
        clone's dataset ref still resolves. `target_profile`
        (T121) clones into a different profile — a profile clone
        copying its projects — instead of the source profile."""
        profile = validate_slug(profile, "profile name")
        project = validate_slug(project, "project name")
        new_slug = validate_slug(new_slug, "new project name")
        dst_profile = validate_slug(
            target_profile if target_profile is not None else profile,
            "profile name",
        )
        src = self.get_project(profile, project)
        block = src.get("metamorph")
        metamorph_notes = (
            block.get("notes", "")
            if isinstance(block, dict)
            else ""
        )
        # A custom display name travels; a default one (equal to
        # the slug) becomes the new slug instead of lying about
        # which project it is.
        display = src.get("display_name", project)
        if display == project:
            display = ""
        data = self.create_project(
            dst_profile,
            new_slug,
            display_name=display,
            dataset_ref=src.get("dataset_ref", ""),
            settings=dict(src.get("settings", {})),
            # v0.42.0 (S25): the settings source travels too, the
            # way import preserves it (R88) - an auto clone stays
            # auto (its settings re-pick at run start) and a
            # manual clone stays manual, instead of every clone
            # freezing the resolved values as hand-set ones.
            settings_source=src.get("settings_source"),
            metamorph_mode=metamorph_mode(src),
            metamorph_notes=metamorph_notes,
        )
        ref = src.get("dataset_ref", "")
        if ref and ref == Path(ref).name:
            src_file = self.project_dir(profile, project) / ref
            if src_file.is_file():
                shutil.copy2(
                    src_file,
                    self.project_dir(dst_profile, new_slug) / ref,
                )
        # v0.43.0 (S52): the clone's first notes are written
        # WITHOUT the rotating backup. write_notes would rotate
        # the starter notes create_project just wrote into
        # notes.md.1, so every clone was born holding a backup
        # of notes nobody wrote — an edit history it does not
        # have. Real note edits still rotate, as before.
        self.write_notes(
            dst_profile,
            new_slug,
            f"# {data.get('display_name', new_slug)}\n\n"
            f"Cloned from {project}.\n",
            rotate=False,
        )
        return data

    # -- notes ------------------------------------------------------
    def read_notes(self, profile: str, project: str) -> str:
        pdir = self.project_dir(profile, project)
        notes = pdir / "notes.md"
        if not notes.is_file():
            return ""
        try:
            return notes.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            # R7: bad bytes in one project's notes are a plain
            # error naming the file, not a raw traceback — and
            # never a reason for the whole list to fail.
            raise StellaError(
                f"the notes for project {project!r} have characters "
                f"Stella cannot read: {exc}"
            ) from exc

    def write_notes(
        self, profile: str, project: str, text: str, *,
        rotate: bool = True,
    ) -> None:
        pdir = self.project_dir(profile, project)
        if not (pdir / "project.json").exists():
            raise StellaError(f"no project named {project!r} in profile {profile!r}")
        notes = pdir / "notes.md"
        # The rotating single backup (T119): the previous version
        # is kept as notes.md.1, so a mistaken save loses nothing.
        # Restore by moving notes.md.1 back over notes.md (the
        # README documents it). No backup on the first save —
        # there is nothing previous to keep. rotate=False is for
        # a first write replacing auto-generated starter notes
        # (a clone's fresh notes, v0.43.0 S52): there is no edit
        # history to protect yet, so no backup is made.
        if rotate and notes.is_file():
            shutil.copy2(notes, pdir / "notes.md.1")
        notes.write_text(text, encoding="utf-8")

    # -- profile notes (T166) ---------------------------------------
    # The same pattern as project notes, one level up: why this
    # profile exists, what it is for, what was learned about its
    # base. The file lives in the profile dir, so a rename moves
    # it along (rename renames the whole folder) and a delete
    # trashes it with the profile.
    def read_profile_notes(self, profile: str) -> str:
        pdir = self.profile_dir(profile)
        notes = pdir / "notes.md"
        if not notes.is_file():
            return ""
        try:
            return notes.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            # R7: the same bad-bytes guard as read_notes.
            raise StellaError(
                f"the notes for profile {profile!r} have characters "
                f"Stella cannot read: {exc}"
            ) from exc

    def write_profile_notes(self, profile: str, text: str) -> None:
        pdir = self.profile_dir(profile)
        if not (pdir / "profile.json").exists():
            raise StellaError(f"no profile named {profile!r}")
        notes = pdir / "notes.md"
        # The same rotating single backup as project notes (T119).
        if notes.is_file():
            shutil.copy2(notes, pdir / "notes.md.1")
        notes.write_text(text, encoding="utf-8")

    # -- import/export history (T179) --------------------------------
    # One JSON line per export/import in the home: what went where,
    # and when. Small by design — the log is trimmed to the newest
    # 200 entries whenever it grows past 500, so it never becomes
    # a second database. A bad line is skipped on read, never fatal:
    # the history is a record, not a gate.
    HISTORY_FILE = "history.jsonl"
    HISTORY_KEEP = 200
    HISTORY_TRIM_AT = 500

    def record_history(self, entry: dict) -> None:
        """Append one history entry (T179): {"kind": "export" |
        "import", "package": "project" | "profile", "profile",
        "project" ("" for a profile package), "path"}. The time
        is stamped here, so callers never format one."""
        record = {
            "when": utc_now(),
            "kind": entry.get("kind", ""),
            "package": entry.get("package", ""),
            "profile": entry.get("profile", ""),
            "project": entry.get("project", ""),
            "path": str(entry.get("path", "")),
        }
        self.home.mkdir(parents=True, exist_ok=True)
        log = self.home / self.HISTORY_FILE
        with log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        try:
            lines = log.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            # R7: a bad byte in the history file is not a reason
            # to fail the record — the new entry is already written.
            return
        if len(lines) > self.HISTORY_TRIM_AT:
            log.write_text(
                "\n".join(lines[-self.HISTORY_KEEP:]) + "\n",
                encoding="utf-8",
            )

    def read_history(self) -> list[dict]:
        """Every history entry, oldest first (T179)."""
        log = self.home / self.HISTORY_FILE
        if not log.is_file():
            return []
        out = []
        try:
            lines = log.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            # R7: a bad byte in the history file reads as no
            # history, not a crash.
            return []
        for line in lines:
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                out.append(entry)
        return out
