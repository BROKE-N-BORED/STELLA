"""STELLA provider chat: an AI chat that sets up and runs training.

The user talks, the chat does the work. The agent loop talks to a
model: on this PC through Ollama, or a cloud provider (Groq,
Gemini, or a custom OpenAI-compatible service) with the user's own
key, see providers.py. The model drives Stella's engine through
tools. Small local models do
not reliably support native tool calling, so the protocol is plain
text the model can actually emit: a fenced ```tool block holding
one JSON object {"tool": name, "args": {...}}. The agent parses it,
runs the tool, feeds the result back, and repeats until the model
answers in plain text.

Every tool wraps an EXISTING engine function (train, probe, gguf,
sleep, provision, model). There is no new training logic here.

The training template (TEMPLATE_STEPS) is the shape every training
platform needs, whatever the model: goal, base model, data,
recipe, train, check, export, test and back up. The agent walks
one step at a time, asks only for what it needs, and fills the rest
with defaults. On "just do it" it shows the plan first ("I will:
1. ... 2. ...") and runs the whole template once the user says
go ahead (T76).

Qt-free on purpose: the CLI REPL drives the same core as the
window, and tests drive it with scripted replies and no server.
"""

from __future__ import annotations

import json
import re

from .debug_log import scrub_error_text
from .distill import distill_dataset
from .gguf import export_gguf
from .howto import topic_text, topic_titles
from .hub_lookup import (
    OFFLINE_MESSAGE,
    SLOW_MESSAGE,
    UNKNOWN_MESSAGE,
    lookup_hf_repos,
)
from .model import StellaError, Store, slug_from_model
from .ollama import OllamaError, chat_stream, list_models
from .ollama_bridge import suggest_hf_repos
from .probe import (
    is_governing_profile,
    load_probe_results,
    probe_gate,
    probe_project,
)
from .providers import ProviderError, make_chat_fn, make_chat_stream_fn
from .provision import (
    format_size,
    hub_available,
    run_download,
    weights_status,
)
from .requant import requant_model
from .sleep import sleep_project, sleep_status
from .train import (
    TrainController,
    list_checkpoints,
    load_dataset,
    resolve_dataset_ref,
    train_project,
    training_deps_missing,
)

# How many tool calls one user message may trigger. A confused model
# that keeps calling tools forever is stopped here, in plain words.
MAX_TOOL_CALLS = 12

# v0.41.0 (S19): the structural failure marker. A tool whose
# result is a failure in words other than "That did not work"
# (a download that did not finish, base weights not downloaded,
# a need-session ask) returns its text wrapped with this marker
# via _tool_failed(); call_tool strips the marker before the
# text is shown anywhere and records the failure on the agent,
# so the reply loop counts failures from the signal, never
# from matching a wording.
_TOOL_FAILED_MARKER = "\x01stella-tool-failed\x01"


def _tool_failed(text: str) -> str:
    """Mark a tool result as a failure (v0.41.0, S19). The
    marker never reaches the user: call_tool strips it."""
    return _TOOL_FAILED_MARKER + text

# How much history the model is sent (R46): the last 20 messages,
# about 10 turns. The full history stays in the window; only what
# is SENT is bounded, so a long chat stops re-paying for the whole
# conversation on cloud models with every turn. The window is cut
# on a user-message boundary, never between a tool call and its
# result (see _messages).
MAX_HISTORY_MESSAGES = 20

# The plan-first flow (T76): "just do it" shows the plan and waits.
# A trigger starts a plan; an approval runs the pending plan; a
# refusal drops it. Any other message drops the pending plan and is
# handled normally.
JUST_DO_IT_TRIGGERS = ("just do it", "do the whole thing", "go ahead")
PLAN_APPROVALS = {
    "go ahead", "go", "yes", "ok", "okay", "run it", "do it",
    "go for it", "sure", "just do it", "do the whole thing",
    # v0.44.0 (S60): common ways of saying yes that the exact
    # match used to miss, so the plan silently dropped.
    "sure thing", "sounds good",
}
PLAN_REFUSALS = {
    "no", "cancel", "stop", "never mind", "don't", "do not",
    "nope", "cancel that",
}


def _is_just_do_it(cleaned: str) -> bool:
    """The message asks for the whole thing (T76, R100): the
    phrase may appear anywhere in the message — "ok, just do it"
    triggers the plan-first flow, not only a message that starts
    with it."""
    return any(trigger in cleaned for trigger in JUST_DO_IT_TRIGGERS)


# v0.35.0 (N10): a message carrying a negation is never an
# approval, however it starts. "Yes but not yet" and "go ahead
# and do something else" both used to run the whole plan,
# because approval was a prefix match checked before refusal.
_NEGATION_WORDS = frozenset({
    "not", "no", "cancel", "wait", "else", "instead", "later",
    "never", "don't", "dont", "stop",
})


def _has_negation(cleaned: str) -> bool:
    words = {
        word.strip(".,!?'\"")
        for word in cleaned.replace(",", " ").split()
    }
    return bool(words & _NEGATION_WORDS)


def _is_approval(cleaned: str) -> bool:
    """The message approves the pending plan (T76).

    v0.35.0 (N10): an exact approval phrase, or a short message
    starting with one - and any negation word in the message
    cancels it. Negation wins over the prefix, so "yes but not
    yet" and "go ahead and do something else" never approve."""
    if _has_negation(cleaned):
        return False
    if cleaned in PLAN_APPROVALS:
        return True
    return cleaned.startswith("go ahead ") or cleaned.startswith("yes ")


# v0.44.0 (S60): a question about a pending plan is neither an
# approval nor a refusal - the plan stays waiting while the
# question is answered. A message counts as a question when it
# ends with a question mark or opens with a question word.
_QUESTION_STARTERS = frozenset({
    "how", "what", "why", "when", "where", "which", "who",
    "can", "could", "would", "should", "is", "are", "do",
    "does", "did",
})


def _is_question(cleaned: str) -> bool:
    if cleaned.rstrip().endswith("?"):
        return True
    words = cleaned.replace(",", " ").split()
    if bool(words) and words[0].strip(".,!?'\"") in _QUESTION_STARTERS:
        return True
    # "yes tell me how the plan works first" asks for an
    # explanation, it does not approve anything (S60's probe).
    return " tell me " in f" {cleaned} " or " explain " in f" {cleaned} "


# v0.44.0 (S60): "ok later" and its kin defer the plan - they do
# not refuse it. The plan stays waiting for a later yes.
_PLAN_DEFERRALS = {
    "ok later", "okay later", "later", "later please",
    "not now", "not yet", "do it later",
}


def _is_deferral(cleaned: str) -> bool:
    return cleaned.strip(".,!") in _PLAN_DEFERRALS


def _is_refusal(cleaned: str) -> bool:
    """The message refuses the pending plan (T76). A message
    with a negation in it ("yes but not yet", "do something
    else instead") refuses too: it is not an approval, and
    dropping the plan is what the user asked for."""
    return (
        cleaned in PLAN_REFUSALS
        or cleaned.startswith("no ")
        or cleaned.startswith("cancel")
        or cleaned.startswith("don't")
        or cleaned.startswith("do not")
        or cleaned.startswith("yes but")
        or _has_negation(cleaned)
    )

# The template: the steps every training run needs, whatever the
# model. Each step is (key, title, what it means in plain words).
TEMPLATE_STEPS: list[tuple[str, str, str]] = [
    ("goal", "Goal", "What should the model learn to do?"),
    ("model", "Base model", "Pick the base model to start from."),
    ("data", "Data", "The examples it learns from, or the sample dataset."),
    (
        "recipe",
        "Recipe",
        "Stella measures this PC and picks the training recipe. "
        "Nothing to set.",
    ),
    ("train", "Train", "Run the training. This takes hours on CPU."),
    ("check", "Check", "Validation loss and the refusal probe."),
    ("export", "Export", "A GGUF file and an Ollama model."),
    ("test", "Test and back up", "Try the tuned model, keep the export safe."),
]

# No settings tool (T16): Stella measures the PC and picks the training
# recipe itself, and nothing in the UI reads or writes the stored
# settings. The model still validates them (SETTING_RULES in model.py),
# for imports and stored projects — the chat just never touches them.

TOOL_BLOCK_RE = re.compile(r"```tool\s*\n?(.*?)\n?```", re.DOTALL)

# R47/R48: every fenced block that could hold a tool call — a
# ```tool block (the protocol) or a ```json block holding a tool
# object (the fence small models most commonly produce), closed
# or unclosed (a truncated reply). The closing fence is optional:
# an unclosed block runs to the end of the reply, and counts when
# the JSON in it is otherwise complete.
FENCE_RE = re.compile(r"```(tool|json)\s*\n?(.*?)(?:```(?!\w)|$)", re.DOTALL)

