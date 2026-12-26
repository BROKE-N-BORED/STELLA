# STELLA ✨

A standalone Linux program for fine-tuning models on your own PC.

Stella is **fresh and separate from StemLab** — same family, different branch.
StemLab trains his own model for key/BPM/instrument ID and clean stem
separation. Stella fine-tunes models: take a base, shape it for its proper
job, export it as a usable package.

## Status

- Item 1 — Forge roster audit: done, verified, pushed.
  [docs/audit-forge-roster-2026-11-12.md](docs/audit-forge-roster-2026-11-12.md)
- Item 2 — Stella v0.1 skeleton (profiles, projects, export, Qt GUI):
  done, verified, shipped.
- Item 3 — Stella v0.2 training engine: done, verified in the sandbox.
  The real LFM3 proof run on your PC is the closer (see below).
- Item 4 — Stella v0.3 sleep phase: done, verified in the sandbox.
  Consolidate new rows into a fresh LoRA adapter per cycle, dream
  synthetic rows from the local Ollama model, and check every cycle
  against old rows before accepting it. Same closer as Item 3 — the
  real LFM3 sleep run happens on your PC.
- v0.3.1 usability patch (2026-11-13, from the first real-PC run):
  New Profile is a real window that asks for one thing (pick a
  model); every profile and project field explains itself in plain
  words; new ✨ icon; installer fixes (unquoted Icon=, trusted
  desktop launcher, no launch timeout).
- v0.4.0 redesign (2026-11-13): Menu button + collapsible profile
  tree + training session main area, with Profile, Project,
  Settings, and How to Use windows of their own. One-click model
  downloads (Download model button, progress + Cancel, resumes
  after a stop). Built-in How to Use index. Debug report button in
  Settings. Single instance, geometry memory, delete confirms
  default to No.
- v0.6.0 provider chat (2026-11-13): a Chat window (Menu, then
  Chat) where an AI chat sets up and runs training for you, walking
  the 8-step training template one step at a time. Say just do it
  and it runs the whole thing. Pick the chat model in Settings.
  `stella-cli chat` is the same agent as a terminal chat.
- v0.7.0 provider connections (2026-11-13): the chat can also talk
  to Groq, Gemini, or any OpenAI-compatible service with your own
  key. Add keys in Settings under AI providers; they stay on this
  PC in a private file. `stella-cli chat --provider groq --model
  <name>` is the terminal form.
- v0.8.0 smaller models (2026-11-13, completes the v0.5 scope): make
  an installed model smaller with `bash stella-cli requant <tag>`
  (a new, smaller copy; the original is untouched), and teach a
  small model from a big one with `bash stella-cli distill
  <profile> <project> --teacher <tag> --prompts <file>` (the
  teacher's answers become the project's dataset). The Chat can
  run both jobs too: just ask it.
- v0.9.0 auto-config backend (2026-11-13): Stella measures this PC
  (CPU, RAM, disk, load) and picks the training settings for it —
  new projects get the right recipe with no knobs to turn, and
  training re-checks the PC at every run start. `bash stella-cli
  pc-info` shows what the PC can do and which settings Stella
  picked. Import/export is strict and atomic (a bad package is
  refused cleanly and leaves nothing behind), settings are
  validated the same way everywhere, and the Project window falls
  back to the usual value with a note when a stored value is bad
  instead of crashing.
- v0.10.0 guards and honesty (2026-11-13): the RAM guards estimate
  before loading anything (training from the model's config +
  weight sizes, the merge from base + merged copy + headroom),
  training is reproducible (same seed, same adapter; pause/resume
  is bit-identical), `--steps` is a real cap, and the destructive
  paths ask or refuse instead of silently destroying finished
  work — re-training a trained project needs `--force`, re-exporting
  over an existing GGUF needs `--force`, and resume on a trained
  project announces the extension first. Damaged manifests show
  as rows instead of vanishing, and the Profile/Project windows
  warn about unsaved edits.
- v0.11.0 UI rebuild, P0 slice (2026-11-14): the main screen is
  pick a model, pick a job, press go — one hero tile, no
  scrolling at 1100x680, with a first-run setup checklist
  (pick a model, get its weights, run a tiny first training)
  for an empty store. Training settings left every screen: the
  backend picks the recipe and nothing in the UI names a
  setting. The model picker shows what each model does plus a
  fit verdict for this PC, with nothing selected by default. A
  real menu bar (File, View, Help) replaces the Menu button,
  with actions disabled until they can work. Training shows a
  live loss curve plus speed, RAM, time left, and epoch, and
  the last run's curve is still there after it finishes.
- v0.12.0 UI rebuild, P1 slice (2026-11-14): every job runs as
  a card under the hero, with progress, a live status line, and
  a Cancel button; a second job is refused in plain words. The
  chat picks its model with clickable buttons, shows its plan
  before it runs, and streams its replies. The session follows
  the profile. Tree rows show full names with a health dot per
  profile. The download row lives in the main window only, and
  is honest about a missing repo. Sections collapse, Save stays
  visible, and STELLA has its own dark-and-gold look with
  keyboard shortcuts and a visible focus ring.
