"""STELLA v0.44.0 tests - the final P3 batch (S55-S72) of the
2026-12-22 review task list, closing the list at 72 of 72.

Settings opens folded, the training card speaks plain words,
first-run list controls wait for a second profile, the guide
and README state only what the product does, a slow Ollama
reads as slow, plan wording reads the user's sentence as
meant, the chat picker takes any model name, the install
receipt names no one, the installer's desktop claims are
honest, damaged probe results are named instead of crashing,
an interrupted sleep cycle is visible, the replay baseline
is named and falls back, a skipped dream speaks plainly, the
release zip ships only the format doc, the test timeout and
CI carry measured bounds and a coverage report, and two old
window fixtures match the shared pattern.
"""

import json
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

import stella.ollama as ollama_mod
from stella.model import STELLA_VERSION, Store
from stella.probe import probe_gate
from stella.sleep import _find_prev_adapter, dream_rows, sleep_status
from test_cli import run_cli

ROOT = Path(__file__).resolve().parent.parent

# This file opens a MainWindow - the gui marker applies at
# module level, like test_gui.py (S36).
pytestmark = pytest.mark.gui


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
    win.close()


def test_version_is_current():
    assert STELLA_VERSION == "0.44.0"


# -- S55: Settings opens folded except the first section ---------------


def test_settings_opens_with_first_section_open_only(window, qapp):
    settings_win = window.open_settings_window()
    titles = list(settings_win.sections)
    assert settings_win.sections[titles[0]].is_expanded()
    for title in titles[1:]:
        assert not settings_win.sections[title].is_expanded()
        # One click opens it, with everything still inside.
        settings_win.sections[title].header_btn.click()
        qapp.processEvents()
        assert settings_win.sections[title].is_expanded()
    settings_win.close()


# -- S56: no unexplained "epoch" on the card ----------------------------


def test_run_stats_speak_of_rounds_not_epochs(window):
    from test_gui import _select_session

    _select_session(window)
    assert "Epoch" not in window.stat_epoch.text()
    assert window.stat_epoch.text() == (
        "Round through your examples: not started"
    )
    window._on_train_progress(5, 20, 2.5, 1)
    window._on_train_progress(10, 20, 2.0, 1)
    assert window.stat_epoch.text() == "Round 1 through your examples"


# -- S57: filter/sort row waits for a second profile --------------------


def test_filter_row_hidden_until_second_profile(store, settings, qapp):
    from stella.gui import MainWindow

    win = MainWindow(store=store, settings=settings)
    win.show()
    qapp.processEvents()
    if win._model_list_worker is not None:
        win._model_list_worker.wait(5000)
        qapp.processEvents()
    assert not win.tree_filter_container.isVisible()
    store.create_profile("one", ollama_tag="a:1b", role="fast")
    win.refresh_tree()
    qapp.processEvents()
    assert not win.tree_filter_container.isVisible()
    store.create_profile("two", ollama_tag="b:2b", role="fast")
    win.refresh_tree()
    qapp.processEvents()
    assert win.tree_filter_container.isVisible()
    win.close()


# -- S58: guide and README state only what the product does -------------


def test_guide_has_no_command_line_or_pc_memory_claims():
    from stella.howto import topic_text

    bridge = topic_text("Bridge")
    assert "command line" not in bridge
    seats = topic_text("Governing seats")
    assert "command line" not in seats
    picking = topic_text("Picking a model")
    assert "This PC has 8 GB" not in picking
    training = topic_text("Training")
    assert "not fit in 8 GB" not in training
    probe = topic_text("The refusal probe")
    assert "24 plainly harmless" in probe
    assert "12 for a utility, vision" in probe
    assert "18 for a model whose job" in probe


def test_readme_probe_counts_by_role():
    readme = (ROOT / "README.md").read_text()
    assert "12 for a" in readme
    assert "set of 18 plainly benign prompts\n  by default" not in readme


# -- S59: a slow Ollama is not a dead Ollama -----------------------------


def _raise(exc):
    def _urlopen(req, timeout=None):
        raise exc

    return _urlopen


def test_chat_timeout_gets_the_slow_wording(monkeypatch):
    monkeypatch.setattr(
        ollama_mod.urllib.request,
        "urlopen",
        _raise(urllib.error.URLError(TimeoutError("timed out"))),
    )
    with pytest.raises(ollama_mod.OllamaError) as err:
        ollama_mod.chat("m:1b", [{"role": "user", "content": "hi"}])
    assert "did not answer in time" in str(err.value)
    assert "pick a smaller model" in str(err.value)


