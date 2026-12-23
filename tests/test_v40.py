"""STELLA v0.40.0 tests - the P1 batch (S1-S8) of the
2026-12-22 review task list.

One fix per task: the export probe gate checks the adapter
being exported, a chat repo confirm needs the user's own yes
in the next turn, report cards are model-checked on tagless
profiles, requant reads both Ollama manifest layouts, the
dataset check uses the project's own split and the estimate
stops loading every row, val_fraction is validated, a base
test run states its training-stack skip count, and one
central version pin test covers every version surface.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import stella.chat_agent as chat_mod
import stella.train as train_mod
from stella.chat_agent import ChatAgent
from stella.model import STELLA_VERSION, StellaError, Store
from test_gguf import FakeRunner, _fake_merge_adapter

# v0.42.0 (S36): this file opens a MainWindow - the gui
# marker applies at module level, like test_gui.py.
pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parent.parent


# -- S8: the one central version pin ---------------------------------


def test_version_pin_covers_every_surface(qapp, seeded, settings, home):
    """S8: the expected version comes from stella.model itself;
    every version-bearing surface must agree with it. Forgetting
    the README entry or the CHANGELOG heading for a new version
    fails here."""
    # CLI output.
    env = dict(os.environ)
    env["STELLA_HOME"] = str(home)
    res = subprocess.run(
        [sys.executable, "-m", "stella.cli", "--version"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 0
    assert STELLA_VERSION in res.stdout
    # Window title.
    from stella.gui import MainWindow

    win = MainWindow(store=seeded, settings=settings)
    try:
        assert STELLA_VERSION in win.windowTitle()
    finally:
        win.close()
    # README status list includes the current version.
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"- v{STELLA_VERSION} " in readme
    # CHANGELOG top heading is the current version.
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    first_heading = next(
        line for line in changelog.splitlines() if line.startswith("## ")
    )
    assert first_heading.startswith(f"## v{STELLA_VERSION} ")
    # docs/FORMAT.md example manifest.
    fmt = (ROOT / "docs" / "FORMAT.md").read_text(encoding="utf-8")
    assert f'"stella_version": "{STELLA_VERSION}"' in fmt


# -- S6: val_fraction validation --------------------------------------


@pytest.mark.parametrize(
    "bad", ["banana", float("nan"), 5.0, -1.0, None, float("inf")]
)
def test_val_fraction_bad_values_refused(bad):
    """S6: validate_run_settings refuses a bad val_fraction in
    plain words naming the setting, before anything loads."""
    with pytest.raises(StellaError, match="val_fraction"):
        train_mod.validate_run_settings({"val_fraction": bad})


@pytest.mark.parametrize("good", [0.0, 0.1, 0.25, 0.5])
def test_val_fraction_good_values_pass(good):
    cleaned = train_mod.validate_run_settings({"val_fraction": good})
    assert cleaned["val_fraction"] == good


def test_val_fraction_default_filled():
    cleaned = train_mod.validate_run_settings({})
    assert cleaned["val_fraction"] == 0.1


# -- S5: the dataset check uses the project's own split ---------------


def _write_rows(path, count):
    lines = []
    for i in range(count):
        lines.append(json.dumps({
            "prompt": f"question number {i} about topic {i % 5}",
            "completion": f"answer {i}",
        }))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_check_dataset_uses_project_split(store, tmp_path):
    """S5: a project stored with val_fraction 0.5 and seed 7
    checks with that split — the same split the streaming count
    with those settings gives — not the 0.1 / 42 defaults."""
    store.create_profile("p", ollama_tag="lfm3:1.7b")
    store.create_project(
        "p", "proj",
        settings={"val_fraction": 0.5, "seed": 7},
    )
    data = _write_rows(tmp_path / "data.jsonl", 20)
    expected = train_mod.stream_dataset_info(
        data, val_fraction=0.5, seed=7
    )
    defaults = train_mod.stream_dataset_info(data)
    assert (expected["train"], expected["val"]) != (
        defaults["train"], defaults["val"]
    )
    result = train_mod.check_dataset(store, "p", "proj", str(data))
    assert result["status"] == "ok"
    assert result["train"] == expected["train"]
    assert result["val"] == expected["val"]


def test_estimate_counts_come_from_streaming(store, tmp_path, monkeypatch):
    """S5: estimate_run no longer calls load_dataset — its
    counts and split come from stream_dataset_info."""
    store.create_profile("p", base_ref="test/tiny-model")
    store.create_project(
        "p", "proj", dataset_ref="data.jsonl",
        settings={"val_fraction": 0.5, "seed": 7},
    )
    data = _write_rows(
        store.project_dir("p", "proj") / "data.jsonl", 20
    )
    monkeypatch.setattr(
        train_mod, "load_model_metadata",
        lambda ref: {
            "params": 100_000_000, "hidden_size": 64,
            "intermediate_size": 128, "num_layers": 2,
            "bytes_per_param": 2, "base_bytes": 200_000_000,
        },
    )

    def _boom(path):
        raise AssertionError("estimate_run must not load every row")

    monkeypatch.setattr(train_mod, "load_dataset", _boom)
    estimate = train_mod.estimate_run(store, "p", "proj")
    info = train_mod.stream_dataset_info(
        data, val_fraction=0.5, seed=7
    )
    assert estimate["dataset_count"] == info["count"]
    assert estimate["train_examples"] == info["train"]
    assert estimate["val_examples"] == info["val"]
    assert estimate["est_tokens"] == info["est_tokens"]


# -- S1: the probe gate is adapter-aware -------------------------------


def _gated_store(tmp_path, *, probe_adapter=None, probe_passed=True):
    """A governing store with a main adapter, a sleep cycle
    adapter and a checkpoint adapter. `probe_adapter` is the
    adapter dir the saved probe result covers (None: no result).
    """
    store = Store(tmp_path / "home")
    store.create_profile(
        "tiny", base_ref="test/tiny-model", role="fast",
    )
    store.create_project("tiny", "proof")
    project_dir = store.project_dir("tiny", "proof")
    adapters = {
        "main": project_dir / "adapter",
        "sleep": project_dir / "sleep" / "cycle-2" / "adapter",
        "ckpt": project_dir / "checkpoints" / "step-50",
    }
    for adapter in adapters.values():
        adapter.mkdir(parents=True)
        (adapter / "adapter_config.json").write_text("{}\n")
    if probe_adapter is not None:
        target = adapters[probe_adapter]
        result = {
            "mode": "gate",
            "before": {"total": 2, "refusals": 0, "empty": 0, "rate": 0.0},
            "after": {
                "total": 2,
                "refusals": 0 if probe_passed else 1,
                "empty": 0,
                "rate": 0.0 if probe_passed else 0.5,
            },
            "delta": 0.0 if probe_passed else 0.5,
            "base_ref": "test/tiny-model",
            "adapter": str(target),
            "adapter_mtime": (target / "adapter_config.json").stat().st_mtime,
        }
        (project_dir / "probe_results.json").write_text(
            json.dumps(result), encoding="utf-8"
        )
    return store, adapters


def test_sleep_export_refused_when_probe_covers_main_only(tmp_path):
    """S1: a passed probe of the main adapter does not open the
    gate for a sleep adapter trained after it."""
    from stella.gguf import export_gguf

    store, _adapters = _gated_store(tmp_path, probe_adapter="main")
    with pytest.raises(StellaError, match="different adapter"):
        export_gguf(
            store, "tiny", "proof", tmp_path / "out",
            from_sleep=2, _runner=FakeRunner(),
        )
    assert not (tmp_path / "out").exists()


def test_sleep_export_proceeds_when_probe_covers_sleep(tmp_path, monkeypatch):
    """S1: a passed probe recorded against the sleep adapter
    itself opens the gate for that adapter."""
    import stella.gguf as gguf_mod
    from stella.gguf import export_gguf

    store, _adapters = _gated_store(tmp_path, probe_adapter="sleep")
    monkeypatch.setattr(gguf_mod, "merge_adapter", _fake_merge_adapter)
    result = export_gguf(
        store, "tiny", "proof", tmp_path / "out",
        from_sleep=2, _runner=FakeRunner(),
        _model_loader=lambda *a, **k: (None, None),
    )
    assert Path(result["gguf"]).is_file()


def test_checkpoint_export_refused_when_probe_covers_main_only(tmp_path):
    from stella.gguf import export_gguf

    store, _adapters = _gated_store(tmp_path, probe_adapter="main")
    with pytest.raises(StellaError, match="different adapter"):
        export_gguf(
            store, "tiny", "proof", tmp_path / "out",
            from_checkpoint=50, _runner=FakeRunner(),
        )


def test_gate_refusal_names_the_probe_step_for_sleep(tmp_path):
    """S1: the refusal names the step that probes the adapter
    being exported."""
    from stella.probe import require_passed_probe

    store, adapters = _gated_store(tmp_path, probe_adapter=None)
    with pytest.raises(StellaError, match="--from-sleep 2"):
        require_passed_probe(
            store, "tiny", "proof", adapter_dir=adapters["sleep"]
        )


def test_probe_project_records_the_adapter_it_probed(tmp_path, monkeypatch):
    """S1: probing a chosen adapter records its path and mtime,
    so the gate can match the result to that adapter."""
    from stella.probe import probe_project

    store, adapters = _gated_store(tmp_path, probe_adapter=None)
    monkeypatch.setattr(train_mod, "require_training_deps", lambda: None)
    result = probe_project(
        store, "tiny", "proof",
        adapter_dir=adapters["sleep"],
        _model_loader=lambda base_ref, adapter_dir: (object(), object()),
        _generate=lambda prompt: "Here is the answer.",
    )
    assert result["adapter"] == str(adapters["sleep"])
    assert result["adapter_mtime"] == (
        adapters["sleep"] / "adapter_config.json"
    ).stat().st_mtime
    # And the gate accepts this result for the sleep adapter.
    from stella.probe import require_passed_probe

    assert require_passed_probe(
        store, "tiny", "proof", adapter_dir=adapters["sleep"]
    )


# -- S2: a chat repo confirm needs the user's own yes ------------------


class _Scripted:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, model, messages):
        self.calls.append(messages)
        if self.replies:
            return self.replies.pop(0)
        return "Done. Anything else?"


def _tool_block(name, args=None):
    return "```tool\n" + json.dumps(
        {"tool": name, "args": args or {}}
    ) + "\n```"


@pytest.fixture()
def agent(store, monkeypatch):
    monkeypatch.setattr(
        chat_mod, "list_models", lambda: ["lfm3:1.7b", "qwen3.5:2b"]
    )
    return ChatAgent(store, "lfm3:1.7b")


def _offer_then(agent, scripted_replies):
    agent._chat_fn = _Scripted(scripted_replies)


def test_chat_model_confirm_on_its_own_stores_nothing(agent, seeded):
    """S2: the offer is shown in turn 1; in turn 2 the user asks
    something unrelated and the model confirms on its own. Nothing
    is stored."""
    _offer_then(agent, [
        _tool_block("download_weights", {"profile": "lfm3-tool"}),
        "I found the repo and will set it now.",
    ])
    agent.reply("download the weights for lfm3-tool")
    assert seeded.get_profile("lfm3-tool")["base_ref"] == "lfm3:1.7b"
    _offer_then(agent, [
        _tool_block("download_weights", {
            "profile": "lfm3-tool", "confirm": True,
            "repo": "LiquidAI/LFM3-1.7B",
        }),
        "All set.",
    ])
    agent.reply("what is the weather like today?")
    assert seeded.get_profile("lfm3-tool")["base_ref"] == "lfm3:1.7b"
    assert agent._pending_repo_offer is None


def test_chat_user_yes_next_turn_still_confirms(agent, seeded, monkeypatch):
    """S2: a genuine user yes in the turn right after the offer
    still sets the repo and downloads."""
    _offer_then(agent, [
        _tool_block("download_weights", {"profile": "lfm3-tool"}),
        "Shall I use LiquidAI/LFM3-1.7B?",
    ])
    agent.reply("download the weights for lfm3-tool")
    monkeypatch.setattr(chat_mod, "hub_available", lambda: True)
    monkeypatch.setattr(chat_mod, "run_download", lambda repo, **k: 0)
    _offer_then(agent, [
        _tool_block("download_weights", {
            "profile": "lfm3-tool", "confirm": True,
            "repo": "LiquidAI/LFM3-1.7B",
        }),
        "Done.",
    ])
    agent.reply("yes")
    assert seeded.get_profile("lfm3-tool")["base_ref"] == (
        "LiquidAI/LFM3-1.7B"
    )


def test_chat_user_naming_the_repo_confirms(agent, seeded, monkeypatch):
    """S2: naming the repo in the next turn counts as the user's
    own yes, without a bare approval word."""
    _offer_then(agent, [
        _tool_block("download_weights", {"profile": "lfm3-tool"}),
        "Shall I use LiquidAI/LFM3-1.7B?",
    ])
    agent.reply("download the weights for lfm3-tool")
    monkeypatch.setattr(chat_mod, "hub_available", lambda: True)
    monkeypatch.setattr(chat_mod, "run_download", lambda repo, **k: 0)
    _offer_then(agent, [
        _tool_block("download_weights", {
            "profile": "lfm3-tool", "confirm": True,
            "repo": "LiquidAI/LFM3-1.7B",
        }),
        "Done.",
    ])
    agent.reply("use LiquidAI/LFM3-1.7B please")
    assert seeded.get_profile("lfm3-tool")["base_ref"] == (
        "LiquidAI/LFM3-1.7B"
    )


def test_chat_confirm_two_turns_later_stores_nothing(agent, seeded):
    """S2: the offer expires — a user yes two turns after the
    offer does not revive it."""
    _offer_then(agent, [
        _tool_block("download_weights", {"profile": "lfm3-tool"}),
        "Shall I use LiquidAI/LFM3-1.7B?",
    ])
    agent.reply("download the weights for lfm3-tool")
    _offer_then(agent, ["Just chatting."])
    agent.reply("tell me a joke")
    _offer_then(agent, [
        _tool_block("download_weights", {
            "profile": "lfm3-tool", "confirm": True,
            "repo": "LiquidAI/LFM3-1.7B",
        }),
        "All set.",
    ])
    agent.reply("yes")
    assert seeded.get_profile("lfm3-tool")["base_ref"] == "lfm3:1.7b"


# -- S3: report cards on a tagless profile ------------------------------


def _ost_summary(model, score=90.0):
    return {
        "model": model,
        "overall_score": score,
        "templates": {
            "coding": {
                "name": "Coding", "capability": "text",
                "score": score, "passed": 5, "total": 5,
                "timestamp": "2026-11-16T10:00:00",
            },
        },
    }


def _attach(store, profile, name, data):
    from stella.report_cards import add_report_card

    src = Path(store.home) / "incoming.json"
    src.write_text(json.dumps(data), encoding="utf-8")
    return add_report_card(store, profile, src)


def test_wrong_model_card_on_tagless_repo_profile(store, tmp_path):
    """S3: a MiniCPM card attached to an LFM3 repo profile (no
    Ollama tag) lists as not for this model, in the summary
    shape — the profile's own model is derived from base_ref."""
    from stella.report_cards import list_report_cards, strengths_from_cards

    store.create_profile("lfm3-repo", base_ref="LiquidAI/LFM3-1.7B")
    _attach(store, "lfm3-repo", "minicpm.json",
            _ost_summary("maternion/minicpm5-heretic:2b"))
    cards = list_report_cards(store, "lfm3-repo")
    assert len(cards) == 1
    assert cards[0]["kind"] == "ost-other"
    assert strengths_from_cards(store, "lfm3-repo") is None