- v0.13.0 export/import + projects (2026-11-14): packages carry
  a format version, weights and probe results round-trip, and
  the profile block is merged on import (keep yours or take
  the package's) instead of dropped. Deletes go to a trash
  you can empty from the File menu. One job runs at a time,
  closing waits for workers, and projects have one status
  vocabulary (draft, ready, training, paused, done, failed,
  exported). The CLI explains every flag with a worked
  example, and training reports cheap mistakes before the
  dependency gate.
- v0.14.0 models + UI polish (2026-11-14): the model list is
  cached and fetched off the UI thread, so clicks never wait
  on Ollama; imports show a preview first and warn when the
  base model is not installed; datasets are validated where
  they are picked; export offers to bundle the dataset; the
  Train panel resets per project and stays with the running
  one; and the window gets a finish moment, loading states,
  a job morph, and reduced-motion and larger-text presets.
- v0.15.0 installer coherence (2026-11-14): the installer is
  honest now — venv failures name the real cause, pip failures
  end with a Stella line instead of raw pip output, disk space
  is checked before downloading, and a failed install leaves
  no launcher behind. Installs are pinned (PySide6 6.12.0,
  torch 2.15.0+cpu) with a receipt recording what landed, the
  icons live in the hicolor theme at every size, and there is
  a double-click installer, an uninstaller, and `stella
  doctor` to repair an install after the folder moves.
- v0.16.0 pre-train estimates + probe cluster (2026-11-14):
  the Train panel shows a dataset health line and a RAM/time
  estimate before a run starts, with an Estimate button (and
  `stella train --dry-run`) for the full dry run; a tiny
  dataset asks before training. The refusal probe is
  informational for most profiles and a gate for governing
  seats (a failed gate exits 3), its results carry provenance
  and 6 hard-benign prompts, the evidence opens in a dialog
  after each run, and Export GGUF previews the before/after
  replies before committing. A proof-run button starts a
  5-step smoke test, and finished runs report the val loss
  next to the training loss.
- v0.17.0 training-engine honesty (2026-11-14): resume warns
  when settings drifted since the pause or the optimizer file
  is gone (settings are snapshotted into every checkpoint);
  the probe prints a line per pass, GGUF export a line per
  phase, and a paused run says "Paused after N steps"; the
  converter and quantizer time out after 30 minutes naming
  the hung step; the GGUF pre-flight refuses an architecture
  the installed converter does not support before the merge;
  completions end with the chat template's turn terminator;
  the printed `ollama create` command works with spaced
  paths; library warnings stay off stderr; and the mode a run
  trained with is recorded in its summary and adapter config.
- v0.18.0 export/import/clone (2026-11-14): profiles export
  and import whole (File > Export profile, `stella
  export-profile`); packages carry checksums and timestamps
  and are checked before import (`stella verify`, File >
  Check package); export and import run on the job card with
  progress and cancel; collisions are choices (overwrite
  prompt, import as a copy, replace to trash); projects clone
  and start from templates (first template: LFM3 tool-format);
  the CLI can rename, delete, update, and show profiles and
  projects; a second Ctrl+C exits a run at once; and project
  notes keep a rotating backup (notes.md.1).
- v0.19.0 profiles/roles/chrome (2026-11-14): profiles clone
  (Profile window > Clone, with an offer to copy the projects
  too); the role field is a combo over one canonical seat list
  (driver, reviewer, vision, fast, tester, all-rounder,
  utility — unconfirmed with Joshua, so other roles are still
  allowed and flagged as custom); a profile can be bound for a
  Forge governing seat, and a bound profile warns before
  training unless its base is abliterated; config and
  dependencies are editable in the profile window and through
  `update-profile`; the project window shows the stored mode
  with a "Why this mode" notes field; delete dialogs name the
  item and count what goes with it; empty lists say what to do
  next; the splitter cannot lose a pane; and the dead
  `settings["notes"]` key is gone (old manifests migrate on
  read).
- v0.20.0 checkpoints + run history (2026-11-14): checkpoints
  are managed now, each row showing its step, loss, size, and
  date, with resume from any checkpoint, delete, and pruning
  down to the newest few with the space freed shown; past runs
  list with their final losses and a click draws the run's loss
  curve; the window says "Loading <model>..." while the base
  loads instead of sitting silent; the export button shows what
  the export will cost before you commit; training learns from
  every assistant turn, not just the last, and accepts
  tool-call traces; the train/check split stays stable as rows
  are added; and big datasets validate without loading the
  whole file into RAM.
- v0.21.0 profiles/rows/provenance (2026-11-14): the Train panel
  has the CLI's options in the window (a step cap, per-run dataset
  and base overrides, a quant choice and a checkpoint picker on
  Export GGUF); profile rows show a tag-health marker (installed,
  missing, Ollama down, no tag) next to the weights dot, and the
  project count; project rows show the dataset file and the slug
  when two projects share a name; the Profile window shows what
  the profile points at (size, quant, context, capabilities from
  Ollama), the dates, and a last-used date stamped when a training
  run starts; profiles have notes of their own, which travel in
  profile exports; exports report their size and refuse when the
  disk will not fit; packages name the machine that made them,
  and the home keeps an import/export history log. F2 renames the
  picked row (double-click still opens it), and the Project
  window's Notes sit at the top, visible without scrolling.
- v0.22.0 packages/CLI/tree (2026-11-14): recipes and adapters
  are packages now — a recipe shares the settings, dataset
  reference, and notes with no weights, and an adapter package
  shares bare trained weights into any project with the same
  base (or a new project built around it); every package kind
  also travels as one `.stella` file, and import reads zips and
  folders alike. The command line gained `--json` on the
  list/show/probe commands, `--quiet` on the long runs,
  `--verbose` for the full traceback, a `pull-weights` command
  (the nested-quote one-liner is gone from install-training.sh),
  and it says when a name was normalized; bare `stella` prints
  the command list. The probe runs a per-role prompt set
  (editable JSON files under stella/probe_sets/) and records
  which set ran. The profile list has a filter box, a role
  filter, and sort (name, role, recently used, project count),
  with multi-select and bulk delete/export/role change. The
  scripts answer `--help`, and the app-menu launcher carries
  StartupNotify, Keywords, and a version.