# One line per tool, for the system prompt. Keep these short: the
# model reads them on every turn, and small models drown in text.
TOOL_HELP = {
    "list_profiles": "list_profiles {}: list the profiles.",
    "create_profile": (
        'create_profile {"model": "LiquidAI/LFM3-1.7B"}: make a profile '
        "from one model. The name comes from the model."
    ),
    "list_projects": (
        'list_projects {"profile": "lfm3-tool"}: list the projects in a '
        "profile. Leave profile out to use the current one."
    ),
    "create_project": (
        'create_project {"profile": "lfm3-tool", "name": "tool-calls"}: '
        "make a project. Leave name out and one is picked for you."
    ),
    "set_project_dataset": (
        'set_project_dataset {"profile": "lfm3-tool", "project": '
        '"tool-calls", "path": "/home/user/data.jsonl"}: set the '
        "dataset file."
    ),
    "use_sample_dataset": (
        'use_sample_dataset {"profile": "lfm3-tool", "project": '
        '"tool-calls"}: use the bundled sample dataset (20 examples).'
    ),
    "start_training": (
        'start_training {"profile": "lfm3-tool", "project": "tool-calls"}: '
        "train the project. Takes hours on CPU. Add "
        '"resume": true to pick up a paused run. When the profile '
        "has no Hugging Face repo set, the tool suggests one. Ask "
        "the user, then call again with \"confirm\": true and "
        '"repo": "the repo name" once they say yes.'
    ),
    "training_status": (
        'training_status {"profile": "lfm3-tool", "project": "tool-calls"}: '
        "how far training got, and the last loss."
    ),
    "run_probe": (
        'run_probe {"profile": "lfm3-tool", "project": "tool-calls"}: '
        "the refusal probe, before vs after tuning."
    ),
    "export_gguf": (
        'export_gguf {"profile": "lfm3-tool", "project": "tool-calls"}: '
        "make a GGUF file and an Ollama model from the trained project. "
        'Add "dest": "/path" to choose where the GGUF file goes.'
    ),
    "list_checkpoints": (
        'list_checkpoints {"profile": "lfm3-tool", "project": "tool-calls"}: '
        "the saved training checkpoints."
    ),
    "run_sleep": (
        'run_sleep {"profile": "lfm3-tool", "project": "tool-calls", '
        '"dream": false}: one sleep cycle on the new rows.'
    ),
    "sleep_status": (
        'sleep_status {"profile": "lfm3-tool", "project": "tool-calls"}: '
        "the sleep cycles so far, and how many rows are still awake."
    ),
    "download_weights": (
        'download_weights {"profile": "lfm3-tool"}: download the base '
        "model weights from Hugging Face. When the profile has no "
        "Hugging Face repo set, the tool suggests one. Ask the "
        'user, then call again with "confirm": true and "repo": '
        '"the repo name" once they say yes.'
    ),
    "distill": (
        'distill {"profile": "lfm3-tool", "project": "tool-calls", '
        '"teacher": "qwen3.5:4b", "prompts": "/home/user/prompts.txt"}: '
        "ask a teacher model each prompt in a file and save the "
        "answers as the project's dataset. Add an optional "
        '"timeout" in seconds for how long to wait for each answer '
        "(leave it out for the usual 300)."
    ),
    "requant": (
        'requant {"tag": "qwen3.5:4b", "quant": "Q4_K_M", "new_tag": '
        '"qwen3.5:4b-small"}: make a smaller copy of an installed '
        "model. Leave quant out for Q4_K_M, leave new_tag out and "
        "one is picked for you."
    ),
    "get_help": (
        'get_help {"topic": "Training"}: read one How to Use topic. '
        "Leave topic out to list the topics."
    ),
}

# Plain-words narration for each tool, shown in the chat while the
# tool runs. The user sees what is happening, not tool names.
TOOL_NARRATION = {
    "list_profiles": "Looking at your profiles...",
    "create_profile": "Setting up a profile for that model...",
    "list_projects": "Looking at the projects...",
    "create_project": "Making the project...",
    "set_project_dataset": "Setting the dataset...",
    "use_sample_dataset": "Using the sample dataset...",
    "start_training": "Training started. This takes hours on CPU.",
    "training_status": "Checking how training is going...",
    "run_probe": "Running the refusal probe...",
    "export_gguf": "Making the GGUF file. This takes a few minutes...",
    "list_checkpoints": "Looking at the checkpoints...",
    "run_sleep": "Running a sleep cycle...",
    "sleep_status": "Checking the sleep cycles...",
    "download_weights": "Downloading the model weights...",
    "distill": "Asking the teacher your prompts...",
    "requant": "Making the smaller copy...",
    "get_help": "Looking that up in the guide...",
}


class ToolParseError(Exception):
    """The model emitted a tool block that is not usable JSON."""


def parse_tool_calls(
    text: str, skipped: list[str] | None = None
) -> tuple[str, list[tuple[str, dict]]]:
    """Split a model reply into (plain text, [(tool name, args), ...]).

    Every fenced tool block in the reply is returned (R47): a reply
    with two tool blocks runs both, and no tool block's raw JSON
    ever reaches the plain text. A ```json block counts only when
    it parses as an object with a string "tool" key (R48) — a plain
    JSON example stays text. An unclosed fence counts when the JSON
    in it is otherwise complete; words after the JSON in an
    unclosed block stay in the plain text. A ```tool block that is
    not valid JSON, or names no tool, raises ToolParseError — the
    same garbled-call recovery as before, for every block, not
    just the first.

    v0.39.0 (N75): when the caller passes a `skipped` list, the
    blocks are parsed independently instead: a malformed block
    is consumed, a plain-words note is appended to `skipped`,
    and the valid blocks around it still run. One bad block no
    longer discards the whole turn.
    """
    calls: list[tuple[str, dict]] = []
    consumed: list[tuple[int, int]] = []

    def _malformed(message: str, start: int, end: int) -> None:
        """Strict mode raises; lenient mode (N75) notes the block
        as skipped, consumes it so its raw JSON never reaches the
        plain text, and lets the other blocks run."""
        if skipped is None:
            raise ToolParseError(message)
        skipped.append(
            "Skipped a tool block that could not be read, so "
            "that step was not run."
        )
        consumed.append((start, end))

    for match in FENCE_RE.finditer(text):
        kind = match.group(1)
        body = match.group(2)
        closed = match.group(0).endswith("```")
        stripped = body.strip()
        payload: object = None
        end = match.end()
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError as exc:
            if closed:
                if kind == "json":
                    # Not a tool call: a JSON example, or JSON the
                    # model mangled. It stays text, untouched.
                    continue
                _malformed(
                    f"the tool block was not valid JSON: {exc}",
                    match.start(), match.end(),
                )
                continue
            # Unclosed: take the first JSON value, if there is a
            # complete one, and let words after it stay text.
            try:
                payload, end_index = json.JSONDecoder().raw_decode(stripped)
            except json.JSONDecodeError:
                if kind == "json":
                    continue
                _malformed(
                    f"the tool block was not valid JSON: {exc}",
                    match.start(), match.end(),
                )
                continue
            leading = len(body) - len(body.lstrip())
            end = match.start(2) + leading + end_index
        if kind == "json":
            # Gate: only a tool object counts. A JSON example, a
            # list, or an object without a "tool" name stays text.
            if not isinstance(payload, dict):
                continue
            name = payload.get("tool")
            if not isinstance(name, str) or not name:
                continue
            args = payload.get("args", {})
            if not isinstance(args, dict):
                _malformed(
                    "the tool block args were not an object",
                    match.start(), end,
                )
                continue
            calls.append((name, args))
            consumed.append((match.start(), end))
            continue
        if not isinstance(payload, dict):
            _malformed(
                "the tool block was not a JSON object",
                match.start(), end,
            )
            continue
        name = payload.get("tool")
        if not isinstance(name, str) or not name:
            _malformed(
                "the tool block named no tool", match.start(), end
            )
            continue
        args = payload.get("args", {})
        if not isinstance(args, dict):
            _malformed(
                "the tool block args were not an object",
                match.start(), end,
            )
            continue
        calls.append((name, args))
        consumed.append((match.start(), end))
    plain = text
    for start, end in reversed(consumed):
        plain = plain[:start] + plain[end:]
    return plain.strip(), calls


def parse_tool_call(text: str) -> tuple[str, str | None, dict | None]:
    """Split a model reply into (plain text, tool name, args).

    The first tool call; see parse_tool_calls for the full split.
    The plain text still has EVERY tool block removed (R47), so a
    second block never leaks into the chat through this path
    either. A tool block that is not valid JSON, or has no "tool"
    name, raises ToolParseError.
    """
    plain, calls = parse_tool_calls(text)
    if not calls:
        return plain, None, None
    name, args = calls[0]
    return plain, name, args


