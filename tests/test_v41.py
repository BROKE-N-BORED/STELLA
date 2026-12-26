"""STELLA v0.41.0 tests - the P2 first-half batch (S9-S22) of the
2026-12-22 review task list.

One fix per task: requant's overwrite check asks the same
Ollama its create uses, a distill run that kept nothing no
longer reports success, the weights size estimate asks the Hub
for file sizes, dry runs honour resume state and validate the
dataset before the network, the tag-only profile line names its
button, picking a job scrolls to its section, New Project opens
without an exception, the Trash summary wraps, error text is
scrubbed before chat, chat's failed-step note lands on every
exit and counts failures structurally, the chat dedupe spans
the whole turn, the distill retry announcement reaches both
screens, and the bridge command falls back to the live lookup.
"""

import io
import json
import urllib.error
import warnings

import pytest

import stella.chat_agent as chat_mod
import stella.cli as cli_mod
import stella.distill as distill_mod
import stella.ollama as ollama_mod
import stella.providers as providers_mod
import stella.requant as requant_mod
import stella.train as train_mod
from stella.chat_agent import ChatAgent
from stella.debug_log import scrub_error_text
from stella.distill import distill_dataset
from stella.model import STELLA_VERSION, StellaError
from stella.ollama_bridge import format_bridge_report
from stella.provision import estimate_repo_size
from stella.train import estimate_run, format_estimate
from test_distill import TEACHER, fake_teacher, make_prompts
from test_train import _estimable_project

# v0.42.0 (S36): this file opens a MainWindow - the gui
# marker applies at module level, like test_gui.py.
pytestmark = pytest.mark.gui


# -- shared fixtures ---------------------------------------------------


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


@pytest.fixture()
def teacher_up(monkeypatch):
    monkeypatch.setattr(
        distill_mod.ollama_client, "reachable", lambda url=None: True
    )
    monkeypatch.setattr(
        distill_mod.ollama_client,
        "list_models",
        lambda url=None: [TEACHER, "lfm3:1.7b"],
    )


def _tool_block(name, args=None):
    return (
        "```tool\n"
        + json.dumps({"tool": name, "args": args or {}})
        + "\n```"
    )


class _Scripted:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def __call__(self, model, messages):
        self.calls += 1
        if self.replies:
            return self.replies.pop(0)
        return "Done. Anything else?"


@pytest.fixture()
def agent(store, monkeypatch):
    monkeypatch.setattr(
        chat_mod, "list_models", lambda: ["lfm3:1.7b", "qwen3.5:2b"]
    )
    return ChatAgent(store, "lfm3:1.7b")


# -- S9: requant's overwrite check asks the creating Ollama ------------


def _ollama_stub(tmp_path, list_output=None, list_fail=False):
    bindir = tmp_path / "stubbin"
    bindir.mkdir(exist_ok=True)
    script = bindir / "ollama"
    lines = ["#!/usr/bin/env python3", "import sys"]
    if list_fail:
        lines.append("if sys.argv[1:2] == ['list']:")
        lines.append("    sys.exit(1)")
    elif list_output is not None:
        lines.append("if sys.argv[1:2] == ['list']:")
        lines.append(f"    print({list_output!r})")
    script.write_text("\n".join(lines) + "\n")
    script.chmod(0o755)
    return bindir


def test_s9_collision_seen_through_ollama_list(
    monkeypatch, tmp_path
):
    """S9: the tag exists only in `ollama list` output (the HTTP
    list Stella used to ask is not consulted at all now), and
    the run refuses with the already-exists message."""
    from test_requant import FakeRunner, fake_llama_cpp, fake_ollama_models

    models, _blob = fake_ollama_models(tmp_path)
    cpp = fake_llama_cpp(tmp_path)
    bindir = _ollama_stub(
        tmp_path,
        list_output=(
            "NAME ID SIZE MODIFIED\n"
            "qwen3.5:4b-q4-k-m abc123 2.4 GB 1 day ago\n"
        ),
    )
    monkeypatch.setenv("LLAMA_CPP_DIR", str(cpp))
    monkeypatch.setenv(
        "PATH", str(bindir) + ":" + "/usr/bin:/bin"
    )
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(StellaError, match="already has a model"):
        requant_mod.requant_model(
            "qwen3.5:4b",
            work_dir=tmp_path / "work", _runner=FakeRunner(),
            _models_dir=models,
        )