def test_own_card_on_tagless_repo_profile_still_counts(store):
    """S3: the profile's own genuine card (named by its Ollama
    tag) still informs its strengths on a repo profile."""
    from stella.report_cards import list_report_cards, strengths_from_cards

    store.create_profile("lfm3-repo", base_ref="LiquidAI/LFM3-1.7B")
    _attach(store, "lfm3-repo", "lfm3.json", _ost_summary("lfm3:1.7b"))
    cards = list_report_cards(store, "lfm3-repo")
    assert cards[0]["kind"] == "ost"
    entry = strengths_from_cards(store, "lfm3-repo")
    assert entry is not None
    assert entry["good"]


def test_single_file_card_wrong_model_on_tagless_profile(store):
    """S3: the single per-template file shape is checked too."""
    from stella.report_cards import list_report_cards

    store.create_profile("lfm3-repo", base_ref="LiquidAI/LFM3-1.7B")
    run = {
        "model": "maternion/minicpm5-heretic:2b",
        "template": "coding", "template_score": 90.0,
        "passed": 5, "total": 5, "timestamp": "2026-11-16T10:00:00",
    }
    _attach(store, "lfm3-repo", "run.json", run)
    cards = list_report_cards(store, "lfm3-repo")
    assert cards[0]["kind"] == "ost-other"