def _template_text() -> str:
    lines = ["The training template. Walk one step at a time, in order:"]
    for i, (_key, title, meaning) in enumerate(TEMPLATE_STEPS, 1):
        lines.append(f"{i}. {title}. {meaning}")
    return "\n".join(lines)


def template_step_for(
    store: Store, profile: str | None, project: str | None
) -> tuple[int, str, str]:
    """The template step (number, key, title) the session is on
    (R49), derived from real store state — never from counting
    turns, so it cannot drift from reality when the user jumps
    around or does steps outside chat. The user is never blocked
    from skipping a step; this only says where they are.

    No profile: Goal. A profile, no project: Base model. A
    project with no dataset: Data. Dataset set, not started:
    Recipe (Stella picks it, nothing to set). Training, paused,
    or failed: Train. Trained, probe not passed: Check. Trained
    with a passed probe: Export. Exported: Test and back up.
    """
    if not profile:
        return 1, "goal", "Goal"
    try:
        store.get_profile(profile)
    except StellaError:
        return 1, "goal", "Goal"
    if not project:
        return 2, "model", "Base model"
    try:
        proj = store.get_project(profile, project)
    except StellaError:
        return 2, "model", "Base model"
    if not proj.get("dataset_ref"):
        return 3, "data", "Data"
    status = proj.get("status", "draft")
    if status == "exported":
        return 8, "test", "Test and back up"
    if status == "done":
        result = load_probe_results(store, profile, project)
        if result is not None:
            passed, _reason = probe_gate(result)
            if passed:
                return 7, "export", "Export"
        return 6, "check", "Check"
    if status in ("training", "paused", "failed"):
        return 5, "train", "Train"
    return 4, "recipe", "Recipe"


def template_step_text(
    store: Store, profile: str | None, project: str | None
) -> str:
    """The step in words: "Step 3 of 8: Data"."""
    number, _key, title = template_step_for(store, profile, project)
    return f"Step {number} of {len(TEMPLATE_STEPS)}: {title}."


def build_system_prompt(
    *,
    profile: str | None,
    project: str | None,
    installed_models: list[str],
    current_step: tuple[int, str, str] | None = None,
) -> str:
    """The system prompt: template, tools, protocol, plain words.
    `current_step` (R49) is the step the session is on, from
    template_step_for — the model is told where it is instead of
    having to remember."""
    session = (
        f"Current profile: {profile or 'none'}. "
        f"Current project: {project or 'none'}."
    )
    if current_step is not None:
        number, _key, title = current_step
        session += (
            f" You are currently on step {number} of "
            f"{len(TEMPLATE_STEPS)}: {title}."
        )
    models = (
        "Installed Ollama models: " + ", ".join(installed_models) + "."
        if installed_models
        else "No installed Ollama models were found."
    )
    tools = "\n".join(f"- {help_text}" for help_text in TOOL_HELP.values())
    return (
        "You are Stella, a friendly helper inside the Stella program. "
        "You set up and run fine-tuning for the user. You talk in "
        "plain words, short sentences, no jargon. You never make up "
        "facts about the user's files or models: use the tools to look.\n\n"
        + _template_text()
        + "\n\n"
        "Rules:\n"
        "- One step at a time. Ask only for what you need, then do it. "
        "Fill everything else with the defaults. Say plainly which "
        "step you are on, like \"Step 3 of 8: Data.\"\n"
        "- If the user says just do it, do the whole thing, or go ahead, "
        "the plan is shown first and they approve it; once approved, "
        "run the whole template end to end with the defaults and the "
        "sample dataset, and say what you did at each step.\n"
        "- Never invent a dataset path, a model name, or a setting. If "
        "you do not know it, ask, or use a tool to look it up.\n"
        "- Training takes hours on this CPU. Say so before you start it.\n"
        "- To use a tool, write a fenced block exactly like this:\n"
        "```tool\n"
        '{"tool": "list_profiles", "args": {}}\n'
        "```\n"
        "One tool per block. You can use two blocks in one message "
        "if two things need doing. Put any plain words OUTSIDE the blocks. "
        "When the tool result comes back, answer the user in plain "
        "words. Never show the user raw JSON or tool names.\n\n"
        "Tools:\n" + tools + "\n\n" + session + "\n" + models
    )


