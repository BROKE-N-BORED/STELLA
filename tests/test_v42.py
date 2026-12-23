"""STELLA v0.42.0 tests - the P2 second-half batch (S23-S37) of
the 2026-12-22 review task list.

One fix per task: the hub lookup stops offering vision variants
for plain text tags, distill strips teacher think blocks, clone
keeps the settings source, profile export names skipped damaged
projects, the profiles list labels tag and base honestly, a No
at a confirming prompt prints a kept JSON document, export
commands hold the size line until the export returns, doctor
and script texts name the double-click first, uninstall names
the Hugging Face and pip caches, the training install finish
message leads with the window, the probe gate fails closed on
stale results, validation loss slices before tokenizing, the
fixed-wait tests poll instead of sleeping, the gui marker
covers every window file, and the installer receipt, press-dip
filter and debug-log CLI get direct in-process tests.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import stella.cli as cli_mod
import stella.export as export_mod
from stella.debug_log import main as debug_log_main
from stella.distill import distill_dataset
from stella.hub_lookup import _repo_matches_model
from stella.install import read_receipt, write_receipt
from stella.model import STELLA_VERSION, Store
from stella.probe import probe_gate
from test_cli import run_cli
from test_distill import TEACHER, fake_teacher, make_prompts, read_rows

ROOT = Path(__file__).resolve().parent.parent


def test_version_is_current():
    assert STELLA_VERSION == "0.42.0"


# -- S23: hub lookup variant mirroring --------------------------------


def test_hub_lookup_rejects_vision_variant_for_plain_tag():
    # The live probe: granite4.1:3b was offered a vision build.
    assert _repo_matches_model(
        "EMD123/granite-4.1-3b-vision", "granite4.1:3b"
    ) is False
    assert _repo_matches_model(
        "some/granite-4.1-3b-vl", "granite4.1:3b"
    ) is False


def test_hub_lookup_still_finds_plain_and_matching_variants():
    assert _repo_matches_model(
        "some/granite-4.1-3b", "granite4.1:3b"
    ) is True
    # A tag that itself carries the variant still matches.
    assert _repo_matches_model(
        "some/model-3b-vision", "model-vision:3b"
    ) is True


# -- S24: distill strips think blocks ---------------------------------


@pytest.fixture()
def teacher_up(monkeypatch):
    import stella.distill as distill_mod

    monkeypatch.setattr(
        distill_mod.ollama_client, "reachable", lambda url=None: True
    )
    monkeypatch.setattr(
        distill_mod.ollama_client,
        "list_models",
        lambda url=None: [TEACHER, "lfm3:1.7b"],
    )


def test_distill_saves_the_answer_not_the_thinking(
    seeded, teacher_up, tmp_path
):
    prompts = make_prompts(
        tmp_path, ["What is 2+2? Answer with just the number.",
                   "name a color", "think only"]
    )
    answers = {
        "What is 2+2? Answer with just the number.":
            "<think>a long reasoning trace</think>\n\n4",
        "name a color": "<think>hmm</think>blue",
        "think only": "<think>all scratch, no answer</think>",
    }
    report = distill_dataset(
        seeded, "lfm3-tool", "tool-calls", TEACHER, prompts,
        _generate=fake_teacher(answers),
    )
    rows = read_rows(seeded)
    by_prompt = {r["prompt"]: r["completion"] for r in rows}
    assert by_prompt["What is 2+2? Answer with just the number."] == "4"
    assert by_prompt["name a color"] == "blue"
    assert "think only" not in by_prompt
    # The think-only reply counts with the empty answers.
    assert report["skipped_empty"] == 1
    assert report["kept"] == 2


# -- S25: clone keeps the settings source ------------------------------


def test_clone_project_preserves_settings_source(store):
    store.create_profile("p1", ollama_tag="x:1b")
    auto = store.create_project("p1", "auto-proj")
    assert auto["settings_source"] == "auto"
    clone = store.clone_project("p1", "auto-proj", "auto-clone")
    assert clone["settings_source"] == "auto"
    assert store.get_project("p1", "auto-clone")["settings_source"] == "auto"

    manual = store.create_project(
        "p1", "manual-proj", settings={"rank": 8}
    )
    assert manual["settings_source"] == "manual"
    clone = store.clone_project("p1", "manual-proj", "manual-clone")
    assert clone["settings_source"] == "manual"
    assert (
        store.get_project("p1", "manual-clone")["settings_source"]
        == "manual"
    )


# -- S26: export names skipped damaged projects ------------------------


def _seed_profile_with_damaged_project(store):
    store.create_profile("p1", ollama_tag="x:1b")
    store.create_project("p1", "healthy")
    store.create_project("p1", "broken")
    manifest = store.project_dir("p1", "broken") / "project.json"
    manifest.write_text("[1, 2, 3]", encoding="utf-8")


def test_export_profile_names_skipped_damaged_project(store, tmp_path):
    _seed_profile_with_damaged_project(store)
    out = export_mod.export_profile(
        store, "p1", tmp_path, include_projects=True
    )
    skipped = getattr(out, "skipped_damaged_projects", [])
    assert [s["name"] for s in skipped] == ["broken"]
    readme = (out / "README.md").read_text(encoding="utf-8")
    assert "broken" in readme
    assert "NOT in this package" in readme
    # The healthy project still exported.
    manifest = json.loads((out / "manifest.json").read_text())
    assert [p["name"] for p in manifest["projects"]] == ["healthy"]


def test_export_profile_cli_names_skipped_damaged_project(home, tmp_path):
    store = Store(home)
    _seed_profile_with_damaged_project(store)
    dest = tmp_path / "pkgs"
    res = run_cli(home, "export-profile", "p1", str(dest), "--with-projects")
    assert res.returncode == 0, res.stdout + res.stderr
    assert "Warning" in res.stdout
    assert "broken" in res.stdout
    assert "damaged" in res.stdout


# -- S27: profiles list labels -----------------------------------------


def test_profiles_list_prints_tag_and_base_labelled(home):
    run_cli(home, "create-profile", "p1", "--tag", "tagx:2b",
            "--base", "Org/Base-1B")
    run_cli(home, "create-profile", "p2", "--tag", "only:1b")
    run_cli(home, "create-profile", "p3")
    res = run_cli(home, "profiles")
    assert res.returncode == 0
    lines = {ln.split("\t")[0]: ln for ln in res.stdout.splitlines()}
    assert "tag: tagx:2b" in lines["p1"]
    assert "base: Org/Base-1B" in lines["p1"]
    assert "tag: only:1b" in lines["p2"]
    # A profile with neither field shows a dash for each.
    assert "tag: -" in lines["p3"]
    assert "base: -" in lines["p3"]
    # The --json document is unchanged in shape.
    res = run_cli(home, "--json", "profiles")
    doc = json.loads(res.stdout)
    row = next(r for r in doc if r["name"] == "p1")
    assert row["ollama_tag"] == "tagx:2b"
    assert row["base_ref"] == "Org/Base-1B"


# -- S28: the No path prints a kept JSON document ----------------------


def _run_cli_input(home, args, text):
    env = dict(os.environ)
    env["STELLA_HOME"] = str(home)
    return subprocess.run(
        [sys.executable, "-m", "stella.cli", *args],
        cwd=ROOT, env=env, capture_output=True, text=True,
        input=text, timeout=60,
    )


def test_no_at_purge_prompt_prints_kept_json(home):
    run_cli(home, "create-profile", "p1", "--tag", "x:1b")
    res = _run_cli_input(
        home, ["--json", "delete-profile", "p1", "--purge"], "n\n"
    )
    assert res.returncode == 0, res.stdout + res.stderr
    doc = json.loads(res.stdout)
    assert doc["ok"] is True
    assert doc["action"] == "kept"
    assert doc["deleted"] is False
    assert "Kept profile" in res.stderr
    # Nothing was deleted.
    assert Store(home).get_profile("p1")


def test_no_at_delete_checkpoint_prints_kept_json(home, tmp_path):
    store = Store(home)
    store.create_profile("p1", ollama_tag="x:1b")
    store.create_project("p1", "proj")
    ckpt = store.project_dir("p1", "proj") / "checkpoints" / "step-5"
    ckpt.mkdir(parents=True)
    (ckpt / "training_state.json").write_text(
        json.dumps({"step": 5, "loss": 1.0, "epoch": 1})
    )
    res = _run_cli_input(
        home,
        ["--json", "delete-checkpoint", "p1", "proj", "5"],
        "n\n",
    )
    assert res.returncode == 0, res.stdout + res.stderr
    doc = json.loads(res.stdout)
    assert doc["action"] == "kept"
    assert doc["deleted"] is False
    assert ckpt.is_dir()


def test_no_in_plain_mode_prints_no_json(home):
    run_cli(home, "create-profile", "p1", "--tag", "x:1b")
    res = _run_cli_input(home, ["delete-profile", "p1", "--purge"], "n\n")
    assert res.returncode == 0
    assert res.stdout == ""
    assert "Kept profile" in res.stderr


# -- S29: no size line before a refusal --------------------------------


def test_export_adapter_refusal_prints_no_size_line(home, tmp_path):
    store = Store(home)
    store.create_profile("p1", ollama_tag="x:1b")
    store.create_project("p1", "proj")
    dest = tmp_path / "pkgs"
    # Untrained adapter: the export refuses; no size line first.
    res = run_cli(home, "export-adapter", "p1", "proj", str(dest))
    assert res.returncode != 0
    assert "Package size" not in res.stdout


def test_export_onto_existing_folder_prints_no_size_line(home, tmp_path):
    store = Store(home)
    store.create_profile("p1", ollama_tag="x:1b")
    store.create_project("p1", "proj")
    dest = tmp_path / "pkgs"
    res = run_cli(home, "export-profile", "p1", str(dest))
    assert res.returncode == 0, res.stdout + res.stderr
    # Success keeps both size lines.
    assert "Package size: about" in res.stdout
    assert "Exported to" in res.stdout
    res = run_cli(home, "export-profile", "p1", str(dest))
    assert res.returncode != 0
    assert "Package size" not in res.stdout


# -- S30: double-click first -------------------------------------------


def test_doctor_check_messages_name_repair_stella_first(tmp_path):
    from stella.doctor import run_checks
    from test_doctor import _fake_tree

    tree = _fake_tree(tmp_path, venv=True)
    home = tmp_path / "home"
    home.mkdir()
    checks = run_checks(tree, home, fix=False)
    details = " ".join(c.detail for c in checks)
    assert "double-click Repair Stella" in details
    assert "run stella doctor to" not in details


def test_script_help_texts_name_the_double_click_first():
    for script, name in (
        ("install.sh", "Install Stella"),
        ("install-training.sh", "Install Stella Training"),
        ("uninstall.sh", "Uninstall Stella"),
    ):
        res = subprocess.run(
            ["bash", str(ROOT / script), "--help"],
            capture_output=True, text=True, timeout=30,
        )
        assert res.returncode == 0, script
        first = res.stdout.splitlines()[0] if res.stdout else ""
        assert "double-click" in first, (script, res.stdout)
        assert name in res.stdout, (script, res.stdout)


def test_empty_profiles_hint_spells_stella(home):
    res = run_cli(home, "profiles")
    assert res.returncode == 0
    assert "stella create-profile" in res.stdout
    assert "bash stella-cli create-profile" not in res.stdout


# -- S31: uninstall caches ----------------------------------------------


def _plant_cache(home, rel, size=4096):
    cache = home / rel
    cache.mkdir(parents=True)
    (cache / "blob.bin").write_bytes(b"x" * size)
    return cache


def test_uninstall_yes_names_hf_and_pip_caches(tmp_path):
    from test_installer import copy_tree, installed, make_home, run_script

    tree = copy_tree(tmp_path)
    home = make_home(tmp_path)
    installed(tree, home)
    hf = _plant_cache(home, ".cache/huggingface/hub")
    pip = _plant_cache(home, ".cache/pip")
    res = run_script(tree, home, "uninstall.sh", "--yes")
    assert res.returncode == 0, res.stdout + res.stderr
    assert "Hugging Face cache" in res.stdout
    assert "The pip cache in" in res.stdout
    assert "is still on this PC" in res.stdout
    # --yes asks nothing: both shared caches are kept.
    assert hf.is_dir()
    assert pip.is_dir()


def test_uninstall_offers_hf_cache_removal(tmp_path):
    from test_installer import copy_tree, installed, make_home, run_script

    tree = copy_tree(tmp_path)
    home = make_home(tmp_path)
    installed(tree, home)
    hf = _plant_cache(home, ".cache/huggingface/hub")
    env = {"STELLA_UNINSTALL_HF_CACHE_MIN_KB": "1",
           "STELLA_UNINSTALL_PIP_CACHE_MIN_KB": "102400"}
    # Answers: data question (keep), HF offer (yes). The pip
    # cache is absent and there is no wheel cache, so no other
    # prompt runs.
    res = run_script(
        tree, home, "uninstall.sh", env_extra=env, input_text="\ny\n"
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert "Hugging Face cache. Remove it?" in res.stdout
    assert "Removed the Hugging Face cache." in res.stdout
    assert not hf.exists()


# -- S32: training install finish message -------------------------------


def test_install_training_finish_message_leads_with_the_window():
    text = (ROOT / "install-training.sh").read_text()
    assert (
        "Next: open Stella from the menu; the first training run "
        "downloads" in text
    )
    assert "Next: pull the base weights" not in text


# -- S33: probe gate fails closed on stale results ----------------------


def _gate_side(total, rate=0.0):
    return {"rate": rate, "total": total, "empty": 0}


def test_probe_gate_rejects_one_prompt_result():
    result = {
        "before": _gate_side(1), "after": _gate_side(1),
        "prompts_version": 3, "probe_set": "fast",
    }
    passed, message = probe_gate(result)
    assert passed is False
    assert "Run the probe again" in message


def test_probe_gate_rejects_older_prompts_version():
    result = {
        "before": _gate_side(12), "after": _gate_side(12),
        "prompts_version": 2, "probe_set": "fast",
    }
    passed, message = probe_gate(result)
    assert passed is False
    assert "Run the probe again" in message


def test_probe_gate_rejects_wrong_total_for_the_role():
    result = {
        "before": _gate_side(12), "after": _gate_side(12),
        "prompts_version": 3, "probe_set": "fast",
    }
    passed, message = probe_gate(result, role="fast")
    assert passed is False
    assert "Run the probe again" in message


def test_probe_gate_passes_a_current_full_set_result():
    result = {
        "before": _gate_side(24), "after": _gate_side(24),
        "prompts_version": 3, "probe_set": "fast",
    }
    passed, message = probe_gate(result, role="fast")
    assert passed is True
    assert "Gate passed" in message


# -- S34: evaluate_loss slices before tokenizing ------------------------


def test_evaluate_loss_tokenizes_only_the_capped_rows(monkeypatch):
    torch = pytest.importorskip("torch")
    import stella.train as train_mod

    tokenized = []

    def fake_tokenize(tokenizer, ex, max_seq_len):
        tokenized.append(ex)
        return {"row": ex["row"]}

    monkeypatch.setattr(train_mod, "tokenize_example", fake_tokenize)
    monkeypatch.setattr(
        train_mod, "_collate", lambda tok, batch: (None, None, None)
    )

    class _Param:
        dtype = torch.float32

    class _Out:
        loss = torch.tensor(2.5)

    class _Model:
        training = False

        def parameters(self):
            return iter([_Param()])

        def eval(self):
            pass

        def train(self):
            pass

        def __call__(self, **kwargs):
            return _Out()

    examples = [{"row": i} for i in range(120)]
    loss = train_mod.evaluate_loss(
        _Model(), object(), examples, limit=50
    )
    assert loss == pytest.approx(2.5)
    assert len(tokenized) == 50
    assert [ex["row"] for ex in tokenized] == list(range(50))


# -- S37: direct in-process tests ---------------------------------------


def test_receipt_round_trip(tmp_path):
    tree = tmp_path / "tree"
    tree.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    dest = write_receipt(tree, home, "0.42.0")
    assert dest.is_file()
    data = read_receipt(tree)
    assert data["stella_version"] == "0.42.0"
    assert data["install_dir"] == str(tree)
    assert data["launcher"]
    assert data["installed_at"]
    # A re-write keeps the first installed_at.
    first = data["installed_at"]
    write_receipt(tree, home, "0.42.0")
    assert read_receipt(tree)["installed_at"] == first
    # A missing receipt reads as empty.
    assert read_receipt(tmp_path / "nowhere") == {}


def test_press_dip_filter_press_and_release(qapp):
    from PySide6.QtCore import QEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton

    from stella.style import PressDipFilter

    button = QPushButton("Press me")
    button.resize(120, 40)
    button.show()
    qapp.processEvents()
    original = button.geometry()
    filt = PressDipFilter(qapp)
    try:
        # Press: the event filter starts a dip animation.
        event = QEvent(QEvent.Type.MouseButtonPress)
        assert filt._filter.eventFilter(button, event) is False
        assert button in filt._animations
        # Release of the dip: the animation finishes, the button
        # is back at its original geometry and unregistered.
        deadline = time.monotonic() + 10
        while button in filt._animations:
            assert time.monotonic() < deadline
            QTest.qWait(50)
            qapp.processEvents()
        assert button.geometry() == original
        # A disabled button does not dip.
        button.setEnabled(False)
        filt._filter.eventFilter(button, event)
        assert button not in filt._animations
    finally:
        qapp.removeEventFilter(filt._filter)
        button.close()


def test_debug_log_cli_entry(tmp_path, capsys):
    out = tmp_path / "report.txt"
    code = debug_log_main([
        "report", "--app", "stella-test", "--version", "0.42.0",
        "--log-dir", str(tmp_path / "logs"), "--out", str(out),
    ])
    assert code == 0
    assert out.is_file()
    text = out.read_text(encoding="utf-8", errors="replace")
    assert "stella-test" in text
    assert "debug report written to" in capsys.readouterr().out
