#!/usr/bin/env bash
# Run the Stella test suite. Run with: bash run_tests.sh
#
# The suite runs in Stella's own .venv, never in system Python:
# Mint's Python is externally managed, so pip installing pytest
# into it fails (T68). Run bash install.sh first on a bare checkout.
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

if [ ! -x "$DIR/.venv/bin/python" ]; then
  echo "Stella is not installed yet. Run bash install.sh first," >&2
  echo "then run bash run_tests.sh again." >&2
  exit 1
fi
PY="$DIR/.venv/bin/python"

# R128: pytest-timeout supplies the per-test timeout in pytest.ini —
# without the plugin the timeout would silently do nothing, so it is
# installed wherever pytest is (here and both CI jobs).
if ! "$PY" -m pytest --version >/dev/null 2>&1 || ! "$PY" -c "import pytest_timeout" 2>/dev/null; then
  echo "Installing pytest and pytest-timeout into the Stella venv for the test run..."
  "$PY" -m pip install --quiet --timeout 120 --retries 10 pytest pytest-timeout
fi

# The GUI tests need PySide6. The installed venv already has it; a
# venv without it gets it here, inside the venv (never system pip).
if ! "$PY" -c "import PySide6" 2>/dev/null; then
  echo "Installing PySide6-Essentials into the Stella venv for the GUI tests..."
  "$PY" -m pip install --quiet --timeout 120 --retries 10 PySide6-Essentials
fi

# Training tests need the training stack; without it they skip cleanly
# (pytest.importorskip), so a base install still goes green. Run
# bash install-training.sh first for the full suite.
#
# v0.40.0 (S7): the training-stack skip count is a verdict of its
# own, printed separately from the suite summary. A base run goes
# green while the real training loop, real probe runs, and sleep
# cycles are never exercised — the summary must say so plainly,
# with the count, instead of folding those skips into one number.
# The run's JUnit XML is parsed for the counts: a skipped test is
# a training-stack skip when its skip reason names the training
# stack or one of its packages (torch, peft, transformers, trl,
# datasets, accelerate, bitsandbytes) — the suite's own gate
# reason is "training stack not installed". When the training
# stack IS installed but training-stack tests still skipped,
# this script fails: a full run that silently skipped the core
# verb is not a pass.
RESULTS_XML="$(mktemp /tmp/stella-test-results.XXXXXX.xml)"
set +e
TMPDIR=/tmp QT_QPA_PLATFORM=offscreen "$PY" -m pytest tests/ -q \
  --junitxml="$RESULTS_XML"
SUITE_STATUS=$?
set -e
SUMMARY_STATUS=0
"$PY" - "$RESULTS_XML" <<'PYEOF' || SUMMARY_STATUS=$?
import sys
import xml.etree.ElementTree as ET

TRAINING_PACKAGES = (
    "training stack", "torch", "peft", "transformers", "trl",
    "datasets", "accelerate", "bitsandbytes",
)

tree = ET.parse(sys.argv[1])
passed = failed = skipped = errors = 0
training_skipped = 0
for case in tree.getroot().iter("testcase"):
    if case.find("failure") is not None:
        failed += 1
    elif case.find("error") is not None:
        errors += 1
    elif case.find("skipped") is not None:
        skipped += 1
        skip = case.find("skipped")
        reason = ((skip.get("message") or "") + " " + (skip.text or "")).lower()
        if any(pkg in reason for pkg in TRAINING_PACKAGES):
            training_skipped += 1
    else:
        passed += 1
print(
    f"Suite totals: {passed} passed, {failed} failed, "
    f"{errors} errors, {skipped} skipped."
)
try:
    import torch  # noqa: F401
    stack_installed = True
except Exception:
    stack_installed = False
if training_skipped:
    print(
        f"Training-stack tests skipped and did not run: "
        f"{training_skipped} (of {skipped} skipped). These are "
        "the real training loop, real probe runs, and sleep and "
        "dream cycles with a real model."
    )
else:
    print("Training-stack tests skipped and did not run: 0.")
if stack_installed and training_skipped:
    print(
        "The training stack is installed, so its tests should "
        "have run. This run does not count as a full pass."
    )
    sys.exit(3)
if not stack_installed:
    print(
        "This was a BASE run: the training stack is not "
        "installed, so the training tests above did not run. "
        "Run bash install-training.sh and run this again for "
        "the full suite."
    )
PYEOF
rm -f "$RESULTS_XML"
if [ "$SUITE_STATUS" -ne 0 ]; then
  exit "$SUITE_STATUS"
fi
exit "$SUMMARY_STATUS"