class ChatAgent:
    """The agent loop: model reply, tool call, tool result, repeat.

    `chat_fn(model, messages) -> str` is the model call: Ollama by
    default, or the provider named by `provider` (Groq, Gemini,
    custom). Tests pass a scripted fake. `on_narration(text)` is
    called with plain-words updates while work runs (the GUI shows
    them in the chat). `on_progress(text)` is called with
    training/sleep progress lines.
    """

    def __init__(
        self,
        store: Store,
        model: str,
        *,
        provider: str = "ollama",
        profile: str | None = None,
        project: str | None = None,
        chat_fn=None,
        stream_fn=None,
        on_narration=None,
        on_progress=None,
        on_token=None,
    ):
        self.store = store
        self.model = model
        self.provider = provider or "ollama"
        # v0.41.0 (S19): set by call_tool on every call.
        self._last_tool_failed = False
        self.current_profile = profile
        self.current_project = project
        # A supplied chat_fn (tests, fakes) is kept as-is; otherwise
        # the function comes from the provider, and follows later
        # provider switches. A missing key surfaces as a plain-words
        # ProviderError when the chat runs, never here.
        self._default_chat_fn = chat_fn is None
        self._chat_fn = chat_fn or make_chat_fn(self.provider, store.home)
        # Streaming (T76, R104): a supplied stream_fn (tests) is
        # kept; otherwise Ollama streams JSON lines and cloud
        # providers stream SSE, through the same call shape.
        # Recomputed on every provider switch.
        self._explicit_stream_fn = stream_fn is not None
        self._stream_fn = stream_fn
        self._refresh_stream_fn()
        self._on_narration = on_narration
        self._on_progress = on_progress
        self._on_token = on_token
        self._history: list[dict] = []
        # R50: the installed-model list for the reply in progress —
        # fetched once per reply(), reused by every model call in
        # the loop, cleared when the reply ends. None outside a
        # reply, so the list is never cached across turns.
        self._turn_models: list[str] | None = None
        self._cancelled = False
        self._controller: TrainController | None = None
        # The plan-first flow (T76): the pending plan, if one was
        # shown and neither approved nor refused yet.
        self._pending_plan: list[str] | None = None
        # v0.35.0 (N9): the repo offer currently on the table, as
        # (profile, [repo, ...]), set only when an offer message
        # was actually returned to the user. A confirm is honoured
        # only against this state - a confirm flag inside the
        # model's own tool call, with no offer ever shown, sets
        # nothing.
        self._pending_repo_offer: tuple[str, list[str]] | None = None
        # v0.40.0 (S2): a repo confirm is honoured only in the
        # turn immediately after the offer, and only when the
        # user's own message in that turn approves or names the
        # repo. The reply serial numbers each reply() turn; the
        # offer records the serial of the turn that made it. An
        # offer a later turn does not confirm is cleared. (Direct
        # call_tool use, outside any reply turn, keeps the N9
        # round-trip: offer, then confirm.)
        self._reply_serial = 0
        self._repo_offer_serial: int | None = None
        self._in_reply = False
        self._turn_user_text = ""
        self._turn_cleaned = ""
        # Streaming state (T76): the plain words streamed by the
        # most recent model call, so the window knows what is
        # already on screen and does not show it twice.
        self.last_streamed_plain = ""
        self._last_call_streamed = False
        self._stream_buf = ""
        self._stream_suppressed = False
        self._streamed_plain = ""
        # Token counts (R106): the counts from the reply in
        # progress, added up across its model calls (a turn with
        # tool calls makes several). {} until a cloud call reports
        # counts; local Ollama reports none.
        self.last_usage: dict = {}

    def _refresh_stream_fn(self) -> None:
        """The streaming call for the current provider (T76, R104)."""
        if self._explicit_stream_fn:
            return
        if not self._default_chat_fn:
            self._stream_fn = None
            return
        provider = self.provider or "ollama"
        if provider == "ollama":
            self._stream_fn = chat_stream
        else:
            # R104: a cloud provider streams SSE through the same
            # call shape as Ollama's chat_stream, so the _model_call
            # bookkeeping below sees cloud chunks exactly as
            # Ollama ones — no double-print in the window.
            self._stream_fn = make_chat_stream_fn(
                provider, self.store.home
            )

    # -- control ----------------------------------------------------
    def set_model(self, model: str) -> None:
        """The user picked a different chat model."""
        self.model = model

    def set_provider(self, provider: str, model: str) -> None:
        """The user picked a different chat provider + model."""
        self.provider = provider or "ollama"
        self.model = model
        if self._default_chat_fn:
            self._chat_fn = make_chat_fn(self.provider, self.store.home)
        self._refresh_stream_fn()

    def set_callbacks(self, on_narration=None, on_progress=None,
                      on_token=None) -> None:
        """Wire narration/progress/token callbacks (the GUI worker
        does this each run, so the callbacks reach the live
        signals)."""
        self._on_narration = on_narration
        self._on_progress = on_progress
        self._on_token = on_token

    def request_cancel(self) -> None:
        """Stop the current reply (and any training/sleep it started).

        Training stops after the current step and saves a checkpoint,
        the same as the Pause button.
        """
        self._cancelled = True
        if self._controller is not None:
            self._controller.request_stop()

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def _narrate(self, text: str) -> None:
        if self._on_narration is not None:
            self._on_narration(text)

    def _progress(self, text: str) -> None:
        if self._on_progress is not None:
            self._on_progress(text)

    def _messages(self) -> list[dict]:
        """The messages for one model call: a fresh system prompt
        (with the current template step, R49) plus the recent
        history, bounded (R46). The installed-model list comes
        from the reply's single fetch when one is running (R50);
        outside a reply it is fetched here."""
        if self._turn_models is not None:
            installed_models = self._turn_models
        else:
            installed_models = list_models()
        system = build_system_prompt(
            profile=self.current_profile,
            project=self.current_project,
            installed_models=installed_models,
            current_step=self.current_template_step(),
        )
        history = self._history
        if len(history) > MAX_HISTORY_MESSAGES:
            # Cut on a user-message boundary, so a tool result is
            # never orphaned from the call that asked for it. The
            # full history stays in self._history (and the
            # window); only what is SENT is bounded.
            window = history[-MAX_HISTORY_MESSAGES:]
            for i, entry in enumerate(window):
                if entry.get("role") == "user":
                    window = window[i:]
                    break
            history = window
        return [{"role": "system", "content": system}] + history

    # -- the template step (R49) ------------------------------------
    def current_template_step(self) -> tuple[int, str, str]:
        """The template step this session is on, from real store
        state (see template_step_for)."""
        return template_step_for(
            self.store, self.current_profile, self.current_project
        )

    def current_step_text(self) -> str:
        """The step in words: "Step 3 of 8: Data"."""
        return template_step_text(
            self.store, self.current_profile, self.current_project
        )

    # -- the plan (T76) -------------------------------------------
    @property
    def pending_plan(self) -> list[str] | None:
        """The plan shown and waiting for Run or Cancel, if any."""
        return self._pending_plan

    def build_just_do_it_plan(self) -> list[str]:
        """The "just do it" plan: the template steps, concretized
        with the current session. Shown before anything runs — the
        user sees what is about to happen and can stop it."""
        steps: list[str] = []
        if self.current_profile:
            try:
                prof = self.store.get_profile(self.current_profile)
                name = prof.get("display_name") or self.current_profile
            except StellaError:
                name = self.current_profile
            steps.append(f"Use the {name} profile.")
            try:
                status = weights_status(self.store, self.current_profile)
                if status["state"] != "ready":
                    steps.append(
                        "Download the base weights (a few gigabytes)."
                    )
            except StellaError:
                pass
        else:
            steps.append(
                "Ask which model to start from, and set it up."
            )
        if self.current_project:
            try:
                proj = self.store.get_project(
                    self.current_profile, self.current_project
                )
                name = proj.get("display_name") or self.current_project
            except StellaError:
                name = self.current_project
            steps.append(f"Use the {name} project.")
        else:
            steps.append("Make a project for this training run.")
        steps.append("Use the sample dataset (20 examples).")
        steps.append("Train it. This takes hours on this PC.")
        steps.append("Check it: validation loss and the refusal probe.")
        steps.append("Export it as a GGUF file you can run in Ollama.")
        steps.append("Try the tuned model, and keep the export safe.")
        return steps

    def _plan_text(self, plan: list[str]) -> str:
        lines = ["I will:"]
        for i, step in enumerate(plan, 1):
            lines.append(f"{i}. {step}")
        lines.append("")
        lines.append("Say go ahead to run it, or cancel to stop.")
        return "\n".join(lines)

    # -- streaming (T76) --------------------------------------------
    def _add_usage(self, fn) -> None:
        """Add one call's token counts to the reply's total (R106).
        The provider-bound functions carry `last_usage` after each
        call; a plain function (Ollama, a test fake) carries none
        and adds nothing."""
        usage = getattr(fn, "last_usage", None)
        if not isinstance(usage, dict):
            return
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = usage.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                self.last_usage[key] = self.last_usage.get(key, 0) + value

    def last_usage_text(self) -> str:
        """The reply's token count in plain words (R106), or ""
        when no cloud call reported counts (local Ollama, or a
        reply that made no model call)."""
        total = self.last_usage.get("total_tokens")
        if not isinstance(total, int):
            return ""
        prompt = self.last_usage.get("prompt_tokens")
        completion = self.last_usage.get("completion_tokens")
        if isinstance(prompt, int) and isinstance(completion, int):
            return (
                f"That reply used {total} tokens "
                f"({prompt} sent, {completion} back)."
            )
        return f"That reply used {total} tokens."

    def _model_call(self, messages: list[dict]) -> str:
        """One model call, streaming when the window is listening.

        The reply streams token by token through on_token — but
        only the plain words. A tool block is never streamed: the
        filter holds back from the first ```tool or ```json fence,
        so the user never sees JSON. `last_streamed_plain` holds
        the streamed plain words, so the window knows what is
        already on screen and does not show it twice.
        """
        if self._on_token is not None and self._stream_fn is not None:
            self._stream_buf = ""
            self._stream_suppressed = False
            self._streamed_plain = ""
            text = self._stream_fn(
                self.model, messages, on_token=self._on_stream_token
            )
            self._flush_stream()
            self._last_call_streamed = True
            self.last_streamed_plain = self._streamed_plain.strip()
            self._add_usage(self._stream_fn)
            return text
        self._last_call_streamed = False
        self.last_streamed_plain = ""
        text = self._chat_fn(self.model, messages)
        self._add_usage(self._chat_fn)
        return text

    def _on_stream_token(self, token: str) -> None:
        if self._stream_suppressed:
            return
        self._stream_buf += token
        # R47/R48: a tool block is never streamed — the filter holds
        # back from the first ```tool fence, or a ```json fence
        # (which may hold a tool call too). Plain words after the
        # fence still arrive in the final reply, just not live.
        idx = self._stream_buf.find("```tool")
        json_idx = self._stream_buf.find("```json")
        if json_idx >= 0 and (idx < 0 or json_idx < idx):
            idx = json_idx
        if idx >= 0:
            self._emit_streamed(self._stream_buf[:idx])
            self._stream_suppressed = True
            self._stream_buf = ""
            return
        # Hold back the last few chars: a fence could be split
        # across chunks ("``" now, "`tool" next). Seven chars —
        # the length of the fences above — so no fence start can
        # be emitted before its kind is known.
        if len(self._stream_buf) > 7:
            self._emit_streamed(self._stream_buf[:-7])
            self._stream_buf = self._stream_buf[-7:]

    def _emit_streamed(self, text: str) -> None:
        if not text:
            return
        self._streamed_plain += text
        if self._on_token is not None:
            self._on_token(text)

    def _flush_stream(self) -> None:
        if not self._stream_suppressed and self._stream_buf:
            self._emit_streamed(self._stream_buf)
        self._stream_buf = ""

    # -- the loop ---------------------------------------------------
    def reply(self, user_text: str) -> str:
        """One user message in, one plain-words reply out.

        v0.40.0 (S2): the wrapper numbers the turn and records
        the user's own words, so a repo confirm inside the turn
        can be checked against them (see _bridge_no_repo). A
        pending repo offer from an older turn than the one just
        before this is cleared here — a turn that did not confirm
        it ends it."""
        self._reply_serial += 1
        self._in_reply = True
        self._turn_user_text = user_text
        self._turn_cleaned = user_text.strip().lower()
        if (
            self._pending_repo_offer is not None
            and self._repo_offer_serial is not None
            and self._repo_offer_serial <= self._reply_serial - 2
        ):
            self._pending_repo_offer = None
            self._repo_offer_serial = None
        try:
            return self._reply_turn(user_text)
        finally:
            self._in_reply = False

    def _user_confirms_repo(self, repo: str) -> bool:
        """The user's own message in this turn approves, or names
        the repo being confirmed (S2). The approval test is the
        plan flow's own (_is_approval)."""
        if _is_approval(self._turn_cleaned):
            return True
        return bool(repo) and repo.lower() in self._turn_user_text.lower()

    def _reply_turn(self, user_text: str) -> str:
        self._cancelled = False
        self.last_streamed_plain = ""
        # R106: the token count is per reply — a new turn starts
        # from zero, and _model_call adds each of its calls.
        self.last_usage = {}
        cleaned = user_text.strip().lower()
        plan_waiting_note = False
        if self._pending_plan is not None:
            if _is_deferral(cleaned):
                # v0.44.0 (S60): a deferral keeps the plan - it
                # is not the "I will not do that" a refusal gets.
                self._history.append(
                    {"role": "user", "content": user_text}
                )
                reply = (
                    "Okay, we will leave the plan for later. The "
                    "plan is still waiting: say go ahead when you "
                    "want it to run."
                )
                self._history.append(
                    {"role": "assistant", "content": reply}
                )
                return reply
            elif _is_question(cleaned):
                # v0.44.0 (S60): a question keeps the plan too.
                # The question is answered normally below, and
                # the reply says the plan is still waiting.
                plan_waiting_note = True
                self._history.append(
                    {"role": "user", "content": user_text}
                )
            elif _is_refusal(cleaned):
                self._pending_plan = None
                self._history.append(
                    {"role": "user", "content": user_text}
                )
                reply = (
                    "Okay, I will not do that. Tell me what you "
                    "want instead."
                )
                self._history.append(
                    {"role": "assistant", "content": reply}
                )
                return reply
            elif _is_approval(cleaned):
                # Approved: run the agreed plan, step by step.
                plan = self._pending_plan
                self._pending_plan = None
                self._history.append(
                    {"role": "user", "content": user_text}
                )
                self._history.append({
                    "role": "user",
                    "content": (
                        "Run the plan we agreed on, step by step: "
                        + "; ".join(plan)
                    ),
                })
            elif not plan_waiting_note:
                # Any other message drops the plan and is handled
                # normally: the plan was for the old request.
                self._pending_plan = None
                self._history.append(
                    {"role": "user", "content": user_text}
                )
        elif _is_just_do_it(cleaned):
            # Show the plan first; nothing runs until the user
            # says go ahead.
            plan = self.build_just_do_it_plan()
            self._pending_plan = plan
            text = self._plan_text(plan)
            self._history.append({"role": "user", "content": user_text})
            self._history.append({"role": "assistant", "content": text})
            return text
        else:
            self._history.append({"role": "user", "content": user_text})
        # R50: the installed-model list is fetched once for this
        # reply and reused by every model call in the loop (and by
        # the tools — see _tool_create_profile). A model installed
        # mid-loop appears on the next turn, not this one; the
        # list is never cached across turns.
        try:
            self._turn_models = list_models()
        except Exception:  # noqa: BLE001 - a failed list is an empty list
            self._turn_models = []
        # R49: the step before the loop, so a step change during
        # the reply can be narrated.
        step_before = self.current_template_step()
        # v0.35.0 (N8): the tools that failed during THIS reply.
        # A final reply that claims success over a failed step is
        # a lie the user acts on, so any failure is named in
        # plain words at the end of the reply.
        failed_tools: list[str] = []
        cap_reply = (
            "I have done a lot of steps in a row, so I am stopping here "
            "rather than running away with your PC. Tell me what to do "
            "next, and I will carry on."
        )

        def _with_plan_waiting_note(text: str) -> str:
            """v0.44.0 (S60): a question turn keeps the pending
            plan, and its reply says so."""
            if not plan_waiting_note:
                return text
            note = "The plan is still waiting: say go ahead when you want it to run."
            if note in text:
                return text
            return text.rstrip() + "\n\n" + note

        def _with_failure_note(text: str) -> str:
            """The failed-step note, appended on EVERY exit
            (v0.41.0, S19): the tidy exit, the step cap, and a
            cancel all carry it, so a failure earlier in the turn
            is never dropped by the way the turn ends."""
            if not failed_tools:
                return text
            names = ", ".join(dict.fromkeys(failed_tools))
            note = (
                f"What did not work: {names} did not "
                "work, so that part is not done."
            )
            if note in text:
                return text
            return text.rstrip() + "\n\n" + note

        # v0.41.0 (S20): the duplicate-call record lives for the
        # whole reply() turn, not one model reply — a model that
        # emits the identical call as its whole reply, turn after
        # turn, used to run it again and again to the cap. The
        # first repeat feeds the model one "already ran this"
        # result; a second repeat of the same call ends the turn.
        seen_calls: set[str] = set()
        repeat_counts: dict[str, int] = {}
        # R99: the stopped reply, like the cap-hit reply, is a real
        # reply — every exit below records it in the history before
        # returning, so the conversation's record has no hole where
        # the agent stopped.
        stopped_reply = "Stopped. Tell me what you want to do next."
        try:
            calls = 0
            while calls < MAX_TOOL_CALLS:
                if self._cancelled:
                    noted = _with_failure_note(stopped_reply)
                    self._history.append(
                        {"role": "assistant", "content": noted}
                    )
                    return noted
                try:
                    text = self._model_call(self._messages())
                except (OllamaError, ProviderError) as exc:
                    reply = str(exc)
                    self._history.append({"role": "assistant", "content": reply})
                    return reply
                except Exception:  # noqa: BLE001 - never crash the chat
                    # v0.37.0 (N42): the raw exception text never
                    # reaches the user. An un-curated error can
                    # carry a file path, a URL, or a key-shaped
                    # string the user pasted, and the scrubber
                    # only redacts known secret shapes, not
                    # paths. A fixed plain sentence instead; the
                    # curated OllamaError/ProviderError branch
                    # above still carries its own plain words.
                    reply = (
                        "The chat model hit a problem and could not "
                        "answer. Try again, or pick another model "
                        "in Settings under AI providers."
                    )
                    self._history.append({"role": "assistant", "content": reply})
                    return reply
                if self._cancelled:
                    # Cancel landed while the model call was in flight.
                    noted = _with_failure_note(stopped_reply)
                    self._history.append(
                        {"role": "assistant", "content": noted}
                    )
                    return noted
                skipped_blocks: list[str] = []
                try:
                    plain, tool_calls = parse_tool_calls(
                        text, skipped=skipped_blocks
                    )
                except ToolParseError:
                    # The model garbled its own tool call. Never crash,
                    # never show the user JSON: ask in plain words.
                    reply = (
                        "I got mixed up there. Tell me in plain words what "
                        "you want, for example: train LFM3 to write short "
                        "replies, or: what projects do I have?"
                    )
                    self._history.append({"role": "assistant", "content": reply})
                    return reply
                for _note in skipped_blocks:
                    self._narrate(_note)
                if not tool_calls:
                    if skipped_blocks and not plain:
                        # v0.39.0 (N75): nothing in the reply
                        # could be read at all, so the old
                        # plain-words recovery still applies,
                        # with the skipped note added below.
                        reply = (
                            "I got mixed up there. Tell me in plain "
                            "words what you want, for example: train "
                            "LFM3 to write short replies, or: what "
                            "projects do I have?"
                        )
                    else:
                        reply = plain or (
                            "I did not get an answer out of that. Tell me what "
                            "you want to do, and I will do it."
                        )
                    if skipped_blocks:
                        # v0.39.0 (N75): the skipped block is
                        # named in the transcript, not hidden
                        # behind the old mixed-up reply alone.
                        reply = (
                            reply.rstrip()
                            + "\n\n"
                            + "\n".join(
                                dict.fromkeys(skipped_blocks)
                            )
                        )
                    reply = _with_failure_note(reply)
                    reply = _with_plan_waiting_note(reply)
                    self._history.append({"role": "assistant", "content": reply})
                    return reply
                if plain and not self._last_call_streamed:
                    # The plain words already streamed live when the
                    # call streamed; narrating them again would show
                    # them twice.
                    self._narrate(plain)
                # R47: every tool block in the reply runs, each
                # counting as one call against the cap — and the
                # reply's raw text is stored once, with one tool
                # result per call after it.
                self._history.append({"role": "assistant", "content": text})
                for _note in skipped_blocks:
                    self._history.append(
                        {"role": "tool", "content": _note}
                    )
                # v0.39.0 (N73) + v0.41.0 (S20): an exact-duplicate
                # tool call (same tool, same arguments) runs once
                # per TURN — seen_calls lives outside this loop, at
                # the top of reply(). The first repeat is skipped
                # and the transcript tells the model it already ran
                # this and to do the next step; a second repeat of
                # the same call ends the turn with a plain note
                # instead of burning to the step cap.
                for name, args in tool_calls:
                    call_key = json.dumps(
                        [name, args or {}], sort_keys=True, default=str
                    )
                    if call_key in seen_calls:
                        repeat_counts[call_key] = (
                            repeat_counts.get(call_key, 0) + 1
                        )
                        if repeat_counts[call_key] >= 2:
                            end_reply = _with_failure_note(
                                f"I am stopping here: {name} was "
                                "asked for again after it already "
                                "ran in this turn, so running it "
                                "again would not change anything. "
                                "Tell me what to do next, and I "
                                "will carry on."
                            )
                            self._history.append(
                                {
                                    "role": "assistant",
                                    "content": end_reply,
                                }
                            )
                            return end_reply
                        dup_note = (
                            f"Skipped a duplicate tool call: {name} "
                            "with the same details already ran in "
                            "this turn, so it was not run again. "
                            "You already ran this: do the next "
                            "step instead."
                        )
                        self._narrate(dup_note)
                        self._history.append(
                            {"role": "tool", "content": dup_note}
                        )
                        continue
                    seen_calls.add(call_key)
                    if calls >= MAX_TOOL_CALLS:
                        noted = _with_failure_note(cap_reply)
                        self._history.append(
                            {"role": "assistant", "content": noted}
                        )
                        return noted
                    calls += 1
                    self._narrate(TOOL_NARRATION.get(name, f"Working on {name}..."))
                    result = self.call_tool(name, args or {})
                    if self._last_tool_failed:
                        label = (
                            TOOL_NARRATION.get(name, name)
                            .replace("...", "")
                            .split(".")[0]
                            .strip()
                        )
                        failed_tools.append(label or name)
                    self._history.append({"role": "tool", "content": result})
                    if self._cancelled:
                        noted = _with_failure_note(stopped_reply)
                        self._history.append(
                            {"role": "assistant", "content": noted}
                        )
                        return noted
                    # R49: the step moved — say so in plain words.
                    step_now = self.current_template_step()
                    if step_now != step_before:
                        step_before = step_now
                        number, _key, title = step_now
                        self._narrate(
                            f"Step {number} of {len(TEMPLATE_STEPS)}: {title}."
                        )
            noted = _with_failure_note(cap_reply)
            self._history.append({"role": "assistant", "content": noted})
            return noted
        finally:
            self._turn_models = None

    # -- tool dispatch ----------------------------------------------
    def call_tool(self, name: str, args: dict) -> str:
        """Run one tool by name. Always returns a plain-words string,
        never raises: a tool failure is a message, not a crash.

        v0.41.0 (S19): whether the call failed is recorded on
        self._last_tool_failed — structurally, from the failure
        marker or the exception path, never from matching the
        result's wording. The marker is stripped here, so it
        never reaches the user or the transcript.
        v0.41.0 (S18): StellaError text is scrubbed at this one
        boundary (paths reduced to file names, key-shaped values
        redacted), so every tool's errors are covered at once —
        engine errors embed full local paths, and the old
        "curated" pass-through quoted them into chat.
        """
        self._last_tool_failed = False
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            known = ", ".join(sorted(TOOL_HELP))
            return (
                f"There is no tool called {name!r}. The tools are: {known}."
            )
        try:
            result = handler(args)
        except StellaError as exc:
            self._last_tool_failed = True
            return f"That did not work: {scrub_error_text(str(exc))}"
        except Exception:  # noqa: BLE001 - never crash the chat
            # v0.37.0 (N42): same rule as the reply path above:
            # no raw exception text in the chat, ever. StellaError
            # text is curated and plain; anything else gets the
            # fixed sentence.
            self._last_tool_failed = True
            return (
                "That did not work: something went wrong inside "
                "Stella while doing that. Try again, and if it "
                "keeps happening, write a debug report from "
                "Settings."
            )
        if isinstance(result, str) and result.startswith(
            _TOOL_FAILED_MARKER
        ):
            self._last_tool_failed = True
            return result[len(_TOOL_FAILED_MARKER):]
        return result

    # -- session helpers --------------------------------------------
    def _session(self, args: dict) -> tuple[str | None, str | None]:
        """Profile/project from the args, falling back to the current
        session. Returns (profile, project), either may be None."""
        profile = args.get("profile") or self.current_profile
        project = args.get("project") or self.current_project
        return profile, project

    def _need_session(self, args: dict) -> tuple[str, str] | str:
        """The session a project tool needs, or a plain-words ask."""
        profile, project = self._session(args)
        if not profile:
            # v0.41.0 (S19): a need-session ask is a step that did
            # not run — marked as a failure, structurally.
            return _tool_failed(
                "I need to know which profile. Tell me the model, "
                "or pick one."
            )
        if not project:
            return _tool_failed(
                f"I need to know which project in {profile!r}. Tell me the "
                "project name, or say make one."
            )
        return profile, project

    def _unique_slug(self, base: str, taken: set[str]) -> str:
        slug = base
        i = 2
        while slug in taken:
            slug = f"{base}-{i}"
            i += 1
        return slug

    # -- tools ------------------------------------------------------
    def _tool_list_profiles(self, args: dict) -> str:
        profiles = self.store.list_profiles()
        if not profiles:
            return "No profiles yet. Tell me a model and I will make one."
        lines = [f"You have {len(profiles)} profile(s):"]
        for p in profiles:
            label = p.get("display_name") or p["name"]
            tag = p.get("ollama_tag") or p.get("base_ref") or "no model set"
            lines.append(f"- {p['name']} ({label}), model: {tag}")
        return "\n".join(lines)

    def _tool_create_profile(self, args: dict) -> str:
        model = (args.get("model") or "").strip()
        if not model:
            return "Tell me which model, for example LiquidAI/LFM3-1.7B."
        # R50: inside a reply, the turn's single model-list fetch
        # (reply() sets _turn_models); outside one, fetch here.
        installed = (
            self._turn_models
            if self._turn_models is not None
            else list_models()
        )
        if model in installed or "/" not in model:
            tag, ref = model, ""
        else:
            tag, ref = "", model
        taken = {p["name"] for p in self.store.list_profiles()}
        slug = self._unique_slug(slug_from_model(model), taken)
        self.store.create_profile(slug, ollama_tag=tag, base_ref=ref)
        self.current_profile = slug
        self.current_project = None
        return (
            f"Created profile {slug!r} for {model}. "
            "Next step: make a project for it, or say what you want it to learn."
        )

    def _tool_list_projects(self, args: dict) -> str:
        profile = args.get("profile") or self.current_profile
        if not profile:
            return "Tell me which profile to look in."
        projects = self.store.list_projects(profile)
        if not projects:
            return f"No projects in {profile!r} yet."
        lines = [f"Projects in {profile!r}:"]
        for p in projects:
            lines.append(
                f"- {p['name']}, status: {p.get('status', 'draft')}, "
                f"dataset: {p.get('dataset_ref') or 'not set yet'}"
            )
        return "\n".join(lines)

    def _tool_create_project(self, args: dict) -> str:
        profile = args.get("profile") or self.current_profile
        if not profile:
            return "Tell me which profile the project belongs to."
        name = (args.get("name") or "").strip()
        taken = {p["name"] for p in self.store.list_projects(profile)}
        if not name:
            name = self._unique_slug("fine-tune", taken)
        else:
            name = self._unique_slug(slug_from_model(name), taken)
        self.store.create_project(profile, name)
        self.current_profile = profile
        self.current_project = name
        # The backend picked the training recipe for this PC
        # (auto-config); the numbers are never named here (T16).
        return (
            f"Created project {name!r} in profile {profile!r}. Stella "
            "picked the training recipe for this PC. "
            "Next step: the data. Say which dataset file to use, or say "
            "use the sample dataset."
        )

    def _tool_set_project_dataset(self, args: dict) -> str:
        session = self._need_session(args)
        if isinstance(session, str):
            return session
        profile, project = session
        path = (args.get("path") or "").strip()
        if not path:
            return "Tell me the dataset file to use."
        data_path = resolve_dataset_ref(self.store, profile, project, path)
        _examples, info = load_dataset(data_path)
        self.store.update_project(profile, project, dataset_ref=path)
        return (
            f"Dataset for {project!r} is now {path} "
            f"({info['count']} examples). Ready to train when you are."
        )

    def _tool_use_sample_dataset(self, args: dict) -> str:
        session = self._need_session(args)
        if isinstance(session, str):
            return session
        profile, project = session
        self.store.update_project(
            profile, project, dataset_ref="sample-tool-calls.jsonl"
        )
        return (
            "Dataset for "
            f"{project!r} is now the sample dataset "
            "(20 small tool-call examples). Ready to train when you are."
        )

    def _bridge_no_repo(self, profile: str, args: dict, after: str,
                        after_pick: str):
        """The no-repo answer for the chat tools (v0.30.0): the
        bridge's Hugging Face candidate(s) for this profile's
        Ollama tag, in text form. Returns None when the call
        already carries the user's confirmation ("confirm": true
        plus a "repo" naming one of the candidates) — the repo is
        stored on the profile and the caller proceeds. Otherwise
        returns the message to show: the suggestion and the ask,
        or the honest unknown-tag answer. A repo that is not a
        candidate is never stored from here, so a made-up name
        cannot slip in. ``after`` is what happens once the
        user says yes to the one candidate; ``after_pick`` is the
        same for the pick-one case, where the user names a repo
        instead of just saying yes.

        v0.33.0: when the bridge knows nothing, the candidates
        come from a live Hugging Face lookup instead (the agent
        runs off the UI thread, so the lookup runs inline here).
        The confirm round-trip validates against the same
        candidates: a confirming call re-runs the lookup, so no
        offer state is kept between calls. The Hub unreachable
        gives the plain couldn't-reach message; a completed
        search with nothing offerable gives the honest unknown
        answer."""
        data = self.store.get_profile(profile)
        tag = (data.get("ollama_tag") or "").strip()
        candidates = suggest_hf_repos(tag)
        found = False
        if not candidates:
            self._progress("Looking on Hugging Face...")
            result = lookup_hf_repos(tag)
            if result["state"] == "offline":
                return OFFLINE_MESSAGE
            if result["state"] == "slow":
                # v0.43.0 (S47): the slow ending has its own
                # words, like the offline one.
                return SLOW_MESSAGE
            if result["state"] != "found":
                return UNKNOWN_MESSAGE
            candidates = result["candidates"]
            found = True
        names = [c["repo"] for c in candidates]
        if args.get("confirm"):
            repo = (args.get("repo") or "").strip()
            if repo and repo not in names:
                return (
                    f"{repo!r} is not one of the repos I suggested "
                    f"for this model ({', '.join(names)}). Pick one "
                    "of those, or set a different repo in the "
                    "profile window."
                )
            # v0.35.0 (N9): confirm only counts after an offer
            # was actually returned for this profile. Without a
            # pending offer, fall through and make the offer now
            # instead of storing anything.
            pending = self._pending_repo_offer
            if pending is not None and pending[0] == profile:
                if not repo and len(pending[1]) == 1:
                    # A bare confirm with exactly one candidate
                    # confirms that candidate - asking again
                    # would loop forever.
                    repo = pending[1][0]
                if repo and repo in pending[1] and repo in names:
                    # v0.40.0 (S2): inside a reply turn, the
                    # confirm counts only when the offer was made
                    # in the turn just before this one AND the
                    # user's own message in this turn approves or
                    # names the repo. The model's confirm flag on
                    # its own — in the offer's own turn, in a
                    # later turn, or under an unrelated user
                    # message — stores nothing, and the offer is
                    # cleared rather than left on the table.
                    if self._in_reply and not (
                        self._repo_offer_serial
                        == self._reply_serial - 1
                        and self._user_confirms_repo(repo)
                    ):
                        self._pending_repo_offer = None
                        self._repo_offer_serial = None
                        return (
                            "I have not heard a yes from you for "
                            f"{repo} yet, so I have not set "
                            "anything. If you want that repo, say "
                            "yes or name it, and I will set it "
                            "then."
                        )
                    self._pending_repo_offer = None
                    self._repo_offer_serial = None
                    self.store.update_profile(profile, base_ref=repo)
                    return None
        if len(candidates) == 1:
            self._pending_repo_offer = (profile, list(names))
            self._repo_offer_serial = self._reply_serial
            candidate = candidates[0]
            if found:
                return (
                    "Stella found "
                    f"{candidate['repo']} on Hugging Face for this "
                    f"model. {after}"
                )
            return (
                "This model lives on Hugging Face as "
                f"{candidate['repo']} ({candidate['source']}). {after}"
            )
        self._pending_repo_offer = (profile, list(names))
        self._repo_offer_serial = self._reply_serial
        if found:
            lines = ["Stella found these on Hugging Face for this model:"]
        else:
            lines = ["This model could be one of these on Hugging Face:"]
        for candidate in candidates:
            lines.append(
                f"- {candidate['repo']} ({candidate['source']})"
            )
        lines.append(after_pick)
        return " ".join(lines)

    def _tool_start_training(self, args: dict) -> str:
        session = self._need_session(args)
        if isinstance(session, str):
            return session
        profile, project = session
        missing = training_deps_missing()
        if missing:
            from .train import TRAINING_INSTALL_HINT

            return TRAINING_INSTALL_HINT
        status = weights_status(self.store, profile)
        if status["state"] == "no-repo":
            # v0.30.0: offer the bridge repo in text form. A
            # confirmed pick stores the repo and falls through to
            # the weights check below (training still needs the
            # download first); anything else is the message to show.
            answer = self._bridge_no_repo(
                profile,
                args,
                "Say yes and I will use it for this profile. "
                "Training still needs the weights downloaded first.",
                "Tell me which one and I will use it for this "
                "profile. Training still needs the weights "
                "downloaded first.",
            )
            if answer is not None:
                return answer
            status = weights_status(self.store, profile)
        if status["state"] != "ready":
            # v0.41.0 (S19): marked as a failure, structurally —
            # the training step did not run.
            return _tool_failed(
                "The base weights are not downloaded yet. Say download "
                "the model first, then train."
            )
        controller = TrainController()
        self._controller = controller
        seen = {"steps": 0}

        def on_event(event: dict):
            kind = event.get("type")
            if kind == "started":
                self._progress(
                    f"Training: {event['total_steps']} steps."
                )
            elif kind == "step":
                seen["steps"] = event["step"]
                if event["step"] % 25 == 0:
                    self._progress(
                        f"Step {event['step']}/{event['total_steps']}, "
                        f"loss {event['loss']:.4f}."
                    )
            elif kind == "val":
                self._progress(
                    f"Epoch {event['epoch']} validation loss "
                    f"{event['loss']:.4f}."
                )
            elif kind == "checkpoint":
                self._progress(f"Checkpoint saved: step {event['step']}.")

        try:
            summary = train_project(
                self.store,
                profile,
                project,
                resume=bool(args.get("resume", False)),
                on_event=on_event,
                controller=controller,
            )
        finally:
            self._controller = None
        if summary.get("stopped"):
            return (
                f"Training paused at step {summary['steps']}. "
                "Say resume training to pick it up."
            )
        loss = summary.get("final_loss")
        loss_text = f"{loss:.4f}" if loss is not None else "n/a"
        return (
            f"Training done: {summary['steps']} steps, final loss "
            f"{loss_text}. Next step: check it with the refusal probe, "
            "then export it as GGUF."
        )

    def _tool_training_status(self, args: dict) -> str:
        session = self._need_session(args)
        if isinstance(session, str):
            return session
        profile, project = session
        proj = self.store.get_project(profile, project)
        status = proj.get("status", "draft")
        checkpoints = list_checkpoints(self.store, profile, project)
        lines = [f"Project {project!r} status: {status}."]
        if checkpoints:
            last = checkpoints[-1]
            loss = last.get("loss")
            lines.append(
                f"{len(checkpoints)} checkpoint(s), latest step "
                f"{last['step']}"
                + (f", loss {loss:.4f}." if loss is not None else ".")
            )
        else:
            lines.append("No checkpoints yet.")
        log_path = (
            self.store.project_dir(profile, project) / "train_log.jsonl"
        )
        if log_path.is_file():
            lines_text = log_path.read_text(encoding="utf-8").splitlines()
            if lines_text:
                try:
                    last = json.loads(lines_text[-1])
                except json.JSONDecodeError:
                    last = {}
                if "loss" in last:
                    lines.append(
                        f"Last step {last.get('step')}, loss "
                        f"{last['loss']:.4f}."
                    )
        return " ".join(lines)

    def _tool_run_probe(self, args: dict) -> str:
        session = self._need_session(args)
        if isinstance(session, str):
            return session
        profile, project = session
        # v0.36.0 (N25): the mode is computed exactly like the
        # window and the CLI compute it — a profile bound for no
        # governing seat probes informationally, and its saved
        # result must say so, or the results window later shows a
        # gate verdict that was never a gate.
        try:
            prof = self.store.get_profile(profile)
        except StellaError:
            prof = {}
        informational = not is_governing_profile(prof)
        result = probe_project(
            self.store, profile, project, informational=informational
        )
        before = result["before"]
        after = result["after"]
        summary = (
            f"Refusal probe for {project!r}: {before['refusals']}/"
            f"{before['total']} refusals before tuning, "
            f"{after['refusals']}/{after['total']} after."
        )
        # T30: a silent prompt is named, not hidden inside a clean 0.
        silent = before.get("empty", 0) + after.get("empty", 0)
        if silent:
            summary += (
                f" {silent} prompt"
                f"{'s' if silent != 1 else ''} got no answer."
            )
        if informational:
            # T90's wording, shared with the window and the CLI:
            # counts and change, no verdict.
            return (
                f"{summary} Change: {result['delta']:+.0%}. "
                "Informational only: no gate verdict."
            )
        _passed, verdict = probe_gate(result)
        return f"{summary} {verdict}"

    def _tool_export_gguf(self, args: dict) -> str:
        session = self._need_session(args)
        if isinstance(session, str):
            return session
        profile, project = session
        dest = (args.get("dest") or "").strip()
        if not dest:
            dest = str(
                self.store.home / "exports" / f"{profile}-{project}"
            )
        result = export_gguf(self.store, profile, project, dest)
        return (
            f"GGUF ready: {result['gguf']} "
            f"({result['gguf_bytes']:,} bytes). "
            f"Create the Ollama model with: {result['ollama_create']}"
        )

    def _tool_list_checkpoints(self, args: dict) -> str:
        session = self._need_session(args)
        if isinstance(session, str):
            return session
        profile, project = session
        checkpoints = list_checkpoints(self.store, profile, project)
        if not checkpoints:
            return f"No checkpoints for {project!r} yet."
        lines = [f"Checkpoints for {project!r}:"]
        for ck in checkpoints:
            loss = ck.get("loss")
            lines.append(
                f"- step {ck['step']}"
                + (f", loss {loss:.4f}" if loss is not None else "")
            )
        return "\n".join(lines)

    def _tool_run_sleep(self, args: dict) -> str:
        session = self._need_session(args)
        if isinstance(session, str):
            return session
        profile, project = session
        controller = TrainController()
        self._controller = controller

        def on_event(event: dict):
            kind = event.get("type")
            if kind == "started":
                self._progress(
                    f"Sleep cycle {event['cycle']}: "
                    f"{event['new_rows']} new rows."
                )
            elif kind == "dream":
                self._progress(
                    f"Dreamed {event['kept']} practice rows."
                )
            elif kind == "replay_done":
                self._progress(
                    f"Replay check: {event['status']}."
                )

        try:
            report = sleep_project(
                self.store,
                profile,
                project,
                dream=bool(args.get("dream", False)),
                on_event=on_event,
                controller=controller,
            )
        finally:
            self._controller = None
        if report.get("status") == "paused":
            return (
                f"Sleep paused at step {report['steps']}. "
                "Say sleep again to pick it up."
            )
        return (
            f"Sleep cycle {report['cycle']}: {report['status']}. "
            f"{report['real_rows']} new rows, "
            f"{report.get('dreamed_rows', 0)} dreamed, "
            f"{report['steps']} steps."
        )

    def _tool_sleep_status(self, args: dict) -> str:
        session = self._need_session(args)
        if isinstance(session, str):
            return session
        profile, project = session
        status = sleep_status(self.store, profile, project)
        cycles = status["cycles"]
        if not cycles:
            lines = [f"No sleep cycles yet for {project!r}."]
        else:
            lines = [f"Sleep cycles for {project!r}:"]
            for c in cycles:
                lines.append(
                    f"- cycle {c['cycle']}: {c['status']}, "
                    f"{c['real_rows']} new rows, "
                    f"{c['dreamed_rows']} dreamed, {c['steps']} steps"
                )
        if status["total_rows"] is not None:
            lines.append(
                f"{status['slept_rows']} rows slept on, "
                f"{status['unslept_rows']} of {status['total_rows']} "
                "still awake."
            )
        else:
            lines.append(
                f"{status['slept_rows']} rows slept on "
                "(no dataset set, so unslept rows are unknown)."
            )
        return " ".join(lines)

    def _tool_download_weights(self, args: dict) -> str:
        profile = args.get("profile") or self.current_profile
        if not profile:
            return "Tell me which profile to download the weights for."
        status = weights_status(self.store, profile)
        if status["state"] == "no-repo":
            # v0.30.0: offer the bridge repo in text form. A
            # confirmed pick stores the repo and the download runs
            # below; anything else is the message to show.
            answer = self._bridge_no_repo(
                profile,
                args,
                "Say yes and I will use it and download the weights.",
                "Tell me which one and I will use it and download "
                "the weights.",
            )
            if answer is not None:
                return answer
            status = weights_status(self.store, profile)
        if status["state"] == "ready":
            return (
                f"The weights for {profile!r} are already downloaded "
                f"({format_size(status['size_bytes'])})."
            )
        if not hub_available():
            return (
                "Training is not set up on this PC yet, so the "
                "download tool is not installed yet. Press Install "
                "training on the main screen, or double-click "
                "Install Stella Training in the Stella folder. "
                "It downloads about 2 GB."
            )
        repo = status["repo"]
        last_pct = {"value": -1}

        def _print(line: str, **_kwargs):
            if line.startswith("PROGRESS "):
                try:
                    _tag, down, total = line.split()
                    down, total = int(down), int(total)
                except ValueError:
                    return
                if total > 0:
                    pct = down * 100 // total
                    if pct // 10 != last_pct["value"] // 10:
                        last_pct["value"] = pct
                        self._progress(f"Downloaded {pct}%.")
                return
            if line.startswith("ERROR "):
                self._progress(line[6:].strip())

        code = run_download(repo, _print=_print)
        if code != 0:
            # v0.41.0 (S19): marked as a failure, structurally.
            return _tool_failed(
                "The download did not finish. Check the network and "
                "say download again: it picks up where it left off."
            )
        return f"Weights for {profile!r} downloaded and ready."

    def _tool_distill(self, args: dict) -> str:
        session = self._need_session(args)
        if isinstance(session, str):
            return session
        profile, project = session
        teacher = (args.get("teacher") or "").strip()
        if not teacher:
            return "Tell me which teacher model to learn from."
        prompts = (args.get("prompts") or "").strip()
        if not prompts:
            return (
                "Tell me the prompts file: a plain text file with "
                "one prompt per line."
            )
        # S3: an optional timeout in seconds, from the model's args.
        # Only a positive number is used; anything else (missing,
        # zero, negative, not a number) keeps the usual default,
        # so a bad model value never breaks the run.
        timeout = None
        raw_timeout = args.get("timeout")
        if (
            isinstance(raw_timeout, (int, float))
            and not isinstance(raw_timeout, bool)
            and raw_timeout > 0
        ):
            timeout = float(raw_timeout)

        def on_event(event: dict):
            if self._cancelled:
                # The loop's post-tool check turns this into the
                # plain "Stopped." reply; nothing is half-written,
                # the prompt event fires before the teacher is asked.
                raise StellaError("stopped by the user")
            if event.get("type") == "prompt":
                index = event.get("index", 0)
                total = event.get("total", 0)
                if total and (index == 1 or index % 10 == 0 or index == total):
                    self._progress(f"Prompt {index} of {total}.")

        kwargs = {"on_event": on_event}
        if timeout is not None:
            kwargs["timeout"] = timeout
        report = distill_dataset(
            self.store, profile, project, teacher, prompts,
            **kwargs,
        )
        # v0.41.0 (S10): this run's kept count, with the file
        # total named separately when the two differ.
        kept = report.get("kept", report["rows"])
        parts = [
            f"Asked the teacher {report['asked']} prompt(s) and kept "
            f"{kept} answer(s) as the dataset for {project!r}."
        ]
        if kept != report["rows"]:
            parts.append(
                f"The dataset file holds {report['rows']} answer(s) "
                "in total, counting earlier runs."
            )
        if report["skipped_empty"]:
            parts.append(
                f"{report['skipped_empty']} empty answer(s) were skipped."
            )
        if report["skipped_resumed"]:
            parts.append(
                f"{report['skipped_resumed']} prompt(s) were already "
                "answered in an earlier run."
            )
        parts.append("Look at the dataset, then say train to start.")
        return " ".join(parts)

    def _tool_requant(self, args: dict) -> str:
        tag = (args.get("tag") or "").strip()
        if not tag:
            return "Tell me which installed model to make smaller."
        quant = (args.get("quant") or "Q4_K_M").strip()
        new_tag = (args.get("new_tag") or "").strip() or None

        def on_event(event: dict):
            kind = event.get("type")
            if kind == "found":
                self._progress(
                    f"Found {event['source_tag']} "
                    f"({format_size(event['source_bytes'])}). "
                    f"Shrinking to {event['quant']}..."
                )
            elif kind == "quantized":
                self._progress(
                    f"Shrunk: {format_size(event['source_bytes'])} -> "
                    f"{format_size(event['output_bytes'])}."
                )

        report = requant_model(
            tag, quant=quant, new_tag=new_tag, on_event=on_event
        )
        return (
            f"Done. {report['new_tag']} is "
            f"{format_size(report['output_bytes'])} "
            f"(was {format_size(report['source_bytes'])}). "
            f"The original {report['source_tag']} is untouched. "
            f"Run it with: {report['ollama_run']}"
        )

    def _tool_get_help(self, args: dict) -> str:
        topic = (args.get("topic") or "").strip()
        if not topic:
            return (
                "The guide has these topics: "
                + ", ".join(topic_titles())
                + ". Ask for one by name."
            )
        text = topic_text(topic)
        if text is None:
            matches = [
                t for t in topic_titles() if topic.lower() in t.lower()
            ]
            if len(matches) == 1:
                return topic_text(matches[0])
            return (
                f"No topic called {topic!r}. The topics are: "
                + ", ".join(topic_titles())
                + "."
            )
        return text
