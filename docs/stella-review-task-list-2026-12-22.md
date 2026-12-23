# STELLA review task list, 2026-12-22 (review 3, build v0.39.0)

Status: 72 of 72 tasks are DONE (S1-S72, in v0.40.0-v0.44.0); 0 tasks are OPEN.
Source: 83 findings from the nine area audits of 2026-12-22, folded into
72 tasks (11 findings folded into a sibling task that fixes the same
defect). Every task states how it preserves Stella's purpose and
functions; proposals that would degrade either were rejected at review
time and are listed in the report, not here.
Priorities: 8 P1 (important), 29 P2 (correctness and polish),
35 P3 (nice to have). No P0: nothing found is an emergency.
The coverage map at the end proves every finding is covered exactly once.

## S1 (P1): The refusal probe gate never checks sleep or checkpoint adapters
Covers: SP-F1.
Status: DONE in v0.40.0.
Problem: the GGUF export gate (stella/gguf.py:893-895) always calls require_passed_probe for the main project adapter, even when the export source is a sleep cycle adapter (gguf.py:857-859) or a checkpoint adapter. A governing seat's sleep adapter trained after a passed probe exports with no probe of that adapter ever run. Proven live on scratch data: a sleep adapter newer than the passing result still returned "Gate passed". The How to Use Governing seats topic promises this cannot happen.
Fix: make the gate adapter-aware. Record which adapter a probe result covers (path and mtime) and require the passed probe to cover the adapter being exported; otherwise refuse in plain words naming the step that probes it.
Done when: exporting a sleep or checkpoint adapter with no probe recorded against that adapter refuses in plain words, a probe recorded against it passes, and the main-adapter behaviour is unchanged.
Purpose: strengthens the probe as the safety gate for governing seats; sleep and export keep every capability they have.

## S2 (P1): Chat can set a repo and start a big download on the model's word alone
Covers: CH-F1.
Status: DONE in v0.40.0.
Problem: the pending repo offer in chat (stella/chat_agent.py:603, 1329-1353) never expires and is honoured whenever the model itself sends confirm: true, in any later turn, whatever the user actually said. Probe: offer shown in turn 1, user asked an unrelated question in turn 2, the model confirmed on its own, and Stella stored meta-llama/Llama-3.2-1B and began fetching weights. The N9 fix only closed the "no offer was ever shown" case.
Fix: honour a repo confirm only in the turn immediately after the offer, and only when the user's own message in that turn approves or names the repo (the approval test the plan flow already uses). Clear the pending offer at the end of any turn that does not confirm it.
Done when: the probe above ends with nothing stored and no download started, while a genuine user yes in the next turn still sets the repo and downloads.
Purpose: the offer, ask, confirm flow stays exactly as designed; it only gains the user's own yes the design already promises.

## S3 (P1): A report card for the wrong model is trusted on profiles with no Ollama tag
Covers: PP-F1, PP-F5.
Status: DONE in v0.40.0.
Problem: the card parser takes its model hint only from ollama_tag (stella/report_cards.py:391); with no tag the model check is skipped entirely (lines 238-245), so any model's card reads as this profile's own. Repo profiles (a normal creation path in the GUI and chat) have no tag. Probe: a real minicpm OST card attached to an LFM3 repo profile was listed as "OST tested this model" and its weakness shown as the LFM3 profile's own measured result. Same family, smaller hole: in list-shaped cards, a row with no model named is credited to the profile while the same row alone is refused (lines 275-282).
Fix: when there is no tag, derive the matching hint from the profile's base identity (base_ref mapped through the slug and bridge knowledge Stella already keeps). When neither tag nor base names a model, list the card as stored and unread. In the list branch, skip rows whose model is missing as well as rows whose model differs, when a hint exists.
Done when: a wrong-model card on a tagless repo profile lists as not-for-this-model in every card shape, the profile's own genuine cards still inform its strengths, and unattributed list rows no longer count as evidence.
Purpose: report cards still inform strengths and every shape still attaches, lists and removes; only evidence for one base model stops being credited to a different one.

## S4 (P1): Requant reads Ollama manifests from the old folder layout, and its vision guard can be bypassed
Covers: GX-F1.
Status: DONE in v0.40.0.
Problem: stella/requant.py:116 and 176-179 build manifest paths under manifests/registry.ollama.ai, but Ollama v0.40.16 writes under manifests-v2/ollama.com. Proven live: the manifest lookup returned None for a model the private Ollama had just created; resolution survived only through the ollama show fallback, and without ollama on PATH the same installed model was refused as "not installed". Worse, the R5 vision guard's projector check (requant.py:481-486) reads only the old layout, so a projector-style vision model pulled with current Ollama passes both vision checks and can be requanted with its vision parts silently dropped.
Fix: read both manifest layouts in the blob lookup and the projector check; when both the manifest and the modelfile fallback fail, say the model file could not be found and name what was tried, instead of claiming the model is not installed.
Done when: a model created by current Ollama is found by the manifest path, a projector-style vision model in the new layout is refused by the vision guard, and the not-installed message only appears for models that are truly absent.
Purpose: keeps requant working on current Ollama and restores the vision protection; no capability changes.

## S5 (P1): The dataset check counts the split with default settings, and the estimate loads the whole dataset into memory
Covers: TE-F1, TE-F4.
Status: DONE in v0.40.0.
Problem: check_dataset (stella/train.py:772) takes no settings and calls stream_dataset_info with the hard coded defaults (val_fraction 0.1, seed 42, train.py:827), while the run and the estimate split with the project's own values. Exercised: a project stored with val_fraction 0.5 and seed 7 showed 17 train / 3 validation on screen while the estimate and the run split 11 / 9. The window prints the check counts as the split the user will get (gui.py:3183, 9928). Separately, estimate_run loads every row with load_dataset (train.py:1637) although the streaming path already computes the counts and character totals it needs, so previewing a very large dataset on an 8 GB PC holds every row in memory.
Fix: resolve the project's effective settings inside check_dataset the way estimate_run does and pass val_fraction and seed through; take the estimate's counts, split sizes and character totals from stream_dataset_info instead of load_dataset.
Done when: for a project with non-default val_fraction and seed, the check, the estimate and the run all report the same split, and a dry run over a large dataset no longer holds its rows in memory.
Purpose: changes no training behaviour; the display becomes honest about the run the backend already picks, and the preview stops preloading what only the run needs.

## S6 (P1): val_fraction is never validated by the engine settings check
Covers: TE-F2.
Status: DONE in v0.40.0.
Problem: RUN_SETTING_RULES (stella/train.py:129-140) omits val_fraction although its header says it re-checks every numeric setting the engine reads. A hand-edited project.json with val_fraction "banana" made estimate_run and train_project crash with a bare ValueError that never names the setting; val_fraction 5.0 silently split 1 train / 3 validation, against the stored rule that at most half may be held out.
Fix: add val_fraction to RUN_SETTING_RULES with the engine's own bounds (a float, finite, 0.0 to 0.5 to match the stored rule), so validate_run_settings refuses a bad value with a StellaError naming the setting, as it already does for learning_rate. Pin it with a parametrized bad-settings test.
Done when: banana, NaN, 5.0, -1.0 and None are each refused in plain words naming val_fraction before anything loads, and valid values split exactly as before.
Purpose: the backend still picks and runs every setting; the existing plain-words refusal simply extends to a setting the engine already reads.

## S7 (P1): A base test run goes green while real training is never exercised
Covers: TS-F2.
Status: DONE in v0.40.0.
Problem: 68 of the 72 skips in a base suite run are the torch-gated tests: the real training loop, real probe runs, sleep and dream cycles with a real model. Coverage confirms the training loop body (train.py 2784-3104) is unhit in a base run. The summary line "2243 passed, 72 skipped" gives no signal that the skipped tests are the product's core verb. The CI full-stack job exists but does not block the base result.
Fix: make the skip visible as a verdict. run_tests.sh and the release checklist print and require the training-stack count separately, and the shipped TEST-REPORT states the full-stack totals from the CI train job next to the base totals. Keep the importorskip pattern; base installs still run.
Done when: a base run's summary states plainly how many training-stack tests were skipped and did not run, and a release report cannot be written without the full-stack numbers beside the base numbers.
Purpose: training is Stella's core function; this makes the suite prove it where it claims to, and weakens nothing.