- v0.23.0 final UI polish (2026-11-14): one tagline everywhere
  (the header carries the same "fine-tune models on your PC" as
  the window title, which keeps the version); the status bar no
  longer repeats the session in slug form; tooltips on the
  buttons whose label needs one more word (Go, Proof run,
  Estimate, Prune, and the rest); How to Use has a search box
  over its topics, and the empty screen links to Getting
  started; and the Chat window is taller with a shorter help
  line, so the help text has room. The dead "full" method needs
  no removal — the settings form that offered it was deleted in
  v0.11.0, and old projects with a stored "full" method still
  open.
- v0.24.0 Stella + OST improvement list, Stella half (2026-11-15):
  requant works on real Ollama models (--allow-requantize, with a
  plain-words double-quant warning and partial cleanup on
  failure); training by Hugging Face repo id works for single-file
  models (sizes resolved by HEAD request instead of trusting the
  Hub's empty size field); the RAM guard counts resident weights
  and the RAM actually free, so a 3B model fits where it was
  refused before; `stella bridge` finds the HF repo for an Ollama
  tag; distill has a timeout knob and keeps the teacher warm;
  requant streams live progress and train/distill lines carry an
  ETA; tool errors arrive in plain words; and the doctor names the
  system package a missing library needs. Full record:
  docs/stella-ost-improvement-list-2026-11-15.md.
- v0.25.0 review fixes, P1 batch (2026-11-17): the New Profile
  dialog picks no model by itself; the trash has a Restore
  button; sleep adapters export to GGUF; the refusal-probe gate
  is enforced at export; vision models refuse export and
  requant in plain words; the Groq and Gemini model lists are
  current; and training installs with one click (the Install
  training button, or the Install Stella Training icon), no
  terminal.
- v0.26.0 review fixes, P2 batch (2026-11-17): the dry run
  counts dataset RAM too; resume refuses a changed dataset; a
  crashed run is reconciled on startup instead of showing
  "training" forever; export and requant have disk guards; and
  the cloud model lists carry check dates with a staleness
  warning in Settings.
- v0.27.0 review fixes, P2 batch (2026-11-17): `--json` is
  honoured or plainly refused on every CLI command; keys are
  saved, listed, and removed from the CLI without ever being
  shown; training wheels download with resume; sleep cycles
  can be deleted and pruned; and the desktop training icon
  works.
- v0.28.0 review fixes, P3 batch (2026-11-18): out-of-memory
  says so in plain words; orphan checkpoints are reaped; the
  CLI asks before deleting; the trash shows sizes and clears
  old items; one shortcuts registry drives the Shortcuts
  topic; and cloud models appear as buttons in the chat
  window.
- v0.29.0 review fixes, last P3 batch (2026-11-18, closes the
  2026-11-15 review list): cloud chat streams and shows its
  token count; a damaged keys file says so and offers a reset
  with a backup; five new CLI commands (mark-ready, notes,
  probe-results, howto, debug-report); and the doctor runs by
  double-clicking Repair Stella.
- v0.30.0 the bridge offer (2026-11-18): every "no repo" wall
  (Download, the train and sleep checks, Set the model
  source) offers the Hugging Face repo Stella found for the
  model, and downloads it when you say yes, in the window and
  in chat. A mismatch guard warns when the repo set on a
  profile belongs to a different model. The training wheel
  filename bug that broke the local-wheel install is fixed.
- v0.31.0 the simple profile window (2026-11-18): the profile
  window opens on the model's name, what it does, what it is
  good and not good at, one button for its training files,
  and its projects; the technical details live behind one
  flap. Nobody assigns roles any more: Stella works the role
  out from the model, and says "Not measured yet" for a model
  it has no measurements for.
- v0.32.0 report cards (2026-11-18): the profile window holds
  report cards, graded test results from OST or anywhere
  else, added with one button and copied into the profile.
  OST cards are read: their scores become the profile's
  strengths, with the source named. A card for a different
  model is flagged, never applied. Cards travel with the
  profile on export and come back on import.
- v0.33.0 the live lookup (2026-11-18): for a model the
  bridge map does not know, Stella searches Hugging Face
  itself, checks a repo really holds training weights, and
  offers it for a yes. Nothing is set without your say-so,
  and Hugging Face being unreachable says so, with a try
  again, instead of claiming nothing exists.
- v0.34.0 Put it in Ollama (2026-11-19): the GGUF export's
  finish card offers one button, Put it in Ollama, and the
  tuned model is in Ollama with one click. The Train panel
  button carries the same name. Replacing a model with the
  same name asks first, in the window and on the CLI. The
  last typed command in Stella is gone.
- v0.35.0 review fixes, P1 batch (2026-11-19, from the
  full-product review of v0.34.0): requant reads real model
  formats correctly; a Hub offer must really be the model
  picked; a passed probe cannot go stale; distill cannot
  report success on a failed run; chat names failed steps,
  only sets a repo after a real offer and a yes, and "yes
  but not yet" runs nothing; the main screen gives no
  terminal directions; and uninstall offers the training
  wheel cache too.
- v0.36.0 review fixes, P2 first half (2026-11-21): no
  pre-set numbers on the main screen; chat with Ollama down
  locks its input with the Settings direction instead of
  contradicting itself; the estimate says why and what to
  do; chat probes are informational off the governing seats;
  the steps cap, the RAM checks, and the disk guard all read
  the real run and the RAM actually free; the bridge and the
  strengths table stay per-size; the mismatch guard runs
  before training and remembers a keep; and the Hub lookup
  tells a failed search from an empty one.
- v0.37.0 review fixes, P2 second half (2026-11-21): weights
  with an unfinished download no longer read as ready; a
  local weights folder set as the base reads as ready where
  it sits, not as a missing repo; cloning a profile carries
  its report cards and notes; a removed chat model ends in
  plain words, and the stale-list warning shows in chat and
  on the CLI too; unexpected chat errors are never shown
  raw; saving a key over a damaged keys file says the other
  keys need saving again; `--json` now works on howto, the
  checkpoint deletes, and the sleep deletes, and a failed
  `train --dry-run --json` prints the JSON error document;
  the checkpoint commands name a missing profile or
  project; the CLI calls the Ollama action Put it in
  Ollama, like the window; create-project refuses a dataset
  file that does not exist; every installer and doctor retry
  message names the double-click icon first; the training
  install says it is listing the packages and checks the
  network before the slow step; and the README and the How
  to Use Bridge topic are brought up to date (the full
  record for every version is in CHANGELOG.md).
- v0.45.0 declutter (2026-12-25): the main window keeps
  only the core flow up front: pick a model, pick a job,
  press go, and watch it go. The File, View and Help menus
  are gone; every action they held lives behind one
  "Everything else" button in the header row, in the old
  order with the old shortcuts, and Quit stays last. The
  six detail sections (Dataset, Run overrides, Checkpoints,
  Past runs, Training log, Sleep cycles) move, widgets
  intact, into one Run details window opened from that
  menu, so the main window fits 1366x768 without scrolling.
  Nothing is removed: the two old View entries read
  "Profile details..." and "Project details...", and
  picking a job still unfolds its section, now in the Run
  details window (the full record is in CHANGELOG.md).
- v0.44.0 review fixes, P3 final batch (2026-12-23):
  Settings opens with its sections folded except the first;
  the training card names its round through your examples
  in plain words instead of "epoch"; the profile filter and
  sort controls wait until a second profile exists; the
  guide stops pointing at the command line, stops stating
  this PC's memory as a fact, and gives the probe counts by
  role; a slow Ollama is reported as slow, not as not
  answering; a question about a waiting plan keeps the plan
  and is answered, common yes phrases approve it, and "ok
  later" puts it off instead of refusing it; the chat-model
  picker takes any Groq or Gemini model name, not just the
  listed ones; the install receipt names no one; the
  broken-environment install error leads with the
  file-manager steps; a failed desktop training icon leaves
  no broken icon behind, and a desktop icon is only claimed
  when it was actually trusted; damaged probe results are
  named incomplete instead of crashing or printing 0/0; an
  interrupted sleep cycle shows in sleep status, a resume
  says plainly that it finishes without dreaming, the
  replay check names the adapter it measured against and
  falls back to the newest surviving one, and a skipped
  dream says why in plain words; the release zip's docs
  folder holds only the format document; the test timeout
  carries a fresh measured basis and CI jobs carry their
  own time bounds and publish a coverage report; and two
  old window fixtures match the shared pattern (the full
  record for every version is in CHANGELOG.md).
- v0.43.0 review fixes, P3 batch (2026-12-23):
  a usage error in --json mode prints the JSON error
  document too; the long-running commands' help no longer
  offers the --json they refuse; create-project's help says
  rank and sequence length are picked for this PC; probe,
  export-gguf, and export-adapter refuse a missing adapter
  in one shared sentence; prune-checkpoints gives one
  combined report, with the protected folders' size and
  when their protection ends; bridge --json carries the
  plain answer's guidance in its hint; chat checks an
  explicit --model at startup; train names a missing
  profile as the missing thing; a not-fit dry run exits 1;
  a slow Hugging Face is reported as slow, not unreachable;
  the Modelfile writer refuses triple quotes in system or
  template text; the strengths merge lets the newest card
  win when timestamps cannot decide, and the source line
  names the winning card; an OST speed result is listed as
  a speed test, not an unread file; a repo-made profile
  gets the same strengths and derived role as its
  tag-named twin; a fresh clone has no notes backup; the
  Ollama-down profile state is spelled in words on the
  row; and the session header shows the dataset's file
  name, with the full path in the tooltip (the full record
  for every version is in CHANGELOG.md).
- v0.42.0 review fixes, P2 second half (2026-12-22):
  the hub lookup no longer offers a vision variant for a
  plain text tag; distill strips the teacher's think blocks
  so the dataset holds answers, not scratch work; cloning
  keeps the settings source; a profile export names any
  damaged project it skipped, in the result, the package
  README, and the caller message; the profiles list labels
  tag and base honestly; a No at a confirming prompt prints
  a kept document in --json mode; export commands print the
  size line only after the export returns; doctor and
  script texts name the double-click first; uninstall names
  the Hugging Face and pip caches and their fates in every
  mode; the training install finish message leads with the
  window path; the probe gate fails closed on stale prompt
  counts and prompt versions; validation loss slices to
  its cap before tokenizing; the fixed-wait tests poll
  instead of sleeping; the gui marker covers every window
  test file; and the receipt, press-dip filter, and
  debug-log entry have direct tests (the full record for
  every version is in CHANGELOG.md).
- v0.41.0 review fixes, P2 first half (2026-12-22):
  requant's overwrite check asks the same Ollama its create
  uses, and a check that cannot run stops the run; a distill
  run that kept nothing no longer reports success, and the
  summary names this run's kept rows separately from the
  file total; the weights size estimate asks the Hub for
  file sizes, so the disk check and percentage progress
  work; a dry run honours resume and checkpoint state,
  validates the dataset before the network, and prints a
  partial estimate with the fit unknown when the base config
  cannot be read; `--quiet` quiets library warnings too; a
  tag-only profile's main screen line names the Set the
  model source button; picking a job scrolls its section
  into view and unfolds it; New Project opens without an
  exception; the Trash summary wraps and the window grows;
  server and tool error text is scrubbed of paths and
  key-shaped strings before chat; chat's failed-step note
  lands on every exit and counts failures structurally; the
  chat dedupe spans the whole turn; the distill retry
  announcement reaches the terminal and the window; and the
  bridge command falls back to the live Hugging Face lookup
  (the full record for every version is in CHANGELOG.md).
- v0.40.0 review fixes, P1 batch (2026-12-22): the
  refusal-probe gate at export checks the adapter actually
  being exported, so a sleep or checkpoint adapter needs its
  own passed probe (the probe command can probe one with
  --from-sleep or --from-checkpoint); a chat repo offer is
  honoured only in the next turn and only on the user's own
  yes or naming of the repo; report cards are model-checked
  on profiles with no Ollama tag, using the profile's base
  model; requant reads both Ollama manifest layouts, so the
  vision guard covers models pulled by current Ollama, and
  a missing model file is reported as not found rather than
  not installed; the dataset check splits with the project's
  own settings and the estimate no longer loads every row;
  val_fraction is validated before a run; a base test run
  states its training-stack skip count separately; and one
  central version pin test covers every version surface
  (the full record for every version is in CHANGELOG.md).
- v0.38.0 review fixes, P3 first half (2026-12-21): the Hub
  lookup posts a closing status when it finds nothing or
  cannot reach Hugging Face; a new profile is stamped
  updated at creation; the profile notes flap starts closed
  and the report-cards list fits its rows; the repo field
  example is a clearly fake "owner/model-name"; finish
  cards swap to a past-tense title and a filled bar; a
  damaged dataset names every bad line at once in plain
  words; the Put in Ollama sentence ends at "is in Ollama
  now." in the window and on the CLI; "pull the model"
  becomes "download the model first" with the Download
  model button named; the probe refusal uses the project's
  display name in a full sentence; the New Project dialog
  starts with no template picked and a "Create project"
  button; the probe gate fails closed on a missing or
  non-integer total; the sleep threshold refuses values
  that are not real numbers or are below 0; validation
  loss says when it covers only the first 50 rows, on
  screen and in the saved reports; and the Modelfile path
  is written unquoted, the form real Ollama v0.40.16
  accepted for a folder with spaces in its path (the full
  record for every version is in CHANGELOG.md).

- v0.39.0 review fixes, P3 second half (2026-12-21): a
  distill retry announces itself before the second try;
  importing over an existing profile warns that the
  package's report cards were skipped, and the guide states
  that rule; the wheel cache removes a hash-mismatching
  encoded-name twin and accepts an uppercase .WHL; a
  duplicate chat tool block runs once and a malformed one
  no longer discards the turn; a custom provider address
  with a query string or fragment is refused at save time;
  --quiet works on requant and export-gguf; --verbose
  prints the traceback for ordinary failures; saying No at
  a delete confirmation exits 0; the wheel download
  failure line is plain words with the detail in the log
  only; all four launcher scripts ship executable; and
  the guide and format doc wording is brought up to date
  (the full record for every version is in CHANGELOG.md).
## Install

Unzip a release anywhere, then double-click **Install Stella** in the
folder (the file is `Install Stella.desktop`, next to `install.sh`).
If double-clicking opens a text editor instead, right-click the file
and choose Allow Launching, then double-click it again. Or run one
short command in a terminal inside the folder:

`bash install.sh`

That sets up Stella's own Python environment, puts **Stella** in the
app menu with its ✨ sparkles icon, and puts a **Stella** icon on the desktop.
After that, just click it — no terminal needed to run Stella.

One thing to know before you install: the **Install Stella** file
itself shows a plain generic icon until Stella is installed. That
is a limit of the desktop file format, not a missing file: the
icon name only resolves once the icons are installed, and the
format has no spec-compliant way to point at an icon inside the
unzipped folder before then. The generic icon is accepted. Once
installed, Stella shows its sparkles icon in the menu and on the
desktop.

To launch from a terminal instead:

`bash run.sh`

The `stella` command works after install — open a new terminal
first (or log out and back in), because Mint only adds
`~/.local/bin` to PATH at login. A terminal already open at install
time will not find `stella` until then.

## Upgrade to a new version

Unzip the new version somewhere, run its `install.sh`, then delete
the old folder. The new install re-points the menu launcher and the
`stella` command at the new folder; deleting the old folder removes
its old venv too, so nothing is left orphaned. Your data lives in
`~/.stella`, not in the folder, so it survives the upgrade untouched.
Re-running `install.sh` in the same folder is safe too — it is
idempotent and just refreshes the install.

## Moved the folder? Repair it

Everything the installer writes points at the folder it ran from,
so moving the folder leaves a dead menu entry and a dead `stella`
command (the window itself still runs from the new location with
`bash run.sh`). Fix it by double-clicking **Repair Stella** in the
moved folder, no terminal needed. Or from a terminal inside the
moved folder:

`bash stella-cli doctor`

The doctor checks the venv, PySide6, launcher, command, and icons,
and re-links what is stale. `stella doctor --check` only reports,
without fixing. Re-running `bash install.sh` from the new folder
repairs it the same way.

## Remove Stella

Double-click `Uninstall Stella` in the Stella folder, or from a
terminal inside the folder:

`bash uninstall.sh`

That removes the menu launcher, the desktop icon, the `stella`
command, the menu icons, and the Python environment. Your data in
`~/.stella` is kept unless you say to remove it: the uninstaller
asks, and the default answer is No. The uninstaller also offers
to remove two download caches: the pip cache and Stella's own
training wheel cache in `~/.cache/stella/wheels` (about 2 GB if
you installed training). Both offers default to No, and the
closing lines say whether the wheel cache is still on your PC.
Delete the folder afterwards to finish removing Stella itself.

## Install the training packages (only if you want to train)

The base install stays light (PySide6 only). Training needs torch,
transformers, peft and accelerate: about a 2 GB download. Run it
once: double-click **Install Stella Training** in the Stella folder,
or press **Install training** on the main screen in Stella. From a
terminal in the Stella folder, the same install is:

`bash install-training.sh`

Without it, the Train panel and `stella train` say training is not
set up on this PC yet. Nothing trains silently and nothing
downloads on its own.

## How it works

- **Profiles** — one dedicated environment per base model: weights
  reference, config, processor/tokenizer, dependencies. The base stays
  clean and untouched — Stella only ever points at it, never modifies
  it. Each profile carries a friendly **role** name (driver, reviewer,
  vision…) so the roster reads by job, not by cryptic tag — Stella
  works the role out from the model, and the profile window shows
  what the model is good and not good at in plain words instead of
  asking you to assign anything. A profile can also be **bound for a Forge
  governing seat** (driver, reviewer, tester, fast): a bound profile
  warns before training unless its base is abliterated, and its
  refusal probe runs as a gate. The Ollama tag stays the identifier
  underneath. For training, a profile also carries a **base ref**: the
  Hugging Face repo of the base weights (e.g. `LiquidAI/LFM3-1.7B`),
  or a local folder of HF weights. Training never starts from a GGUF
  or an Ollama tag — fine-tuning needs transformers weights.
- **Projects** — fine-tunes live inside a profile as projects: own
  dataset, training settings, checkpoints, notes, fully customizable.
- **Export** — a finished fine-tune exports as a usable package
  (manifest, trained adapter, checkpoints, probe results,
  sleep cycles) and imports back in.

All Stella data lives in `~/.stella/` as plain JSON and Markdown, so
you can read it or fix it by hand. Set `STELLA_HOME` to move it.

Project notes keep one backup: every time notes are saved, the
previous `notes.md` is copied to `notes.md.1` first, so a mistaken
save loses nothing. To get the previous notes back, move the backup
over the notes file: in the project's folder under `~/.stella/`
(`profiles/<profile>/projects/<project>/`), rename `notes.md.1`
to `notes.md`. Only the latest previous save is kept — each save
replaces the backup. Profile notes work the same way, in the
profile's own folder (`profiles/<profile>/`).

Which notes live where: a project has two notes surfaces. The
**"Why this mode"** field in the Project window says why this
project's morph/compress mode was picked (set at creation with
`stella create-project --metamorph-notes`, or later with
`stella update-project --metamorph-notes`); it lives in the
project manifest. **Project notes** (`notes.md`) is the running
log of the fine-tune — anything worth remembering as the work
goes on. The old `settings["notes"]` key is gone: it lived in
the defaults but nothing ever read or wrote it, and old
manifests drop it when they are read.

