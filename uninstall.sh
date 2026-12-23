#!/usr/bin/env bash
# STELLA uninstaller — run: bash uninstall.sh
# Removes the launcher, desktop copy, `stella` command, menu icons,
# venv, and install receipt. Your Stella data in ~/.stella is KEPT
# unless you ask to remove it (never deleted silently).
#
#   bash uninstall.sh              ask about ~/.stella, then remove
#   bash uninstall.sh --yes        remove, keep ~/.stella, no questions
#   bash uninstall.sh --remove-data remove everything including ~/.stella
#
# Run it with bash, never sh: it uses set -euo pipefail.
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
# Resolve symlinks, so uninstalling through a link still finds this folder.
SOURCE="${BASH_SOURCE[0]}"
while [ -L "$SOURCE" ]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
  SOURCE="$(readlink "$SOURCE")"
  [[ "$SOURCE" != /* ]] && SOURCE="$DIR/$SOURCE"
done
DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
cd "$DIR"

REMOVE_DATA=0
YES=0
for arg in "$@"; do
  case "$arg" in
    --yes) YES=1 ;;
    --remove-data) REMOVE_DATA=1 ;;
    --help|-h)
      echo "usage: double-click Uninstall Stella in this folder, or run: bash uninstall.sh [--yes] [--remove-data]"
      echo "  --yes          remove Stella, keep your data in ~/.stella"
      echo "  --remove-data  remove Stella and your data in ~/.stella"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg (try bash uninstall.sh --help)" >&2
      exit 1
      ;;
  esac
done

# Ask about the data BEFORE removing anything, so stopping here
# leaves the install intact. Default is No: data is never deleted
# silently, and a non-interactive run (piped stdin) keeps it.
if [ "$YES" -eq 0 ] && [ "$REMOVE_DATA" -eq 0 ]; then
  printf "Remove your Stella data in %s too? [y/N] " "$HOME/.stella"
  read -r answer || answer=""
  case "$answer" in
    y|Y|yes|YES) REMOVE_DATA=1 ;;
  esac
fi

echo "Removing Stella ..."

# R59: only remove launch artifacts that point at THIS install.
# After an upgrade, the launcher, desktop icon, and command point
# at the NEW folder — an old folder's uninstall must leave them
# alone. A launcher belongs to this install when its Exec line
# names this folder's run.sh ("$DIR/run.sh" as a fixed string, so
# a neighbouring folder like "$DIR-2" never matches); the command
# belongs to it when the symlink resolves to this folder's
# stella-cli. Anything else is left alone, with a line saying so.
# The third argument overrides the marker (the desktop training
# icon names install_training_launcher.py, not run.sh).
remove_launcher_if_ours() { # $1 = file, $2 = plain name, $3 = marker (default $DIR/run.sh)
  local file="$1" name="$2" marker="${3:-$DIR/run.sh}" other=""
  [ -e "$file" ] || return 0
  if grep -Fq "$marker" "$file" 2>/dev/null; then
    rm -f "$file"
  elif [ "$marker" = "$DIR/run.sh" ]; then
    other="$(grep '^Exec=' "$file" 2>/dev/null | head -n 1 | sed 's/^Exec="//; s|/run.sh".*$||; s|/run.sh$||')"
    if [ -n "$other" ]; then
      echo "The $name points at another install ($other), so it was left alone."
    else
      echo "The $name does not point at this install, so it was left alone."
    fi
  else
    echo "The $name does not point at this install, so it was left alone."
  fi
}
# The real desktop folder (R119): `xdg-user-dir DESKTOP` names a
# localized desktop (~/Bureau, ~/Schreibtisch); ~/Desktop is the
# fallback when the tool is absent or answers nothing. Removal
# tries BOTH dirs: an icon installed on a localized desktop lives
# in the resolved dir, while an older install only ever used
# ~/Desktop — checking both leaves neither behind.
resolve_desktop_dir() {
  local dir=""
  if command -v xdg-user-dir >/dev/null 2>&1; then
    dir="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
  fi
  if [ -n "$dir" ]; then
    printf '%s' "$dir"
  else
    printf '%s' "$HOME/Desktop"
  fi
}
DESKTOP_DIR="$(resolve_desktop_dir)"
remove_launcher_if_ours "$HOME/.local/share/applications/stella.desktop" "menu launcher"
remove_launcher_if_ours "$DESKTOP_DIR/Stella.desktop" "desktop icon"
if [ "$DESKTOP_DIR" != "$HOME/Desktop" ]; then
  remove_launcher_if_ours "$HOME/Desktop/Stella.desktop" "desktop icon"
fi
# The desktop training icon (v0.27.0 form names this install's
# launcher by absolute path, so ownership is checkable; the
# v0.25.0 %k form names no install and is left alone — litter
# beats breaking another install's icon).
remove_launcher_if_ours "$DESKTOP_DIR/Install Stella Training.desktop" "desktop training icon" "$DIR/install_training_launcher.py"
if [ "$DESKTOP_DIR" != "$HOME/Desktop" ]; then
  remove_launcher_if_ours "$HOME/Desktop/Install Stella Training.desktop" "desktop training icon" "$DIR/install_training_launcher.py"
fi
if [ -e "$HOME/.local/bin/stella" ] || [ -L "$HOME/.local/bin/stella" ]; then
  link_target="$(readlink -f "$HOME/.local/bin/stella" 2>/dev/null || true)"
  if [ "$link_target" = "$DIR/stella-cli" ]; then
    rm -f "$HOME/.local/bin/stella"
  else
    echo "The stella command points at another install (${link_target:-unknown}), so it was left alone."
  fi
fi

# Menu icons (hicolor theme, T138). The shared remover also refreshes
# the icon cache when the tool is available. The manual loop is a
# REAL fallback (R115): it runs when there is no venv python AND
# when the python remover fails (a damaged venv used to swallow
# its failure with `|| true` and leave the icons behind). The
# python call itself stays silenced — a damaged venv's traceback
# is noise — but its exit code decides.
remove_hicolor_icons_manual() {
  for size in 16 22 24 32 48 64 128 256 512; do
    rm -f "$HOME/.local/share/icons/hicolor/${size}x${size}/apps/stella.png"
  done
  if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
  fi
}
if [ -x "$DIR/.venv/bin/python" ]; then
  if ! "$DIR/.venv/bin/python" -c "
import sys; sys.path.insert(0, '$DIR')
from stella import install as _i
from pathlib import Path as _P
_i.remove_hicolor_icons(_P.home())
" 2>/dev/null; then
    remove_hicolor_icons_manual
  fi
else
  remove_hicolor_icons_manual
fi

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
fi

rm -rf "$DIR/.venv"
rm -f "$DIR/.stella-install-receipt"

# Pip cache (R116): the training install downloads about 2 GB of
# wheels, and pip keeps them in ~/.cache/pip after the venv is
# gone. The cache is shared with anything else using pip, so this
# is an OFFER, never a silent delete - and a non-interactive run
# keeps it (default No, like the data prompt above; --yes asks
# nothing at all). The venv is already gone by here, so the
# removal is a plain rm of the cache dir, not `pip cache purge`.
# STELLA_UNINSTALL_PIP_CACHE_MIN_KB overrides the "worth asking
# about" threshold (tests use it); the default is 100 MB.
# v0.42.0 (S31): the pip cache is tracked like the wheel cache
# below (kept, removed, or none), so the closing lines name it
# and its size when kept, in every mode including --yes - a
# --yes uninstall used to keep it with no word at all.
PIP_CACHE_STATE="none"
PIP_CACHE_SIZE=""
if [ -d "$HOME/.cache/pip" ]; then
  PIP_CACHE_MIN_KB="${STELLA_UNINSTALL_PIP_CACHE_MIN_KB:-102400}"
  case "$PIP_CACHE_MIN_KB" in
    ''|*[!0-9]*) PIP_CACHE_MIN_KB="102400" ;;
  esac
  PIP_CACHE_KB="$(du -sk "$HOME/.cache/pip" 2>/dev/null | cut -f1)"
  case "$PIP_CACHE_KB" in
    ''|*[!0-9]*) PIP_CACHE_KB="0" ;;
  esac
  if [ "$PIP_CACHE_KB" -ge 1048576 ]; then
    PIP_CACHE_SIZE="about $((PIP_CACHE_KB / 1048576)) GB"
  else
    PIP_CACHE_SIZE="about $((PIP_CACHE_KB / 1024)) MB"
  fi
  PIP_CACHE_STATE="kept"
  if [ "$YES" -eq 0 ] && [ "$PIP_CACHE_KB" -ge "$PIP_CACHE_MIN_KB" ]; then
    printf "Stella's downloads left %s in the pip cache. Remove it? [y/N] " "$PIP_CACHE_SIZE"
    read -r pip_answer || pip_answer=""
    case "$pip_answer" in
      y|Y|yes|YES)
        rm -rf "$HOME/.cache/pip"
        echo "Removed the pip cache."
        PIP_CACHE_STATE="removed"
        ;;
    esac
  fi
fi

# Training wheel cache (v0.35.0): install-training.sh downloads
# the training wheels into ~/.cache/stella/wheels (about 2 GB),
# and that cache is Stella's own - not pip's, not the user's
# data. Same treatment as the pip cache above: an OFFER, never
# a silent delete, default No, only worth asking about over a
# size threshold. --yes asks nothing, so the cache is kept.
# STELLA_UNINSTALL_WHEEL_CACHE_MIN_KB overrides the threshold
# (tests use it); the default is 100 MB.
WHEEL_CACHE_STATE="none"
WHEEL_CACHE_SIZE=""
if [ -d "$HOME/.cache/stella/wheels" ]; then
  WHEEL_CACHE_MIN_KB="${STELLA_UNINSTALL_WHEEL_CACHE_MIN_KB:-102400}"
  case "$WHEEL_CACHE_MIN_KB" in
    ''|*[!0-9]*) WHEEL_CACHE_MIN_KB="102400" ;;
  esac
  WHEEL_CACHE_KB="$(du -sk "$HOME/.cache/stella/wheels" 2>/dev/null | cut -f1)"
  case "$WHEEL_CACHE_KB" in
    ''|*[!0-9]*) WHEEL_CACHE_KB="0" ;;
  esac
  if [ "$WHEEL_CACHE_KB" -ge 1048576 ]; then
    WHEEL_CACHE_SIZE="about $((WHEEL_CACHE_KB / 1048576)) GB"
  else
    WHEEL_CACHE_SIZE="about $((WHEEL_CACHE_KB / 1024)) MB"
  fi
  WHEEL_CACHE_STATE="kept"
  if [ "$YES" -eq 0 ] && [ "$WHEEL_CACHE_KB" -ge "$WHEEL_CACHE_MIN_KB" ]; then
    printf "Stella's training downloads left %s in its wheel cache. Remove it? [y/N] " "$WHEEL_CACHE_SIZE"
    read -r wheel_answer || wheel_answer=""
    case "$wheel_answer" in
      y|Y|yes|YES)
        rm -rf "$HOME/.cache/stella/wheels"
        echo "Removed the wheel cache."
        WHEEL_CACHE_STATE="removed"
        ;;
    esac
  fi
fi

# Hugging Face hub cache (v0.42.0, S31): the training weights
# Stella downloads live in ~/.cache/huggingface/hub (about
# 3.5 GB for the usual base). The wheel cache's treatment,
# exactly: measure it, offer removal with default No above a
# size threshold, and name it in the closing lines either way.
# The cache is shared with other tools, so it is never deleted
# silently - --yes asks nothing and keeps it, named below.
# STELLA_UNINSTALL_HF_CACHE_MIN_KB overrides the threshold
# (tests use it); the default is 100 MB.
HF_CACHE_STATE="none"
HF_CACHE_SIZE=""
if [ -d "$HOME/.cache/huggingface/hub" ]; then
  HF_CACHE_MIN_KB="${STELLA_UNINSTALL_HF_CACHE_MIN_KB:-102400}"
  case "$HF_CACHE_MIN_KB" in
    ''|*[!0-9]*) HF_CACHE_MIN_KB="102400" ;;
  esac
  HF_CACHE_KB="$(du -sk "$HOME/.cache/huggingface/hub" 2>/dev/null | cut -f1)"
  case "$HF_CACHE_KB" in
    ''|*[!0-9]*) HF_CACHE_KB="0" ;;
  esac
  if [ "$HF_CACHE_KB" -ge 1048576 ]; then
    HF_CACHE_SIZE="about $((HF_CACHE_KB / 1048576)) GB"
  else
    HF_CACHE_SIZE="about $((HF_CACHE_KB / 1024)) MB"
  fi
  HF_CACHE_STATE="kept"
  if [ "$YES" -eq 0 ] && [ "$HF_CACHE_KB" -ge "$HF_CACHE_MIN_KB" ]; then
    printf "Stella's training weights left %s in the Hugging Face cache. Remove it? [y/N] " "$HF_CACHE_SIZE"
    read -r hf_answer || hf_answer=""
    case "$hf_answer" in
      y|Y|yes|YES)
        rm -rf "$HOME/.cache/huggingface/hub"
        echo "Removed the Hugging Face cache."
        HF_CACHE_STATE="removed"
        ;;
    esac
  fi
fi

if [ "$REMOVE_DATA" -eq 1 ]; then
  rm -rf "$HOME/.stella"
  echo "Removed Stella and your Stella data in $HOME/.stella."
else
  echo "Removed Stella. Your data is still in $HOME/.stella."
fi
# The closing lines name the wheel cache either way, so they
# never claim removal is finished while 2 GB of it remains.
if [ "$WHEEL_CACHE_STATE" = "removed" ]; then
  echo "The training wheel cache in $HOME/.cache/stella/wheels was removed too."
elif [ "$WHEEL_CACHE_STATE" = "kept" ]; then
  echo "The training wheel cache in $HOME/.cache/stella/wheels ($WHEEL_CACHE_SIZE) is still on this PC. Delete that folder too if you want it gone."
else
  echo "There was no training wheel cache to remove."
fi
# v0.42.0 (S31): the pip cache and the Hugging Face cache are
# named the same way, in every mode including --yes, so the
# closing lines never read as if nothing else is left.
if [ "$PIP_CACHE_STATE" = "removed" ]; then
  echo "The pip cache in $HOME/.cache/pip was removed too."
elif [ "$PIP_CACHE_STATE" = "kept" ]; then
  echo "The pip cache in $HOME/.cache/pip ($PIP_CACHE_SIZE) is still on this PC. Delete that folder too if you want it gone."
else
  echo "There was no pip cache to remove."
fi
if [ "$HF_CACHE_STATE" = "removed" ]; then
  echo "The Hugging Face cache in $HOME/.cache/huggingface/hub was removed too."
elif [ "$HF_CACHE_STATE" = "kept" ]; then
  echo "The Hugging Face cache in $HOME/.cache/huggingface/hub ($HF_CACHE_SIZE) is still on this PC. Delete that folder too if you want it gone."
else
  echo "There was no Hugging Face cache to remove."
fi
echo "Delete the folder $DIR to finish removing it."