## S8 (P1): The version pin set is scattered, hand-updated, and already incomplete
Covers: TS-F1.
Status: DONE in v0.40.0.
Problem: the current-version literal is pinned by hand in six test files with no discovery list, the same hand process that missed five pins at v0.37.0. The README status pin (test_v37.py:605-618) stops at v0.37.0 and never asserts v0.38.0 or v0.39.0; no test pins the CHANGELOG at all; four pin tests are still named test_version_is_0_37_0 while asserting 0.39.0.
Fix: one central pin test that derives the expected version from stella.model.STELLA_VERSION and checks every version-bearing surface: CLI output, window title, README status list including the current version, CHANGELOG top heading, and the docs/FORMAT.md example. Rename the stale test functions to version-neutral names.
Done when: forgetting the README entry or the CHANGELOG heading for a new version fails the suite, and the pin tests are findable by one search.
Purpose: strengthens what the suite proves about the version reporting Stella already does; removes no test or assertion.

## S9 (P2): Requant's overwrite check asks a different Ollama than the one it creates in
Covers: GX-F4.
Status: DONE in v0.41.0.
Problem: the collision check (stella/requant.py:827) lists models over HTTP from STELLA_OLLAMA_URL or the default port, with a 2 second timeout that returns an empty list on any failure; the create and verify steps use the ollama command, which speaks to OLLAMA_HOST. Proven live: with the two pointed at different servers, requant silently overwrote an existing tag and exited 0.
Fix: make the collision check ask the same Ollama the create will use (ollama list or ollama show through the same subprocess path), and treat an unreachable check as a stop with a plain message, not as an empty list.
Done when: the GX probe refuses with the already-exists message on any Ollama setup, and a timed-out check stops the run instead of waving it through.
Purpose: requant keeps its full function; its promise that existing models stay untouched becomes true on every setup.

## S10 (P2): A distill run that kept nothing can still report success
Covers: GX-F2.
Status: DONE in v0.41.0.
Problem: the N7 success gate (stella/distill.py:350) counts only failed prompts. When every answer was truncated or empty, and stale rows sat in the file, distill returned success, repointed the project at the dataset, and the CLI announced the file total as this run's kept count (cli.py prints report rows, the whole file count from distill.py:368). Proven in two probes: success with 0 rows kept this run.
Fix: extend the gate so a run that kept 0 new rows does not say done or repoint the project, whatever the reason the rows were lost (failures, truncations, empty answers). Report this run's kept count separately from the file total in the CLI summary.
Done when: the all-truncated and all-empty probes end with a plain refusal and the project unmoved, and a healthy run's summary names the rows this run kept.
Purpose: distill stays the same feature; its success message stops claiming a teaching run happened when no teaching happened.

## S11 (P2): The weights download size estimate always comes back empty, so the disk check and the percentage progress never happen
Covers: GX-F5.
Status: DONE in v0.41.0.
Problem: estimate_repo_size (stella/provision.py:175) calls model_info without files_metadata, and the Hub returns size None for every sibling in that form, so the estimate is always None against the real Hub (proven live for LFM3-1.7B and Qwen3-0.6B; the same call with files_metadata=True returns real sizes). The pre-download disk check at provision.py:236 only runs when the total is above 0, so it is dead code in real use, and progress lines never carry a percentage.
Fix: pass files_metadata=True in the model_info call, keeping the None return for genuine failures.
Done when: estimate_repo_size returns a real byte total for a public repo, the disk check fires before an oversized download, and progress shows a percentage.
Purpose: pull-weights keeps its function; its disk guard and progress start working as designed.

## S12 (P2): A dry run ignores resume, checkpoint, and already-trained state
Covers: TE-F3.
Status: DONE in v0.41.0.
Problem: the dry run branch (stella/cli.py:1573-1594) calls estimate_run with no resume context, and estimate_run has no such parameter. Exercised: --dry-run --from-checkpoint 99 on a project with no checkpoints exited 0 with the fresh estimate while the real resume refuses; --dry-run --resume did the same; a done project's dry run exited 0 while the real run refuses without --force.
Fix: pass resume and from_checkpoint through into estimate_run; resolve the checkpoint the real run would use, refuse with the same plain messages when it does not exist, quote remaining steps from that step, and mirror the already-trained refusal.
Done when: the three probes above answer exactly as the real run would, and a plain fresh dry run is byte-identical to today.
Purpose: resume and checkpoint picking stay as they are; the one safe preview describes the same run the engine would start.

## S13 (P2): A dry run reaches for the network before checking the dataset, and quiet does not quiet the library warnings
Covers: CLI-F4.
Status: DONE in v0.41.0.
Problem: train --dry-run tries to read the base model config from Hugging Face before reporting that the project has no dataset, and on an offline PC the whole estimate fails on that lookup even though the dataset side needs no network. The Hugging Face library warnings also print under --quiet, whose help promises quiet.
Fix: validate the dataset first; when the base config cannot be read, print the known parts of the estimate (dataset, steps, disk) with the fit marked unknown instead of failing the whole dry run; route third-party library warnings through the same quiet handling Stella applies to its own progress lines.
Done when: an offline dry run on a dataset-less project reports the dataset problem, an offline dry run on a valid project prints a partial estimate with fit unknown, and --quiet shows no library warnings.
Purpose: the dry run still estimates and still refuses a real run that cannot fit; it stops failing wholesale on a missing network.

## S14 (P2): A normal Ollama profile reads as broken on the main screen
Covers: GUI-F4.
Status: DONE in v0.41.0.
Problem: a profile made the normal way (pick an Ollama model) shows "No Hugging Face repo set." on the main screen, the Download model button is greyed out, and the First steps "Get its weights" button leads to "nothing downloaded" (gui.py:201, 5614, 7734; screenshots 40 and 45). The working fix button, Set the model source, is present, but nothing connects the warning to it.
Fix: for a tag-only profile, change the line to plain words that name the button, for example: "This model came from Ollama. Stella still needs its training files: press Set the model source to find them." Keep the state, the bridge and the Download behaviour exactly as they are.
Done when: the seeded tag-only profile's main screen explains itself and points at the working button, and repo profiles read as before.
Purpose: the download and bridge flows are untouched; only the explanation names the button that already does the job.

## S15 (P2): Picking Sleep, Make smaller, or Teach a small model changes nothing the user can see
Covers: GUI-F3.
Status: DONE in v0.41.0.
Problem: the three panel screenshots are identical apart from button shading. Sleep's only real choice (Dream first, plus its cycle list) sits at the very bottom of the long main scroll, past six other sections (gui.py:5652-5668, 6036-6083; screenshots 41 and 43). A user can press Go without ever seeing it.
Fix: when a job is picked, scroll the page so that job's own section is in view, and open that section if it is folded. No new controls, no removed controls.
Done when: picking Sleep brings the Sleep section, with Dream first and the cycle list, onto the screen; Train and the other jobs behave the same way.
Purpose: every job and every control stays; the page just moves to show the controls that belong to the job picked.

## S16 (P2): Opening New Project throws an exception inside the window code every time
Covers: GUI-F1.
Status: DONE in v0.41.0.
Problem: the template picker's change signal is connected at gui.py:4974 and setCurrentIndex(-1) at gui.py:4983 fires it before self.description_label exists (created at gui.py:4986). A live drive of the real dialog printed AttributeError from _on_template_changed (gui.py:5002) on every open. The dialog looks fine today; any future change that makes slot errors fatal turns this into a crash on a core path.
Fix: create the description label before connecting the signal and setting the index, and add a GUI test that opens the dialog with stderr captured and asserts no exception was printed.
Done when: opening New Project prints no exception, and the new test fails on the old ordering.
Purpose: only the order of existing code changes; the dialog, the picker and the blank start stay exactly as they are.