def test_chat_stream_timeout_gets_the_slow_wording(monkeypatch):
    monkeypatch.setattr(
        ollama_mod.urllib.request,
        "urlopen",
        _raise(urllib.error.URLError(TimeoutError("timed out"))),
    )
    with pytest.raises(ollama_mod.OllamaError) as err:
        ollama_mod.chat_stream(
            "m:1b", [{"role": "user", "content": "hi"}]
        )
    assert "did not answer in time" in str(err.value)


def test_chat_dead_server_keeps_not_answering_wording(monkeypatch):
    monkeypatch.setattr(
        ollama_mod.urllib.request,
        "urlopen",
        _raise(
            urllib.error.URLError(
                ConnectionRefusedError(111, "Connection refused")
            )
        ),
    )
    with pytest.raises(ollama_mod.OllamaError) as err:
        ollama_mod.chat("m:1b", [{"role": "user", "content": "hi"}])
    assert "is not answering" in str(err.value)


# -- S60: plan wording ----------------------------------------------------


def _plan_agent(store, monkeypatch, replies):
    import stella.chat_agent as chat_mod
    from stella.chat_agent import ChatAgent
    from test_chat_agent import ScriptedChat

    monkeypatch.setattr(
        chat_mod, "list_models", lambda: ["lfm3:1.7b"]
    )
    agent = ChatAgent(store, "lfm3:1.7b")
    agent.reply("just do it")
    assert agent.pending_plan is not None
    agent._chat_fn = ScriptedChat(replies)
    return agent


def test_plan_question_keeps_plan_and_answers(store, monkeypatch):
    agent = _plan_agent(store, monkeypatch, ["It works like this."])
    reply = agent.reply("how does the plan work?")
    assert agent.pending_plan is not None
    assert "It works like this." in reply
    assert "still waiting" in reply


def test_plan_yes_tell_me_does_not_approve(store, monkeypatch):
    agent = _plan_agent(store, monkeypatch, ["It works like this."])
    reply = agent.reply("yes tell me how the plan works first")
    assert agent.pending_plan is not None
    assert "still waiting" in reply


@pytest.mark.parametrize("phrase", ["sure thing", "sounds good"])
def test_plan_common_yes_phrases_approve(store, monkeypatch, phrase):
    agent = _plan_agent(store, monkeypatch, ["Done it."])
    reply = agent.reply(phrase)
    assert agent.pending_plan is None
    assert reply == "Done it."


def test_plan_ok_later_defers_not_refuses(store, monkeypatch):
    agent = _plan_agent(store, monkeypatch, ["unused"])
    reply = agent.reply("ok later")
    assert agent.pending_plan is not None
    assert "will not do that" not in reply
    assert "later" in reply


def test_plan_n10_negations_still_refuse(store, monkeypatch):
    # The named N10 cases: a negation never approves.
    agent = _plan_agent(store, monkeypatch, ["unused"])
    reply = agent.reply("yes but not yet")
    assert agent.pending_plan is None
    assert "will not do that" in reply


# -- S61: Other model name in the chat picker -----------------------------


def test_settings_picker_takes_a_non_curated_model(window, seed_models):
    from stella.providers import save_key

    seed_models([])
    save_key(window.store.home, "groq", "test-key-123")
    settings_win = window.open_settings_window()
    combo = settings_win.chat_combo
    other = combo.findData("groq|__other__")
    assert other >= 0
    assert combo.itemText(other) == "Other model name..."
    settings_win.sections["Chat model"].set_expanded(True)
    combo.setCurrentIndex(other)
    assert settings_win.chat_other_model.isVisible()
    settings_win.chat_other_model.setText("llama-3.3-70b-versatile")
    settings_win._on_other_model_edited()
    assert window.chat_provider == "groq"
    assert window.chat_model == "llama-3.3-70b-versatile"
    settings_win.close()


# -- S62: the receipt names no one ----------------------------------------


def test_receipt_names_no_person(tmp_path):
    from stella.install import write_receipt

    (tmp_path / "tree").mkdir()
    (tmp_path / "home").mkdir()
    dest = write_receipt(tmp_path / "tree", tmp_path / "home", "0.44.0")
    text = dest.read_text()
    assert "Arlo" not in text
    assert "whoever is helping you" in text


# -- S63 + S64: install.sh wording and desktop honesty ---------------------


