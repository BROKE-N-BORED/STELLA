"""STELLA v0.38.0 tests - the P3 first half (N56-N69) of the
2026-11-19 review task list.

One fix per task: the Hub lookup posts a closing status, a new
profile is stamped updated at creation, the profile notes flap
starts closed and the report-cards list fits its rows, the repo
field example is a clearly fake repo, finish cards swap to a
past-tense title and a filled bar, a damaged dataset names
every bad line in plain words, the Put in Ollama sentence ends
at the fact on both surfaces, "pull the model" becomes
"download the model first" with the place in Stella named, the
probe status-bar refusal uses the display name in a full
sentence, the New Project dialog starts with no template
picked and a "Create project" button, the probe gate fails
closed on a missing or non-integer total, the sleep threshold
refuses nan and negatives at the CLI and in sleep_project,
validation loss says when it covers only the first 50 rows
(screen and saved report), and the Modelfile FROM line is
unquoted, the form real Ollama v0.40.16 accepted.
"""

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

import stella.cli as cli_mod
import stella.probe as probe_mod
import stella.sleep as sleep_mod
import stella.train as train_mod
from stella.model import STELLA_VERSION, StellaError, Store
from stella.probe import probe_gate
from stella.sleep import validate_threshold
from stella.train import check_dataset, val_loss_note

# v0.42.0 (S36): this file opens a MainWindow - the gui
# marker applies at module level, like test_gui.py.
pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def need_torch():
    pytest.importorskip("torch", reason="training stack not installed")
    pytest.importorskip("peft", reason="training stack not installed")


@pytest.fixture()
def window(qapp, seeded, settings):
    from stella.gui import MainWindow

    win = MainWindow(store=seeded, settings=settings)
    win.show()
    qapp.processEvents()
    if win._model_list_worker is not None:
        win._model_list_worker.wait(5000)
        qapp.processEvents()
    yield win
    from tests.test_gui import _wait_for_all_workers

    _wait_for_all_workers(win, qapp)
    if win._hub_lookup_worker is not None:
        win._hub_lookup_worker.wait(5000)
        qapp.processEvents()
    win.close()


# -- Version --------------------------------------------------------