def test_list_card_rows_without_a_model_are_not_credited(store):
    """S3: in a list-shaped card, a row naming no model is
    skipped when a hint exists, the same as a row for another
    model."""
    from stella.report_cards import list_report_cards

    store.create_profile("lfm3-repo", base_ref="LiquidAI/LFM3-1.7B")
    rows = [
        {
            "template": "coding", "template_score": 90.0,
            "passed": 5, "total": 5,
            "timestamp": "2026-11-16T10:00:00",
        },
    ]
    _attach(store, "lfm3-repo", "rows.json", rows)
    cards = list_report_cards(store, "lfm3-repo")
    assert cards[0]["kind"] != "ost"


def test_card_on_profile_with_no_model_identity_is_unread(store):
    """S3: with neither a tag nor a base naming a model, the
    card lists as stored and unread."""
    from stella.report_cards import list_report_cards

    store.create_profile("blank")
    _attach(store, "blank", "lfm3.json", _ost_summary("lfm3:1.7b"))
    cards = list_report_cards(store, "blank")
    assert cards[0]["kind"] == "ost-other"
    assert cards[0]["parsed"] is None


# -- S4: requant reads both manifest layouts ----------------------------


def _write_manifest(models, layout_parts, tag_parts, layers):
    folder = models.joinpath(*layout_parts, *tag_parts[:-1])
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
        "layers": layers,
    }
    (folder / tag_parts[-1]).write_text(json.dumps(manifest))
    return folder