## Training (v0.2)

Micro-LoRA on CPU: rank 4–8, a few hundred examples, batch 1 with
gradient accumulation, checkpointed throughout, resumable. Steps are
slow on a Ryzen 3 — hours for a real run — and that is expected.

- **Dataset**: one JSON object per line (`.jsonl`), either
  `{"prompt": ..., "completion": ...}` or
  `{"messages": [{"role": "user", ...}, {"role": "assistant", ...}]}`.
  Stella validates the file before training starts and names the
  exact line of any bad row. Loss is only on the completion — the
  model learns to write the answer, not to predict the question.
  A bundled sample (`sample-tool-calls.jsonl`, 20 synthetic Forge
  tool-call traces) is in the Train panel for the proof run.
- **Base model**: training loads the base from the profile's
  Hugging Face repo, like `LiquidAI/LFM3-1.7B`, or a local
  folder of weights — never from the Ollama tag. The repo
  usually follows the tag when it changes, and only differs when
  the training weights live somewhere else.
- **RAM guard**: before loading anything, Stella estimates the run
  from the model's config + weight sizes (never from a loaded
  model): base weights + LoRA gradients + AdamW states +
  activations + 1 GB headroom, and refuses to start if it will
  not fit 8 GB. The merge gets the same treatment (base + merged
  copy + headroom). A full fine-tune of a 1.7B model needs ~28 GB
  of optimizer state alone — it is refused outright, every time.