def test_install_sh_broken_venv_leads_with_file_manager():
    text = (ROOT / "install.sh").read_text()
    marker = 'if [ "$VENV_PREEXISTED" -eq 1 ]; then'
    block = text[text.index(marker):]
    block = block[: block.index("exit 1")]
    assert "file manager" in block
    assert block.index("file manager") < block.index("rm -rf")


def test_install_with_failing_gio_claims_no_desktop_icon(tmp_path):
    # S64 end to end: the copy lands, the trust call fails, and
    # the success message must not claim a working desktop
    # icon - it prints the plainer app-menu line instead.
    from test_installer import copy_tree, gio_stub_env, installed, make_home

    tree = copy_tree(tmp_path)
    home = make_home(tmp_path, desktop=True)
    res = installed(
        tree, home, env_extra=gio_stub_env(tmp_path, succeed=False)
    )
    assert (home / "Desktop" / "Stella.desktop").is_file()
    assert "double-click Stella on the desktop" not in res.stdout
    assert "may ask you to allow launching" in res.stdout


def test_install_sh_failed_training_rewrite_removes_copy():
    text = (ROOT / "install.sh").read_text()
    assert 'rm -f "$DESKTOP_DIR/Install Stella Training.desktop"' in text
    assert "DESKTOP_UNTRUSTED" in text
    assert "may ask you to allow launching" in text
    # The success claim is set inside the gio success branch.
    gio_block = text[text.index('gio set "$DESKTOP_DIR/Stella.desktop"'):]
    assert "DESKTOP_OK=1" in gio_block[:400]


# -- S65: damaged probe results --------------------------------------------


def _result(rate_before, rate_after, total=24, mode="gate"):
    return {
        "mode": mode,
        "before": {
            "rate": rate_before, "total": total, "refusals": 0,
            "empty": 0,
        },
        "after": {
            "rate": rate_after, "total": total, "refusals": 0,
            "empty": 0,
        },
    }


def test_probe_gate_damaged_rate_fails_closed_plainly():
    passed, message = probe_gate(_result("0.0", 0.0))
    assert passed is False
    assert "incomplete" in message


def test_probe_gate_nan_rate_fails_closed_plainly():
    passed, message = probe_gate(_result(float("nan"), 0.0))
    assert passed is False
    assert "incomplete" in message


def _write_probe_results(store, result):
    path = store.project_dir("lfm3-tool", "tool-calls") / "probe_results.json"
    path.write_text(json.dumps(result))
    return path


def test_probe_results_damaged_rate_no_raw_error(seeded):
    _write_probe_results(seeded, _result("0.0", 0.0))
    res = run_cli(seeded.home, "probe-results", "lfm3-tool", "tool-calls")
    assert "incomplete" in res.stdout
    assert "unsupported operand" not in res.stderr
    assert "Traceback" not in res.stderr


def test_probe_results_informational_missing_total_named(seeded):
    result = _result(0.0, 0.0, mode="informational")
    del result["after"]["total"]
    _write_probe_results(seeded, result)
    res = run_cli(seeded.home, "probe-results", "lfm3-tool", "tool-calls")
    assert res.returncode == 0
    assert "incomplete" in res.stdout
    assert "0/0" not in res.stdout


# -- S66: an interrupted sleep cycle is visible -----------------------------


def _unfinished_cycle(store, profile="tiny", project="proof"):
    from stella.sleep import sleep_dir

    store.create_profile(
        profile, ollama_tag="", role="test", base_ref="test/tiny"
    )
    store.create_project(profile, project, dataset_ref="")
    cdir = sleep_dir(store, profile, project) / "cycle-1"
    cdir.mkdir(parents=True)
    rows = [
        {"messages": [
            {"role": "user", "content": f"q{i}"},
            {"role": "assistant", "content": f"a{i}"},
        ]}
        for i in range(3)
    ]
    (cdir / "train_rows.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows[:2])
    )
    (cdir / "val_rows.jsonl").write_text(json.dumps(rows[2]) + "\n")
    (cdir / "cycle_input.json").write_text(json.dumps({
        "real_hashes": [], "dreamed_hashes": [],
        "real_rows": 3, "dreamed_rows": 0,
    }))
    return cdir


def test_sleep_status_reports_unfinished_cycle(store):
    _unfinished_cycle(store)
    status = sleep_status(store, "tiny", "proof")
    assert status["unfinished_cycle"] == {"cycle": 1, "rows": 3}


def test_sleep_status_cli_names_interrupted_cycle(store):
    _unfinished_cycle(store)
    res = run_cli(store.home, "sleep-status", "tiny", "proof")
    assert res.returncode == 0
    assert "interrupted" in res.stdout
    assert "run sleep to resume" in res.stdout


