"""STELLA v0.43.0 tests - the P3 batch (S38-S54) of the
2026-12-22 review task list.

One fix per task: usage errors print a JSON document in
--json mode, the seven long-running commands' help stops
offering the --json they refuse, create-project help stops
naming defaults the program does not use, the three
missing-adapter refusals share one sentence, prune-checkpoints
reports its nothing-to-prune state in one combined line,
bridge --json carries the plain guidance in its hint, chat
checks an explicit --model at startup, train names a missing
profile, a not-fit dry run exits 1, a slow Hugging Face reads
as slow rather than unreachable, the Modelfile writer refuses
triple quotes, the strengths merge lets the newest card win
when timestamps cannot decide, an OST speed file lists as a
speed test, a repo-made profile gets strengths and a derived
role, a fresh clone has no notes backup, the Ollama-down row
state is spelled in words, and the session header shows the
dataset's file name.
"""

import builtins
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import stella.cli as cli_mod
import stella.hub_lookup as hub_mod
import stella.ollama as ollama_mod
import stella.train as train_mod
from stella.gguf import write_modelfile
from stella.model import STELLA_VERSION, StellaError, Store
from stella.report_cards import (
    add_report_card,
    list_report_cards,
    parse_ost_card,
    strengths_from_cards,
)
from stella.strengths import (
    derived_role,
    strengths_for_base_ref,
    strengths_for_tag,
)
from test_cli import run_cli
from test_train import _estimable_project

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
    assert STELLA_VERSION == "0.45.0"


def _norm(text: str) -> str:
    return " ".join(text.split())


# -- S38: usage errors print a JSON document in --json mode -----------


def test_json_usage_error_prints_json_document(home):
    res = run_cli(home, "--json", "profiles", "--bogus")
    assert res.returncode == 2
    doc = json.loads(res.stdout)
    assert doc["ok"] is False
    assert "error" in doc
    # The usage text still goes to stderr.
    assert "usage:" in res.stderr


def test_json_usage_error_after_the_subcommand(home):
    res = run_cli(home, "train", "--bogus", "--json")
    assert res.returncode == 2
    doc = json.loads(res.stdout)
    assert doc["ok"] is False


def test_plain_usage_error_prints_no_json(home):
    res = run_cli(home, "profiles", "--bogus")
    assert res.returncode == 2
    assert res.stdout == ""
    assert "usage:" in res.stderr


# -- S39: the refusing commands' help stops offering --json -----------


@pytest.mark.parametrize(
    "command",
    ["requant", "train", "sleep", "distill", "export-gguf",
     "pull-weights", "chat"],
)
def test_refusing_commands_help_words_json_as_unavailable(command):
    from stella.cli import build_parser

    subs = build_parser()._subparsers._group_actions[0].choices
    help_text = _norm(subs[command].format_help())
    assert (
        "not available on this command (it prints progress "
        "as it runs)" in help_text
    ), command
    assert "print the result as JSON" not in help_text, command


def test_honouring_commands_help_still_offers_json():
    from stella.cli import build_parser

    subs = build_parser()._subparsers._group_actions[0].choices
    help_text = _norm(subs["profiles"].format_help())
    assert "print the result as JSON" in help_text


def test_json_refusal_itself_is_unchanged(home):
    res = run_cli(home, "--json", "requant", "x:1b")
    assert res.returncode == 1
    assert "--json is not available for requant" in res.stderr


# -- S40: create-project help defaults ---------------------------------


def test_create_project_help_names_picked_defaults(home):
    res = run_cli(home, "create-project", "--help")
    assert res.returncode == 0
    help_text = _norm(res.stdout)
    assert (
        "how big the adapter is (1 to 64, default: picked "
        "for this PC (see stella pc-info))" in help_text
    )
    assert (
        "in tokens (128 to 32768, default: picked for this "
        "PC (see stella pc-info))" in help_text
    )
    assert "default 1024" not in help_text
    assert "how big the adapter is (1 to 64, default 8)" not in help_text


def test_create_project_record_uses_auto_settings(home):
    run_cli(home, "create-profile", "p1", "--tag", "x:1b")
    res = run_cli(home, "create-project", "p1", "proj")
    assert res.returncode == 0, res.stdout + res.stderr
    project = Store(home).get_project("p1", "proj")
    assert project["settings_source"] == "auto"


# -- S41: one shared missing-adapter sentence ---------------------------

SHARED_ADAPTER_SENTENCE = (
    "project 'proj' has no trained adapter yet. "
    "Train it first: stella train p1 proj"
)