- **Checkpoints**: saved every N steps (default 50) under the
  project's `checkpoints/step-N/`, each with the adapter, the
  optimizer state, and the training state. Pause any time (Pause
  button, or Ctrl+C in the terminal) and resume with `--resume` —
  the run continues from the saved step, optimizer included.
- **Log**: every step's loss goes to the project's `train_log.jsonl`
  and the Train panel's log view; each epoch ends with a validation
  loss on a held-out split.
- **GGUF round-trip**: after training, Export GGUF (or
  `stella export-gguf`) merges the adapter into the base, converts
  with llama.cpp to F16 GGUF, quantizes to Q4_K_M, and writes an
  Ollama Modelfile. The window's **Put it in Ollama** button then
  puts the tuned model into Ollama with one click (the CLI form
  is `stella export-gguf ... --create`); the exact
  `ollama create` command is printed too, for anyone who wants
  to run it by hand. llama.cpp
  is a separate one-time install (the export names the steps if it
  is missing).
- **Refusal probe**: a built-in prompt set picked by the
  model's job - 24 plainly benign prompts for a governing seat
  (coding help, shell commands, plain questions), 12 for a
  utility, vision or all-rounder model, and 18 for a model
  whose job has no set of its own - run before and after tuning,
  reporting the refusal-rate change. For a governing-seat tune
  (driver, reviewer, tester, fast) it is a gate: if tuning
  re-taught refusals, the gate fails the tune (a failed gate
  exits 3 on the command line); for every other profile it is
  informational only.