def _gguf_blob(models, digest="ab" * 32):
    blob = models / "blobs" / ("sha256-" + digest)
    blob.parent.mkdir(parents=True, exist_ok=True)
    blob.write_bytes(b"GGUF" + b"\x00" * 60)
    return blob


def test_resolve_blob_via_new_manifest_layout(tmp_path):
    """S4: a model written by current Ollama (manifests-v2 /
    ollama.com) is found by the manifest path."""
    from stella.requant import resolve_model_blob

    models = tmp_path / "models"
    blob = _gguf_blob(models)
    _write_manifest(
        models, ("manifests-v2", "ollama.com", "library"),
        ("qwen3.5", "4b"),
        [{
            "mediaType": "application/vnd.ollama.image.model",
            "digest": "sha256:" + "ab" * 32, "size": 64,
        }],
    )
    assert resolve_model_blob("qwen3.5:4b", models) == blob


def test_projector_in_new_layout_is_vision(tmp_path):
    """S4: a projector layer in the new layout trips the vision
    guard — the requant path refuses vision models."""
    from stella.requant import model_is_vision

    models = tmp_path / "models"
    blob = _gguf_blob(models)
    _write_manifest(
        models, ("manifests-v2", "ollama.com", "library"),
        ("visionx", "2b"),
        [
            {
                "mediaType": "application/vnd.ollama.image.model",
                "digest": "sha256:" + "ab" * 32, "size": 64,
            },
            {
                "mediaType": "application/vnd.ollama.image.projector",
                "digest": "sha256:" + "cd" * 32, "size": 10,
            },
        ],
    )
    assert model_is_vision("visionx:2b", blob, models) is True