## S17 (P2): The Trash window cuts off the sentence about automatic deletion
Covers: GUI-F2.
Status: DONE in v0.41.0.
Problem: the Trash summary label (gui.py:3285) has no word wrap, so the line explaining that items older than 30 days are deleted automatically stops mid-word at the window edge (screenshot 33; full text built at gui.py:3346-3359).
Fix: turn word wrap on for the summary label, matching the other summary labels, and let the window grow taller if the text needs a second line.
Done when: the full sentence is readable in the Trash window at 1366x768.
Purpose: only an existing message becomes readable; no control or behaviour changes.

## S18 (P2): Error text from servers and from Stella's own tools reaches chat unscrubbed
Covers: CH-F2, CH-F3.
Status: DONE in v0.41.0.
Problem: provider and Ollama error replies echo the server's raw error text into chat (stella/providers.py:497, 644; stella/ollama.py:669, 728, the Ollama ones uncapped). A probe server's 400 message containing a file path and a key-shaped string came straight back in the chat-facing error. Separately, call_tool passes StellaError text through as "curated" (chat_agent.py:1131-1132), but engine errors embed full paths: a dataset error quoted a full local path, key-shaped filename included, back into chat. N42 scrubbed raw exceptions only.
Fix: run provider and Ollama error detail through the existing debug-log scrubber and drop path-shaped content (or stop echoing detail for non-404 errors, as the model-gone path already does), and scrub StellaError text at the call_tool boundary so one scrub point covers every tool.
Done when: the probe server's path and key-shaped string no longer appear in any chat-facing error, and a dataset path error names the file without its full path.
Purpose: errors stay plain-words and useful; only raw server text and raw paths stop being quoted. This is also a secrets-rule fix: keys must never appear in chat.

## S19 (P2): Chat's failed-step note is dropped on some exits and misses some failure wordings
Covers: CH-F4, CH-F6.
Status: DONE in v0.41.0.
Problem: the "What did not work" note is appended only on the tidy exit (chat_agent.py:1039-1047); both step-cap exits and the cancelled exit return without it (lines 1088, 1114-1115). Proven: a turn that failed a dataset step then hit the cap ended with no mention of the failure. And the note counts only failures worded "That did not work" (line 1092); tools that fail in other words (download did not finish, base weights not downloaded, need-session asks) are never counted, so a model's flat "Training is all done!" after a step that never ran reached the user uncorrected.
Fix: have tools signal failure structurally (a marker the agent strips before showing the result) instead of matching one wording, and append the failed-step note on every exit, including cap and cancelled.
Done when: the cap probe ends with the failure named, and a success claim after a need-session or download failure is corrected in the final reply.
Purpose: no behaviour changes; the honesty note N8 already writes is written completely, on every exit.

## S20 (P2): The repeated-step dedupe only works inside one model reply
Covers: CH-F5.
Status: DONE in v0.41.0.
Problem: seen_calls is created fresh for each model reply (chat_agent.py:1067). A model that emits the identical tool call as its whole reply, turn after turn within one user message, runs it again and again: probe ran the same call 12 times to the cap. The v0.39.0 dedupe (N73) works only within a single reply.
Fix: keep the seen-calls set for the whole reply() turn; after a repeat, feed the model one "you already ran this, do the next step" result, and if it repeats again, end the turn with a plain note. Legitimate re-checks across different user turns stay repeatable.
Done when: the probe's repeated call runs once, the model is told once, and the turn ends plainly instead of burning to the cap.
Purpose: every distinct step still runs; only exact repeats within a turn stop being re-executed, which is what N73 already promises inside one reply.

## S21 (P2): The distill retry announcement is emitted but no screen shows it
Covers: GX-F3.
Status: DONE in v0.41.0.
Problem: distill.py:270 emits a "retrying" event before the second attempt, but neither consumer handles it: cmd_distill's on_event (cli.py) and the GUI distill job's on_event (gui.py) handle only prompt and warning events. Both screens sit silent through a second full wait (up to the 300 second default), the exact dead air N70 claimed to fix. The shipped test covers the event at module level only.
Fix: handle the retrying event in both consumers: print or log its message, including under --quiet like warnings. Add a consumer-level test for each.
Done when: a failed first attempt shows the retrying message in the terminal and in the window, and the tests pin both consumers.
Purpose: distill is unchanged as a feature; its progress reporting finishes the job N70 started.

## S22 (P2): The bridge command never falls back to the live Hugging Face lookup
Covers: GX-F6.
Status: DONE in v0.41.0.
Problem: cmd_bridge (stella/cli.py:2470) uses only the curated map, while the GUI and chat fall back to lookup_hf_repos for unknown tags. Live comparison: bridge dead-ended huihui_ai/qwen3.5-abliterated:2b with "find the model on huggingface.co" while the lookup found huihui-ai/Huihui-Qwen3.5-2B-abliterated in the same session.
Fix: when the map has no suggestion, cmd_bridge falls back to lookup_hf_repos and presents found candidates the same way the window does (candidates to confirm, never set silently), with the offline and none states in the existing plain words.
Done when: the tag above gets a confirmable candidate from the CLI, and nothing is ever set without the user's confirmation.
Purpose: bridge keeps its purpose and gains the reach the rest of Stella already has; the no-silent-set rule is unchanged.

## S23 (P2): The live hub lookup can offer a vision variant for a plain text tag
Covers: GX-F7.
Status: DONE in v0.42.0.
Problem: a live lookup for granite4.1:3b offered EMD123/granite-4.1-3b-vision as a candidate. hub_lookup.py:217-222 checks variant words in the tag only; extra variant words in the repo name (vision, vl) are never checked, and the file-list check passes a vision repo.
Fix: in the repo-matching rule, treat a repo name carrying a variant word the tag does not carry (at minimum vision and vl) as not this model, mirroring the existing size agreement rule.
Done when: the granite4.1:3b lookup no longer offers the vision build, and text matches it found before are still found.
Purpose: the lookup keeps finding repos for unknown tags; it stops offering a different kind of model as the match, which otherwise wastes a multi-GB download and ends at Stella's own vision refusal.

## S24 (P2): Distill saves the teacher's thinking traces as training answers
Covers: GX-F8.
Status: DONE in v0.42.0.
Problem: distill saves the generate reply verbatim (stella/distill.py, row building). A real run against a Qwen3 teacher saved "<think>... a long reasoning trace ...</think>\n\n4" as the completion for "What is 2+2? Answer with just the number." The student learns the teacher's scratch work, not its answers.
Fix: strip a leading think block from each teacher reply before saving, and count a reply that is only a think block as empty. Keep the final answer text untouched.
Done when: the same distill run saves "4" as the completion, and a think-only reply is counted with the empty answers.
Purpose: distill keeps teaching a small model from a big one; the dataset holds the answers the teacher gave, not its scratch pad. Thinking models stay legitimate teachers.

## S25 (P2): Cloning a project silently turns auto settings into manual settings
Covers: PP-F2.
Status: DONE in v0.42.0.
Problem: clone_project (stella/model.py:1514-1522) passes the settings but never settings_source, so the clone freezes the old PC-resolved values as hand-set ones. Probe: original recorded "auto", clone recorded "manual", nothing said. Import preserves the source (R88); clone is the odd one out.
Fix: pass the source project's settings_source through in clone_project, the same one line the import path uses. Add a clone test pinning source preservation for auto and manual projects.
Done when: a cloned auto project re-picks its settings at run start exactly like its original, and a manual clone stays manual.
Purpose: a clone is meant to be the same fine-tune under a new name; keeping the settings source makes it behave like the original, and removes no capability.

## S26 (P2): Exporting a profile silently leaves a damaged project out of the package
Covers: PP-F3.
Status: DONE in v0.42.0.
Problem: export_profile (stella/export.py:970-977) filters out damaged projects silently; the manifest and package README never mention the missing one, and no caller warns. Probe: a package for a profile holding one healthy and one damaged project contains only the healthy one, and the damaged project's name appears nowhere. Clone already names skipped damaged projects (R40); export is the odd one out.
Fix: have export_profile report the skipped damaged projects the way clone does, name them in the package README, and surface the warning in the CLI and GUI. Keep the export succeeding for the healthy projects.
Done when: the probe export names the skipped project in the result, the README and the caller's message, and still packages everything healthy.
Purpose: the package still carries everything it can carry; only the silence about the one thing it could not carry ends. A profile package is the backup path, so this is a data-loss warning, not cosmetics.