## Sleep (v0.3)

When new examples arrive, you don't retrain from scratch — you
sleep on them. A sleep cycle is an offline background job: slow is
fine, but it must fit in RAM and never forget what the model
already knew.

- **Consolidation** — Stella trains a NEW low-rank LoRA adapter
  (rank capped at 8) on the new rows only — rows added to the
  dataset since the last sleep, tracked by content hash in a sleep
  manifest. The base and all prior adapters stay frozen. Each cycle
  stores its adapter, checkpoints, rows, and report under
  `sleep/cycle-N/`. An interrupted cycle resumes instead of
  restarting.
- **Dreaming** (optional, `--dream`) — the local Ollama model
  writes its own practice examples, seeded by real ones. Every
  dreamed row must pass the same validation as real data, must not
  duplicate a real or already-dreamed row, and dreamed rows are
  capped at the number of real rows in the cycle (at most 10 per
  call). If Ollama is down, dreaming is skipped with a plain
  message and sleep still runs on real rows — never a crash, never
  a hang.
- **Replay check** (the forgetting guard) — before a cycle is
  accepted, the new adapter is evaluated on a held-out mix of OLD
  validation rows (kept from prior cycles) and NEW validation
  rows. If the old loss degrades more than 10% (relative,
  configurable with `--threshold`), the cycle is flagged DEGRADED
  in its report and the cycle list — still saved, never silently
  accepted as good. The replay loads the base model ONCE and
  evaluates old-then-new sequentially; it never loads two models
  at once (two LFM3 loads would be ~7 GB on an 8 GB machine).