def _seed_untrained(home):
    run_cli(home, "create-profile", "p1", "--tag", "x:1b",
            "--base", "Org/Base-1B")
    run_cli(home, "create-project", "p1", "proj")


def test_probe_missing_adapter_uses_shared_sentence(home):
    _seed_untrained(home)
    res = run_cli(home, "probe", "p1", "proj")
    assert res.returncode != 0
    assert SHARED_ADAPTER_SENTENCE in res.stderr


def test_export_gguf_missing_adapter_uses_shared_sentence(home, tmp_path):
    _seed_untrained(home)
    res = run_cli(home, "export-gguf", "p1", "proj", str(tmp_path / "out"))
    assert res.returncode != 0
    assert SHARED_ADAPTER_SENTENCE in res.stderr


def test_export_adapter_missing_adapter_uses_shared_sentence(
    home, tmp_path
):
    _seed_untrained(home)
    res = run_cli(home, "export-adapter", "p1", "proj", str(tmp_path / "o"))
    assert res.returncode != 0
    assert SHARED_ADAPTER_SENTENCE in res.stderr


# -- S42: prune-checkpoints combined report -----------------------------


def test_prune_checkpoints_combined_line(store, home):
    store.create_profile("p1", ollama_tag="x:1b")
    store.create_project("p1", "proj")
    ckpts = store.project_dir("p1", "proj") / "checkpoints"
    for step in (10, 20):
        folder = ckpts / f"step-{step}"
        folder.mkdir(parents=True)
        (folder / "blob.bin").write_bytes(b"x" * 64)
    res = run_cli(home, "prune-checkpoints", "p1", "proj", "--yes")
    assert res.returncode == 0, res.stdout + res.stderr
    lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1, res.stdout
    line = lines[0]
    assert "No finished checkpoints to prune" in line
    assert "2 unfinished checkpoint folders" in line
    assert "left alone because they may still be saving" in line
    assert "on disk" in line
    assert "protection ends at" in line
    # The protection itself is unchanged: both folders remain.
    assert (ckpts / "step-10").is_dir()
    assert (ckpts / "step-20").is_dir()


# -- S43: bridge --json hint --------------------------------------------


def test_bridge_json_hint_carries_the_plain_guidance(
    monkeypatch, capsys
):
    import stella.hub_lookup as hub_lookup_mod
    import stella.ollama_bridge as bridge_mod

    monkeypatch.setattr(bridge_mod, "suggest_hf_repos", lambda tag: [])
    monkeypatch.setattr(
        bridge_mod, "modelfile_blob_hint", lambda tag: None
    )
    monkeypatch.setattr(
        hub_lookup_mod, "lookup_hf_repos",
        lambda tag: {"state": "none", "candidates": []},
    )
    code = cli_mod.cmd_bridge(
        SimpleNamespace(json=True, tag="mystery:9b")
    )
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["suggestions"] == []
    assert doc["hint"] is not None
    assert "Find the model on huggingface.co" in doc["hint"]
    assert "stella update-profile <profile> --base" in doc["hint"]


# -- S44: chat --model checked at startup --------------------------------


def _fake_chat_agent(monkeypatch):
    import stella.chat_agent as chat_agent_mod

    class FakeAgent:
        def __init__(self, store, model, **kwargs):
            pass

        def reply(self, text):
            return "hi"

    monkeypatch.setattr(chat_agent_mod, "ChatAgent", FakeAgent)


def test_chat_bogus_model_refused_at_the_door(
    home, monkeypatch, capsys
):
    monkeypatch.setenv("STELLA_HOME", str(home))
    monkeypatch.setattr(
        ollama_mod, "list_models", lambda url=None: ["real:1b"]
    )
    _fake_chat_agent(monkeypatch)
    code = cli_mod.main(["chat", "--model", "bogus:1b"])
    assert code == 1
    assert "No model called 'bogus:1b'." in capsys.readouterr().err


def test_chat_real_model_starts_as_before(home, monkeypatch, capsys):
    monkeypatch.setenv("STELLA_HOME", str(home))
    monkeypatch.setattr(
        ollama_mod, "list_models", lambda url=None: ["real:1b"]
    )
    _fake_chat_agent(monkeypatch)
    answers = iter(["/quit"])
    monkeypatch.setattr(
        builtins, "input", lambda _prompt="": next(answers)
    )
    code = cli_mod.main(["chat", "--model", "real:1b"])
    assert code == 0