## S27 (P2): The profiles list prints the Ollama tag under the word base
Covers: CLI-F1.
Status: DONE in v0.42.0.
Problem: cmd profiles builds the line from the tag first (stella/cli.py:288-289) but always labels it base:. A profile with tag tagx:2b and base Org/Base-1B lists as "base: tagx:2b" while show-profile shows both correctly.
Fix: print both fields, labelled honestly (tag: ... base: ...), with a dash for whichever is unset. Leave the --json document as it is; it already carries both fields under their right names.
Done when: the list line and show-profile agree about which model is the training base.
Purpose: keeps the list command and adds the missing field; no capability is removed.

## S28 (P2): Answering No at a destructive prompt prints no JSON document
Covers: CLI-F2.
Status: DONE in v0.42.0.
Problem: in --json mode, the No path of confirming commands (delete-profile --purge, delete-checkpoint, and siblings) exits 0 with empty stdout, while the error path and the success path both print a JSON document. A script parsing stdout gets nothing exactly when a person said No, and could misread empty output as a successful delete.
Fix: on the No path of every confirming command, when --json is on, print one document such as {"ok": true, "action": "kept", "deleted": false} on stdout. Keep the prompt and kept wording on stderr and exit 0.
Done when: every confirming command's No path emits the kept document in --json mode, and plain mode is unchanged.
Purpose: the confirmation, the default No and the clean stop all stay; only the script-facing receipt for that outcome is added.

## S29 (P2): Export commands print a package size before a refusal
Covers: CLI-F3.
Status: DONE in v0.42.0.
Problem: cmd_export_adapter and its siblings print the size estimate before calling the export, so refusals raised inside the export land after it: exporting onto an existing folder prints "Package size: about 1 KB." for a package that does not exist, and an untrained adapter export prints "about 0 bytes". The R53 fix moved only the missing-profile/project check ahead of the size line.
Fix: hold the estimate line until the export call returns, or compute it only after the cheap refusal checks (target exists without --force, adapter present) have passed. The success path keeps both size lines exactly as now.
Done when: the two probes above print no size line, and a successful export prints the same lines as today.
Purpose: same commands, same success output; only the ordering on failure changes.

## S30 (P2): Doctor check messages and script help texts hand the user a terminal instead of the double-click
Covers: IN-F1, IN-F8, CLI-F8.
Status: DONE in v0.42.0.
Problem: four doctor check-only messages (stella/doctor.py:297, 304, 338, 364) say "run stella doctor" and never name Repair Stella, although double-clicking Repair Stella runs exactly the fixing form; the line is also circular for someone who just ran the doctor in check mode. The broken-venv line (doctor.py:262-265) names the double-click first but trails "or run bash install.sh from a terminal". The three script --help texts (install.sh, install-training.sh, uninstall.sh) give terminal-only directions. The empty-profiles CLI hint spells the program "bash stella-cli" while every other message says "stella ...". The v0.37.0 wording pass (N49/N52) did not cover these surfaces.
Fix: name the double-click first in all of them, exactly as the retry messages already do, keep the terminal form second where it belongs, and spell the profiles hint "stella create-profile ..." like the rest of the program.
Done when: every doctor check line and help text names its double-click route first, and no surface spells the program two ways.
Purpose: wording only; the doctor checks and repairs the same things and every command keeps working.

## S31 (P2): Uninstall never mentions the Hugging Face weights cache, and the pip cache is silently kept under --yes
Covers: IN-F2, IN-F5.
Status: DONE in v0.42.0.
Problem: training weights live in ~/.cache/huggingface/hub (about 3.5 GB for the LFM3 base), but uninstall.sh never mentions that cache at all, and its closing line "Delete the folder to finish removing it" reads as if nothing else is left. The wheel cache gets the full offer-and-report treatment (N15); the HF cache gets none. Separately, the pip cache offer runs only in interactive mode, so a --yes uninstall silently keeps it with no closing line in any mode.
Fix: give the HF hub cache the wheel cache's treatment (measure it, offer removal with default No above a size threshold, name it in the closing lines either way; it is shared with other tools, so never a silent delete), and track the pip cache like the wheel cache (kept, removed, or none) with a closing line naming it and its size when kept, in every mode including --yes.
Done when: an uninstall on a machine with both caches names all three caches and their fates, interactively and under --yes.
Purpose: uninstall removes or names the same downloads Stella itself made; shared-cache data is still only deleted on a yes.

## S32 (P2): The training install finish message recommends a command that may not exist yet
Covers: IN-F3.
Status: DONE in v0.42.0.
Problem: install-training.sh:179-184 leads with "Next: pull the base weights, e.g. stella pull-weights ..." but Mint only adds ~/.local/bin to PATH at login (install.sh itself warns about this), so the terminal the double-click launcher opened will often answer "stella: command not found" to the exact command the success message recommends, making a good install look broken. No window path is named before it.
Fix: lead with the window path ("Next: open Stella from the menu; the first training run downloads the base weights on its own"); if the terminal form stays, give the bash stella-cli form that works from the folder, or note the new-terminal condition the way install.sh does.
Done when: the finish message's first next step is one that works on first contact.
Purpose: the same weights download and training happen; only the directions point at a route that works.

## S33 (P2): The probe gate accepts any prompt count and any prompts version
Covers: SP-F2.
Status: DONE in v0.42.0.
Problem: after the v0.38.0 fix, the gate checks only that the recorded total is an int and not 0 (stella/probe.py, probe_gate). Nothing compares it with the size of the current probe set for the profile's role, and prompts_version (recorded since T92, current version 3 at probe.py:57) is never read. Exercised: a 1-prompt result passed the gate, and a v2-era 12-prompt result passed for a seat whose current set is 24.
Fix: fail closed when the recorded total does not match the prompt count of the set the profile's role would run now, or when prompts_version is older than the current version, in the same plain wording style as the existing incomplete-result message.
Done when: the 1-prompt and v2-era probes refuse with "run the probe again" wording, and a current full-set result still passes.
Purpose: the gate keeps its full strength with the current prompt battery; only stale evidence stops counting as a pass.

## S34 (P2): Validation loss tokenizes the whole validation set and only then applies its cap
Covers: TE-F5.
Status: DONE in v0.42.0.
Problem: evaluate_loss (stella/train.py:2223) tokenizes every validation example (lines 2244-2246) and only the scoring loop limits itself to the first 50. On a large dataset, every epoch-end validation tokenizes what can be thousands of held-out rows and throws away all but 50: time and RAM spent every epoch on work whose result is never used, on the machine least able to spare either.
Fix: slice the examples to the limit before tokenizing (examples[:limit]); the scoring already reads the first rows in order and the partial-coverage note already names that.
Done when: validation tokenizes at most the capped number of rows and reports the identical loss and note.
Purpose: the validation loss, its cap and its disclosure stay identical; only the discarded tokenization goes away.

## S35 (P2): Fixed-time waits after cancel are the test suite's main fragility
Covers: TS-F3.
Status: DONE in v0.42.0.
Problem: five GUI tests click cancel, wait one fixed QTest.qWait(500), and assert the finished state (test_gui.py:3409, 3437, 3488, 3518, 3543), although the same file has bounded polling helpers (_wait_for_job, _wait_for_all_workers) that do it right. The known environment flake is one of these five; in this review it passed under full-chunk load and failed solo in 1.44 s, the signature of a fixed wait racing worker teardown. Fixed sleeps also remain in test_cli.py (2 s, twice) and test_provision.py (1.2 s).
Fix: convert the five cancel tests and the fixed sleeps to the existing polling helpers, waiting until the worker is gone and the state is as expected, with a bounded deadline. Same assertions, same coverage.
Done when: no fixed-wait cancel test remains, and the known flake test passes solo and under load repeatedly.
Purpose: keeps every assertion these tests make today and makes them prove the same cancel behaviour reliably.

