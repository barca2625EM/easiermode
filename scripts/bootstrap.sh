#!/bin/bash
# easiermode from nothing, in ONE command: get easiermode, then install it (conda if missing, env, tools, settings).
# Works from a pipe, so a new user needs nothing downloaded first:
#
#   curl -fsSL https://raw.githubusercontent.com/asav9/easiermode/main/scripts/bootstrap.sh | bash                    # dry-run
#   curl -fsSL https://raw.githubusercontent.com/asav9/easiermode/main/scripts/bootstrap.sh | bash -s -- --apply      # does it
#
# or, with the repo already here:  bash <repo>/scripts/bootstrap.sh [--apply] [options]
#
# Without --apply it only shows what it would do and changes nothing.
#
# Options:
#   --folder <folder>    where easiermode goes (default: ~/easiermode; about 40 GB free, the tools go inside it).
#                        An easiermode folder that exists (e.g. your lab's) is used as it is.
#   --gui                after cloning, open the Setup window (needs a desktop) instead of installing in the terminal
#   --repo-url <url>     clone from here (default: $EASIERMODE_REPO_URL, else https://github.com/asav9/easiermode.git)
#   --branch <name>      branch to clone (default: main)
#   --conda-dir <folder> where Miniforge (conda) is installed if conda is missing (default: ~/miniforge3)
#   --tools-root <folder> where the tools (about 35 GB) go (default: <folder>/tools)
#   --yes                do not ask: use the locations as given or the defaults
#
# With --apply in a terminal it first SHOWS the locations (easiermode, new conda, tools) and lets you change each,
# then asks once before anything is installed. Nothing is asked without a terminal (cron, CI): defaults are used.
#   Any other option (--tools <folder>, --site workstation|hpc, --no-missalignment, --no-install-conda, ...) is
#   passed on to scripts/easy_install.sh.
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
set -Eeuo pipefail

URL="${EASIERMODE_REPO_URL:-https://github.com/asav9/easiermode.git}"
BRANCH=main; FOLDER="$HOME/easiermode"; APPLY=0; GUI=0; PASS=(); YES=0
FOLDER_SET=0; CONDA_DIR="${MINIFORGE_DIR:-$HOME/miniforge3}"; CONDA_SET=0; TOOLS_ROOT=; TOOLS_SET=0
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --gui) GUI=1 ;;
    --folder) FOLDER="$2"; FOLDER_SET=1; shift ;;
    --conda-dir) CONDA_DIR="$2"; CONDA_SET=1; shift ;;
    --tools-root) TOOLS_ROOT="$2"; TOOLS_SET=1; shift ;;
    --yes|-y) YES=1 ;;
    --repo-url) URL="$2"; shift ;;
    --branch) BRANCH="$2"; shift ;;
    --tools) PASS+=("$1" "$2"); TOOLS_SET=1; shift ;;
    --site|--conda) PASS+=("$1" "$2"); shift ;;
    -h|--help) sed -n '2,28p' "$0"; exit 0 ;;
    *) PASS+=("$1") ;;
  esac
  shift
done
[ $APPLY = 1 ] && PASS+=(--apply)

# ---- confirm the locations (terminal only; the prompts read /dev/tty, so this also works with curl | bash)
TTY=0
{ [ -r /dev/tty ] && : </dev/tty; } 2>/dev/null && TTY=1
absdir() { local d="${1/#\~/$HOME}"; readlink -m "$d"; }
ask() {   # ask <var> <label> <default>: Enter keeps the default
  local reply=""
  printf '   %s\n   [%s] > ' "$2" "$3" >/dev/tty
  IFS= read -r reply </dev/tty || reply=""
  printf -v "$1" '%s' "$(absdir "${reply:-$3}")"
}
FOLDER="$(absdir "$FOLDER")"; CONDA_DIR="$(absdir "$CONDA_DIR")"
CONDA_FOUND=0
{ command -v conda >/dev/null 2>&1 || [ -n "${CONDA_EXE:-}" ] || [ -x "$CONDA_DIR/bin/conda" ]; } && CONDA_FOUND=1
if [ $APPLY = 1 ] && [ $YES = 0 ] && [ $TTY = 1 ]; then
  echo
  echo "== Where should things go? (press Enter to keep the shown folder, or type another one)"
  [ $FOLDER_SET = 0 ] && ask FOLDER "easiermode (the program; about 1 GB):" "$FOLDER"
  if [ $CONDA_FOUND = 0 ] && [ $CONDA_SET = 0 ]; then
    ask CONDA_DIR "conda was not found: Miniforge (conda) will be installed in (about 1 GB):" "$CONDA_DIR"
  fi
  if [ $TOOLS_SET = 0 ] && [ ! -f "$FOLDER/tools/VERSIONS.txt" ]; then
    ask TOOLS_ROOT "the tools (WarpTools, easymode, AreTomo3, ...; about 35 GB, on the HPC: storage the compute nodes see):" "${TOOLS_ROOT:-$FOLDER/tools}"
    TOOLS_SET=1
  fi
  echo
  echo "   easiermode : $FOLDER"
  [ $CONDA_FOUND = 0 ] && echo "   conda      : $CONDA_DIR   (new Miniforge)" || echo "   conda      : the one already on this machine"
  echo "   tools      : ${TOOLS_ROOT:-$FOLDER/tools}"
  printf '   Install here? [Y/n] ' >/dev/tty
  IFS= read -r go </dev/tty || go=n
  case "${go:-y}" in y|Y|yes|YES) ;; *) echo "Cancelled. Nothing was changed. Run it again to choose other folders."; exit 1 ;; esac