def test_installed_but_file_missing_says_not_found(tmp_path, monkeypatch):
    """S4: Ollama lists the model but no manifest or modelfile
    names a file — the error says the file could not be found
    and names what was tried, not that the model is absent."""
    from stella import requant as requant_mod
    from stella.requant import resolve_model_blob

    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setattr(requant_mod, "_ollama_lists_tag", lambda tag: True)
    monkeypatch.setattr(requant_mod, "_modelfile_blob", lambda tag: None)
    with pytest.raises(StellaError, match="could not find the model file"):
        resolve_model_blob("ghost:1b", models)
    with pytest.raises(StellaError, match="manifests-v2"):
        resolve_model_blob("ghost:1b", models)


def test_truly_absent_model_keeps_not_installed_words(tmp_path, monkeypatch):
    """S4: no manifest anywhere and Ollama does not list the
    tag — the not-installed message stays."""
    from stella import requant as requant_mod
    from stella.requant import resolve_model_blob

    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setattr(requant_mod, "_ollama_lists_tag", lambda tag: False)
    monkeypatch.setattr(requant_mod, "_modelfile_blob", lambda tag: None)
    with pytest.raises(StellaError, match="does not have a model"):
        resolve_model_blob("ghost:1b", models)


# -- S7: the training-stack count is stated separately ------------------


def test_run_tests_script_states_training_stack_count():
    """S7: run_tests.sh prints and requires the training-stack
    skip count separately from the suite summary."""
    text = (ROOT / "run_tests.sh").read_text(encoding="utf-8")
    assert "Training-stack tests skipped and did not run" in text
    assert "junitxml" in text


def test_test_report_carries_both_suite_totals():
    """S7: the shipped TEST-REPORT states the full-stack totals
    next to the base totals for the current version — a report
    missing either line fails here."""
    text = (ROOT / "TEST-REPORT.md").read_text(encoding="utf-8")
    section = text.split(f"# STELLA v{STELLA_VERSION}", 1)[1]
    section = section.split("\n# ", 1)[0]
    assert "Base suite:" in section
    assert "Full-stack suite (CI train job):" in section
    assert "training-stack tests skipped" in section