def test_s9_unreachable_check_stops_the_run(monkeypatch, tmp_path):
    """S9: when `ollama list` cannot be asked, the run stops with
    a plain message instead of treating the check as empty."""
    from test_requant import FakeRunner, fake_llama_cpp, fake_ollama_models

    models, _blob = fake_ollama_models(tmp_path)
    cpp = fake_llama_cpp(tmp_path)
    bindir = _ollama_stub(tmp_path, list_fail=True)
    monkeypatch.setenv("LLAMA_CPP_DIR", str(cpp))
    monkeypatch.setenv(
        "PATH", str(bindir) + ":" + "/usr/bin:/bin"
    )
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(StellaError, match="could not ask Ollama"):
        requant_mod.requant_model(
            "qwen3.5:4b",
            work_dir=tmp_path / "work", _runner=FakeRunner(),
            _models_dir=models,
        )


# -- S10: a distill run that kept nothing is not a success --------------


def test_s10_all_truncated_run_refuses(
    seeded, teacher_up, tmp_path
):
    """S10: every answer cut off mid-sentence — nothing failed
    outright, yet the run must refuse and leave the project
    unmoved."""
    prompts = make_prompts(tmp_path, ["one", "two"])

    def gen(tag, prompt):
        return {"text": "half an ans", "done_reason": "length"}

    before = seeded.get_project("lfm3-tool", "tool-calls")
    with pytest.raises(StellaError, match="kept no new answers"):
        distill_dataset(
            seeded, "lfm3-tool", "tool-calls", TEACHER, prompts,
            _generate=gen,
        )
    after = seeded.get_project("lfm3-tool", "tool-calls")
    assert after.get("dataset_ref") == before.get("dataset_ref")


def test_s10_all_empty_run_refuses(seeded, teacher_up, tmp_path):
    prompts = make_prompts(tmp_path, ["one", "two"])
    gen = fake_teacher({"one": "   ", "two": ""})
    with pytest.raises(StellaError, match="kept no new answers"):
        distill_dataset(
            seeded, "lfm3-tool", "tool-calls", TEACHER, prompts,
            _generate=gen,
        )


def test_s10_report_names_this_runs_kept_count(
    seeded, teacher_up, tmp_path
):
    """S10: the report carries this run's kept count separately
    from the file total."""
    prompts = make_prompts(tmp_path, ["first", "second"])
    first = distill_dataset(
        seeded, "lfm3-tool", "tool-calls", TEACHER, prompts,
        _generate=fake_teacher({}),
    )
    assert first["kept"] == 2 and first["rows"] == 2
    prompts = make_prompts(tmp_path, ["first", "second", "third"])
    second = distill_dataset(
        seeded, "lfm3-tool", "tool-calls", TEACHER, prompts,
        _generate=fake_teacher({}),
    )
    assert second["kept"] == 1 and second["rows"] == 3


def test_s10_fully_resumed_run_still_succeeds(
    seeded, teacher_up, tmp_path
):
    """S10 guard: a run that asks nothing because every prompt
    was already answered is a success, not a refusal — the
    dataset is already complete."""
    prompts = make_prompts(tmp_path, ["first", "second"])
    distill_dataset(
        seeded, "lfm3-tool", "tool-calls", TEACHER, prompts,
        _generate=fake_teacher({}),
    )
    again = distill_dataset(
        seeded, "lfm3-tool", "tool-calls", TEACHER, prompts,
        _generate=fake_teacher({}),
    )
    assert again["asked"] == 0 and again["kept"] == 0
    assert again["rows"] == 2


# -- S11: the size estimate asks for file metadata ----------------------


def test_s11_estimate_repo_size_requests_file_metadata():
    seen = {}

    class _Sib:
        def __init__(self, size):
            self.size = size

    class _Info:
        siblings = [_Sib(100), _Sib(250)]

    class _Api:
        def model_info(self, repo_id, **kwargs):
            seen.update(kwargs)
            return _Info()

    assert estimate_repo_size("a/b", _api=_Api()) == 350
    assert seen.get("files_metadata") is True


# -- S12: dry runs honour resume state ----------------------------------