elif [ $APPLY = 1 ] && [ $YES = 0 ] && [ $TTY = 0 ]; then
  echo "   note   : no terminal to ask in: using the locations shown (use --folder / --conda-dir / --tools-root to change them)"
fi
[ $CONDA_FOUND = 0 ] && PASS+=(--miniforge-dir "$CONDA_DIR")
[ -n "$TOOLS_ROOT" ] && [ "$TOOLS_ROOT" != "$FOLDER/tools" ] && PASS+=(--tools-root "$(absdir "$TOOLS_ROOT")")

echo "== easiermode bootstrap"
echo "   mode   : $([ $APPLY = 1 ] && echo APPLY || echo 'dry-run (nothing is changed; add --apply to do it)')"
echo "   folder : $FOLDER"
echo "   source : $URL ($BRANCH)"
[ $CONDA_FOUND = 0 ] && echo "   conda  : not found; Miniforge would go into $CONDA_DIR"
echo "   tools  : ${TOOLS_ROOT:-$FOLDER/tools}"

if [ -f "$FOLDER/environment.yml" ] && [ -f "$FOLDER/scripts/easy_install.sh" ]; then
  echo "   get    : $FOLDER is an easiermode folder already; using it"
else
  if [ -e "$FOLDER" ] && { [ ! -d "$FOLDER" ] || [ -n "$(ls -A "$FOLDER" 2>/dev/null)" ]; }; then
    echo "STOP: $FOLDER exists, is not empty and is not an easiermode folder. Give a new folder with --folder."
    exit 1
  fi
  PARENT="$(dirname "$FOLDER")"
  while [ ! -d "$PARENT" ]; do PARENT="$(dirname "$PARENT")"; done
  [ -w "$PARENT" ] || { echo "STOP: cannot write in $PARENT"; exit 1; }
  if command -v git >/dev/null 2>&1; then HOW="git clone"
  elif command -v curl >/dev/null 2>&1 && command -v tar >/dev/null 2>&1; then HOW="download of the branch as .tar.gz (git is missing, so 'git pull' will not work later)"
  else echo "STOP: git (or curl and tar) is needed to get easiermode."; exit 1; fi
  echo "   get    : $HOW into $FOLDER, free disk there: $(df -BG --output=avail "$PARENT" | tail -1 | tr -d ' ') (needs about 40 GB)"
  if [ $APPLY = 0 ]; then
    echo "   then   : scripts/easy_install.sh: conda (if missing), easiermode env, tools (30-60 min), settings"
    echo
    echo "RESULT: dry-run. Nothing was changed. Run the same with --apply."
    exit 0
  fi
  mkdir -p "$(dirname "$FOLDER")"
  if command -v git >/dev/null 2>&1; then
    git clone --branch "$BRANCH" "$URL" "$FOLDER"
  else
    mkdir -p "$FOLDER"
    curl -fsSL "${URL%.git}/archive/refs/heads/$BRANCH.tar.gz" | tar -xz --strip-components=1 -C "$FOLDER"
  fi
fi

if [ $GUI = 1 ] && [ $APPLY = 1 ]; then
  if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && [ "$(uname -s)" = Linux ]; then
    echo "   gui    : no desktop here (no DISPLAY); installing in the terminal instead"
  else
    # the Setup window needs a Python with Tkinter: conda's. Install Miniforge first when conda is missing.
    if ! command -v conda >/dev/null 2>&1 && [ ! -x "${MINIFORGE_DIR:-$HOME/miniforge3}/bin/conda" ]; then
      bash "$FOLDER/scripts/install_miniforge.sh" --dir "$CONDA_DIR" --apply
    fi
    [ -x "$CONDA_DIR/bin/conda" ] && export CONDA_EXE="$CONDA_DIR/bin/conda"
    exec bash "$FOLDER/scripts/setup_gui.sh"
  fi
fi
exec bash "$FOLDER/scripts/easy_install.sh" --folder "$FOLDER" --repo-url "$URL" ${PASS[@]+"${PASS[@]}"}