## S36 (P2): The gui test marker covers only one file, so the GUI suite cannot be run or skipped as a group
Covers: TS-F4.
Status: DONE in v0.42.0.
Problem: pytest.ini declares the gui marker and a guard test states the intent (test_installer.py:1859), but only test_gui.py carries the module mark. Measured: -m gui selects 376 of 2315 tests; -m "not gui" still selects 1939, including at least 64 window tests across test_v22 to test_v38. The guard test only checks the marker string inside test_gui.py, so it passes while the group claim is false.
Fix: apply the gui marker at module level in every file that opens a MainWindow (or move the shared window fixture into conftest.py and mark there), and extend the guard test to assert every file defining a window fixture carries the marker.
Done when: -m "not gui" selects no window test, -m gui selects all of them, and the guard test fails if a new window file forgets the mark.
Purpose: changes selection only; every GUI test still runs in a full run, exactly as today.

## S37 (P2): Two modules are genuinely thin on tests, and the desktop validation tests can skip to green
Covers: TS-F5.
Status: DONE in v0.42.0.
Problem: stella/style.py sits at 45 percent in-process coverage with its PressDipFilter event code (style.py:278-327) unhit in the coverage run; stella/install.py is at 51 percent with write_receipt (205-246) and main (264-289) unhit in-process; debug_log.py's CLI entry is likewise unhit. Behaviour is partly covered through subprocesses, but no in-process test pins the receipt contents from the module itself. Separately, the combined desktop-validate/shellcheck test skips if both tools are missing and silently half-checks if exactly one is present; on a machine without the lint tools the suite proves nothing about the double-click entries while reporting green (CI's lint job does cover this).
Fix: add direct in-process tests for write_receipt and read_receipt round-tripping, for PressDipFilter press and release behaviour, and for the debug-log CLI entry; split the combined desktop/shellcheck test into two tests that each skip, or fail with a clear message, on their own tool.
Done when: the named blocks are hit in-process, and each lint proof stands or skips on its own tool.
Purpose: adds proof for the installer and the window look Stella already ships; removes no existing test.

## S38 (P3): Argument errors print no JSON document in --json mode
Covers: CLI-F6.
Status: DONE in v0.43.0.
Problem: a script that passed --json gets a JSON document for every StellaError failure but raw usage text for a mistyped flag value (argparse raises before the JSON error handler can see it). Exit 2 is sane; only the document is missing.
Fix: subclass the argument parser so that, when --json appears anywhere in the raw arguments, a usage error also prints {"ok": false, "error": ...} on stdout before exiting 2. Keep the usage text on stderr and the exit code at 2.
Done when: stella --json profiles --bogus prints the JSON document on stdout and still exits 2.
Purpose: adds a script receipt for an existing failure; no command, flag or exit code changes.

## S39 (P3): Long-running commands' own help lists --json, which they then refuse
Covers: CLI-F5.
Status: DONE in v0.43.0.
Problem: every subcommand help repeats the global flag list verbatim, so stella requant --help (and train, sleep, distill, export-gguf, pull-weights, chat) promises --json, which the command then refuses at run time. The refusal itself is plain and correct (the R52 gate); the top-level help explains the exception; the per-command help does not.
Fix: in the seven refusing commands, drop --json from that command's option list or change its one line there to "not available on this command (it prints progress as it runs)". The gate and the refusal wording stay.
Done when: no subcommand help offers a flag the command refuses.
Purpose: no flag is removed from any command that honours it; the help stops promising what the code refuses.

## S40 (P3): create-project help states defaults the program does not use
Covers: CLI-F7.
Status: DONE in v0.43.0.
Problem: the help states rank default 8 and max-seq-len default 1024, but a project created without the flags takes this PC's auto settings (rank 4, sequence 512 on the review VM), which is Stella working as designed. The help never mentions the per-PC picking.
Fix: reword those two help lines to "default: picked for this PC (see stella pc-info)", or print the actual auto values in the help at build time.
Done when: the help and the created record agree.
Purpose: training settings stay auto-picked per PC; only the words about them become true.

## S41 (P3): Three refusal messages for the same missing adapter use three different wordings
Covers: CLI-F9.
Status: DONE in v0.43.0.
Problem: probe, export-gguf and export-adapter each refuse a missing adapter in a different sentence (one capitalised with a next step in words, one lower case with a command in brackets, one in between). This is the N47 wording parity area; the parity does not hold across these three.
Fix: one shared sentence for the missing-adapter state, with the command to run, used by all three commands.
Done when: the three commands refuse with the same sentence.
Purpose: wording only; every command keeps its own work.

## S42 (P3): prune-checkpoints reports 0 checkpoints and 2 folders left alone in the same breath
Covers: CLI-F10.
Status: DONE in v0.43.0.
Problem: with two unfinished checkpoint folders present and no finished checkpoints, the output says "has 0 checkpoints; keeping 1 deletes nothing" and then "Left 2 recent unfinished checkpoint folders alone". Both lines are true and the protection is correct, but together they read as a contradiction, and neither says how much is on disk or when the protection ends.
Fix: one combined line, for example "No finished checkpoints to prune. 2 unfinished checkpoint folders were left alone because they may still be saving." Behaviour, including the protection, stays.
Done when: the same state produces one readable report.
Purpose: the cautious protection of a live save stays; only its report becomes readable.

## S43 (P3): bridge --json drops the guidance the plain answer gives
Covers: CLI-F11.
Status: DONE in v0.43.0.
Problem: for an unknown tag, the plain bridge answer gives its most useful guidance (find the model, then the update-profile command), but the JSON document's hint field is null in exactly that case.
Fix: fill hint with the same guidance text the plain path prints when suggestions are empty.
Done when: the JSON and plain answers for an unknown tag carry the same next step.
Purpose: bridge keeps answering for every tag; the JSON answer becomes as complete as the plain one.

## S44 (P3): chat --model never checks the tag before the first message
Covers: CLI-F12.
Status: DONE in v0.43.0.
Problem: with no --model, chat checks Ollama and fails in plain words; with an explicit bogus --model, no check happens before the loop starts, so a typo surfaces later as a model error mid-conversation.
Fix: when --model is given for the Ollama provider, check the tag against the installed list once at startup and refuse in the same plain words the no-model path uses. Cloud provider paths are untouched.
Done when: a bogus tag is refused at the door and a real tag starts chat as before.
Purpose: chat keeps every provider and the ask-which-model flow; one startup check is added, nothing taken away.

## S45 (P3): The train command names the wrong missing thing when the profile does not exist
Covers: TE-F6.
Status: DONE in v0.43.0.
Problem: train ghost goodproj --dry-run answers "no project named 'goodproj' in profile 'ghost'" when the profile itself does not exist; cmd_train resolves the project (cli.py:1543-1546) before anything checks the profile. With --dataset passed, the same ghost profile is reported correctly, so the answer depends on the flags used.
Fix: look up the profile first in cmd_train, so a missing profile says so, matching the T88 fix already made for the projects list.
Done when: both flag forms name the missing profile.
Purpose: corrects an error message only; no command behaviour changes.

## S46 (P3): A dry run that says the run will not fit still exits 0
Covers: TE-F7.
Status: DONE in v0.43.0.
Problem: exercised: a dry run printed "will not fit" and "This run will not fit right now" and exited 0. The JSON form carries fits: false, but a script or a tired user reading only the exit code can proceed straight into the real run.
Fix: keep printing the full estimate, but exit 1 when fits is false in the plain text form as well (matching how the damaged-dataset dry run already exits 1), or print one explicit closing line stating the run would be refused as it stands. The first option is simpler.
Done when: a not-fit dry run's exit code matches its own verdict.
Purpose: the dry run still trains nothing and reports the same numbers; only its success signal stops claiming a fit that is not there.