def _make_checkpoint(store, profile, project, step):
    ckpt = (
        store.project_dir(profile, project)
        / "checkpoints" / f"step-{step}"
    )
    ckpt.mkdir(parents=True)
    (ckpt / "training_state.json").write_text(
        json.dumps({"step": step}), encoding="utf-8"
    )


def test_s12_dry_run_from_missing_checkpoint_refuses(
    store, tmp_path
):
    _estimable_project(store, tmp_path)
    _make_checkpoint(store, "p1", "proj", 5)
    with pytest.raises(StellaError, match="no checkpoint step-99"):
        estimate_run(
            store, "p1", "proj", cli=True, from_checkpoint=99
        )


def test_s12_dry_run_resume_without_checkpoints_refuses(
    store, tmp_path
):
    _estimable_project(store, tmp_path)
    with pytest.raises(StellaError, match="nothing to resume"):
        estimate_run(store, "p1", "proj", cli=True, resume=True)


def test_s12_dry_run_resume_quotes_remaining_steps(
    store, tmp_path
):
    _estimable_project(store, tmp_path)
    fresh = estimate_run(store, "p1", "proj", cli=True)
    _make_checkpoint(store, "p1", "proj", 5)
    resumed = estimate_run(store, "p1", "proj", cli=True, resume=True)
    assert resumed["resume_step"] == 5
    assert resumed["total_steps"] == fresh["steps"]
    assert resumed["steps"] == fresh["steps"] - 5
    picked = estimate_run(
        store, "p1", "proj", cli=True, from_checkpoint=5
    )
    assert picked["steps"] == resumed["steps"]


def test_s12_dry_run_done_project_refuses_like_the_real_run(
    store, tmp_path
):
    _estimable_project(store, tmp_path)
    store.update_project("p1", "proj", status="done")
    with pytest.raises(StellaError, match="already trained"):
        estimate_run(store, "p1", "proj", cli=True)
    # A resume of a finished project extends it: no refusal.
    _make_checkpoint(store, "p1", "proj", 5)
    estimate = estimate_run(store, "p1", "proj", cli=True, resume=True)
    assert estimate["steps"] >= 0


def test_s12_cli_dry_run_from_checkpoint_refuses(
    store, tmp_path, monkeypatch, capsys
):
    """S12 at the command line: --dry-run --from-checkpoint 99
    answers as the real resume would."""
    _estimable_project(store, tmp_path)
    _make_checkpoint(store, "p1", "proj", 5)
    monkeypatch.setenv("STELLA_HOME", str(store.home))
    code = cli_mod.main([
        "train", "p1", "proj", "--dry-run", "--from-checkpoint", "99",
    ])
    assert code == 1
    assert "no checkpoint step-99" in capsys.readouterr().err


# -- S13: dataset first, partial estimate, quiet libraries ---------------


def test_s13_dataset_problem_reported_before_network(
    store, tmp_path, monkeypatch
):
    """S13: a dataset-less project on an offline PC reports the
    dataset problem, not the failed model-config lookup."""
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    store.create_profile("p1", base_ref="someone/some-model")
    store.create_project("p1", "proj")
    monkeypatch.setattr(
        train_mod, "_fetch_hf_file",
        lambda *a, **k: (_ for _ in ()).throw(OSError("offline")),
    )
    with pytest.raises(StellaError, match="has no dataset set"):
        estimate_run(store, "p1", "proj", cli=True)


def test_s13_offline_valid_project_gets_partial_estimate(
    store, tmp_path, monkeypatch
):
    """S13: the known parts print, with the fit marked unknown."""
    from test_train import prompt_rows, write_dataset

    data = write_dataset(tmp_path / "data.jsonl", prompt_rows(10))
    store.create_profile("p1", base_ref="someone/some-model")
    store.create_project("p1", "proj", dataset_ref=str(data))
    monkeypatch.setattr(
        train_mod, "_fetch_hf_file",
        lambda *a, **k: (_ for _ in ()).throw(OSError("offline")),
    )
    estimate = estimate_run(store, "p1", "proj", cli=True)
    assert estimate["fit_unknown"] is True
    assert estimate["fits"] is None
    assert estimate["dataset_count"] == 10
    assert estimate["steps"] > 0
    report = format_estimate(estimate)
    assert "unknown" in report
    assert "Steps:" in report


