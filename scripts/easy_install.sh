#!/bin/bash
# easiermode in ONE command, for beginners: (1) your easiermode conda env, (2) the tools into <repo>/tools,
# (3) the connection between them (easiermode setup). Steps already done are skipped, so running it again is safe.
#
#   bash <repo>/scripts/easy_install.sh            # dry-run: checks and shows what it would do, changes nothing
#   bash <repo>/scripts/easy_install.sh --apply    # does it (keep the terminal open; up to about 1 h)
#
# Options (normally none):
#   --folder <folder>   the easiermode folder to use: a NEW (or empty) folder = easiermode is cloned from GitHub into
#                       it and its tools go into <folder>/tools; an easiermode folder that exists (e.g. your lab's,
#                       with tools/ inside) = it is used as it is (default: the folder this script is in)
#   --site <name>       workstation or hpc (default: hpc if Slurm's sbatch is found, else workstation)
#   --tools <folder>    use a tool install that exists already (e.g. your lab's) instead of <repo>/tools
#   --no-missalignment  install the tools without MissAlignment (11 GB less)
#   --conda <conda.sh>  <conda>/etc/profile.d/conda.sh (default: the conda of this terminal)
#   --repo-url <url>    where easiermode is cloned from when --folder is new (default: $EASIERMODE_REPO_URL, else the
#                       asav9 fork https://github.com/asav9/easiermode.git)
#   --tools-root <folder>  where NEW tools are installed (default: <easiermode folder>/tools; about 35 GB)
#   --miniforge-dir <folder>  where Miniforge goes when conda is missing (default: ~/miniforge3)
#   --no-install-conda  do not install Miniforge when conda is missing (stop instead)
#
# Needs: internet and about 40 GB free. conda is installed for you (Miniforge in ~/miniforge3, scripts/install_miniforge.sh)
# when it is missing; use --no-install-conda to stop instead. No GPU needed to install (without one,
# conda is told CUDA 12.9: the GPU machines that later run the tools need driver >= 570). USER_GUIDE.md section 3.
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
set -Eeuo pipefail

REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
URL="${EASIERMODE_REPO_URL:-https://github.com/asav9/easiermode.git}"
APPLY=0; TOOLS=; TOOLS_ARGS=(); CONDA_SH=; FOLDER=; SITE=; PASS=(); INSTALL_CONDA=1; TOOLS_ROOT=; TOOLS_EXISTING=
while [ $# -gt 0 ]; do
  case "$1" in
    --folder) FOLDER="$2"; shift; shift; continue ;;
    --apply) APPLY=1 ;;
    --tools) TOOLS="$2"; TOOLS_EXISTING=1; PASS+=("$1"); shift ;;
    --tools-root) TOOLS_ROOT="$2"; PASS+=("$1"); shift ;;
    --miniforge-dir) MINIFORGE_DIR="$2"; PASS+=("$1"); shift ;;
    --no-missalignment) TOOLS_ARGS+=(--no-missalignment) ;;
    --conda) CONDA_SH="$2"; PASS+=("$1"); shift ;;
    --site) SITE="$2"; PASS+=("$1"); shift ;;
    --repo-url) URL="$2"; PASS+=("$1"); shift ;;
    --no-install-conda) INSTALL_CONDA=0 ;;
    -h|--help) sed -n '2,26p' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (see: bash $0 --help)"; exit 2 ;;
  esac
  PASS+=("$1"); shift
done
case "$SITE" in ''|workstation|hpc) ;; *) echo "--site: workstation or hpc, not $SITE"; exit 2 ;; esac

# Installing needs no GPU. Only conda asks for one: warp's PyTorch is a CUDA 12.9 build, and without a GPU driver
# here conda refuses it ("nothing provides __cuda"). Tell conda the CUDA of the GPU machines that will RUN the tools
# (they need driver >= 570, which supports CUDA 12.x).
if [ -z "${CONDA_OVERRIDE_CUDA+x}" ] && ! { command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L 2>/dev/null | grep -q '^GPU'; }; then
  export CONDA_OVERRIDE_CUDA=12.9
  echo "== no GPU here: fine for installing; CONDA_OVERRIDE_CUDA=12.9 (the GPU machines that run the tools need driver >= 570)"
fi

