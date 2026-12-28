#!/bin/bash
# Open the easiermode Setup window (install + tools + connect with one button) BEFORE anything is installed.
# Needs a desktop (a workstation, or on an HPC an Open OnDemand interactive desktop) and conda.
#   bash <repo>/scripts/setup_gui.sh
# It uses the Python of your conda base (it has Tkinter); nothing is installed by this line itself.
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
SELF="$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || echo "${BASH_SOURCE[0]}")"   # also macOS
REPO="$(cd "$(dirname "$SELF")/.." && pwd)"
PY=
# the easiermode env first (its Tk has smooth fonts), then the conda base Python
for base in "$(dirname "$(dirname "${CONDA_EXE:-/none/x/y}")")/envs/easiermode" "$HOME/miniforge3/envs/easiermode" \
            "$HOME/miniconda3/envs/easiermode" "$HOME/.conda/envs/easiermode" \
            "$(dirname "$(dirname "${CONDA_EXE:-/none/x/y}")")" "$(command -v conda >/dev/null 2>&1 && conda info --base 2>/dev/null)" \
            "$HOME/miniforge3" "$HOME/miniconda3" "$HOME/anaconda3" "$HOME/mambaforge"; do
  if [ -n "$base" ] && [ -x "$base/bin/python" ] && "$base/bin/python" -c 'import tkinter' 2>/dev/null; then
    PY="$base/bin/python"; break
  fi
done
if [ -z "$PY" ]; then
  if command -v python3 >/dev/null 2>&1 && python3 -c 'import tkinter' 2>/dev/null; then PY=python3
  else
    echo "No conda (or no Python with Tkinter) found. Install Miniforge first (USER_GUIDE.md 3a), or use the"
    echo "terminal instead: bash $REPO/scripts/easy_install.sh"
    exit 1
  fi
fi
exec env PYTHONNOUSERSITE=1 "$PY" "$REPO/easiermode/setup_gui.py"
