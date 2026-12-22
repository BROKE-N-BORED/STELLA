"""STELLA v0.39.0 tests - the P3 second half (N70-N83) of the
2026-11-19 review task list, and the last batch of that review.

One fix per task: the distill retry announces itself, import
warns when report cards were skipped and the guide states the
rule, the wheel cache drops a hash-mismatching encoded twin and
accepts an uppercase .WHL, a duplicate chat tool block runs
once, a malformed chat tool block no longer discards the turn,
a custom provider address with a query string or fragment is
refused at save time, --quiet works on requant and export-gguf,
--verbose prints a traceback for ordinary failures, a deliberate
No at a delete confirmation exits 0, the wheel failure line is
plain words, all four launchers ship executable, and the guide
and format doc wording is brought up to date.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import stella.cli as cli_mod
import stella.export as export_mod
from stella.chat_agent import parse_tool_calls
from stella.model import STELLA_VERSION, StellaError, Store
from stella.providers import get_custom_config, save_key
from stella.wheel_fetch import (
    CannotFetchError,
    WheelFetchError,
    fetch_file,
    wheels_from_report,
)
from test_cli import _seed_cli_home, _seed_cli_sleep_cycle, run_cli

ROOT = Path(__file__).resolve().parent.parent
FAKE_KEY = "sk-test-fake-key-1234567890"


def _run_cli_input(home, args, text_input):
    env = dict(os.environ)
    env["STELLA_HOME"] = str(home)
    return subprocess.run(
        [sys.executable, "-m", "stella.cli", *args],
        cwd=ROOT, env=env, capture_output=True, text=True,
        input=text_input, timeout=60,
    )


# -- Version --------------------------------------------------------


def test_version_is_current(home):
    # v0.40.0 (S8): derived from STELLA_VERSION, not a literal.
    assert STELLA_VERSION
    res = run_cli(home, "--version")
    assert res.returncode == 0
    assert STELLA_VERSION in res.stdout


# -- N70: distill retry announces itself ------------------------------
# Choice: the retry keeps the FULL timeout (a teacher still
# loading on the first try can need the whole wait on the
# second); the fix is the 'retrying' event between attempts.


@pytest.fixture()
def teacher_up(monkeypatch):
    import stella.distill as distill_mod

    monkeypatch.setattr(
        distill_mod.ollama_client, "reachable", lambda url=None: True
    )
    monkeypatch.setattr(
        distill_mod.ollama_client, "list_models",
        lambda url=None: ["qwen3.5:4b", "lfm3:1.7b"],
    )


def _prompts(tmp_path, lines):
    path = tmp_path / "prompts.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_distill_retry_emits_retrying_event(seeded, teacher_up, tmp_path):
    from stella.distill import distill_dataset

    prompts = _prompts(tmp_path, ["one", "two"])
    calls = []

    def _generate(tag, prompt):
        calls.append(prompt)
        if prompt == "one" and calls.count("one") == 1:
            raise StellaError("the teacher had no answer (fake)")
        return f"answer to {prompt}"

    events = []
    report = distill_dataset(
        seeded, "lfm3-tool", "tool-calls", "qwen3.5:4b", prompts,
        _generate=_generate, on_event=events.append,
    )
    assert report["rows"] == 2
    retrying = [e for e in events if e.get("type") == "retrying"]
    assert len(retrying) == 1
    assert retrying[0]["index"] == 1
    assert "asked again" in retrying[0]["message"]


def test_distill_retrying_event_before_second_failure(
    seeded, teacher_up, tmp_path
):
    from stella.distill import distill_dataset

    prompts = _prompts(tmp_path, ["one", "two", "three"])

    def _generate(tag, prompt):
        if prompt == "two":
            raise StellaError("the teacher had no answer (fake)")
        return f"answer to {prompt}"

    events = []
    report = distill_dataset(
        seeded, "lfm3-tool", "tool-calls", "qwen3.5:4b", prompts,
        _generate=_generate, on_event=events.append,
    )
    assert report["failed"] == 1
    assert [e["type"] for e in events].count("retrying") == 1


# -- N71: import warns when report cards are skipped -------------------


def test_import_over_existing_profile_warns_cards_skipped(tmp_path):
    src = Store(tmp_path / "src-home")
    src.create_profile("solo", ollama_tag="lfm3:1.7b", role="fast")
    cards = src.profile_dir("solo") / "report-cards"
    cards.mkdir(parents=True)
    (cards / "card-one.txt").write_text("graded results\n")
    out = export_mod.export_profile(src, "solo", tmp_path)
    assert (out / "report-cards" / "card-one.txt").is_file()

    dst = Store(tmp_path / "dst-home")
    dst.create_profile("solo", ollama_tag="lfm3:1.7b", role="fast")
    result = export_mod.import_profile_export(dst, out)
    assert result["profile_existed"] is True
    assert any(
        "report cards" in w and "not" in w and "brought back" in w
        for w in result["warnings"]
    ), result["warnings"]
    # The existing profile keeps its own (empty) cards.
    assert not (
        dst.profile_dir("solo") / "report-cards" / "card-one.txt"
    ).exists()


def test_import_new_profile_brings_cards_without_warning(tmp_path):
    src = Store(tmp_path / "src-home")
    src.create_profile("solo", ollama_tag="lfm3:1.7b", role="fast")
    cards = src.profile_dir("solo") / "report-cards"
    cards.mkdir(parents=True)
    (cards / "card-one.txt").write_text("graded results\n")
    out = export_mod.export_profile(src, "solo", tmp_path)

    dst = Store(tmp_path / "dst-home")
    result = export_mod.import_profile_export(dst, out)
    assert result["profile_existed"] is False
    assert (
        dst.profile_dir("solo") / "report-cards" / "card-one.txt"
    ).is_file()
    assert not any(
        "report cards" in w for w in result["warnings"]
    )


def test_howto_export_topic_states_cards_rule_and_probe_results():
    from stella.howto import topic_text

    text = topic_text("Export and import")
    assert "refusal-probe results" in text  # N81: the export list
    assert "only come back when the import" in text
    assert "creates a new profile" in text


# -- N72: wheel twin + uppercase .WHL -----------------------------------


def test_wheels_from_report_accepts_uppercase_whl():
    report = {
        "install": [{
            "download_info": {
                "url": "https://example.com/pkg-1.0-py3-none-any.WHL",
                "archive_info": {"hashes": {"sha256": "a" * 64}},
            },
        }],
    }
    wheels = wheels_from_report(report)
    assert wheels[0]["name"].endswith(".WHL")


def test_fetch_removes_hash_mismatching_encoded_twin(tmp_path):
    # The encoded twin holds the wrong bytes: it is deleted, and
    # the wheel is fetched fresh under its decoded name.
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    data = b"W" * 1024

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        encoded = "pkg-1.0%2Babc-py3-none-any.whl"
        wheel_dir = tmp_path / "wheels"
        wheel_dir.mkdir()
        (wheel_dir / encoded).write_bytes(b"corrupt, not a wheel")
        printed = []
        dest = fetch_file(
            f"http://127.0.0.1:{port}/{encoded}", wheel_dir,
            expected_sha256=hashlib.sha256(data).hexdigest(),
            _print=printed.append,
        )
        assert dest.name == "pkg-1.0+abc-py3-none-any.whl"
        assert dest.read_bytes() == data
        assert not (wheel_dir / encoded).exists()
        assert any("Removed" in line for line in printed)
    finally:
        server.shutdown()
        server.server_close()


# -- N73 + N75: chat duplicates and malformed blocks ---------------------


def _tool_block(name, args=None):
    return (
        "```tool\n"
        + json.dumps({"tool": name, "args": args or {}})
        + "\n```"
    )


class _Scripted:
    def __init__(self, replies):
        self.replies = list(replies)

    def __call__(self, model, messages):
        if self.replies:
            return self.replies.pop(0)
        return "Done. Anything else?"


@pytest.fixture()
def agent(store, monkeypatch):
    import stella.chat_agent as chat_mod

    monkeypatch.setattr(
        chat_mod, "list_models", lambda: ["lfm3:1.7b", "qwen3.5:2b"]
    )
    return chat_mod.ChatAgent(store, "lfm3:1.7b")


def test_duplicate_tool_block_runs_once(agent, store):
    block = _tool_block(
        "create_profile", {"model": "LiquidAI/LFM3-1.7B"}
    )
    agent._chat_fn = _Scripted([block + "\n" + block, "Ready."])
    reply = agent.reply("make a profile for LFM3")
    assert reply == "Ready."
    # One profile only: no lfm3-1-7b-2 from a second run.
    names = [p["name"] for p in store.list_profiles()]
    assert names == ["lfm3-1-7b"]
    history_text = "\n".join(
        m.get("content", "") for m in agent._history
    )
    assert "Skipped a duplicate tool call" in history_text


def test_parse_lenient_keeps_valid_and_notes_malformed():
    text = (
        "Doing it.\n"
        + _tool_block("list_profiles")
        + "\n```tool\n{not json\n```\n"
        + _tool_block("list_projects", {"profile": "lfm3-tool"})
    )
    skipped = []
    plain, calls = parse_tool_calls(text, skipped=skipped)
    assert [name for name, _a in calls] == [
        "list_profiles", "list_projects",
    ]
    assert len(skipped) == 1
    assert "Skipped a tool block" in skipped[0]
    assert "{not json" not in plain
    assert plain == "Doing it."


def test_parse_strict_still_raises_without_skipped_list():
    with pytest.raises(Exception):
        parse_tool_calls("```tool\n{not json\n```")


def test_malformed_block_does_not_discard_valid_call(agent, store):
    text = (
        _tool_block(
            "create_profile", {"model": "LiquidAI/LFM3-1.7B"}
        )
        + "\n```tool\n{broken\n```"
    )
    agent._chat_fn = _Scripted([text, "Your profile is ready."])
    reply = agent.reply("make a profile for LFM3")
    assert reply == "Your profile is ready."
    assert store.get_profile("lfm3-1-7b")["base_ref"] == (
        "LiquidAI/LFM3-1.7B"
    )
    history_text = "\n".join(
        m.get("content", "") for m in agent._history
    )
    assert "Skipped a tool block" in history_text


# -- N74: custom provider address validation ------------------------------


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://host.example/v1?foo=bar",
        "https://host.example/v1#section",
        "https://host.example/v1?foo=bar#section",
    ],
)
def test_custom_base_url_with_query_or_fragment_refused(home, bad_url):
    with pytest.raises(StellaError) as excinfo:
        save_key(home, "custom", FAKE_KEY, base_url=bad_url, model="m1")
    message = str(excinfo.value)
    assert "?" in message
    assert "query" in message or "extra parts" in message
    # Nothing was saved with the bad address.
    assert get_custom_config(home).get("base_url", "") in ("",)


def test_custom_base_url_plain_still_saves(home):
    save_key(
        home, "custom", FAKE_KEY,
        base_url="https://host.example/v1", model="m1",
    )
    assert get_custom_config(home)["base_url"] == (
        "https://host.example/v1"
    )


# -- N76: --quiet on requant and export-gguf -------------------------------


def _requant_args(quiet):
    return SimpleNamespace(
        tag="m:1b", quant="Q4_K_M", as_tag=None, quiet=quiet,
        json=False,
    )


def test_requant_quiet_silences_progress(monkeypatch, capsys):
    import stella.requant as requant_mod

    def fake_requant(tag, quant=None, new_tag=None, on_event=None):
        on_event({"type": "found", "source_tag": tag,
                  "source_bytes": 10, "quant": "Q4_K_M",
                  "new_tag": "m-small:1b"})
        on_event({"type": "quantize_progress", "done": 1, "total": 2})
        return {"new_tag": "m-small:1b", "output_bytes": 5,
                "source_bytes": 10, "quant": "Q4_K_M",
                "ollama_run": "ollama run m-small:1b",
                "source_tag": tag}

    monkeypatch.setattr(requant_mod, "requant_model", fake_requant)
    assert cli_mod.cmd_requant(_requant_args(quiet=True)) == 0
    out = capsys.readouterr().out
    assert "shrinking..." not in out
    assert "Found m:1b" not in out
    assert "Done. m-small:1b" in out  # the summary still prints

    assert cli_mod.cmd_requant(_requant_args(quiet=False)) == 0
    out = capsys.readouterr().out
    assert "shrinking..." in out


def _gguf_args(quiet):
    return SimpleNamespace(
        profile="p1", project="proj", dir="/tmp/out", quant="Q4_K_M",
        from_checkpoint=None, from_sleep=None, force=False,
        create=False, yes=False, quiet=quiet, json=False,
    )


def test_export_gguf_quiet_silences_progress(monkeypatch, capsys):
    import stella.gguf as gguf_mod

    def fake_estimate(*a, **k):
        raise StellaError("no adapter yet")

    def fake_export(store, profile, project, dest, **kwargs):
        kwargs["on_event"]({"type": "phase", "message": "Merging..."})
        return {"merged_hf": "/tmp/m", "quant": "Q4_K_M",
                "gguf": "/tmp/m.gguf", "gguf_bytes": 12,
                "modelfile": "/tmp/Modelfile",
                "ollama_create": "ollama create x -f /tmp/Modelfile",
                "ollama_name": "x"}

    monkeypatch.setattr(gguf_mod, "estimate_export", fake_estimate)
    monkeypatch.setattr(gguf_mod, "export_gguf", fake_export)
    monkeypatch.setattr(cli_mod, "_store", lambda: Store("/tmp"))
    assert cli_mod.cmd_export_gguf(_gguf_args(quiet=True)) == 0
    out = capsys.readouterr().out
    assert "Merging..." not in out
    assert "GGUF (Q4_K_M)" in out  # the result still prints

    assert cli_mod.cmd_export_gguf(_gguf_args(quiet=False)) == 0
    out = capsys.readouterr().out
    assert "Merging..." in out


# -- N77: --verbose prints the traceback for a StellaError ------------------


def test_verbose_prints_traceback_for_ordinary_failure(home):
    res = _run_cli_input(home, ["--verbose", "show-profile", "ghost"], "")
    assert res.returncode == 1
    assert "Traceback" in res.stderr
    assert "no profile named 'ghost'" in res.stderr


def test_default_failure_output_has_no_traceback(home):
    res = _run_cli_input(home, ["show-profile", "ghost"], "")
    assert res.returncode == 1
    assert "Traceback" not in res.stderr
    assert res.stderr.strip() == (
        "stella: no profile named 'ghost'"
    )


# -- N78: a deliberate No at a delete confirmation exits 0 -------------------


def test_no_at_delete_profile_purge_exits_0(home):
    _seed_cli_home(home)
    res = _run_cli_input(
        home, ["delete-profile", "p1", "--purge"], "n\n"
    )
    assert res.returncode == 0
    assert "Kept profile 'p1'." in res.stderr
    assert Store(home).get_profile("p1")


def test_no_at_delete_project_purge_exits_0(home):
    _seed_cli_home(home)
    res = _run_cli_input(
        home, ["delete-project", "p1", "proj", "--purge"], "n\n"
    )
    assert res.returncode == 0
    assert "Kept project 'proj'." in res.stderr


def _plant_checkpoint(home, step=1):
    store = Store(home)
    ckpt = (
        store.project_dir("p1", "proj") / "checkpoints" / f"step-{step}"
    )
    ckpt.mkdir(parents=True, exist_ok=True)
    (ckpt / "training_state.json").write_text(
        json.dumps({"step": step, "epoch": 1, "loss": 1.0})
    )
    return ckpt


def test_no_at_delete_checkpoint_exits_0(home):
    _seed_cli_home(home)
    _plant_checkpoint(home, 1)
    res = _run_cli_input(
        home, ["delete-checkpoint", "p1", "proj", "1"], "n\n"
    )
    assert res.returncode == 0
    assert "Kept checkpoint step-1." in res.stderr


def test_no_at_prune_checkpoints_exits_0(home):
    _seed_cli_home(home)
    _plant_checkpoint(home, 1)
    _plant_checkpoint(home, 2)
    res = _run_cli_input(
        home, ["prune-checkpoints", "p1", "proj", "--keep", "1"], "n\n"
    )
    assert res.returncode == 0
    assert "Kept every checkpoint." in res.stderr


def test_no_at_sleep_delete_exits_0(home):
    _seed_cli_home(home)
    _seed_cli_sleep_cycle(home, 1)
    res = _run_cli_input(home, ["sleep-delete", "p1", "proj", "1"], "n\n")
    assert res.returncode == 0
    assert "Kept sleep cycle 1." in res.stderr


def test_no_at_sleep_prune_exits_0(home):
    _seed_cli_home(home)
    _seed_cli_sleep_cycle(home, 1)
    _seed_cli_sleep_cycle(home, 2)
    res = _run_cli_input(
        home, ["sleep-prune", "p1", "proj", "--keep", "1"], "n\n"
    )
    assert res.returncode == 0
    assert "Kept every sleep cycle." in res.stderr


def test_real_delete_failure_stays_exit_1(home):
    _seed_cli_home(home)
    res = _run_cli_input(
        home, ["delete-checkpoint", "p1", "proj", "9"], "y\n"
    )
    assert res.returncode == 1


# -- N79: plain wheel failure line -------------------------------------------


def test_fetch_failure_message_is_plain(tmp_path, monkeypatch):
    import stella.wheel_fetch as fetch_mod

    monkeypatch.setattr(fetch_mod, "RETRY_DELAYS", (0.0, 0.0))

    def opener(req, timeout=None):
        raise OSError("urlopen error [Errno 111] Connection refused")

    with pytest.raises(WheelFetchError) as excinfo:
        fetch_file(
            "https://example.com/pkg-1.0-py3-none-any.whl", tmp_path,
            _opener=opener, _print=lambda _t: None,
        )
    message = str(excinfo.value)
    assert message == "could not download pkg-1.0-py3-none-any.whl"
    assert "Errno" not in message
    assert "urlopen" not in message
    # The detail is still reachable for the log/debug path.
    assert excinfo.value.__cause__ is not None


# -- N80: launchers executable in the tree (the zip keys off the bit) --------


@pytest.mark.parametrize(
    "name",
    [
        "install_launcher.py",
        "install_training_launcher.py",
        "uninstall_launcher.py",
        "repair_launcher.py",
    ],
)
def test_launcher_is_executable_in_tree(name):
    mode = (ROOT / name).stat().st_mode
    assert mode & 0o111, name


# -- N82 + N83: docs wording ---------------------------------------------------


def test_format_example_version_is_current():
    text = (ROOT / "docs" / "FORMAT.md").read_text(encoding="utf-8")
    assert f'"stella_version": "{STELLA_VERSION}"' in text


def test_howto_chat_topic_says_loss_number():
    from stella.howto import topic_text

    chat = topic_text("Chat")
    assert "The loss number and the refusal probe" in chat
    assert "Validation loss" not in chat