# another easiermode folder: use it as it is, or clone easiermode into a new one, then continue with ITS script
if [ -n "$FOLDER" ] && [ "$(readlink -m "$FOLDER")" != "$REPO" ]; then
  FOLDER="$(readlink -m "$FOLDER")"
  if [ -f "$FOLDER/environment.yml" ] && [ -f "$FOLDER/scripts/easy_install.sh" ]; then
    echo "== get easiermode: $FOLDER is an easiermode folder already; using it"
    exec bash "$FOLDER/scripts/easy_install.sh" "${PASS[@]}"
  fi
  if [ -e "$FOLDER" ] && { [ ! -d "$FOLDER" ] || [ -n "$(ls -A "$FOLDER" 2>/dev/null)" ]; }; then
    echo "STOP: $FOLDER exists, is not empty and is not an easiermode folder."
    echo "      Give a new folder (easiermode is cloned into it) or an easiermode folder (e.g. your lab's)."
    exit 1
  fi
  PARENT="$(dirname "$FOLDER")"
  while [ ! -d "$PARENT" ]; do PARENT="$(dirname "$PARENT")"; done     # nearest folder that exists (dry-run makes none)
  echo "== get easiermode  (clone $URL into $FOLDER)"
  ok=1
  command -v git >/dev/null 2>&1 || { echo "   STOP  git is missing"; ok=0; }
  [ -w "$PARENT" ] || { echo "   STOP  cannot write in $PARENT"; ok=0; }
  echo "   info  free disk there: $(df -BG --output=avail "$PARENT" | tail -1 | tr -d ' ') (needs about 40 GB)"
  [ $ok = 1 ] || { echo; echo "Stopped because of the STOP line(s) above. Nothing was changed."; exit 1; }
  echo "   then, in it: 1. conda env, 2. tools into $FOLDER/tools (about 35 GB, 30-60 min), 3. connect"
  if [ $APPLY = 0 ]; then
    echo
    echo "RESULT: dry-run. Nothing was changed. If the plan looks right, run the same with --apply."
    exit 0
  fi
  mkdir -p "$(dirname "$FOLDER")"
  git clone "$URL" "$FOLDER"
  exec bash "$FOLDER/scripts/easy_install.sh" "${PASS[@]}"
fi
[ -z "$TOOLS" ] && TOOLS="${TOOLS_ROOT:-$REPO/tools}"
TOOLS="$(readlink -m "$TOOLS")"
ENV=easiermode

echo "== easiermode easy install  ($(date '+%F %T'), host $(hostname -s), user ${USER:-$(id -un)})"
echo "   mode  : $([ $APPLY = 1 ] && echo APPLY || echo 'dry-run (nothing is changed; add --apply to do it)')"
echo "   repo  : $REPO"
echo "   tools : $TOOLS"
echo

# conda: the one of this terminal; else a Miniforge from an earlier install (~/miniforge3); else install Miniforge
if [ -n "$CONDA_SH" ]; then :
elif [ -n "${CONDA_EXE:-}" ]; then CONDA_SH="$(dirname "$(dirname "$CONDA_EXE")")/etc/profile.d/conda.sh"
elif command -v conda >/dev/null 2>&1; then CONDA_SH="$(conda info --base)/etc/profile.d/conda.sh"; fi
NEED_CONDA=0
MF_DIR="$(readlink -m "${MINIFORGE_DIR:-$HOME/miniforge3}")"
if [ -z "$CONDA_SH" ] || [ ! -f "$CONDA_SH" ]; then
  if [ -f "$MF_DIR/etc/profile.d/conda.sh" ]; then
    CONDA_SH="$MF_DIR/etc/profile.d/conda.sh"
    echo "   conda : not loaded in this terminal; using the Miniforge in $MF_DIR"
  elif [ $INSTALL_CONDA = 0 ]; then
    echo "STOP: conda was not found in this terminal. Install or load it first (USER_GUIDE.md 3a), then run this again."
    exit 1
  else
    NEED_CONDA=1
    CONDA_SH="$MF_DIR/etc/profile.d/conda.sh"
    echo "   conda : not found; Miniforge will be installed into $MF_DIR"
    bash "$REPO/scripts/install_miniforge.sh" --dir "$MF_DIR" | grep -v "^RESULT:" || { echo; echo "Stopped: see the lines above. Nothing was changed."; exit 1; }
    if [ $APPLY = 1 ]; then
      echo
      echo "== 0/3 conda (Miniforge)"
      bash "$REPO/scripts/install_miniforge.sh" --dir "$MF_DIR" --apply
      NEED_CONDA=0
      echo
    fi
  fi