def test_version_is_current(home):
    # v0.40.0 (S8): this pins the CURRENT version, derived from
    # STELLA_VERSION like the central pin test in test_v40.py.
    assert STELLA_VERSION
    env = dict(os.environ)
    env["STELLA_HOME"] = str(home)
    res = subprocess.run(
        [sys.executable, "-m", "stella.cli", "--version"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 0
    assert STELLA_VERSION in res.stdout


# -- N56: Hub lookup closing status -----------------------------------


def test_hub_lookup_none_posts_closing_status(window, monkeypatch):
    warned = []
    monkeypatch.setattr(window, "_warn", warned.append)
    window._on_hub_lookup_done({"state": "none", "candidates": []})
    assert window.statusBar().currentMessage() == (
        "Nothing found on Hugging Face for this model."
    )
    assert window.activity_text.text() == "Idle"
    assert warned  # the honest-ending dialog still opened


def test_hub_lookup_offline_posts_closing_status(window, monkeypatch):
    warned = []
    monkeypatch.setattr(window, "_warn", warned.append)
    window._on_hub_lookup_done({"state": "offline", "candidates": []})
    assert window.statusBar().currentMessage() == (
        "Could not reach Hugging Face."
    )
    assert window.activity_text.text() == "Idle"
    assert warned


# -- N57: new profile stamped updated ---------------------------------


def test_new_profile_updated_equals_created(store):
    prof = store.create_profile("p1", base_ref="owner/model")
    assert prof["updated"] == prof["created"]
    assert store.get_profile("p1")["updated"] == prof["created"]


def test_imported_profile_keeps_its_updated_stamp(store):
    prof = store.create_profile(
        "p1", base_ref="owner/model",
        created="2026-11-02T11:00:00+00:00",
        updated="2026-11-03T11:00:00+00:00",
    )
    assert prof["created"] == "2026-11-02T11:00:00+00:00"
    assert prof["updated"] == "2026-11-03T11:00:00+00:00"


# -- N58: profile window flaps + cards list ----------------------------


def test_profile_notes_flap_starts_closed(window):
    win = window.open_profile_window("lfm3-tool")
    assert win.notes_section.header_btn.isChecked() is False
    assert win.details_section.header_btn.isChecked() is False
    win.close()


def test_cards_list_height_capped_to_rows(window):
    win = window.open_profile_window("lfm3-tool")
    win.cards_list.addItem("Card one - 2026-11")
    win._fit_cards_list_height()
    # One row plus frame: far under the old window-filling stretch.
    assert win.cards_list.maximumHeight() < 80
    win.cards_list.addItem("Card two - 2026-11")
    win.cards_list.addItem("Card three - 2026-11")
    win._fit_cards_list_height()
    assert win.cards_list.maximumHeight() < 130
    win.close()


# -- N59: fake repo example --------------------------------------------


def test_repo_field_example_is_fake(window):
    win = window.open_profile_window("lfm3-tool")
    assert win.base_edit.placeholderText() == "owner/model-name"
    from PySide6.QtWidgets import QLabel

    labels = [w.text() for w in win.findChildren(QLabel)]
    assert any("owner/model-name" in t for t in labels)
    assert not any("LiquidAI/LFM3-1.7B" in t for t in labels)
    win.close()


# -- N60: finish cards ---------------------------------------------------


def test_finish_card_swaps_title_and_fills_bar(qapp):
    from stella.gui import JobCard

    card = JobCard()
    card.start(
        "Exporting GGUF", False, finish_title="Export done"
    )
    assert card.title_label.text() == "Exporting GGUF"
    assert card.progress.maximum() == 0  # busy bar while working
    card.finish_moment("GGUF ready.")
    assert card.title_label.text() == "Export done"
    assert card.progress.maximum() == 100
    assert card.progress.value() == 100
    card.finish()


def test_finish_card_put_in_ollama_title(qapp):
    from stella.gui import JobCard

    card = JobCard()
    card.start(
        "Putting it in Ollama", False,
        finish_title="Put in Ollama done",
    )
    card.finish_moment("thing is in Ollama now.")
    assert card.title_label.text() == "Put in Ollama done"
    assert card.progress.value() == 100
    card.finish()


# -- N61: damaged dataset, every bad line, plain words -------------------


def _write_dataset(tmp_path, lines):
    path = tmp_path / "d.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_check_dataset_names_every_bad_line(seeded, tmp_path):
    good = '{"prompt": "a", "completion": "b"}'
    path = _write_dataset(
        tmp_path, [good, "not json", "{broken", "also not json", good]
    )
    check = check_dataset(seeded, "lfm3-tool", "tool-calls", str(path))
    assert check["status"] == "invalid"
    assert check["error"] == "lines 2, 3 and 4 look damaged"
    assert check["bad_lines"] == [2, 3, 4]
    # No parser vocabulary in the headline.
    assert "JSON" not in check["error"]
    assert "Expecting" not in check["error"]
    # The structured detail is still carried.
    assert set(check["line_errors"]) == {2, 3, 4}


def test_check_dataset_single_bad_line(seeded, tmp_path):
    good = '{"prompt": "a", "completion": "b"}'
    path = _write_dataset(tmp_path, [good, "nope", good])
    check = check_dataset(seeded, "lfm3-tool", "tool-calls", str(path))
    assert check["status"] == "invalid"
    assert check["error"] == "line 2 looks damaged"
    assert check["bad_lines"] == [2]


def test_check_dataset_bad_row_shape_is_a_damaged_line(
    seeded, tmp_path
):
    good = '{"prompt": "a", "completion": "b"}'
    path = _write_dataset(
        tmp_path, [good, '{"prompt": "only"}', good]
    )
    check = check_dataset(seeded, "lfm3-tool", "tool-calls", str(path))
    assert check["status"] == "invalid"
    assert check["bad_lines"] == [2]


# -- N62: Put in Ollama sentence -----------------------------------------


def test_put_in_ollama_sentence_has_no_code_forge_clause():
    gui_src = (ROOT / "stella" / "gui.py").read_text(encoding="utf-8")
    cli_src = (ROOT / "stella" / "cli.py").read_text(encoding="utf-8")
    assert "It will show up in Code Forge's model list" not in gui_src
    assert "It will show up in Code Forge's model list" not in cli_src
    assert "is in Ollama now." in gui_src
    assert "is in Ollama now." in cli_src


# -- N63: download, not pull ----------------------------------------------


def test_requant_missing_model_says_download_first(tmp_path):
    from stella.requant import resolve_model_blob

    with pytest.raises(StellaError) as excinfo:
        resolve_model_blob("ghost:1b", tmp_path / "models")
    message = str(excinfo.value)
    assert "download the model first" in message
    assert "Download model" in message
    assert "pull" not in message.lower()


def test_distill_missing_teacher_says_download_first(monkeypatch):
    import stella.distill as distill_mod
    import stella.ollama as ollama_mod

    monkeypatch.setattr(ollama_mod, "reachable", lambda url=None: True)
    monkeypatch.setattr(
        ollama_mod, "list_models", lambda url=None: ["other:1b"]
    )
    with pytest.raises(StellaError) as excinfo:
        distill_mod._check_teacher("ghost:1b", None)
    message = str(excinfo.value)
    assert "download the model first" in message
    assert "pull" not in message.lower()


def test_no_pull_the_model_wording_left_in_stella_text():
    for name in ("requant.py", "ollama.py", "distill.py",
                 "tool_errors.py"):
        src = (ROOT / "stella" / name).read_text(encoding="utf-8")
        assert "pull the model" not in src.lower(), name


# -- N64: probe refusal in the status bar ---------------------------------


def test_probe_refusal_uses_display_name_and_full_sentence(
    window, seeded, monkeypatch, qapp
):
    from tests.test_gui import _select_session, _wait_for_job

    seeded.update_project(
        "lfm3-tool", "tool-calls", display_name="Tool Calls"
    )

    def fake_probe(store, profile, project, **kwargs):
        raise StellaError(
            "project 'tool-calls' has no trained adapter yet. "
            "Run training first, then probe."
        )

    monkeypatch.setattr(probe_mod, "probe_project", fake_probe)
    _select_session(window)
    window.run_probe_gui()
    _wait_for_job(window, qapp)
    assert window.statusBar().currentMessage() == (
        "Project Tool Calls has no trained adapter yet. "
        "Train it first, then run the probe."
    )


# -- N65: New Project dialog -----------------------------------------------


def test_new_project_dialog_starts_unset(window):
    from PySide6.QtWidgets import QDialogButtonBox

    from stella.gui import NewProjectDialog
    from stella.templates import list_templates

    dlg = NewProjectDialog(window, list_templates())
    assert dlg.template_combo.currentIndex() == -1
    assert dlg.template_name() is None
    ok_button = dlg.button_box.button(
        QDialogButtonBox.StandardButton.Ok
    )
    assert ok_button.text() == "Create project"
    # Picking the blank entry still works as an explicit pick.
    dlg.template_combo.setCurrentIndex(0)
    assert dlg.template_name() is None
    dlg.close()


# -- N66: probe gate fails closed on a bad total ---------------------------


def _gate_result(before_total, after_total):
    return {
        "before": {
            "rate": 0.0, "total": before_total, "empty": 0,
        },
        "after": {
            "rate": 0.0, "total": after_total, "empty": 0,
        },
    }


def test_probe_gate_missing_total_is_incomplete():
    result = _gate_result(18, 18)
    del result["before"]["total"]
    passed, message = probe_gate(result)
    assert passed is False
    assert "incomplete" in message


def test_probe_gate_non_integer_total_is_incomplete():
    for bad in (2.5, "18", None, True):
        passed, message = probe_gate(_gate_result(bad, 18))
        assert passed is False, bad
        assert "incomplete" in message, bad
        passed, message = probe_gate(_gate_result(18, bad))
        assert passed is False, bad


def test_probe_gate_valid_totals_still_pass():
    passed, _message = probe_gate(_gate_result(18, 18))
    assert passed is True


# -- N67: sleep threshold validation ---------------------------------------


def test_validate_threshold_refuses_nan_and_negatives():
    for bad in (math.nan, float("inf"), float("-inf"), -0.5, -1):
        with pytest.raises(StellaError):
            validate_threshold(bad)
    assert validate_threshold(0) == 0.0
    assert validate_threshold(0.10) == pytest.approx(0.10)


def test_sleep_project_refuses_nan_threshold(seeded):
    with pytest.raises(StellaError) as excinfo:
        sleep_mod.sleep_project(
            seeded, "lfm3-tool", "tool-calls", threshold=math.nan
        )
    assert "threshold" in str(excinfo.value)


def test_cli_sleep_refuses_negative_threshold(home):
    env = dict(os.environ)
    env["STELLA_HOME"] = str(home)
    res = subprocess.run(
        [
            sys.executable, "-m", "stella.cli", "sleep",
            "p1", "proj", "--threshold", "-0.5",
        ],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 1
    assert "threshold" in res.stderr


def test_cli_sleep_refuses_nan_threshold(home):
    env = dict(os.environ)
    env["STELLA_HOME"] = str(home)
    res = subprocess.run(
        [
            sys.executable, "-m", "stella.cli", "sleep",
            "p1", "proj", "--threshold", "nan",
        ],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 1
    assert "threshold" in res.stderr


# -- N68: partial validation loss disclosure --------------------------------


def test_val_loss_note_wording():
    assert val_loss_note(50) is None
    assert val_loss_note(10) is None
    assert val_loss_note(51) == "covers the first 50 of 51 rows"
    assert val_loss_note(120) == "covers the first 50 of 120 rows"


def test_replay_check_loss_note(need_torch, tmp_path, monkeypatch):
    from test_sleep import _tiny_project, tiny_model_and_tokenizer

    import stella.train as train_mod_inner

    store = _tiny_project(Store(tmp_path / "home"), tmp_path, rows=6)
    sleep_mod.sleep_project(
        store, "tiny", "proof",
        _model_loader=tiny_model_and_tokenizer, _dtype="float32",
    )
    cdir = store.project_dir("tiny", "proof") / "sleep" / "cycle-1"
    row = {"messages": [{"role": "user", "content": "Q?"},
                        {"role": "assistant", "content": "A."}]}
    old_val = [dict(row) for _ in range(60)]
    new_val = [dict(row) for _ in range(55)]

    def fake_eval(model, tokenizer, examples, **kwargs):
        return 1.0 if examples else None

    monkeypatch.setattr(train_mod_inner, "evaluate_loss", fake_eval)
    result = sleep_mod.replay_check(
        store, "tiny", "proof", cdir, old_val, new_val,
        _model_loader=tiny_model_and_tokenizer, _dtype="float32",
        max_seq_len=64,
    )
    assert result["loss_note"] is not None
    assert "first 50 of 60 rows" in result["loss_note"]
    assert "first 50 of 55 rows" in result["loss_note"]

    # Under the cap: no note.
    monkeypatch.setattr(train_mod_inner, "evaluate_loss", fake_eval)
    result = sleep_mod.replay_check(
        store, "tiny", "proof", cdir, old_val[:10], new_val[:10],
        _model_loader=tiny_model_and_tokenizer, _dtype="float32",
        max_seq_len=64,
    )
    assert result["loss_note"] is None


def test_sleep_report_carries_loss_note(tmp_path, monkeypatch):
    from test_sleep import _tiny_project

    store = _tiny_project(Store(tmp_path / "home"), tmp_path, rows=6)
    cdir = store.project_dir("tiny", "proof") / "sleep" / "cycle-1"
    (cdir / "adapter").mkdir(parents=True)
    (cdir / "adapter" / "adapter_config.json").write_text("{}\n")
    (cdir / "report.json").write_text(json.dumps({
        "cycle": 1, "status": "OK", "timestamp": "2026-11-13T00:00:00",
        "real_rows": 6, "dreamed_rows": 0, "steps": 3,
        "old_loss_before": None, "old_loss_after": None,
        "new_loss": 1.5,
    }))
    (cdir / "cycle_input.json").write_text(json.dumps({
        "real_hashes": ["h-a", "h-b"], "dreamed_hashes": [],
        "real_rows": 6, "dreamed_rows": 0,
    }))

    def fake_train(*args, **kwargs):
        work_dir = kwargs["work_dir"]
        adapter = work_dir / "adapter"
        adapter.mkdir(parents=True, exist_ok=True)
        (adapter / "adapter_config.json").write_text("{}\n")
        return {
            "stopped": False, "steps": 3, "final_loss": 1.0,
            "trainable_params": 10, "ram_estimate_gb": 0.1,
        }

    def fake_replay(*args, **kwargs):
        return {
            "status": "OK", "old_loss_before": 1.0,
            "old_loss_after": 1.0, "new_loss": 1.0,
            "old_delta_relative": 0.0, "old_val_rows": 60,
            "new_val_rows": 55,
            "loss_note": (
                "old loss covers the first 50 of 60 rows; "
                "new loss covers the first 50 of 55 rows"
            ),
        }

    monkeypatch.setattr(sleep_mod, "train_project", fake_train)
    monkeypatch.setattr(sleep_mod, "replay_check", fake_replay)
    report = sleep_mod.sleep_project(store, "tiny", "proof")
    assert report["loss_note"] is not None
    assert "first 50 of 60 rows" in report["loss_note"]
    saved = json.loads(
        (
            store.project_dir("tiny", "proof") / "sleep"
            / f"cycle-{report['cycle']}" / "report.json"
        ).read_text()
    )
    assert saved["loss_note"] == report["loss_note"]


# -- N69: Modelfile FROM format ----------------------------------------------


def test_modelfile_from_line_unquoted_with_spaces(tmp_path):
    from stella.gguf import write_modelfile

    dest = tmp_path / "my models"
    dest.mkdir()
    gguf = dest / "model.gguf"
    gguf.write_bytes(b"fake")
    modelfile, command = write_modelfile(
        gguf, dest / "Modelfile", name="tiny-proof"
    )
    first_line = modelfile.read_text().splitlines()[0]
    # The exact form real Ollama v0.40.16 accepted in the
    # 2026-12-21 probe: the path bare, spaces and all. The old
    # single-quoted form was rejected ("invalid model name").
    assert first_line == f"FROM {gguf.resolve()}"
    assert "'" not in first_line
    # The printed shell command keeps its quoting.
    assert "'" in command or '"' in command