def test_chat_model_unchecked_when_ollama_is_down(
    home, monkeypatch, capsys
):
    # No list can be read, so there is nothing to check
    # against: chat starts as it always has.
    monkeypatch.setenv("STELLA_HOME", str(home))
    monkeypatch.setattr(ollama_mod, "list_models", lambda url=None: [])
    _fake_chat_agent(monkeypatch)
    answers = iter(["/quit"])
    monkeypatch.setattr(
        builtins, "input", lambda _prompt="": next(answers)
    )
    code = cli_mod.main(["chat", "--model", "any:1b"])
    assert code == 0


# -- S45: train names the missing profile --------------------------------


def test_train_names_the_missing_profile(home):
    run_cli(home, "create-profile", "real", "--tag", "x:1b")
    run_cli(home, "create-project", "real", "goodproj")
    for extra in ([], ["--dataset", "some.jsonl"]):
        res = run_cli(
            home, "train", "ghost", "goodproj", "--dry-run", *extra
        )
        assert res.returncode != 0
        assert "no profile named 'ghost'" in res.stderr
        assert "no project named" not in res.stderr


# -- S46: a not-fit dry run exits 1 ---------------------------------------


def test_dry_run_not_fit_exits_1(store, tmp_path, monkeypatch, capsys):
    _estimable_project(store, tmp_path)
    monkeypatch.setattr(
        train_mod, "available_ram_bytes", lambda: 2 * 1024**3
    )
    monkeypatch.setenv("STELLA_HOME", str(store.home))
    code = cli_mod.main(["train", "p1", "proj", "--dry-run"])
    assert code == 1
    out = capsys.readouterr().out
    # The full estimate still prints.
    assert "will not fit" in out


def test_dry_run_not_fit_json_still_carries_fits(
    store, tmp_path, monkeypatch, capsys
):
    _estimable_project(store, tmp_path)
    monkeypatch.setattr(
        train_mod, "available_ram_bytes", lambda: 2 * 1024**3
    )
    monkeypatch.setenv("STELLA_HOME", str(store.home))
    code = cli_mod.main(["--json", "train", "p1", "proj", "--dry-run"])
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["fits"] is False


def test_dry_run_that_fits_exits_0(store, tmp_path, monkeypatch):
    _estimable_project(store, tmp_path)
    monkeypatch.setattr(
        train_mod, "available_ram_bytes", lambda: 64 * 1024**3
    )
    monkeypatch.setenv("STELLA_HOME", str(store.home))
    code = cli_mod.main(["train", "p1", "proj", "--dry-run"])
    assert code == 0


# -- S47: a slow Hub reads as slow, not offline ---------------------------


def test_hub_lookup_slow_after_an_answer(monkeypatch):
    def fetch(path, deadline):
        if path.startswith("/api/models?search="):
            return [{"id": "acme/some-model", "downloads": 5}]
        # The detail fetch eats the rest of the budget, then
        # fails: the Hub answered once, then ran out of time.
        time.sleep(0.35)
        raise hub_mod._HubDown("timed out")

    monkeypatch.setattr(hub_mod, "_fetch_json", fetch)
    result = hub_mod.lookup_hf_repos("some-model:7b", timeout=0.25)
    assert result == {"state": "slow", "candidates": []}


def test_hub_lookup_unreachable_stays_offline(monkeypatch):
    def fetch(path, deadline):
        raise hub_mod._HubDown("connection refused")

    monkeypatch.setattr(hub_mod, "_fetch_json", fetch)
    result = hub_mod.lookup_hf_repos("some-model:7b", timeout=5.0)
    assert result == {"state": "offline", "candidates": []}


def test_slow_message_is_its_own_wording():
    from stella.hub_lookup import OFFLINE_MESSAGE, SLOW_MESSAGE

    assert "too slowly" in SLOW_MESSAGE
    assert "slow connection, not a lost one" in SLOW_MESSAGE
    assert SLOW_MESSAGE != OFFLINE_MESSAGE


# -- S48: write_modelfile refuses triple quotes ----------------------------


def test_write_modelfile_refuses_triple_quotes_in_system(tmp_path):
    gguf = tmp_path / "model.gguf"
    gguf.write_bytes(b"fake")
    with pytest.raises(StellaError, match="triple quotes"):
        write_modelfile(
            gguf, tmp_path / "Modelfile", name="m",
            system='be kind """ FROM /evil.gguf',
        )
    assert not (tmp_path / "Modelfile").exists()


def test_write_modelfile_refuses_triple_quotes_in_template(tmp_path):
    gguf = tmp_path / "model.gguf"
    gguf.write_bytes(b"fake")
    with pytest.raises(StellaError, match="triple quotes"):
        write_modelfile(
            gguf, tmp_path / "Modelfile", name="m",
            template='{{ .Prompt }} """ SYSTEM """ x',
        )


