#!/bin/sh
# Ground Control setup for Linux (X11). Run from this folder:  sh setup.sh
# Checks what the system needs, makes .venv, installs the Python packages and prints the command that adds it to
# Claude Code. It never uses sudo: missing system packages are listed for you to install.
set -eu
cd "$(dirname "$0")"
root=$(pwd)
missing=""
need() { command -v "$1" >/dev/null 2>&1 || missing="$missing $2"; }
need python3 python3
need xdotool xdotool
need xclip xclip
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null || { echo "Python 3.11 or newer is needed."; exit 1; }
python3 -c 'import ensurepip, venv' 2>/dev/null || missing="$missing python3-venv"
python3 -c 'import tkinter' 2>/dev/null || missing="$missing python3-tk"
python3 -c 'import gi; gi.require_version("Atspi", "2.0"); from gi.repository import Atspi' 2>/dev/null \
  || missing="$missing python3-gi gir1.2-atspi-2.0 at-spi2-core"
if [ -n "$missing" ]; then
  echo "Install these first (names are for Ubuntu, Debian and Mint), then run setup.sh again:"
  echo "  sudo apt install$missing"
  exit 1
fi
command -v tesseract >/dev/null 2>&1 || echo "Optional, to read text inside pictures:  sudo apt install tesseract-ocr"
[ -d .venv ] || python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -q -r server/requirements-linux.txt
problem=$(cd server && ../.venv/bin/python -c 'import guard; print(guard.native.problem() or "")')
if [ -n "$problem" ]; then
  echo "Installed, but it cannot work in this session: $problem"
fi
screens=$(cd server && ../.venv/bin/python -c 'import guard; print(len(guard.monitors()))' 2>/dev/null || echo "?")
echo "Packages ok. Screens: $screens"
if [ "$screens" != "1" ]; then
  echo "With more than one screen, choose the work screen: add  -e LOCAL_SCREEN_MONITOR=left  (or right, primary, 1, 2)"
  echo "before the -- in the next command."
fi
echo "Add it to Claude Code:"
echo "  claude mcp add ground-control -s user -- \"$root/.venv/bin/python\" \"$root/server/launch.py\""