## S47 (P3): The hub lookup reports a slow Hugging Face as unreachable
Covers: GX-F9.
Status: DONE in v0.43.0.
Problem: in one live session of six lookups, two ended "offline" after about 30 seconds while the Hub was plainly reachable throughout (hub_lookup.py:85 caps each request at 10 s; the 30 s total budget turns a slow rung into an offline verdict). The user is told to check a connection that is fine.
Fix: when the budget runs out mid-search after at least one successful Hub response, report a "took too long" state with its own plain words (slow connection, try again) instead of the offline words.
Done when: the slow case produces the slow wording, and a genuinely unreachable Hub still produces the offline wording.
Purpose: the lookup keeps its honest failure states; the slow case stops being mislabelled as a dead connection.

## S48 (P3): write_modelfile does not guard system or template text against triple quotes (latent)
Covers: GX-F10.
Status: DONE in v0.43.0.
Problem: gguf.py:790 writes TEMPLATE and SYSTEM values inside triple quotes with no escaping or rejection. A probe value containing triple quotes broke out of its block and produced a second FROM line. No current caller passes user text into these fields (both callers use the empty defaults), so this is latent, not live.
Fix: refuse or escape a system or template containing triple quotes in write_modelfile, with a plain StellaError naming the problem.
Done when: the probe value is refused in plain words and ordinary exports are byte-identical.
Purpose: the GGUF export keeps its exact function; its Modelfile writer stops being a trap for the next feature that uses it.

## S49 (P3): In the strengths merge, a newer result with no timestamp never replaces an older timestamped one
Covers: PP-F4.
Status: DONE in v0.43.0.
Problem: strengths_from_cards (report_cards.py:574-585) replaces a merged entry only when the new entry's stamp is not None and newer, so an unstamped newer result can never win. Probe: an old card (coding 95, timestamped) beat a newer card (coding 10, no timestamp) while the source line printed the newer card's date next to the older card's verdict. The same rule sits in the list-shape merge (lines 285-295).
Fix: when stamps cannot decide, fall back to the card order list_report_cards already computed (newest first): the first card in that order carrying a template wins it, and the source line names the card the winning evidence came from. Timestamps break the decision only when both entries have one.
Done when: the probe shows the newer card's verdict with its own date, and the N4 merge across a run is unchanged.
Purpose: the whole-run merge stays as designed; "newest" means the newest card Stella itself ranked first.

## S50 (P3): A real OST speed result file is listed as a file Stella does not read
Covers: PP-F6.
Status: DONE in v0.43.0.
Problem: a genuine OST speed result (template_score null, because speed runs carry no grade) parses as no card (report_cards.py:147-162), so attaching a whole OST run leaves the speed file listed as kind other with "Stored here. Stella does not read it.", the same words used for a random text file. Speed is deliberately never a strength; the label is the problem.
Fix: recognise an OST-shaped file whose only template is ungraded as an OST card with its own plain line, for example "An OST speed test. Speed is not graded as a strength." It still contributes nothing to strengths.
Done when: attaching a full real OST run lists every file truthfully, speed included.
Purpose: cards still inform strengths only through graded tests; the list simply tells the truth about what the file is.

## S51 (P3): A profile made from a Hugging Face repo never gets strengths or a derived role
Covers: PP-F7.
Status: DONE in v0.43.0.
Problem: role derivation reads only ollama_tag (model.py:845-846) and the window's strengths lookup reads only the tag (gui.py:2407-2408), so a repo profile for a model Stella knows well (base_ref LiquidAI/LFM3-1.7B) stores no role and shows "Not measured yet.", while its tag-named twin shows the full record. The governing-seat warning logic that keys off the derived role never engages for it either.
Fix: when the tag is empty, run the same strengths and role lookup against base_ref, mapping a repo id to its table entry through the bridge and slug knowledge Stella already keeps.
Done when: the repo profile shows the same Good at / Not good at lines and derived role as the tag profile for the same base model.
Purpose: a profile is one base model however it was named; the evidence and the table do not change, the repo-named profile just reaches the same record.

## S52 (P3): A freshly cloned project contains a notes backup for notes nobody wrote
Covers: PP-F8.
Status: DONE in v0.43.0.
Problem: clone_project finishes by calling write_notes (model.py:1532-1537), which rotates the starter notes.md that create_project just wrote into notes.md.1. Every clone is born with a backup of an auto-generated header, implying an edit history it does not have.
Fix: write the clone's notes without the rotation (write the file directly, or skip the starter notes when a clone write is about to replace them).
Done when: a fresh clone's folder holds notes.md and no notes.md.1, and real note edits still rotate as before.
Purpose: the clone's notes and the one-backup safety rule for real edits both stay; only the meaningless first backup goes.

## S53 (P3): Profile rows end with a bare question mark that nothing on screen explains
Covers: GUI-F5.
Status: DONE in v0.43.0.
Problem: when Ollama is down, every profile row ends with " ?" (gui.py:254-260, applied at 6179). The meaning (the tag cannot be checked) exists only in the tooltip. For this user Ollama is closed most of the time, so the mystery mark is the normal state.
Fix: spell it in words on the row, the way neighbouring states already do: for example "(not checked: Ollama is off)". Same check, same states.
Done when: no bare symbol state remains on profile rows.
Purpose: the tag health check and all four states stay; only the down state gets words instead of a symbol.

## S54 (P3): The session header shows the dataset as a full file path
Covers: GUI-F6.
Status: DONE in v0.43.0.
Problem: the main screen's session header prints the raw stored dataset reference, a long machine path (gui.py:6797-6802), while the tree row for the same project shows just the file name.
Fix: show the file name in the header; the full path stays in the tooltip and in the project window, where it can be edited.
Done when: the header shows the short name the tree already uses.
Purpose: the dataset, its storage and its editing are untouched; only the header shows the short form.

## S55 (P3): The Settings window opens with every section already unfolded
Covers: GUI-F7.
Status: DONE in v0.44.0.
Problem: on open, all five Settings sections are expanded (gui.py:3490-3594; screenshots 14 and 15), making one long scroll with three sets of key fields on first view. The collapsible sections exist but do no work.
Fix: open Settings with the sections collapsed except the first, like a contents list; each section still opens with one click and keeps everything inside it.
Done when: Settings opens as a short list of five topics.
Purpose: every setting stays in the same window in the same section; only the starting fold state changes.

## S56 (P3): Epoch is shown on the main screen and never explained
Covers: GUI-F8.
Status: DONE in v0.44.0.
Problem: the How it is going card shows "Epoch: not started" (gui.py:5747, updated at 7676). The design brief names the live stats the user watches: loss, speed, RAM, progress. Epoch is a fifth word with no label, tooltip or help line saying what one is.
Fix: either drop the epoch readout, or rename it in plain words with its total, for example "Round 2 of 5 through your examples".
Done when: the card carries no unexplained word.
Purpose: training and its progress reporting stay; only one unexplained word is removed or explained.

## S57 (P3): First run shows list controls for a list that does not exist yet
Covers: GUI-F11.
Status: DONE in v0.44.0.
Problem: with zero profiles, the left pane still shows the Filter profiles box, the All roles picker and the Name sort picker above an empty list (screenshot 01), and the bottom line repeats what the First steps panel already says.
Fix: hide the filter and sort row until at least two profiles exist, and let it appear on its own when the second profile is created.
Done when: the first-run screen shows only what can be used, and the controls appear with the second profile.
Purpose: filtering and sorting stay fully available for every list that can use them; they stop taking space on an empty first-run screen.