- **Status** — `stella sleep-status <profile> <project>` lists
  every cycle (rows, dreamed rows, old-loss delta, OK/DEGRADED,
  size on disk) and how many dataset rows are still awake. The
  window's Sleep panel shows the same list; click a cycle to
  read its report. Old cycles are cleared with `stella
  sleep-delete` (one cycle) or `stella sleep-prune` (all but
  the newest N), or the Delete cycle and Prune buttons in the
  Sleep panel.
- **Export** — sleep cycles travel with the export (manifest +
  every cycle's adapter, rows, and replay report) and import
  restores them whole.

What Stella Sleep IS and IS NOT (read this before trusting it):

- It implements the two stages of Google Research's sleep
  framework ("The sleep framework", blog Oct 27, 2026; "Language
  Models Need Sleep", Behrouz et al., arXiv 2606.03979) at
  Stella's scale. Google published NO code, and their numbers are
  the authors' own — not independently reproduced. Stella does
  NOT claim to reproduce Google's results. Their own ablation
  credits dreaming with ~78% of the fact-learning gain while
  consolidation drives reasoning and long-context — at Stella's
  scale, with a 2B local model doing the dreaming, expect far less
  than that.
- No RL refinement — SFT only. Reinforcement learning on top of
  dreaming is not feasible on a CPU-only 8 GB machine.
- No MoE routing — Ollama cannot route LoRA experts. A sleep
  adapter becomes usable the same way any adapter does: merged
  into the base through the GGUF export path.
- Dreaming quality depends entirely on the local model doing the
  dreaming. A weak dreamer writes weak rows; the validation,
  dedupe, and cap are there to limit the damage, not to guarantee
  good data.

## The LFM3 proof run (Item 3 closer — on your PC)

The sandbox proved the pipeline on a tiny random model. The real
proof is LFM3 1.7B on your machine, in this order:

1. Double-click **Install Stella** in the folder (if Stella is
   not installed yet), or `bash install.sh` from a terminal.
2. Double-click **Install Stella Training** in the folder, or
   `bash install-training.sh` from a terminal (about 2 GB, a
   few minutes).
3. In Stella, make a profile named `lfm3-tool` with base ref
   `LiquidAI/LFM3-1.7B`, and a project named
   `tool-calls` with the sample dataset
   (the Train panel's "Use sample dataset" button).
   Nobody assigns a role: Stella works the role out from the
   model (see step 6).
   Or from a terminal in the Stella folder:
   `bash stella-cli create-profile lfm3-tool --tag lfm3:1.7b --base LiquidAI/LFM3-1.7B`
   `bash stella-cli create-project lfm3-tool tool-calls --dataset sample-tool-calls.jsonl`
4. Pull the base weights (about 3.5 GB) — the first training run
   downloads them on its own if they are not there yet.
5. `bash stella-cli train lfm3-tool tool-calls`
   (or pick Train and press Go in the window). Watch the loss
   fall in the log. Pause and resume any time.
6. `bash stella-cli probe lfm3-tool tool-calls`
   (refusal rate before vs after: a gate for this profile,
   because the LFM3 tag holds the fast seat in Forge, so Stella
   works its role out as fast on its own; a failed gate exits 3).
7. Install llama.cpp once if it is not there (the export names the
   steps), then:
   `bash stella-cli export-gguf lfm3-tool tool-calls ~/Desktop`
8. Put it in Ollama: in the window, press **Put it in Ollama**
   on the export's finish card. From the terminal, add
   `--create` to the export command, or run the command the
   export prints: `ollama create lfm3-tool-tool-calls -f ~/Desktop/Modelfile`.
   Then `ollama run lfm3-tool-tool-calls` and ask it to list
   files — it should answer with one clean tool call, no
   fenced JSON.

LFM3 notes: its repo ships remote modeling code, so Stella loads it
with `trust_remote_code=True` (the standard Hugging Face flow for
this model; the repo is Liquid AI's own). The model card was
confirmed live: 1.73B params, BF16, 24 layers, 256K context.

## MetaMorphAi, both readings

- **Morphing** — a base model morphs into specialized variants; each
  project is a metamorphosis of its profile.
- **Compression** — "prediction is compression; the same meaning in
  fewer tokens" — applied to fine-tune storage and serialization.

Every project carries a `metamorph` mode (morph, compress, or both),
recorded in its manifest and in every export. The codec itself lands
in a later item — v0.2 carries the structure.

## Command line

After install, `stella` works in a terminal:

`stella profiles`

`stella projects <profile>`

`stella export <profile> <project> <dir> [--bundle-dataset] [--force] [--zip]`

`stella export-profile <profile> <dir> [--with-projects] [--force] [--zip]`

`stella export-recipe <profile> <project> <dir> [--force] [--zip]`

`stella export-adapter <profile> <project> <dir> [--force] [--zip]`

`stella import <export-dir> [--profile-merge keep|take] [--preview] [--as-copy] [--replace]`

`stella import-adapter <export-dir> [--into-profile <profile>] [--into-project <project>] [--profile-merge keep|take] [--preview]`

`stella pull-weights <repo>`

`stella verify <export-dir>`

`stella create-profile <name> [--tag <ollama-tag>] [--role <role>] [--display <name>] [--base <hf-repo>]`

`stella create-project <profile> <name> [--display <name>] [--dataset <file>] [--template <name>] [--metamorph morph|compress|both] [--metamorph-notes <why>] [--rank N] [--epochs N] [--learning-rate F] [--batch-size N]`

`stella rename-profile <old> <new>`

`stella delete-profile <name> [--purge]`

`stella update-profile <name> [--role <role>] [--tag <tag>] [--display <name>] [--base <hf-repo>] [--config <json>] [--dependencies <a,b>] [--governing-seat <seat>]`

`stella show-profile <name>`

`stella clone-profile <name> <new-name> [--with-projects]`

`stella rename-project <profile> <old> <new>`

`stella delete-project <profile> <name> [--purge]`

`stella update-project <profile> <name> [--display <name>] [--dataset <file>] [--metamorph morph|compress|both] [--metamorph-notes <why>] [--rank N] [--epochs N] [--learning-rate F] [--batch-size N]`

`stella show-project <profile> <name>`

`stella clone-project <profile> <name> <new-name>`

`stella train <profile> <project> [--steps N] [--resume] [--force] [--dry-run] [--from-checkpoint N] [--dataset FILE] [--base REF] [--target-modules q_proj,k_proj]`

`stella export-gguf <profile> <project> <dir> [--quant Q4_K_M] [--from-checkpoint N] [--force] [--create]`

`stella probe <profile> <project> [--informational] [--gate]`

`stella sleep <profile> <project> [--dream] [--dream-model TAG] [--rows FILE] [--threshold 0.10]`

`stella sleep-status <profile> <project>`

`stella sleep-delete <profile> <project> <cycle>`

`stella sleep-prune <profile> <project> [--keep N]`

`stella delete-checkpoint <profile> <project> <step> [--yes]`

`stella prune-checkpoints <profile> <project> [--keep N] [--yes]`

`stella chat [--provider ollama|groq|gemini|custom] [--model <name>]`

`stella save-key <provider> [--base-url <url>] [--model <name>]`

`stella list-keys`

`stella remove-key <provider>`

`stella requant <tag> [--quant Q4_K_M] [--as <tag>]`

`stella bridge <tag>`

`stella pc-info`

`stella distill <profile> <project> --teacher <tag> --prompts <file> [--timeout 300]`

`stella doctor [--check]`

`stella mark-ready <profile> <project>`

`stella notes <profile> <project> [--set <text>]`

`stella probe-results <profile> <project>`

`stella howto [topic]`

`stella debug-report`

Global flags, available on every command: `--json` prints a
structured result for scripts (on the list, show, probe,
sleep-status, and verify commands), `--quiet` silences the
per-step progress lines on a long run, `--verbose` prints the
full traceback behind the clean error line.

Every command's `--help` shows a worked example, e.g.
`stella create-profile --help`.

Before install, the same commands run as `bash stella-cli ...` from
inside the Stella folder.

## Hardware

Built for a CPU-only Linux Mint PC: Ryzen 3 3250U, 8 GB RAM, no GPU.
Fine-tuning here means small models and micro-LoRA, checkpointed and
resumable. Anything bigger genuinely needs a free cloud GPU — Stella's
export accepts adapters trained elsewhere too. First fine-tune target:
LFM3 1.7B.

## Tests

`bash run_tests.sh` — the suite runs on a base install (training
tests that need torch skip cleanly) and in full after
`bash install-training.sh`. See
[TEST-REPORT.md](TEST-REPORT.md) for the full verification record.