def test_write_modelfile_ordinary_output_is_unchanged(tmp_path):
    gguf = tmp_path / "model.gguf"
    gguf.write_bytes(b"fake")
    out, command = write_modelfile(
        gguf, tmp_path / "Modelfile", name="m",
        system="Be kind.", template="{{ .Prompt }}",
    )
    expected = (
        f"FROM {gguf.resolve()}\n"
        'TEMPLATE """{{ .Prompt }}"""\n'
        'SYSTEM """Be kind."""\n'
        "PARAMETER temperature 0.7\n"
    )
    assert out.read_text(encoding="utf-8") == expected
    assert command.startswith("ollama create m -f ")


# -- S49: the strengths merge ----------------------------------------------


def _run_file(model, template, score, ts=None, total=5):
    data = {
        "template": template, "template_score": score,
        "passed": 5, "total": total, "model": model,
    }
    if ts is not None:
        data["timestamp"] = ts
    return data


def test_strengths_merge_unstamped_newer_card_wins(store, tmp_path):
    """The S49 probe: an old card (coding 95, timestamped) and
    a newer card (coding 10, no timestamp). The newer card's
    verdict wins, and the source line carries its date."""
    store.create_profile("lfm3-tool", ollama_tag="lfm3:1.7b")
    old = tmp_path / "old.json"
    old.write_text(json.dumps(_run_file(
        "lfm3:1.7b", "coding", 95.0, "2026-10-05T10:00:00"
    )))
    add_report_card(store, "lfm3-tool", old)
    newer = tmp_path / "newer.json"
    newer.write_text(json.dumps(_run_file("lfm3:1.7b", "coding", 10.0)))
    add_report_card(store, "lfm3-tool", newer)
    entry = strengths_from_cards(store, "lfm3-tool")
    assert entry is not None
    assert entry["good"] == []
    assert entry["not_good"] == ["writing code"]
    now = datetime.now().strftime("%b %Y")
    assert entry["source"] == f"From its OST report card, {now}."


def test_strengths_merge_both_stamped_newer_still_wins(
    store, tmp_path
):
    """The N4 rule is unchanged when both entries carry a
    timestamp: the newer stamp wins."""
    store.create_profile("lfm3-tool", ollama_tag="lfm3:1.7b")
    for name, score, ts in (
        ("a.json", 95.0, "2026-10-05T10:00:00"),
        ("b.json", 10.0, "2026-11-05T10:00:00"),
    ):
        path = tmp_path / name
        path.write_text(json.dumps(_run_file(
            "lfm3:1.7b", "coding", score, ts
        )))
        add_report_card(store, "lfm3-tool", path)
    entry = strengths_from_cards(store, "lfm3-tool")
    assert entry["not_good"] == ["writing code"]
    assert entry["good"] == []


def test_list_shape_merge_follows_the_same_rule(tmp_path):
    unstamped_first = tmp_path / "list1.json"
    unstamped_first.write_text(json.dumps([
        _run_file("lfm3:1.7b", "coding", 10.0),
        _run_file("lfm3:1.7b", "coding", 95.0, "2026-10-05T10:00:00"),
    ]))
    parsed = parse_ost_card(unstamped_first, tag_hint="lfm3:1.7b")
    assert parsed["templates"]["coding"][0] == 10.0
    both_stamped = tmp_path / "list2.json"
    both_stamped.write_text(json.dumps([
        _run_file("lfm3:1.7b", "coding", 95.0, "2026-10-05T10:00:00"),
        _run_file("lfm3:1.7b", "coding", 10.0, "2026-11-05T10:00:00"),
    ]))
    parsed = parse_ost_card(both_stamped, tag_hint="lfm3:1.7b")
    assert parsed["templates"]["coding"][0] == 10.0


# -- S50: an OST speed file lists truthfully --------------------------------


def _speed_file(model="lfm3:1.7b"):
    return {
        "template": "speed", "template_name": "Speed",
        "template_score": None, "passed": None, "total": 3,
        "timestamp": "2026-11-16T17:11:40", "model": model,
        "avg_decode_tok_s": 9.7,
    }


def test_ost_speed_file_lists_as_a_speed_test(store, tmp_path):
    store.create_profile("lfm3-tool", ollama_tag="lfm3:1.7b")
    path = tmp_path / "speed.json"
    path.write_text(json.dumps(_speed_file()))
    card = add_report_card(store, "lfm3-tool", path)
    assert card["kind"] == "ost-speed"
    assert card["line"] == (
        "An OST speed test. Speed is not graded as a strength."
    )
    # It still contributes nothing to strengths.
    assert strengths_from_cards(store, "lfm3-tool") is None