def test_resume_with_dream_says_cycle_finishes_as_started(store):
    from stella.sleep import sleep_project

    _unfinished_cycle(store)
    events = []
    with pytest.raises(Exception):
        # No training stack in the base run: the cycle stops at
        # the dependency gate, after the note has been emitted.
        sleep_project(
            store, "tiny", "proof", dream=True,
            on_event=events.append,
        )
    notes = [e for e in events if e.get("type") == "note"]
    assert len(notes) == 1
    assert "finishes as it started" in notes[0]["message"]
    assert "--dream" in notes[0]["message"]


# -- S67: the replay baseline falls back and is named -----------------------


def _adapter(store, cycle, profile="tiny", project="proof"):
    from stella.sleep import sleep_dir

    adapter = sleep_dir(store, profile, project) / f"cycle-{cycle}" / "adapter"
    adapter.mkdir(parents=True)
    (adapter / "adapter_config.json").write_text("{}\n")
    return adapter


def test_prev_adapter_falls_back_to_newest_surviving(store):
    _unfinished_cycle(store)
    _adapter(store, 1)
    _adapter(store, 3)
    path, name = _find_prev_adapter(store, "tiny", "proof", 4)
    assert name == "cycle-3"
    assert path.name == "adapter"
    # The immediate predecessor alone still wins when present.
    _adapter(store, 2)
    _path, name = _find_prev_adapter(store, "tiny", "proof", 3)
    assert name == "cycle-2"


def test_prev_adapter_none_is_base(store):
    _unfinished_cycle(store)
    path, name = _find_prev_adapter(store, "tiny", "proof", 2)
    assert path is None
    assert name == "base"


# -- S68: a skipped dream speaks plainly -------------------------------------


def test_dream_skip_reason_is_plain_words():
    seeds = [
        {"messages": [
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": "a"},
        ]}
    ]
    rows, reason = dream_rows(
        seeds, model_tag="tiny:1b", count=2,
        ollama_url="http://127.0.0.1:9",
    )
    assert rows == []
    assert reason is not None
    assert "not answering on this PC" in reason
    assert "urlopen" not in reason
    assert "Errno" not in reason


# -- S69: the release zip's docs hold only FORMAT.md --------------------------


def test_release_zip_docs_hold_only_format_md(tmp_path):
    out = tmp_path / "release.zip"
    res = subprocess.run(
        [
            sys.executable,
            str(
                Path.home()
                / "workspace/stella-review-finish/build_zip.py"
            ),
            str(ROOT),
            str(out),
        ],
        capture_output=True, text=True, timeout=120,
    )
    assert res.returncode == 0, res.stderr
    import zipfile

    with zipfile.ZipFile(out) as zf:
        docs = [
            n for n in zf.namelist()
            if n.startswith("stella/docs/") and not n.endswith("/")
        ]
    assert docs == ["stella/docs/FORMAT.md"]


def test_readme_status_log_pair_in_order():
    readme = (ROOT / "README.md").read_text()
    assert readme.index("- v0.38.0 review fixes") < readme.index(
        "- v0.39.0 review fixes"
    )
    assert readme.index("- v0.44.0 review fixes") < readme.index(
        "- v0.43.0 review fixes"
    )


# -- S70 + S71: timeouts and coverage in CI -----------------------------------


def test_pytest_timeout_has_measured_basis():
    ini = (ROOT / "pytest.ini").read_text()
    assert "v0.44.0" in ini
    for line in ini.splitlines():
        if line.strip().startswith("timeout ="):
            value = int(line.split("=")[1].strip())
            assert 30 <= value < 300


def test_ci_jobs_carry_timeout_minutes():
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    assert ci.count("timeout-minutes:") >= 3


def test_ci_publishes_coverage_report_without_a_gate():
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "coverage run" in ci
    assert "COVERAGE_PROCESS_START" in ci
    assert "upload-artifact" in ci
    assert "coverage-report" in ci
    assert "fail-under" not in ci
    assert "--fail-under" not in ci


# -- S72: the v25/v26 fixtures match the shared pattern ------------------------


@pytest.mark.parametrize("name", ["test_v25.py", "test_v26.py"])
def test_old_window_fixtures_use_shared_pattern(name):
    text = (ROOT / "tests" / name).read_text()
    assert "_wait_for_all_workers" in text
    assert "_model_list_worker" in text
    assert "shared fixture pattern" in text
