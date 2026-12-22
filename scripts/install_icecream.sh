#!/bin/bash
# Add the IceCream env (denoise.method: icecream) to an easiermode tool install: <root>/envs/icecream.
# scripts/install_tools.sh calls it for a new install; run it alone to add IceCream to an install made before.
# Only the person who made the install runs it (a lab's shared install is read-only for everybody else).
#
# Dry-run by default (prints the plan, changes nothing). Real install only with --apply.
#   bash <repo>/scripts/install_icecream.sh --root <tools folder>            # plan
#   bash <repo>/scripts/install_icecream.sh --root <tools folder> --apply    # install (internet, about 8 GB, 10 min)
# Options: --conda <conda.sh> (default: the conda active in this shell)
# Nothing else in the install is touched; VERSIONS.txt gets one line. If envs/icecream exists, it stops.
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
set -Eeuo pipefail

# IceCream 0.4.0 has no release on PyPI: a fixed commit of its GitHub repository (tested 2026-12).
# torch 2.8: the IceCream authors report a half-precision training bug in torch 2.9.
IC_REPO=https://github.com/swing-research/icecream.git
IC_COMMIT=39c891a55af3e1cd96ef0d585668b0c2af4c177d
TORCH_VER=2.8.0; TORCH_IDX=https://download.pytorch.org/whl/cu128
ROOT=; CONDA_SH=; APPLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --root) ROOT="$2"; shift ;;
    --conda) CONDA_SH="$2"; shift ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown option: $1"; exit 2 ;;
  esac
  shift
done
unset PYTHONPATH; export PYTHONNOUSERSITE=1
export PIP_CONFIG_FILE=/dev/null     # only pypi.org and the PyTorch index, as in install_tools.sh
unset PIP_INDEX_URL PIP_EXTRA_INDEX_URL PIP_FIND_LINKS PIP_NO_INDEX
if [ -z "$CONDA_SH" ]; then
  if [ -n "${CONDA_EXE:-}" ]; then CONDA_SH="$(dirname "$(dirname "$CONDA_EXE")")/etc/profile.d/conda.sh"
  elif command -v conda >/dev/null 2>&1; then CONDA_SH="$(conda info --base)/etc/profile.d/conda.sh"; fi
fi

echo "== install_icecream.sh: IceCream ${IC_COMMIT:0:7}, torch $TORCH_VER (CUDA 12.8), python 3.11 -> ${ROOT:-?}/envs/icecream"
ok=1
if [ -z "$ROOT" ]; then echo "   STOP  give --root <tools folder> (the one with VERSIONS.txt)"; ok=0
else
  ROOT="$(readlink -f "$ROOT")"
  if [ -d "$ROOT/envs" ]; then echo "   OK    tool install: $ROOT"
  else echo "   STOP  $ROOT has no envs/ (not an easiermode tool install)"; ok=0; fi
  if [ -e "$ROOT/envs/icecream" ]; then echo "   STOP  $ROOT/envs/icecream exists already; nothing to do"; ok=0; fi
  if [ -w "$ROOT/envs" ]; then echo "   OK    can write in $ROOT/envs"
  else echo "   STOP  cannot write in $ROOT/envs (only the person who made the install adds to it)"; ok=0; fi
fi
if [ -f "$CONDA_SH" ]; then echo "   OK    conda.sh found"; else echo "   STOP  conda.sh not found: ${CONDA_SH:-?} (give --conda)"; ok=0; fi
if command -v git >/dev/null 2>&1; then echo "   OK    git found (pip installs IceCream from GitHub)"
else echo "   STOP  git not found (pip needs it to install IceCream from GitHub)"; ok=0; fi
[ $ok = 1 ] || { echo; echo "Stopped because of the STOP line(s) above. Nothing was changed."; exit 1; }
if [ $APPLY = 0 ]; then echo; echo "Dry-run only. Nothing changed. Now you can run it again with --apply to install."; exit 0; fi

L=$ROOT/logs; mkdir -p "$L"
LOG=$L/icecream.log
trap 'echo; echo "ERROR: IceCream install failed. Last 30 lines of $LOG:"; tail -n 30 "$LOG" | sed "s/^/  /"; exit 1' ERR
source "$CONDA_SH"
export PIP_CACHE_DIR=$ROOT/.pip_cache_ic
echo "== $(date '+%T') conda env (log: $LOG)"
conda create -p "$ROOT/envs/icecream" python=3.11 --override-channels -c conda-forge -y > "$LOG" 2>&1
echo "== $(date '+%T') torch $TORCH_VER (cu128)"
"$ROOT/envs/icecream/bin/pip" install "torch==$TORCH_VER" --index-url "$TORCH_IDX" >> "$LOG" 2>&1
echo "== $(date '+%T') IceCream ${IC_COMMIT:0:7}"
"$ROOT/envs/icecream/bin/pip" install "git+$IC_REPO@$IC_COMMIT" >> "$LOG" 2>&1
"$ROOT/envs/icecream/bin/pip" show icecream | grep -E '^(Name|Version)'
[ -x "$ROOT/envs/icecream/bin/icecream" ] || { echo "ERROR: icecream missing in $ROOT/envs/icecream/bin"; exit 1; }
# Login nodes limit the threads per user; OpenBLAS starts one per core (64 on many nodes) and fails with
# "pthread_create failed". One thread each is enough for a --help check.
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
echo "== $(date '+%T') check: icecream --help"
echo "   The first start imports torch, scipy and more. On a network drive (HPC research storage) this can take"
echo "   5-15 minutes. Please wait and do NOT press Ctrl-C: an interrupted check leaves a half-finished install."
if ! timeout 1800 "$ROOT/envs/icecream/bin/icecream" --help >> "$LOG" 2>&1; then
  echo "ERROR: 'icecream --help' failed or took more than 30 min (see $LOG)."
  echo "       To start over: rm -rf $ROOT/envs/icecream, then run this script again."
  exit 1
fi
rm -rf "$PIP_CACHE_DIR"
[ -f "$ROOT/VERSIONS.txt" ] && echo "IceCream        $("$ROOT/envs/icecream/bin/pip" show icecream | awk '/^Version/{print $2}') ${IC_COMMIT:0:7}  (torch $TORCH_VER; added $(date '+%F') by $USER)" >> "$ROOT/VERSIONS.txt"
trap - ERR
echo "== done: $ROOT/envs/icecream. Use it with denoise.method: icecream (easiermode post --method icecream)."