def test_s13_quiet_silences_library_warnings():
    """S13: under --quiet, a warning raised from a third-party
    module is filtered; the filter is the one main() applies."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        cli_mod._silence_library_warnings_quiet()
        warnings.warn("library noise", UserWarning, stacklevel=1)
    assert caught == []


# -- S14: the tag-only profile line names its button ---------------------


@pytest.mark.gui
def test_s14_tag_only_profile_line_names_the_button(window):
    window.set_session("lfm3-tool", "tool-calls")
    window._checklist_dismiss()
    text = window.download_status_label.text()
    assert "came from Ollama" in text
    assert "Set the model source" in text
    assert not text.startswith("No Hugging Face repo set.")


def test_s14_weights_label_shapes():
    from stella.gui import _weights_label

    tag_only = {"state": "no-repo", "ollama_tag": "lfm3:1.7b"}
    assert "Set the model source" in _weights_label(tag_only)
    bare = {"state": "no-repo", "ollama_tag": ""}
    assert _weights_label(bare) == "No Hugging Face repo set."
    ready = {"state": "ready", "size_bytes": 2048, "ollama_tag": "x:1b"}
    assert _weights_label(ready).startswith("Ready:")


# -- S15: picking a job unfolds (and, if open, scrolls to) its section ---


@pytest.mark.gui
def test_s15_picking_sleep_unfolds_and_shows_its_section(
    window, qapp
):
    """S15, updated v0.45.0: the sections live in the Run
    details window now. With that window open, picking Sleep
    unfolds its section and scrolls the window's scroll area
    to it; with it closed, picking only unfolds (see
    test_v45 for the closed-window case)."""
    window.set_session("lfm3-tool", "tool-calls")
    window._checklist_dismiss()
    window.resize(1100, 700)
    window.open_run_details_window()
    window.run_details_window.resize(760, 500)
    qapp.processEvents()
    window.sleep_section.set_expanded(False)
    assert window.sleep_section.is_expanded() is False
    window.job_buttons["sleep"].click()
    qapp.processEvents()
    assert window.sleep_section.is_expanded() is True
    viewport = window.run_details_window.scroll.viewport()
    top = window.sleep_section.mapTo(
        viewport, window.sleep_section.rect().topLeft()
    )
    assert viewport.rect().adjusted(0, 0, 0, 60).contains(top)
    window.run_details_window.close()


@pytest.mark.gui
def test_s15_picking_train_unfolds_dataset_section(window, qapp):
    window.set_session("lfm3-tool", "tool-calls")
    window._checklist_dismiss()
    window.dataset_section.set_expanded(False)
    window.job_buttons["train"].click()
    qapp.processEvents()
    assert window.dataset_section.is_expanded() is True


# -- S16: New Project opens without an exception --------------------------


@pytest.mark.gui
def test_s16_new_project_dialog_opens_clean(qapp, capsys):
    from stella.gui import NewProjectDialog

    templates = [{
        "name": "chat",
        "title": "Chat helper",
        "description": "Learns short replies.",
    }]
    dialog = NewProjectDialog(None, templates)
    try:
        err = capsys.readouterr().err
        assert "AttributeError" not in err
        assert "Traceback" not in err
        # The picker still works: picking the template shows its
        # description, and the unset start reads as blank.
        assert dialog.template_name() is None
        dialog.template_combo.setCurrentIndex(1)
        assert dialog.description_label.text() == "Learns short replies."
        assert dialog.template_name() == "chat"
    finally:
        dialog.close()


# -- S17: the Trash summary wraps -----------------------------------------


@pytest.mark.gui
def test_s17_trash_summary_wraps_and_window_grows(qapp, store):
    from types import SimpleNamespace

    from stella.gui import TrashDialog

    dialog = TrashDialog(SimpleNamespace(store=store))
    try:
        assert dialog.summary_label.wordWrap() is True
        dialog.show()
        qapp.processEvents()
        assert "deleted automatically" in dialog.summary_label.text()
        # Two lines of text need more height than one line.
        one_line = dialog.summary_label.fontMetrics().height()
        assert dialog.summary_label.height() > one_line
    finally:
        dialog.close()


# -- S18: error text is scrubbed before chat ------------------------------


def test_s18_scrub_error_text_paths_and_keys():
    text = (
        "failed reading /srv/probe/models/secret.gguf "
        "with key sk-abcdefghijklmnop1234567890 inside"
    )
    out = scrub_error_text(text)
    assert "/srv/probe" not in out
    assert "sk-abcdefghijklmnop1234567890" not in out
    assert "secret.gguf" in out  # the file is still named


def test_s18_provider_error_is_scrubbed(home, monkeypatch):
    from stella.providers import chat, save_key

    save_key(home, "groq", "gsk_testkeyfortests123456")
    detail = (
        "bad file /srv/probe/secret.gguf "
        "sk-abcdefghijklmnop1234567890"
    )
    body = io.BytesIO(
        json.dumps({"error": {"message": detail}}).encode("utf-8")
    )
    error = urllib.error.HTTPError(
        "https://example.invalid/", 400, "error", {}, body
    )

    def _fake(request, timeout=None):
        raise error

    monkeypatch.setattr("urllib.request.urlopen", _fake)
    with pytest.raises(providers_mod.ProviderError) as exc:
        chat(
            "groq", "some-model",
            [{"role": "user", "content": "hi"}], home,
        )
    text = str(exc.value)
    assert "/srv/probe" not in text
    assert "sk-abcdefghijklmnop1234567890" not in text


def test_s18_ollama_error_is_scrubbed(monkeypatch):
    detail = (
        "bad file /srv/probe/secret.gguf "
        "sk-abcdefghijklmnop1234567890"
    )
    body = io.BytesIO(
        json.dumps({"error": detail}).encode("utf-8")
    )
    error = urllib.error.HTTPError(
        "http://127.0.0.1:11434/", 500, "error", {}, body
    )

    def _fake(request, timeout=None):
        raise error

    monkeypatch.setattr("urllib.request.urlopen", _fake)
    with pytest.raises(ollama_mod.OllamaError) as exc:
        ollama_mod.chat(
            "some-model", [{"role": "user", "content": "hi"}]
        )
    text = str(exc.value)
    assert "/srv/probe" not in text
    assert "sk-abcdefghijklmnop1234567890" not in text


def test_s18_tool_error_path_is_scrubbed_at_call_tool(
    agent, seeded
):
    """S18: a dataset error naming a full local path reaches
    chat with only the file named, and a key-shaped file name
    redacted."""
    agent.current_profile = "lfm3-tool"
    agent.current_project = "tool-calls"
    result = agent.call_tool(
        "set_project_dataset",
        {
            "profile": "lfm3-tool", "project": "tool-calls",
            "path": "/srv/probe/sk-abcdefghijklmnop1234567890.jsonl",
        },
    )
    assert "/srv/probe" not in result
    assert "sk-abcdefghijklmnop1234567890" not in result
    assert result.startswith("That did not work")


# -- S19: the failed-step note, structurally, on every exit ---------------


def test_s19_download_failure_counts_as_failed(agent, store, monkeypatch):
    """S19: 'The download did not finish' never matched the old
    wording check; the marker counts it, and the marker itself
    never reaches the user."""
    store.create_profile("dl-prof", base_ref="Owner/Some-Model-1B")
    monkeypatch.setattr(chat_mod, "hub_available", lambda: True)
    monkeypatch.setattr(
        chat_mod, "run_download", lambda repo, _print=None: 1
    )
    result = agent.call_tool(
        "download_weights", {"profile": "dl-prof"}
    )
    assert "download did not finish" in result
    assert "\x01" not in result
    assert agent._last_tool_failed is True


def test_s19_need_session_ask_counts_as_failed(agent):
    result = agent.call_tool("start_training", {})
    assert result.startswith("I need to know which profile.")
    assert agent._last_tool_failed is True


def test_s19_failure_note_on_step_cap_exit(agent, seeded):
    """S19: a turn that fails a step and then hits the step cap
    still ends by naming the failure."""
    blocks = []

    def always_failing(model, messages):
        n = len(blocks)
        blocks.append(n)
        return _tool_block("set_project_dataset", {
            "profile": "lfm3-tool", "project": "tool-calls",
            "path": f"/no/such/file-{n}.jsonl",
        })

    agent._chat_fn = always_failing
    agent.current_profile = "lfm3-tool"
    agent.current_project = "tool-calls"
    reply = agent.reply("set the dataset, keep trying")
    assert "stopping here" in reply
    assert "What did not work" in reply


def test_s19_failure_note_on_cancel_exit(agent, seeded):
    """S19: a turn cancelled after a failed step still names
    the failure."""
    state = {"n": 0}

    def fail_then_cancel(model, messages):
        state["n"] += 1
        if state["n"] == 1:
            return _tool_block("set_project_dataset", {
                "profile": "lfm3-tool", "project": "tool-calls",
                "path": "/no/such/file.jsonl",
            })
        agent.request_cancel()
        return "All done!"

    agent._chat_fn = fail_then_cancel
    agent.current_profile = "lfm3-tool"
    agent.current_project = "tool-calls"
    reply = agent.reply("set the dataset then stop")
    assert reply.startswith("Stopped.")
    assert "What did not work" in reply


def test_s19_success_claim_after_download_failure_is_corrected(
    agent, store, monkeypatch
):
    """S19: the model's flat success claim after a failed
    download is corrected in the final reply."""
    store.create_profile("dl-prof", base_ref="Owner/Some-Model-1B")
    monkeypatch.setattr(chat_mod, "hub_available", lambda: True)
    monkeypatch.setattr(
        chat_mod, "run_download", lambda repo, _print=None: 1
    )
    agent._chat_fn = _Scripted([
        _tool_block("download_weights", {"profile": "dl-prof"}),
        "Training is all done!",
    ])
    reply = agent.reply("download the weights and train")
    assert "Training is all done!" in reply
    assert "What did not work" in reply


# -- S20: the dedupe spans the whole turn ---------------------------------


def test_s20_repeated_call_runs_once_and_turn_ends(agent, store):
    """S20: the same call as the model's whole reply, turn after
    turn: it runs once, the model is told once, and the turn
    ends plainly instead of burning to the cap."""
    block = _tool_block(
        "create_profile", {"model": "LiquidAI/LFM3-1.7B"}
    )
    scripted = _Scripted([block, block, block, block])
    agent._chat_fn = scripted
    reply = agent.reply("make a profile for LFM3")
    names = [p["name"] for p in store.list_profiles()]
    assert names == ["lfm3-1-7b"]
    assert scripted.calls == 3
    assert "already ran in this turn" in reply
    history_text = "\n".join(
        m.get("content", "") for m in agent._history
    )
    assert "You already ran this: do the next step" in history_text


def test_s20_rechecks_across_turns_stay_repeatable(agent, store):
    """S20 guard: the same call in a NEW user turn runs again —
    the dedupe is per turn, never across turns."""
    block = _tool_block(
        "create_profile", {"model": "LiquidAI/LFM3-1.7B"}
    )
    agent._chat_fn = _Scripted([block, "Made it."])
    agent.reply("make a profile for LFM3")
    agent._chat_fn = _Scripted([block, "Made another."])
    reply = agent.reply("make it again")
    assert reply == "Made another."
    names = [p["name"] for p in store.list_profiles()]
    assert names == ["lfm3-1-7b", "lfm3-1-7b-2"]


# -- S21: the retry announcement reaches both consumers --------------------


def test_s21_cli_distill_prints_retrying_even_quiet(
    home, monkeypatch, capsys
):
    monkeypatch.setenv("STELLA_HOME", str(home))

    def fake_distill(store, profile, project, teacher, prompts,
                     **kwargs):
        on_event = kwargs["on_event"]
        on_event({
            "type": "retrying", "index": 1, "total": 2,
            "prompt": "a",
            "message": (
                "prompt 1 of 2 got no answer, so it is being "
                "asked again."
            ),
        })
        return {
            "teacher": teacher, "prompts": 2, "asked": 2,
            "kept": 2, "skipped_empty": 0, "skipped_dup": 0,
            "skipped_resumed": 0, "skipped_truncated": 0,
            "failed": 0, "rows": 2,
            "dataset": "/tmp/x/distilled.jsonl",
        }

    monkeypatch.setattr(
        distill_mod, "distill_dataset", fake_distill
    )
    from test_cli import run_cli

    run_cli(home, "create-profile", "lfm3-tool", "--tag", "lfm3:1.7b")
    run_cli(home, "create-project", "lfm3-tool", "tool-calls")
    code = cli_mod.main([
        "distill", "lfm3-tool", "tool-calls",
        "--teacher", TEACHER, "--prompts", "/tmp/prompts.txt",
        "--quiet",
    ])
    assert code == 0
    out = capsys.readouterr().out
    assert "being asked again" in out
    # S10 at the CLI: kept this run and the file total are named
    # as two different numbers' worth of words.
    assert "kept 2 new answer(s) this run" in out
    assert "now holds 2 answer(s) in total" in out


@pytest.mark.gui
def test_s21_gui_distill_logs_retrying(window, monkeypatch):
    """S21: the window's distill job logs the retrying message."""
    import stella.gui as gui_mod

    class _FakeDialog:
        def __init__(self, parent=None):
            pass

        def exec(self):
            from PySide6.QtWidgets import QDialog

            return QDialog.Accepted

        def teacher(self):
            return TEACHER

        def prompts_path(self):
            return "/tmp/prompts.txt"

        def timeout(self):
            return 30.0

    monkeypatch.setattr(gui_mod, "DistillDialog", _FakeDialog)

    def fake_distill(store, profile, project, teacher, prompts,
                     **kwargs):
        kwargs["on_event"]({
            "type": "retrying", "index": 1, "total": 2,
            "prompt": "a",
            "message": (
                "prompt 1 of 2 got no answer, so it is being "
                "asked again."
            ),
        })
        return {
            "teacher": teacher, "prompts": 2, "asked": 2,
            "kept": 2, "skipped_empty": 0, "skipped_dup": 0,
            "skipped_resumed": 0, "skipped_truncated": 0,
            "failed": 0, "rows": 2,
            "dataset": "/tmp/x/distilled.jsonl",
        }

    monkeypatch.setattr(distill_mod, "distill_dataset", fake_distill)
    logs = []

    class _Ctx:
        is_cancelled = False

        def log(self, text):
            logs.append(text)

        def progress(self, done, total):
            pass

    def run_now(job, title, determinate, **kwargs):
        return job(_Ctx())

    monkeypatch.setattr(window, "_start_job_worker", run_now)
    window.set_session("lfm3-tool", "tool-calls")
    window._start_distill()
    assert any("being asked again" in line for line in logs)