## S58 (P3): The guide and README state things the product does not do
Covers: GUI-F9, GUI-F10, SP-F4.
Status: DONE in v0.44.0.
Problem: three text defects in the teaching surfaces. (a) The How to Use Bridge and Training topics mention using the command line (howto.py:134, 366), a path that does not exist for the no-terminal user the guide serves. (b) The guide states "This PC has 8 GB" as a fact about the reader's PC (howto.py:102, 222); Stella measures the machine everywhere else, and on any other PC the number is wrong. (c) How to Use and the README say the probe runs 18 prompts by default (howto.py, README.md:564-565), but utility, vision and all-rounder profiles run their own 12-prompt sets; 18 is only the fallback for a role with no set of its own.
Fix: delete the command line sentences from the guide topics (the flows are fully covered by the window steps in the same topics); make the memory wording number-free or fill in the measured number when the topic is shown; state the probe counts by role (24 governing, 12 utility/vision/all-rounder, 18 fallback) in both texts.
Done when: every claim in the two named topics and the probe count lines matches the shipped behaviour.
Purpose: docs only; the features, the fit check and the probe sets themselves are untouched. The CLI itself is untouched; only the guide stops pointing at it.

## S59 (P3): A slow Ollama is reported as not answering
Covers: CH-F7.
Status: DONE in v0.44.0.
Problem: ollama.py's chat paths turn every URLError, OSError and TimeoutError into "Ollama is not answering. Start Ollama and try again." Proven live: against a running but loaded Ollama, list_models answered in the same process while the first chat call timed out at 120 s and produced that message. The user is told to start a program that is already running.
Fix: separate the timeout case from the connection case, for example: "Ollama is running but did not answer in time. The model may still be loading, or the PC is busy. Try again, or pick a smaller model."
Done when: a timeout produces the slow wording and a dead server still produces the not-answering wording.
Purpose: same failure, same next steps; the words stop sending the user to restart a healthy program. (Same family as S47, different subsystem.)

## S60 (P3): Plan approval wording misfires at the edges both ways
Covers: CH-F8.
Status: DONE in v0.44.0.
Problem: _is_approval accepts any message starting with "yes " that has no negation word, so "yes tell me how the plan works first" approves and runs the whole plan. PLAN_APPROVALS is exact-match, so "sure thing" is not an approval and the pending plan silently drops. "ok later" is classified as a refusal ("Okay, I will not do that") when the user asked to defer. The named N10 cases all behave; the edges do not.
Fix: for a pending plan, treat a message that is a question as neither approval nor refusal: keep the plan and answer the question, saying the plan is still waiting. Add common approval phrasings ("sure thing", "sounds good") to the exact-match set.
Done when: the three probes above behave as the user meant, and the N10 cases still pass.
Purpose: the plan-first gate stays; it reads the user's sentence the way the user meant it.

## S61 (P3): The chat-model picker cannot offer models beyond the curated lists
Covers: CH-F9.
Status: DONE in v0.44.0.
Problem: the provider layer accepts any model name, but the picker data is exactly the curated lists and Settings has a free-text model field only for Custom. When a provider ships a new model, window users wait for a Stella release to use it for chat, although the call code would accept the name today. The CLI can already pass any name.
Fix: add an "Other model name..." entry per keyed provider in the picker, backed by a small text field, stored the same way the Custom model name is.
Done when: a window user can pick a non-curated Groq or Gemini model for chat and it is used for the conversation.
Purpose: the curated list stays the default guidance; the picker stops being a ceiling the provider layer never imposed.

## S62 (P3): The install receipt tells the user to send it to Arlo
Covers: IN-F4.
Status: DONE in v0.44.0.
Problem: every install receipt carries "Send this file to Arlo when an install breaks" (stella/install.py:220-221). Nothing in the README or the guide introduces an Arlo, gives a contact, or explains who that is. It is an internal development name in a live user-facing instruction, at the exact moment an install is broken.
Fix: change the receipt header to plain words with no name, for example "Send this file to whoever is helping you with the install", or drop the send instruction and keep the factual description of what the file records.
Done when: no receipt names a person the product never introduces.
Purpose: the receipt keeps every version, path and timestamp it records today; only the impossible instruction changes.

## S63 (P3): The broken-venv install error tells a no-terminal user to fix it with rm -rf
Covers: IN-F9.
Status: DONE in v0.44.0.
Problem: when .venv exists but is not a working environment, install.sh:86-90 says "remove it (rm -rf $DIR/.venv), then double-click Install Stella again". Deleting a folder is a file-manager action the user can do by clicking; the message gives only the terminal form, with a long spaced path to type exactly.
Fix: name the file-manager step first (open the Stella folder, show hidden files if needed, delete the .venv folder inside it), with the rm form second for terminal users.
Done when: the error's first instruction is one the user can do by clicking.
Purpose: the same folder is removed and the same reinstall follows; only the instruction matches how the user works.