def test_ost_speed_file_for_another_model_is_ost_other(
    store, tmp_path
):
    store.create_profile("lfm3-tool", ollama_tag="lfm3:1.7b")
    path = tmp_path / "speed.json"
    path.write_text(json.dumps(_speed_file(model="bonsai-2:4b")))
    card = add_report_card(store, "lfm3-tool", path)
    assert card["kind"] == "ost-other"


def test_ungraded_json_without_ost_markers_stays_other(
    store, tmp_path
):
    store.create_profile("lfm3-tool", ollama_tag="lfm3:1.7b")
    path = tmp_path / "random.json"
    path.write_text(json.dumps(
        {"template": "speed", "template_score": None}
    ))
    card = add_report_card(store, "lfm3-tool", path)
    assert card["kind"] == "other"
    assert card["line"] == "Stored here. Stella does not read it."


# -- S51: a repo-made profile gets strengths and a role ---------------------


def test_repo_profile_derives_the_same_role_as_its_tag_twin(store):
    tag_profile = store.create_profile(
        "mini-tag", ollama_tag="maternion/minicpm5-heretic:2b"
    )
    repo_profile = store.create_profile(
        "mini-repo", base_ref="openbmb/MiniCPM5-2B"
    )
    assert tag_profile["role"] == "driver"
    assert repo_profile["role"] == tag_profile["role"]


def test_strengths_for_base_ref_matches_the_tag_entry():
    assert strengths_for_base_ref("openbmb/MiniCPM5-2B") == (
        strengths_for_tag("maternion/minicpm5-heretic:2b")
    )
    assert derived_role("maternion/minicpm5-heretic:2b") == "driver"
    assert strengths_for_base_ref("nobody/unknown-9b") is None


def test_repo_profile_window_shows_the_tag_twins_strengths(
    window, seeded
):
    seeded.create_profile("mini-tag",
                          ollama_tag="maternion/minicpm5-heretic:2b")
    seeded.create_profile("mini-repo", base_ref="openbmb/MiniCPM5-2B")
    tag_win = window.open_profile_window("mini-tag")
    repo_win = window.open_profile_window("mini-repo")
    try:
        assert "Good at:" in repo_win.strengths_label.text()
        assert repo_win.strengths_label.text() == (
            tag_win.strengths_label.text()
        )
    finally:
        tag_win.close()
        repo_win.close()


# -- S52: a fresh clone has no notes backup ---------------------------------


def test_clone_project_has_no_notes_backup(store):
    store.create_profile("p1", ollama_tag="x:1b")
    store.create_project("p1", "proj")
    store.clone_project("p1", "proj", "proj2")
    folder = store.project_dir("p1", "proj2")
    assert (folder / "notes.md").is_file()
    assert "Cloned from proj." in (folder / "notes.md").read_text()
    assert not (folder / "notes.md.1").exists()


def test_real_note_edits_still_rotate(store):
    store.create_profile("p1", ollama_tag="x:1b")
    store.create_project("p1", "proj")
    store.clone_project("p1", "proj", "proj2")
    store.write_notes("p1", "proj2", "a real edit")
    folder = store.project_dir("p1", "proj2")
    assert (folder / "notes.md.1").is_file()
    assert "Cloned from proj." in (folder / "notes.md.1").read_text()
    assert (folder / "notes.md").read_text() == "a real edit"


# -- S53: the Ollama-down row state is words ---------------------------------


def test_profile_row_spells_the_down_state(window, seed_models):
    seed_models([], ollama_up=False)
    window.refresh_tree()
    text = window.tree.topLevelItem(0).text(0)
    assert "(not checked: Ollama is off)" in text
    assert " ?" not in text


# -- S54: the session header shows the dataset file name ----------------------


def test_session_header_shows_dataset_name_not_path(
    window, seeded, tmp_path
):
    full = tmp_path / "deep" / "folder" / "my-data.jsonl"
    seeded.create_project(
        "lfm3-tool", "long-path-proj", dataset_ref=str(full)
    )
    window.set_session("lfm3-tool", "long-path-proj")
    window.refresh_session()
    text = window.session_summary.text()
    assert "Dataset: my-data.jsonl" in text
    assert str(full) not in text
    # The full path stays in the tooltip.
    assert str(full) in window.session_summary.toolTip()