fi
if [ $NEED_CONDA = 0 ]; then
  # shellcheck disable=SC1090
  set +u; source "$CONDA_SH"; set -u
  echo "   conda : $CONDA_SH"
fi

# what is there already
HAVE_ENV=0
[ $NEED_CONDA = 0 ] && conda env list | awk '{print $1}' | grep -qx "$ENV" && HAVE_ENV=1
HAVE_TOOLS=0
[ -f "$TOOLS/VERSIONS.txt" ] && HAVE_TOOLS=1
if [ -z "$SITE" ]; then SITE=workstation; command -v sbatch >/dev/null 2>&1 && SITE=hpc; fi

echo
echo "== Plan"
[ $NEED_CONDA = 1 ] && echo "   0. conda             : install Miniforge into $MF_DIR (about 1 GB, 1 min)"
if [ $HAVE_ENV = 1 ]; then
  echo "   1. conda env '$ENV'  : exists; only re-links it to this repo (pip install -e, seconds)"
else
  echo "   1. conda env '$ENV'  : create it from environment.yml (about 1 GB, 3 min)"
fi
if [ $HAVE_TOOLS = 1 ]; then
  echo "   2. tools             : installed already ($TOOLS/VERSIONS.txt); skipped"
elif [ -n "$TOOLS_EXISTING" ] && [ -e "$TOOLS" ]; then
  echo "   2. tools             : STOP: $TOOLS has no VERSIONS.txt (not a finished tool install)"
else
  echo "   2. tools             : install into $TOOLS with scripts/install_tools.sh (about 35 GB, 30-60 min;"
  echo "                          WarpTools, easymode, AreTomo3, MissAlignment, cryoCARE, IceCream)"
fi
echo "   3. connect           : easiermode setup --site $SITE --tools-root $TOOLS (your ~/.easiermode/settings.yaml)"
echo

if [ $HAVE_TOOLS = 0 ] && [ $NEED_CONDA = 1 ]; then
  echo "== Checks of the tool install: run after conda is installed (this is a dry-run, conda is not there yet)"
  echo
elif [ $HAVE_TOOLS = 0 ]; then
  if [ -n "$TOOLS_EXISTING" ] && [ -e "$TOOLS" ]; then
    echo "Stopped: give the folder of a finished tool install (the one with VERSIONS.txt), or leave --tools out."
    exit 1
  fi
  # the tool installer checks GPU, disk and internet itself and says exactly what is missing
  echo "== Checks of the tool install (scripts/install_tools.sh, dry-run)"
  bash "$REPO/scripts/install_tools.sh" --root "$TOOLS" --conda "$CONDA_SH" "${TOOLS_ARGS[@]}" || {
    echo; echo "Stopped: fix what the tool check says above, then run this script again. Nothing was changed."; exit 1; }
  echo
fi

if [ $APPLY = 0 ]; then
  echo "RESULT: dry-run. Nothing was changed. If the plan looks right, run:"
  echo "    bash $REPO/scripts/easy_install.sh --apply$([ -n "$TOOLS_EXISTING" ] && echo " --tools $TOOLS"; [ -n "$TOOLS_ROOT" ] && echo " --tools-root $TOOLS_ROOT")"
  exit 0
fi

trap 'echo; echo "ERROR: the easy install stopped (see the lines above). Fix the cause and run the same command again: finished steps are skipped."' ERR

echo "== 1/3 conda env '$ENV'"
if [ $HAVE_ENV = 0 ]; then
  conda env create -f "$REPO/environment.yml" -y
fi
conda activate "$ENV"
PYTHONNOUSERSITE=1 pip install -q -e "$REPO"
easiermode --version

echo
echo "== 2/3 tools"
if [ $HAVE_TOOLS = 1 ]; then
  echo "installed already: $TOOLS"
else
  bash "$REPO/scripts/install_tools.sh" --root "$TOOLS" --conda "$CONDA_SH" "${TOOLS_ARGS[@]}" --apply
fi

echo
echo "== 3/3 connect (easiermode setup)"
easiermode setup --site "$SITE" --tools-root "$TOOLS" --apply
trap - ERR

cat <<EOF

== Done. easiermode is installed and connected to its tools.
   In every new terminal first:   conda activate $ENV
   Then the easiest start:        easiermode gui
   (a window for the folders and options; it writes the commands for you, or runs them after you confirm. Or see USER_GUIDE.md section 4.)
EOF
