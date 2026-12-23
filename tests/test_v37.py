"""STELLA v0.37.0 tests - the P2 second half (N38-N55) of the
2026-11-19 review task list.

One fix per task: unfinished downloads never read as ready, a
local weights folder reads as ready where it sits, cloning
carries report cards and notes, a removed chat model ends in
plain words and the stale-list warning shows in chat and on
the CLI, unexpected chat errors are never shown raw, saving a
key over a damaged keys file says the other keys need saving
again, --json works on the five instant commands it always
promised, a failed train dry run prints the JSON error
document, the checkpoint commands name a missing profile or
project, the CLI calls the Ollama action Put it in Ollama,
create-project refuses a dataset that does not exist, every
retry message names the double-click icon first, the training
install announces its slow step and checks the network first,
and the README and the guide describe the product as it is.
"""

import io
import json
import os
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

import stella.chat_agent as chat_mod
import stella.cli as cli_mod
import stella.gui as gui_mod
import stella.providers as providers_mod
import stella.provision as prov_mod
from stella.model import STELLA_VERSION, Store
from stella.providers import ProviderError

# v0.42.0 (S36): this file opens a MainWindow - the gui
# marker applies at module level, like test_gui.py.
pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parent.parent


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
    # v0.40.0 (S8): derived from STELLA_VERSION, not a literal.
    assert STELLA_VERSION
    env = dict(os.environ)
    env["STELLA_HOME"] = str(home)
    res = subprocess.run(
        [sys.executable, "-m", "stella.cli", "--version"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 0
    assert STELLA_VERSION in res.stdout


# -- N38 + N39: weights status ---------------------------------------


def _snap_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(
        prov_mod, "hub_cache_dir", lambda: tmp_path / "hub"
    )
    return (
        tmp_path / "hub" / "models--LiquidAI--LFM3-1.7B"
        / "snapshots" / "deadbeef"
    )


def test_dangling_symlink_weights_are_not_ready(
    store, tmp_path, monkeypatch
):
    """N38: a snapshot weights symlink whose blob never landed
    is not weights: the status is partial, never ready."""
    store.create_profile("lfm3-hf", base_ref="LiquidAI/LFM3-1.7B")
    snap = _snap_dir(tmp_path, monkeypatch)
    snap.mkdir(parents=True)
    (snap / "config.json").write_text("{}")
    target = tmp_path / "hub" / "models--LiquidAI--LFM3-1.7B" / "blobs" / "abc"
    (snap / "model.safetensors").symlink_to(target)
    status = prov_mod.weights_status(store, "lfm3-hf")
    assert status["state"] == "partial"


def test_incomplete_blob_blocks_ready(store, tmp_path, monkeypatch):
    """N38: real weights on disk still do not read as ready
    while an .incomplete blob for the repo remains."""
    store.create_profile("lfm3-hf", base_ref="LiquidAI/LFM3-1.7B")
    snap = _snap_dir(tmp_path, monkeypatch)
    snap.mkdir(parents=True)
    (snap / "config.json").write_text("{}")
    (snap / "model.safetensors").write_bytes(b"x" * 64)
    blobs = snap.parent.parent / "blobs"
    blobs.mkdir(parents=True)
    (blobs / "def.incomplete").write_bytes(b"x")
    status = prov_mod.weights_status(store, "lfm3-hf")
    assert status["state"] == "partial"


def test_local_weights_folder_reads_ready(store, tmp_path):
    """N39: a local folder set as the base is ready where it
    sits, not a missing Hugging Face repo."""
    folder = tmp_path / "my-model"
    folder.mkdir()
    (folder / "config.json").write_text("{}")
    (folder / "model.safetensors").write_bytes(b"x" * 32)
    store.create_profile("local-one", base_ref=str(folder))
    status = prov_mod.weights_status(store, "local-one")
    assert status["state"] == "ready"
    assert status["path"] == str(folder)


# -- N40: clone carries cards and notes -------------------------------


def test_clone_carries_report_cards_and_notes(store, tmp_path):
    """N40: the clone keeps the profile's evidence: its report
    cards and its profile notes (and the notes backup)."""
    from stella.report_cards import add_report_card

    store.create_profile("src-prof", ollama_tag="lfm3:1.7b")
    card_src = tmp_path / "card.json"
    card_src.write_text(json.dumps({"note": "a card"}))
    add_report_card(store, "src-prof", card_src)
    store.write_profile_notes("src-prof", "first notes")
    store.write_profile_notes("src-prof", "second notes")
    store.clone_profile("src-prof", "dst-prof")
    from stella.report_cards import list_report_cards

    cards = list_report_cards(store, "dst-prof")
    assert [c["name"] for c in cards] == ["card.json"]
    assert store.read_profile_notes("dst-prof") == "second notes"
    backup = store.profile_dir("dst-prof") / "notes.md.1"
    assert backup.is_file()
    assert backup.read_text(encoding="utf-8") == "first notes"


# -- N41: removed models and the stale-list warning -------------------


def _http_error(code, body: bytes):
    return urllib.error.HTTPError(
        "https://example.invalid/v1/chat/completions", code,
        "error", {}, io.BytesIO(body),
    )


def test_cloud_404_says_the_model_is_gone(home, monkeypatch):
    """N41: a 404 from a cloud provider ends in plain words
    (the model may have been removed, pick another), never the
    provider's own error text."""
    providers_mod.save_key(home, "groq", "test-key-123")

    def fake_urlopen(req, timeout=None):
        raise _http_error(
            404,
            b'{"error": {"message": "model llama-x not found"}}',
        )

    monkeypatch.setattr(
        providers_mod.urllib.request, "urlopen", fake_urlopen
    )
    with pytest.raises(ProviderError) as excinfo:
        providers_mod.chat(
            "groq", "llama-x",
            [{"role": "user", "content": "hi"}], home,
        )
    text = str(excinfo.value)
    assert "no longer offers" in text
    assert "Pick another model" in text
    assert "HTTP 404" not in text


def test_cli_chat_prints_stale_list_notes(
    home, monkeypatch, capsys
):
    """N41: CLI chat shows the stale-list notes at startup,
    like Settings does, not only there."""
    monkeypatch.setenv("STELLA_HOME", str(home))
    monkeypatch.setattr(
        providers_mod, "stale_list_notes",
        lambda today=None: ["The list of Groq models is old."],
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": "/quit")
    code = cli_mod.main(["chat", "--model", "lfm3:1.7b"])
    assert code == 0
    out = capsys.readouterr().out
    assert "The list of Groq models is old." in out


def test_chat_window_shows_stale_list_notes(
    window, monkeypatch, qapp
):
    """N41: the chat window shows the stale-list notes too."""
    from stella.gui import ChatWindow

    monkeypatch.setattr(
        gui_mod, "stale_list_notes",
        lambda today=None: ["The list of Gemini models is old."],
    )
    chat = ChatWindow(window)
    chat.show()
    qapp.processEvents()
    assert "The list of Gemini models is old." in (
        chat.messages.toPlainText()
    )
    chat.close()


# -- N42: unexpected chat errors are never shown raw ------------------


def test_chat_model_error_never_shows_raw_text(store, monkeypatch):
    """N42: a chat function raising an error carrying a key
    shaped string and a home path produces a plain reply with
    neither in it."""
    secret = "gsk_abcdefghijklmnop1234"
    path = "/home/joshua/.stella/providers.json"

    def boom(model, messages):
        raise RuntimeError(f"failed reading {path} with {secret}")

    agent = chat_mod.ChatAgent(store, "m:1b", chat_fn=boom)
    monkeypatch.setattr(chat_mod, "list_models", lambda: [])
    reply = agent.reply("hello")
    assert secret not in reply
    assert path not in reply
    assert "hit a problem" in reply


def test_tool_error_never_shows_raw_text(store, monkeypatch):
    """N42: the tool path's catch-all is scrubbed the same way:
    a fixed plain sentence, no raw exception text."""
    agent = chat_mod.ChatAgent(store, "m:1b")
    secret = "gsk_abcdefghijklmnop1234"

    def boom(args):
        raise RuntimeError(f"boom {secret} at /home/joshua/x")

    monkeypatch.setattr(
        agent, "_tool_list_profiles", boom, raising=False
    )
    # call_tool dispatches on the class attribute, so patch there.
    monkeypatch.setattr(
        chat_mod.ChatAgent, "_tool_list_profiles", boom
    )
    result = agent.call_tool("list_profiles", {})
    assert secret not in result
    assert "/home/joshua" not in result
    assert result.startswith("That did not work")


# -- N43: saving over a damaged keys file ------------------------------


def _corrupt_providers(home):
    path = providers_mod.providers_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"groq": {"api_key": "old-key",,,')
    return path


def test_save_key_over_damage_reports_the_backup(home):
    """N43: save_key says it backed the damaged file up, and
    the backup holds the old bytes."""
    _corrupt_providers(home)
    backup = providers_mod.save_key(home, "gemini", "new-key-1")
    assert backup is not None
    assert backup.is_file()
    assert "old-key" in backup.read_text(encoding="utf-8")
    assert providers_mod.has_key(home, "gemini")
    assert not providers_mod.has_key(home, "groq")


def test_save_key_on_healthy_file_reports_no_backup(home):
    """N43 guard: a normal save reports no backup."""
    assert providers_mod.save_key(home, "groq", "k1") is None


def test_cli_save_key_over_damage_tells_the_user(
    home, monkeypatch, capsys
):
    """N43: the CLI prints the plain warning, not just
    "Saved the key.\""""
    monkeypatch.setenv("STELLA_HOME", str(home))
    _corrupt_providers(home)
    monkeypatch.setattr(
        cli_mod, "_read_key_secret", lambda prompt: "new-key-1"
    )
    code = cli_mod.main(["save-key", "gemini"])
    assert code == 0
    out = capsys.readouterr().out
    assert "Saved the Gemini key." in out
    assert "was damaged" in out
    assert "save them again" in out


def test_settings_save_over_damage_tells_the_user(
    window, monkeypatch, qapp
):
    """N43: the Settings save path says it too, in the row's
    own status line."""
    from stella.gui import SettingsWindow

    home = window.store.home
    _corrupt_providers(home)
    win = SettingsWindow(window)
    win._key_fields["gemini"].setText("new-key-1")
    win._on_provider_save("gemini")
    qapp.processEvents()
    text = win._key_status["gemini"].text()
    assert "was damaged" in text
    assert "save them again" in text
    win.close()


# -- N44: --json on the five instant commands --------------------------


def test_howto_json_lists_topics_and_reads_one(home):
    """N44: howto honours --json: the topic list, and one
    topic by name, each as one JSON document."""
    from tests.test_cli import run_cli

    res = run_cli(home, "howto", "--json")
    assert res.returncode == 0, res.stderr
    doc = json.loads(res.stdout)
    assert "Bridge" in doc["topics"]
    res = run_cli(home, "howto", "bridge", "--json")
    assert res.returncode == 0, res.stderr
    doc = json.loads(res.stdout)
    assert doc["topic"] == "Bridge"
    assert "Hugging Face" in doc["text"]


def test_checkpoint_and_sleep_json_branches_run(home):
    """N44: delete-checkpoint, prune-checkpoints, sleep-delete,
    and sleep-prune no longer refuse --json. Prune on an empty
    project prints its JSON summary; a delete of something
    missing prints the JSON error document, not a refusal."""
    from tests.test_cli import _seed_cli_home, run_cli

    _seed_cli_home(home)
    res = run_cli(home, "prune-checkpoints", "p1", "proj", "--json")
    assert res.returncode == 0, res.stderr
    doc = json.loads(res.stdout)
    assert doc["action"] == "checkpoints-pruned"
    res = run_cli(home, "sleep-prune", "p1", "proj", "--json")
    assert res.returncode == 0, res.stderr
    doc = json.loads(res.stdout)
    assert doc["action"] == "sleep-cycles-pruned"
    for command, args in (
        ("delete-checkpoint", ["p1", "proj", "5"]),
        ("sleep-delete", ["p1", "proj", "1"]),
    ):
        res = run_cli(home, command, *args, "--json")
        assert "--json is not available" not in res.stderr
        if res.stdout.strip():
            json.loads(res.stdout)


def test_sleep_delete_json_round_trip(home, tmp_path):
    """N44: a real sleep-delete under --json prints the
    structured result."""
    from tests.test_cli import _seed_cli_home, run_cli

    _seed_cli_home(home)
    store = Store(home)
    cycle_dir = (
        store.project_dir("p1", "proj") / "sleep" / "cycle-1"
    )
    cycle_dir.mkdir(parents=True)
    (cycle_dir / "report.json").write_text("{}")
    res = run_cli(
        home, "sleep-delete", "p1", "proj", "1", "--yes", "--json"
    )
    assert res.returncode == 0, res.stderr
    doc = json.loads(res.stdout)
    assert doc["action"] == "sleep-cycle-deleted"
    assert doc["cycle"] == 1
    assert not cycle_dir.exists()


# -- N45: train --dry-run --json failures print JSON -------------------


def test_train_dry_run_json_failure_prints_json_error(
    home, monkeypatch, capsys
):
    """N45: a dataset failure under train --dry-run --json
    leaves the JSON error document on stdout and the clean
    line on stderr, like its sibling commands."""
    from tests.test_cli import _seed_cli_home

    monkeypatch.setenv("STELLA_HOME", str(home))
    _seed_cli_home(home)
    code = cli_mod.main([
        "train", "p1", "proj", "--dry-run", "--json",
        "--dataset", "/nonexistent-dir/nope.jsonl",
    ])
    assert code == 1
    captured = capsys.readouterr()
    doc = json.loads(captured.out)
    assert doc["ok"] is False
    assert "dataset not found" in doc["error"]
    assert "dataset not found" in captured.err


# -- N46: checkpoint commands name a missing profile/project ----------


def test_prune_checkpoints_missing_profile_fails(home):
    """N46: prune on a profile that does not exist is an
    error naming the profile, not a cheerful exit 0."""
    from tests.test_cli import run_cli

    res = run_cli(home, "prune-checkpoints", "nope", "proj")
    assert res.returncode == 1
    assert "no profile named 'nope'" in res.stderr


def test_delete_checkpoint_missing_project_blames_the_project(home):
    """N46: delete-checkpoint with a real profile and a
    missing project blames the project, not the checkpoint."""
    from tests.test_cli import _seed_cli_home, run_cli

    _seed_cli_home(home)
    res = run_cli(home, "delete-checkpoint", "p1", "nope", "5")
    assert res.returncode == 1
    assert "no project named 'nope'" in res.stderr


# -- N47: the CLI says Put it in Ollama --------------------------------


def test_export_gguf_cli_speaks_put_it_in_ollama(
    home, monkeypatch, capsys, tmp_path
):
    """N47: the CLI names the action Put it in Ollama and
    finishes with the window's success sentence."""
    import stella.gguf as gguf_mod
    from tests.test_cli import _seed_cli_home

    monkeypatch.setenv("STELLA_HOME", str(home))
    _seed_cli_home(home)

    def fake_export(store, profile, project, dest, **kwargs):
        return {
            "merged_hf": "/tmp/merged",
            "quant": "Q4_K_M",
            "gguf": "/tmp/out.gguf",
            "gguf_bytes": 1234,
            "modelfile": "/tmp/Modelfile",
            "ollama_create": "ollama create p1-proj -f /tmp/Modelfile",
            "ollama_name": "p1-proj",
        }

    def fake_estimate(*a, **k):
        from stella.model import StellaError

        raise StellaError("no estimate in this test")

    monkeypatch.setattr(gguf_mod, "export_gguf", fake_export)
    monkeypatch.setattr(gguf_mod, "estimate_export", fake_estimate)
    monkeypatch.setattr(
        gguf_mod, "create_in_ollama", lambda *a, **k: ""
    )
    code = cli_mod.main(
        ["export-gguf", "p1", "proj", str(tmp_path), "--create"]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "Put it in Ollama with:" in out
    assert "Create the Ollama model" not in out
    assert "Created in Ollama as" not in out
    assert (
        "p1-proj is in Ollama now."
    ) in out


# -- N48: create-project refuses a missing dataset ---------------------


def test_create_project_refuses_a_missing_dataset(home):
    """N48: the dead path is refused at creation, in plain
    words, and no project is left behind."""
    from tests.test_cli import run_cli

    run_cli(home, "create-profile", "p1", "--tag", "lfm3:1.7b")
    res = run_cli(
        home, "create-project", "p1", "proj",
        "--dataset", "/nonexistent-dir/nope.jsonl",
    )
    assert res.returncode == 1
    assert "dataset not found" in res.stderr
    res = run_cli(home, "show-project", "p1", "proj")
    assert res.returncode == 1


def test_create_project_with_sample_dataset_still_works(home):
    """N48 guard: the bundled sample name resolves and the
    project is created, as before."""
    from tests.test_cli import run_cli

    run_cli(home, "create-profile", "p1", "--tag", "lfm3:1.7b")
    res = run_cli(
        home, "create-project", "p1", "proj",
        "--dataset", "sample-tool-calls.jsonl",
    )
    assert res.returncode == 0, res.stderr
    assert "Created project" in res.stdout


# -- N49 + N50: installer and doctor messages ---------------------------


def test_doctor_retry_messages_name_the_double_click(tmp_path):
    """N49: a broken install's doctor report names the icon
    the user actually double-clicks, first."""
    from stella.doctor import run_checks

    checks = run_checks(tmp_path / "tree", tmp_path / "home")
    details = " ".join(c.detail for c in checks)
    assert "double-click Install Stella" in details


def test_installer_retry_messages_name_the_double_click():
    """N49: every installer retry line names the double-click
    path, and the training installer's failure line in
    wheel_fetch does too."""
    install = (ROOT / "install.sh").read_text(encoding="utf-8")
    training = (ROOT / "install-training.sh").read_text(
        encoding="utf-8"
    )
    wheel = (ROOT / "stella" / "wheel_fetch.py").read_text(
        encoding="utf-8"
    )
    assert "double-click Install Stella in this folder again" in install
    assert (
        "double-click Install Stella Training in this folder again"
        in training
    )
    assert "Double-click Install Stella" in wheel
    assert "install-training.sh again from a terminal" in wheel


def test_training_install_announces_and_checks_network_first():
    """N50: the progress line and the network check both sit
    before the slow package-listing step in the script."""
    training = (ROOT / "install-training.sh").read_text(
        encoding="utf-8"
    )
    listing = training.index("Listing the training packages")
    net_check = training.index("Checking the network connection")
    dry_run = training.index(
        "pip install --quiet --timeout 120 --retries 10 "
        "--dry-run --report"
    )
    assert listing < dry_run
    assert net_check < dry_run


def test_readme_training_section_names_the_double_click():
    """N49: the README's install-training section leads with
    the click, not a bare terminal command."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.split(
        "## Install the training packages", 1
    )[1].split("## ", 1)[0]
    assert "Install Stella Training" in section
    assert "Install training" in section


# -- N51 + N52 + N53: the README record ---------------------------------


def test_readme_proof_run_names_real_buttons():
    """N51: no Start training button exists, and the proof
    run no longer names one."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Start training" not in readme
    assert "pick Train and press Go in the window" in readme


def test_readme_status_covers_v025_to_v037():
    """N52: the Status list runs through the current version,
    and the body names report cards, the live lookup, and
    Put it in Ollama."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for version in (
        "v0.25.0", "v0.26.0", "v0.27.0", "v0.28.0", "v0.29.0",
        "v0.30.0", "v0.31.0", "v0.32.0", "v0.33.0", "v0.34.0",
        "v0.35.0", "v0.36.0", "v0.37.0",
    ):
        assert version in readme, version
    assert "report card" in readme.lower()
    assert "Put it in Ollama" in readme
    assert "searches Hugging Face" in readme


def test_readme_proof_run_teaches_no_manual_role():
    """N53: roles are derived since v0.31.0; the proof run
    must not teach assigning one by hand."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "--role fast" not in readme
    assert "(role: fast)" not in readme
    proof = readme.split("## The LFM3 proof run", 1)[1]
    assert "works the role out" in proof


# -- N54: the profile window tag help ------------------------------------


def test_profile_window_tag_help_matches_the_guide(window, qapp):
    """N54: the Ollama tag help in the profile window says
    what the guide and the code say: dreaming uses it, the
    refusal probe does not."""
    from PySide6.QtWidgets import QLabel

    prof_win = window.open_profile_window("lfm3-tool")
    qapp.processEvents()
    texts = [w.text() for w in prof_win.findChildren(QLabel)]
    assert not any(
        "dreaming and the refusal probe" in t for t in texts
    )
    assert any(
        "The refusal probe does not use it" in t for t in texts
    )
    prof_win.close()


# -- N55: the guide's Bridge topic ---------------------------------------


def test_bridge_topic_covers_live_search_and_mismatch():
    """N55: the Bridge topic describes the live Hugging Face
    search and the mismatch warning, not only the curated
    lookup."""
    from stella.howto import topic_text

    body = " ".join(topic_text("Bridge").split())
    assert "searches Hugging Face itself" in body
    assert "Use the usual repo instead" in body
    assert "Keep the one set" in body