# -- S22: the bridge command falls back to the live lookup -----------------


def _no_blob(monkeypatch):
    import stella.requant as requant_mod

    monkeypatch.setattr(requant_mod, "_modelfile_blob", lambda tag: None)


def test_s22_bridge_report_uses_live_lookup(monkeypatch):
    """S22: a tag the curated map does not know gets a
    confirmable candidate from the live lookup, presented with
    the update-profile command — nothing set silently."""
    _no_blob(monkeypatch)

    def fake_lookup(tag, timeout=30.0):
        assert tag == "huihui_ai/qwen3.5-abliterated:2b"
        return {
            "state": "found",
            "candidates": [{
                "repo": "huihui-ai/Huihui-Qwen3.5-2B-abliterated",
                "downloads": 10,
            }],
        }

    report = format_bridge_report(
        "huihui_ai/qwen3.5-abliterated:2b", _lookup=fake_lookup
    )
    assert "huihui-ai/Huihui-Qwen3.5-2B-abliterated" in report
    assert "found on Hugging Face" in report
    assert (
        "update-profile <profile> --base "
        "huihui-ai/Huihui-Qwen3.5-2B-abliterated" in report
    )


def test_s22_bridge_report_lookup_endings(monkeypatch):
    _no_blob(monkeypatch)
    offline = format_bridge_report(
        "ghost-model:9b",
        _lookup=lambda tag: {"state": "offline", "candidates": []},
    )
    assert "couldn't reach Hugging Face" in offline
    none = format_bridge_report(
        "ghost-model:9b",
        _lookup=lambda tag: {"state": "none", "candidates": []},
    )
    assert "doesn't know where this model's training files" in none
    assert "update-profile" in none


def test_version_is_current():
    # The current-version pin: updated at each version bump
    # (v0.45.0 here), with the central derived pin in
    # test_v40.py covering every version surface.
    assert STELLA_VERSION == "0.45.0"