## S64 (P3): Install can leave a broken desktop icon behind, and claims the desktop icon works before the trust step is checked
Covers: IN-F6, IN-F7.
Status: DONE in v0.44.0.
Problem: (a) If rewriting the desktop training icon's Exec fails, install.sh:258-275 warns but leaves the copy in place; the unrewritten copy cannot run (the %k problem the code's own comment describes), so a broken icon sits on the desktop. (b) The main desktop icon's success claim is set when the copy lands (install.sh:234-241), while the gio trust call that makes double-clicking work on Cinnamon/Nemo is allowed to fail silently, so the message can promise a working desktop icon that refuses as untrusted. (The gio failure itself in this VM is a filesystem quirk; the untied claim is the finding.)
Fix: on rewrite failure, delete the desktop copy the same run just created and keep the warning (matching the installer's own rule for the main launcher). Set the desktop success claim only when the copy landed and, where gio exists, the trust call succeeded; otherwise print the plainer line (open Stella from the app menu; the desktop copy may ask you to allow launching). Same treatment for the training icon block.
Done when: a failed rewrite leaves no icon behind, and the success message only claims a desktop icon that was actually trusted.
Purpose: install writes the same files; only the leftover and the claim become honest.

## S65 (P3): A damaged probe result crashes probe-results, and informational results print a misleading 0/0
Covers: SP-F3.
Status: DONE in v0.44.0.
Problem: a result file with a non-numeric rate ("rate": "0.0") made probe-results print the counts line then fail with the raw error "unsupported operand type(s) for -: 'float' and 'str'" (the subtraction in probe_gate validates totals but never the rates). An informational result whose after side has no total printed "Refusals: 0/12 before, 0/0 after (change +0%)" and exited 0, because cmd_probe_results only calls probe_gate for gate-mode results.
Fix: validate the rates as finite numbers in the same place the totals are validated, failing closed with the existing incomplete-result wording; and run the same completeness check for informational results in probe-results (report only, no verdict), so a missing total is named instead of printed as 0/0.
Done when: both probes produce the plain incomplete-result wording and no raw error.
Purpose: the probe and its saved evidence stay exactly as capable; only the reporting of damaged evidence becomes honest and plain.

## S66 (P3): An interrupted sleep cycle is invisible: resume ignores --dream silently and sleep-status never mentions it
Covers: SP-F5, SP-F6.
Status: DONE in v0.44.0.
Problem: a cycle stopped at the dependency gate leaves its rows and input file on disk and the next run resumes it, but (a) passing --dream on the resume is silently ignored, because the dream block exists only in the fresh-cycle branch (sleep.py, sleep_project resume branch), and (b) sleep-status prints "No sleep cycles yet" and never mentions the waiting cycle, because sleep_status (from sleep.py:1228) never calls the unfinished-cycle finder that sleep_project uses.
Fix: on a resume where --dream was passed but the saved cycle has no dreamed rows, print one plain line saying the cycle finishes as it started and how to start over with dreaming; and have sleep_status report an unfinished cycle when one exists (cycle number, row count, "interrupted, run sleep to resume"), printed by the CLI.
Done when: both probes surface the waiting cycle and the dream choice honestly.
Purpose: status and resume reporting only; sleep's resume behaviour and dreaming are unchanged.

## S67 (P3): The replay check silently changes its before baseline when the previous cycle is gone
Covers: SP-F7.
Status: DONE in v0.44.0.
Problem: the previous adapter is looked up only at cycle N-1 (sleep.py, sleep_project replay section). If that cycle was deleted or pruned (both normal, offered actions), the check measures "before" on the bare base model instead of the last surviving sleep adapter, and the cycle report never records which baseline produced old_loss_before. Two reports with the same numbers can be measuring different baselines.
Fix: fall back to the newest surviving earlier cycle's adapter when the immediate predecessor is missing, and record the baseline used (for example prev_adapter: "cycle-2" or "base") in the cycle report and the replay line.
Done when: after deleting a middle cycle, the next cycle's replay verdict names its baseline and uses the newest surviving adapter.
Purpose: the replay check keeps guarding against forgetting, and its verdict becomes readable; nothing is removed.

## S68 (P3): The dreaming-skipped message leaks a raw library error
Covers: SP-F8.
Status: DONE in v0.44.0.
Problem: dream_rows builds its skip reason with the raw exception text, producing "Ollama unreachable (<urlopen error [Errno 111] Connection refused>). Dreaming skipped", printed by the CLI and saved into the cycle report. The README promises dreaming is "skipped with a plain message" when Ollama is down.
Fix: map the common failures to plain words (connection refused: "Ollama is not answering on this PC"; timeouts and silence keep their existing plain phrasing) and keep the raw error for the debug log only.
Done when: the dead-address probe produces a plain-words skip reason in the terminal and in the saved report.
Purpose: dreaming works exactly as before; only the wording of its skip message matches what the docs promise.

## S69 (P3): The shipped docs folder is mostly internal audit history, and the README status log reads out of order
Covers: SP-F9.
Status: DONE in v0.44.0.
Problem: docs/ in the shipped tree holds 32 files, of which two are product documents (FORMAT.md, and a dated internal design brief). The other 30 are internal working papers from November: audit reports, review documents and task lists, including old verdicts about defects long fixed, with no signpost to FORMAT.md or the built-in How to Use. Companion point: the README Status log prints the v0.39.0 entry before v0.38.0, so the version history reads out of order at the current release.
Fix: ship only FORMAT.md (and any genuinely user-facing doc) in the release tree's docs/ folder; keep the audit and task-list files in the repo's history, out of the zip. Swap the two README Status entries into version order while there.
Done when: the shipped zip's docs/ holds only product documents, and the README status log reads newest-first in order.
Purpose: no product function changes; the docs that teach the real product (FORMAT.md, How to Use, README, CHANGELOG) stay and become findable.

## S70 (P3): The pytest timeout is very loose and CI has no job-level backstop
Covers: TS-F6.
Status: DONE in v0.44.0.
Problem: pytest.ini sets timeout = 300 (about 25 times the slowest legitimate test measured at v0.29.0), its own comment promises a re-measurement that is not recorded since, and no test checks the timeout against a measured slowest test. A hang inside a C-level Qt call may not be interruptible by the signal method, and ci.yml sets no timeout-minutes, so the backstop is GitHub's 6 hour default.
Fix: re-measure the slowest legitimate tests on a full-stack run, record the number in pytest.ini as the comment promises, consider a tighter per-test timeout with the measured margin, and set an explicit timeout-minutes on the CI jobs (for example 60).
Done when: the ini carries a current measured basis and a hung CI job fails within the stated bound.
Purpose: changes only how fast a hung run reports; no test, assertion or product behaviour changes.

## S71 (P3): There is no coverage measurement anywhere, and the obvious measurement is blind to subprocess tests
Covers: TS-F7.
Status: DONE in v0.44.0.
Problem: nothing in the shipped tooling (ci.yml, run_tests.sh, pytest.ini, requirements) measures coverage. When this review measured it, the two most subprocess-tested modules (cli.py, install.py) looked like the worst-covered in the product while being among the most tested in behaviour, so no trustworthy number exists with the current setup, and thin spots stay invisible between audits.
Fix: add a coverage run to CI with subprocess coverage enabled, publish the per-module report as a CI artefact, and only consider a gate after one release of watching the honest numbers. Report first, gate later.
Done when: CI publishes a per-module coverage report that counts subprocess tests truthfully.
Purpose: measurement only; it deletes, loosens and changes nothing in the suite or the product.

## S72 (P3): Two version test files kept an old, weaker window fixture
Covers: TS-F8.
Status: DONE in v0.44.0.
Problem: test_v25.py:32-41 and test_v26.py:42-51 define a window fixture whose whole teardown is win.close(), with no startup model-list settle and no worker wait, while their docstrings say "the same fixture test_gui.py uses". The shared fixture carries both fixes (R17 settle, R74 teardown wait) because a bare close can be ignored while a job runs and leak a worker into the next test. Exposure today is small (1 and 3 tests, none starts a job); it is an isolation hazard waiting for the first job-starting test in those files, plus a docstring that misdescribes the fixture.
Fix: bring the v25 and v26 fixtures up to the shared pattern (or import the shared fixture), and correct the docstrings either way.
Done when: both files use the shared settle and teardown behaviour and their docstrings tell the truth.
Purpose: changes test isolation only; the tests themselves and what they assert stay the same.

## Coverage map

Every finding from the nine audits, and the one task that covers it.
Findings folded into a sibling task are marked (folded).

Training engine (audit 01):
TE-F1 -> S5. TE-F2 -> S6. TE-F3 -> S12. TE-F4 -> S5 (folded).
TE-F5 -> S34. TE-F6 -> S45. TE-F7 -> S46.

GGUF, requant, distill, bridge, hub lookup (audit 02):
GX-F1 -> S4. GX-F2 -> S10. GX-F3 -> S21. GX-F4 -> S9. GX-F5 -> S11.
GX-F6 -> S22. GX-F7 -> S23. GX-F8 -> S24. GX-F9 -> S47. GX-F10 -> S48.

Profiles, projects, report cards, strengths (audit 03):
PP-F1 -> S3. PP-F2 -> S25. PP-F3 -> S26. PP-F4 -> S49.
PP-F5 -> S3 (folded). PP-F6 -> S50. PP-F7 -> S51. PP-F8 -> S52.

GUI (audit 04):
GUI-F1 -> S16. GUI-F2 -> S17. GUI-F3 -> S15. GUI-F4 -> S14.
GUI-F5 -> S53. GUI-F6 -> S54. GUI-F7 -> S55. GUI-F8 -> S56.
GUI-F9 -> S58 (folded). GUI-F10 -> S58 (folded). GUI-F11 -> S57.

Chat agent and providers (audit 05):
CH-F1 -> S2. CH-F2 -> S18 (folded pair). CH-F3 -> S18 (folded pair).
CH-F4 -> S19 (folded pair). CH-F5 -> S20. CH-F6 -> S19 (folded pair).
CH-F7 -> S59. CH-F8 -> S60. CH-F9 -> S61.

CLI (audit 06):
CLI-F1 -> S27. CLI-F2 -> S28. CLI-F3 -> S29. CLI-F4 -> S13.
CLI-F5 -> S39. CLI-F6 -> S38. CLI-F7 -> S40. CLI-F8 -> S30 (folded).
CLI-F9 -> S41. CLI-F10 -> S42. CLI-F11 -> S43. CLI-F12 -> S44.

Installer, doctor, uninstall (audit 07):
IN-F1 -> S30 (folded). IN-F2 -> S31. IN-F3 -> S32. IN-F4 -> S62.
IN-F5 -> S31 (folded). IN-F6 -> S64 (folded pair). IN-F7 -> S64 (folded pair).
IN-F8 -> S30 (folded). IN-F9 -> S63.

Sleep, probe, docs, How to Use (audit 08):
SP-F1 -> S1. SP-F2 -> S33. SP-F3 -> S65. SP-F4 -> S58 (folded).
SP-F5 -> S66 (folded pair). SP-F6 -> S66 (folded pair). SP-F7 -> S67.
SP-F8 -> S68. SP-F9 -> S69.

Test suite health (audit 09):
TS-F1 -> S8. TS-F2 -> S7. TS-F3 -> S35. TS-F4 -> S36. TS-F5 -> S37.
TS-F6 -> S70. TS-F7 -> S71. TS-F8 -> S72.

Totals: 83 findings in, 72 tasks out (11 findings folded into a sibling
task fixing the same defect), 0 findings dropped, 0 findings rejected
as tasks. Proposals rejected under the purpose constraint (33 across
the nine audits) are not findings and are listed in the report.
