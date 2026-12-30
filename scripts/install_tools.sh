#!/bin/bash
#SBATCH --job-name=easiermode_install
#SBATCH --nodes=1
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=04:00:00
#SBATCH --output=easiermode_install_%j.out
#
# easiermode tool install (a lab's shared install, or anybody's own): WarpTools, easymode, AreTomo3, MissAlignment, cryoCARE in ONE fresh folder,
# the versions tested end to end on the workstation (USER_GUIDE.md 3c). Workstation or HPC.
#
# Dry-run by default (prints the plan, changes nothing). Real install only with --apply.
#   bash   <repo>/scripts/install_tools.sh              # plan
#   bash   <repo>/scripts/install_tools.sh --apply      # install (internet) into <repo>/tools
#   sbatch --gres=gpu:1 <repo>/scripts/install_tools.sh --apply   # same as a Slurm job on a GPU node (only if
#                                                       #   compute nodes have internet; checked first)
# Options (defaults need no typing):
#   --root <folder>     install folder (default: <repo>/tools); if it exists, --apply asks before deleting it
#   --conda <conda.sh>  <conda>/etc/profile.d/conda.sh (default: the conda active in this shell)
#   --repo <folder>     easiermode repo (default: the repo this script is in; with sbatch, submit from the repo
#                       folder or give --repo)
#   --no-missalignment  skip MissAlignment (11 GB)
#   --only <tool>       install or update ONE tool in a finished install (--root): warp, easymode, AreTomo3,
#                       miss-alignment, cryoCARE or IceCream, at the version this script pins. The old one is
#                       moved to <its folder>.bak_<date> first (put back if the update fails or is stopped; delete
#                       it by hand later) and its line in VERSIONS.txt is replaced. Run no jobs with it meanwhile.
#
# Run it on a machine with a GPU (workstation, or an HPC interactive GPU session): conda checks the CUDA driver
# when it installs warp's PyTorch, so on a node without a GPU it stops before installing anything. (Only if you
# know the GPU nodes have a driver >= 570: CONDA_OVERRIDE_CUDA=12.9 bash ... installs without a GPU.)
# If the install folder exists already (an earlier, maybe unfinished install), --apply asks whether to delete it
# and install again; nothing else is ever deleted. Old envs elsewhere are left as they are.
# On an error it stops, says which step failed and prints the last 40 lines of that step's log.
# Needs about 40 GB disk, 30-60 min, a GPU driver >= 570 on the nodes that run the tools.
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
set -Eeuo pipefail   # -E: the error report below also covers failures inside shell functions (conda)

SCRIPT_VERSION=0.5.0
ROOT=
CONDA_SH=
REPO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
[ -n "${SLURM_SUBMIT_DIR:-}" ] && [ -f "$SLURM_SUBMIT_DIR/environment.yml" ] && REPO="$SLURM_SUBMIT_DIR"
APPLY=0; MA=1; ONLY=
ARGS="$*"
while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --root) ROOT="$2"; shift ;;
    --conda) CONDA_SH="$2"; shift ;;
    --repo) REPO="$2"; shift ;;
    --no-missalignment) MA=0 ;;
    --only) ONLY="$2"; shift ;;
    -h|--help) sed -n '2,34p' "$0"; exit 0 ;;
    *) echo "unknown option: $1"; exit 2 ;;
  esac
  shift
done

WARP_VER=2.0.0dev41; EM_VER=1.2.7; TF_VER=2.15.1; MA_VER=0.3.0; TORCH_VER=2.8.0; TAU_VER=0.6.0
AT_URL=https://github.com/czimaginginstitute/AreTomo3/releases/download/v2.2.2/AreTomo3_2.2.2_07-11-2025.zip
AT_BIN=AreTomo3_2.2.2_07-11-2025
AT_SHA256=a3455e1b4874e36c8e976df2e76cb47da0c5c82ef2edb0c0f3ea7f00f0adc610   # of $AT_BIN in the zip: a changed or broken download stops

[ -z "$ROOT" ] && ROOT="$REPO/tools"
case "$ONLY" in ''|warp|easymode|AreTomo3|cryoCARE|IceCream) ;; miss-alignment) MA=1 ;;
  *) echo "--only: warp, easymode, AreTomo3, miss-alignment, cryoCARE or IceCream, not $ONLY"; exit 2 ;; esac
want() { [ -z "$ONLY" ] || [ "$ONLY" = "$1" ]; }
tool_dir() {    # the folder of one tool in an install
  case "$1" in warp|easymode|miss-alignment) echo "$ROOT/envs/$1" ;; AreTomo3) echo "$ROOT/AreTomo3" ;;
    cryoCARE) echo "$ROOT/envs/cryocare" ;; IceCream) echo "$ROOT/envs/icecream" ;; esac
}
# Never mix in packages from ~/.local (pip install --user) or PYTHONPATH: the tool envs must hold their own
# tested versions, also for other people using the same install.
export PYTHONNOUSERSITE=1
unset PYTHONPATH
# pip: ignore every pip config file (user, site, global) and index variables, so only pypi.org is used (plus the
# index URLs this script gives). An extra index from someone's pip.conf (e.g. pypi.ngc.nvidia.com) can be
# unreachable from compute nodes (each package then waits through 5 retries) or serve other builds.
export PIP_CONFIG_FILE=/dev/null
unset PIP_INDEX_URL PIP_EXTRA_INDEX_URL PIP_FIND_LINKS PIP_NO_INDEX
if [ -z "$CONDA_SH" ]; then
  if [ -n "${CONDA_EXE:-}" ]; then CONDA_SH="$(dirname "$(dirname "$CONDA_EXE")")/etc/profile.d/conda.sh"
  elif command -v conda >/dev/null 2>&1; then CONDA_SH="$(conda info --base)/etc/profile.d/conda.sh"; fi
fi
if [ -z "$CONDA_SH" ]; then
  echo "ERROR: no conda found in this shell. Load it first (source <conda>/etc/profile.d/conda.sh) or give --conda"; exit 2
fi
ROOT="$(readlink -m "$ROOT")"
echo "== easiermode tool install $SCRIPT_VERSION  ($(date '+%F %T'), host $(hostname -s), user $USER)"
echo "   mode   : $([ $APPLY = 1 ] && echo APPLY || echo 'dry-run (add --apply to install)')"
echo "   root   : $ROOT"
echo "   conda  : $CONDA_SH"
echo "   repo   : $REPO"
echo
echo "== Checks"
ok=1
EXISTS=0
if [ -n "$ONLY" ]; then
  if [ ! -d "$ROOT/envs" ]; then echo "   STOP  --only needs a finished install as --root ($ROOT has no envs/)"; ok=0
  elif [ ! -w "$ROOT/envs" ] || [ ! -w "$ROOT" ]; then
    echo "   STOP  $ROOT is read-only for you (a shared install?): only the person who made it updates it"; ok=0
  else echo "   OK    tool install: $ROOT (writable)"; fi
elif [ ! -e "$ROOT" ]; then
  echo "   OK    $ROOT does not exist yet"
elif [ "$ROOT" = "$REPO" ] || [ "$ROOT" = "$(readlink -m "$HOME")" ] || [ "$ROOT" = / ]; then
  echo "   STOP  --root $ROOT is the repo, your home or /; choose a new folder"; ok=0
elif [ -d "$ROOT" ] && { [ -z "$(ls -A "$ROOT")" ] || [ -d "$ROOT/envs" ] || [ -d "$ROOT/logs" ] || [ -f "$ROOT/VERSIONS.txt" ]; }; then
  if [ ! -w "$ROOT" ] || { [ -d "$ROOT/envs" ] && [ ! -w "$ROOT/envs" ]; }; then
    echo "   STOP  $ROOT exists and is read-only (a finished, shared install?); choose another --root"; ok=0
  else
    EXISTS=1
    if [ -f "$ROOT/VERSIONS.txt" ]; then
      echo "   WARN  $ROOT holds a FINISHED install (VERSIONS.txt); other people may use it"
    else
      echo "   info  $ROOT exists: an earlier install that did not finish"
    fi
    echo "         --apply asks whether to delete it and install again (answer N to keep it)"
  fi
else
  echo "   STOP  $ROOT exists and is not an easiermode tool install (no envs/, logs/, VERSIONS.txt); choose another --root"; ok=0
fi
if [ -n "$ONLY" ]; then :
elif [ -w "$(dirname "$ROOT")" ]; then echo "   OK    can write in $(dirname "$ROOT")"
else echo "   STOP  cannot write in $(dirname "$ROOT")"; ok=0; fi
if [ -f "$CONDA_SH" ]; then echo "   OK    conda.sh found"; else echo "   STOP  conda.sh not found: $CONDA_SH"; ok=0; fi
if [ -f "$REPO/environment.yml" ] && [ -d "$REPO/models/missalignment" ]; then echo "   OK    easiermode repo found"
else echo "   STOP  not a easiermode repo: $REPO"; ok=0; fi
if curl -sS -m 20 -o /dev/null https://conda.anaconda.org; then echo "   OK    internet (conda.anaconda.org)"
else echo "   STOP  no internet from $(hostname -s); run it where downloads work (e.g. the submit node)"; ok=0; fi
free_gb=$(df -P -BG "$(dirname "$ROOT")" 2>/dev/null | awk 'NR==2{gsub("G","",$4); print $4}')
echo "   info  free disk where root goes: ${free_gb:-?} GB (needs about 40 GB)"
drv=
command -v nvidia-smi >/dev/null 2>&1 && drv=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -1 || true)
if [ -n "$drv" ]; then
  echo "   OK    GPU driver here: $drv (the tools need >= 570)"
elif [ -n "${CONDA_OVERRIDE_CUDA+x}" ]; then
  echo "   info  no GPU here; CONDA_OVERRIDE_CUDA=$CONDA_OVERRIDE_CUDA is set, so conda installs the CUDA builds anyway"
  echo "         (the GPU nodes that run the tools need a driver >= 570; check with scripts/hpc_gpu_probe.sbatch)"
else
  echo "   STOP  no GPU found on $(hostname -s) (nvidia-smi is missing or shows no GPU)."
  echo "         warp installs a CUDA build of PyTorch; conda checks for a CUDA driver first and, without one,"
  echo "         refuses (\"nothing provides __cuda\"). Run this on a GPU machine: a workstation, or on the HPC an"
  echo "         interactive GPU session (srun/salloc with a GPU; nvidia-smi -L lists it)."
  echo "         Only if you know the GPU nodes have a driver >= 570, you may install here instead with:"
  echo "           CONDA_OVERRIDE_CUDA=12.9 bash $0 $ARGS"
  ok=0
fi
if command -v module >/dev/null 2>&1; then
  echo "   info  Lmod modules that may matter (check modules first):"
  module -t avail 2>&1 | grep -i -E 'aretomo|warp|easymode|miss|cuda|conda|miniforge' | sed 's/^/          /' || true
fi
[ $ok = 1 ] || { echo; echo "Stopped because of the STOP line(s) above. Nothing was changed."; exit 1; }
E=$ROOT/envs

TS=$(date +%Y%m%d_%H%M%S)
D=; [ -n "$ONLY" ] && D=$(tool_dir "$ONLY")
echo
if [ -n "$ONLY" ]; then
  OLD=$(awk -v t="$ONLY" '$1==t{$1=""; sub(/^ +/, ""); print; exit}' "$ROOT/VERSIONS.txt" 2>/dev/null || true)
  echo "== Plan: $([ -e "$D" ] && echo update || echo install) $ONLY in $ROOT"
  echo "   now    : ${OLD:-not installed}"
  if [ -e "$D" ]; then
    echo "   the old one is moved to $D.bak_$TS first (put back if this fails or is stopped; delete it by hand later)"
  fi
  [ "$ONLY" = easymode ] && echo "   easymode's warp_wrapper patch is made again by the next easiermode run (its step wrapper)"
  echo "   Run no jobs that use $ONLY until this is done. It becomes:"
else
  echo "== Plan (everything goes under $ROOT)"
fi
want warp && echo "   1. envs/warp            warp $WARP_VER (CUDA 12.9 build)             ~13 GB"
want easymode && echo "   2. envs/easymode        easymode $EM_VER, TensorFlow $TF_VER            ~5 GB"
want AreTomo3 && echo "   3. AreTomo3/            AreTomo3 2.2.2 binary + its libraries (CUDA 12.8 runtime, cuFFT, libtiff...) + wrapper  ~0.3 GB"
[ $MA = 1 ] && want miss-alignment && echo "   4. envs/miss-alignment  miss-alignment $MA_VER, torch $TORCH_VER, torch-affine-utils $TAU_VER, torch-projectors cu129  ~11 GB (+ pretrained models ~30 MB in <repo>/models)"
want cryoCARE && echo "   4b. envs/cryocare       cryoCARE 0.2.2, TensorFlow $TF_VER (denoise.method: cryocare)  ~5 GB"
want IceCream && echo "   4c. envs/icecream       IceCream 0.4.0, torch 2.8.0 (denoise.method: icecream)  ~8 GB"
echo "   5. VERSIONS.txt, logs/  (what was installed, full install logs)"
[ -z "$ONLY" ] && echo "   Then (by hand, see the end): easiermode setup per user, easiermode wrapper patch once, chmod read-only."
if [ $APPLY = 0 ]; then echo; echo "Dry-run only. Nothing changed. Now you can run it again with --apply to install."; exit 0; fi

if [ -n "$ONLY" ]; then
  [ -f "$ROOT/VERSIONS.txt" ] && cp -p "$ROOT/VERSIONS.txt" "$ROOT/VERSIONS.txt.bak_$TS"
  if [ -e "$D" ]; then mv "$D" "$D.bak_$TS"; echo "moved the old $ONLY to $D.bak_$TS"; fi
elif [ $EXISTS = 1 ]; then
  echo
  if [ ! -t 0 ]; then
    echo "Stopped: $ROOT exists and this script cannot ask (no terminal, e.g. a batch job). Nothing was changed."
    echo "Delete it by hand (rm -rf $ROOT) or choose another --root, then run again."
    exit 1
  fi
  read -r -p "Delete $ROOT and everything in it, then install again? [y/N] " ans
  case "$ans" in
    y|Y|yes|YES) echo "deleting $ROOT ..."; rm -rf "$ROOT"; echo "deleted" ;;
    *) echo "Stopped: kept $ROOT. Nothing was changed."; exit 0 ;;
  esac
fi

STEP="setup"; STEP_LOG=
step() { STEP="$1"; STEP_LOG="${2:-}"; echo; echo "== $(date '+%T') $1${2:+ (log: $2)}"; }
# fd 3/4 = the terminal: the error report must not end up in a step's log (the failing command's output goes there)
exec 3>&1 4>&2
on_error() {
  local code=$1
  [ "$BASH_SUBSHELL" -gt 0 ] && exit "$code"     # inside a subshell (conda runs in one): the main script reports
  trap - ERR INT
  exec 1>&3 2>&4
  echo
  echo "ERROR: the install stopped because of an error in step \"$STEP\" (exit code $code)."
  if [ -n "$STEP_LOG" ] && [ -s "$STEP_LOG" ]; then
    echo "Last 40 lines of $STEP_LOG:"
    echo "------------------------------------------------------------------------"
    tail -n 40 "$STEP_LOG" | sed 's/^/  /'
    echo "------------------------------------------------------------------------"
    if grep -q "nothing provides __cuda" "$STEP_LOG"; then
      echo "Cause: conda found no CUDA driver on $(hostname -s). Run the install on a GPU machine (see the top of this script)."
    fi
  fi
  if [ -n "$ONLY" ]; then restore_old; exit "$code"; fi
  echo "Install NOT finished. Fix the cause above and run the same command again; it offers to delete the"
  echo "unfinished install in $ROOT first."
  exit "$code"
}
restore_old() {   # --only: put the old tool and VERSIONS.txt back after a failed or stopped update
  rm -rf "$D"
  if [ -e "$D.bak_$TS" ]; then mv "$D.bak_$TS" "$D"; fi
  if [ -f "$ROOT/VERSIONS.txt.bak_$TS" ]; then mv "$ROOT/VERSIONS.txt.bak_$TS" "$ROOT/VERSIONS.txt"; fi
  rm -rf "$ROOT/.pkgs" "$ROOT/.pip_cache" "$ROOT/.pip_cache_ic" "$ROOT/.pip_cache_cc"
  echo "Update NOT done: the old $ONLY is back in $D, as before."
}
stopped() {
  trap - ERR INT TERM; exec 1>&3 2>&4
  echo; echo "Stopped in step \"$STEP\"."
  if [ -n "$ONLY" ]; then restore_old; else echo "Install NOT finished; run the same command again to start over."; fi
  exit "$1"
}
trap 'on_error $?' ERR
trap 'stopped 130' INT
trap 'stopped 143' TERM

mkdir -p "$E" "$ROOT/logs"
L=$ROOT/logs
source "$CONDA_SH"
export CONDA_PKGS_DIRS=$ROOT/.pkgs   # own package cache (shared cache may not be writable)
export PIP_CACHE_DIR=$ROOT/.pip_cache

if want warp; then
step "1/5 warp" "$L/warp.log"
CONDA_CHANNEL_PRIORITY=flexible conda create -p "$E/warp" "warp=$WARP_VER" --override-channels \
  -c warpem -c nvidia/label/cuda-12.9.0 -c conda-forge -y > "$L/warp.log" 2>&1
conda list -p "$E/warp" | grep -E '^warp '
fi

if want easymode; then
step "2/5 easymode" "$L/easymode.log"
conda create -p "$E/easymode" python=3.10 git --override-channels -c conda-forge -y > "$L/easymode.log" 2>&1
"$E/easymode/bin/pip" install "tensorflow[and-cuda]==$TF_VER" >> "$L/easymode.log" 2>&1
"$E/easymode/bin/pip" install "easymode==$EM_VER" >> "$L/easymode.log" 2>&1
"$E/easymode/bin/pip" show easymode | grep -E '^(Name|Version)'
fi

if want AreTomo3; then
step "3/5 AreTomo3" "$L/aretomo3.log"
T=$(mktemp -d "$ROOT/.dl_XXXX")      # own empty folder for the download
curl -sSL -o "$T/at3.zip" "$AT_URL" 2>> "$L/aretomo3.log"
( cd "$T" && unzip -o at3.zip >> "$L/aretomo3.log" 2>&1 )
got=$(sha256sum "$T/$AT_BIN" 2>/dev/null | cut -d' ' -f1)
if [ "$got" != "$AT_SHA256" ]; then
  echo "   STOP  AreTomo3 download is not the expected file (sha256 ${got:-none}, expected $AT_SHA256)."
  echo "         Check the internet connection and $AT_URL, then run again."
  exit 1
fi
A=$ROOT/AreTomo3
mkdir -p "$A/bin" "$A/lib"
cp "$T/$AT_BIN" "$A/bin/AreTomo3_2.2.2"; chmod +x "$A/bin/AreTomo3_2.2.2"
# Bundle every library AreTomo3 needs except the GPU driver (libcuda.so.1), so it does not depend on what the
# machine or a loaded module happens to have. CUDA 12.8: the last CUDA with libnvToolsExt.so.1; driver >= 570.
conda create -p "$T/libs" --override-channels -c conda-forge libtiff=4.4.0 jpeg=9e cuda-version=12.8 \
  cuda-cudart libcufft cuda-nvtx lerc libdeflate -y > "$L/aretomo3.log" 2>&1
for f in libtiff.so.5 libjpeg.so.9 libcudart.so.12 libcufft.so.11 libnvToolsExt.so.1 libLerc.so.4 libdeflate.so.0; do
  cp -L "$T/libs/lib/$f" "$A/lib/$f"         # -L: the real file (conda's CUDA libs are links into targets/)
done
cp "$REPO/scripts/aretomo3_wrapper.sh" "$A/AreTomo3"      # wrapper: bundled ./lib + finds the GPU driver
chmod +x "$A/AreTomo3"
missing=$(LD_LIBRARY_PATH="$A/lib" ldd "$A/bin/AreTomo3_2.2.2" 2>/dev/null | grep "not found" | grep -v "libcuda.so.1" || true)
if [ -n "$missing" ]; then
  echo "   STOP  AreTomo3 libraries missing from $A/lib (see $L/aretomo3.log):"
  echo "$missing" | sed 's/^/     /'
  exit 1
fi
echo "   ok    all AreTomo3 libraries are in $A/lib (libcuda.so.1 comes from the GPU driver)"
"$A/AreTomo3" --version 2>/dev/null | grep -i "^version" | head -1 || echo "   (AreTomo3 --version needs a GPU node; check it in a job)"
rm -rf "$T"
fi

if [ $MA = 1 ] && want miss-alignment; then
  step "4/5 miss-alignment" "$L/missalignment.log"
  conda create -p "$E/miss-alignment" --override-channels -c conda-forge python=3.12 cuda-toolkit=12.9 -y \
    > "$L/missalignment.log" 2>&1
  P=$E/miss-alignment/bin/python
  $P -m pip install "torch==$TORCH_VER" >> "$L/missalignment.log" 2>&1
  $P -m pip install torch-projectors --index-url https://warpem.github.io/torch-projectors/cu129/simple/ \
    >> "$L/missalignment.log" 2>&1
  # torch-affine-utils is not pinned by miss-alignment; 0.7.0 dropped the yx option of R() that miss-alignment
  # 0.3.0 calls (TypeError: R() got an unexpected keyword argument 'yx' during alignment), so pin the one that works
  $P -m pip install "miss-alignment==$MA_VER" "torch-affine-utils==$TAU_VER" >> "$L/missalignment.log" 2>&1
  $P -m pip show miss-alignment | grep -E '^(Name|Version)'
  # pretrained models (about 30 MB) for missalignment.mode: pretrained, into <repo>/models/missalignment
  if ls "$REPO"/models/missalignment/models/*/iter8/model.ckpt > /dev/null 2>&1; then
    echo "   ok    pretrained models already in $REPO/models/missalignment"
  elif MISS_ALIGNMENT_CACHE_DIR="$REPO/models/missalignment" "$E/miss-alignment/bin/miss-alignment" download-models \
       >> "$L/missalignment.log" 2>&1; then
    echo "   ok    pretrained models downloaded to $REPO/models/missalignment"
  else
    echo "   WARN  pretrained models could not be downloaded (see $L/missalignment.log); later, with internet:"
    echo "         MISS_ALIGNMENT_CACHE_DIR=$REPO/models/missalignment $E/miss-alignment/bin/miss-alignment download-models"
  fi
elif [ -z "$ONLY" ]; then
  step "4/5 miss-alignment skipped (--no-missalignment)"
fi

if want cryoCARE; then
  step "4b/5 cryoCARE" "$L/cryocare.log"
  bash "$REPO/scripts/install_cryocare.sh" --root "$ROOT" --conda "$CONDA_SH" --apply
fi

if want IceCream; then
  step "4c/5 IceCream" "$L/icecream.log"
  bash "$REPO/scripts/install_icecream.sh" --root "$ROOT" --conda "$CONDA_SH" --apply
fi

step "5/5 VERSIONS.txt"
OVR=
[ -n "${CONDA_OVERRIDE_CUDA+x}" ] && OVR=" (CONDA_OVERRIDE_CUDA=$CONDA_OVERRIDE_CUDA)"
vline() {     # the VERSIONS.txt line of one tool
  case "$1" in
    warp) echo "warp            $(conda list -p "$E/warp" | awk '$1=="warp"{print $2" "$3}')" ;;
    easymode) echo "easymode        $("$E/easymode/bin/pip" show easymode | awk '/^Version/{print $2}')  (tensorflow $TF_VER)" ;;
    AreTomo3) echo "AreTomo3        2.2.2 (07-11-2025)" ;;
    miss-alignment) echo "miss-alignment  $("$E/miss-alignment/bin/pip" show miss-alignment | awk '/^Version/{print $2}')  (torch $TORCH_VER)" ;;
    cryoCARE) echo "cryoCARE        $("$E/cryocare/bin/pip" show cryoCARE | awk '/^Version/{print $2}')  (tensorflow $TF_VER)" ;;
    IceCream) echo "IceCream        $("$E/icecream/bin/pip" show icecream | awk '/^Version/{print $2}')  (torch 2.8.0)" ;;
  esac
}
if [ -n "$ONLY" ]; then
  # replace this tool's line (the add-on installers append one), keep the others
  NEW="$(vline "$ONLY")  (updated $(date '+%F') by $USER with install_tools.sh $SCRIPT_VERSION$OVR)"
  { awk -v t="$ONLY" '$1!=t' "$ROOT/VERSIONS.txt" 2>/dev/null || true; echo "$NEW"; } > "$ROOT/VERSIONS.txt.new"
  mv "$ROOT/VERSIONS.txt.new" "$ROOT/VERSIONS.txt"
  rm -f "$ROOT/VERSIONS.txt.bak_$TS"
else
  {
    echo "easiermode shared tools, installed $(date '+%F %T') by $USER on $(hostname -s) with install_tools.sh $SCRIPT_VERSION$OVR"
    for t in warp easymode AreTomo3 miss-alignment cryoCARE IceCream; do
      if [ $t != miss-alignment ] || [ $MA = 1 ]; then vline $t; fi
    done
    echo "envs: easymode=$E/easymode warp=$E/warp missalignment=$E/miss-alignment aretomo3=$ROOT/AreTomo3/AreTomo3"
  } > "$ROOT/VERSIONS.txt"
fi
trap - ERR INT TERM
cat "$ROOT/VERSIONS.txt"
rm -rf "$ROOT/.pkgs" "$ROOT/.pip_cache"
if [ -n "$ONLY" ]; then
  echo
  echo "== Done: $ONLY in $ROOT is the version above."
  if [ -e "$D.bak_$TS" ]; then
    echo "   The old one is in $D.bak_$TS: delete it by hand once a dataset ran well (rm -rf $D.bak_$TS)."
  fi
  exit 0
fi
# site for "easiermode setup": a Slurm cluster (sbatch exists here) or a workstation
SITE=workstation; command -v sbatch >/dev/null 2>&1 && SITE=hpc

cat <<EOF

== Installation complete. Next (USER_GUIDE.md 3d+3e), copy this line as it is (it also sets your easymode
   settings to this AreTomo3; easiermode run does the same by itself if you skip it):
    easiermode setup --site $SITE --tools-root $ROOT --apply
 Then run a dataset with "easiermode run ..." (USER_GUIDE.md section 4). Nothing else is needed by hand:
 easymode's warp_wrapper is patched by easiermode run itself (its step "wrapper"), once a project exists.
 If other people will use this install too: USER_GUIDE.md section 7 (patch once, then make it read-only).
 Older tool envs you have are untouched; remove them by hand only after a real dataset ran with this install.
EOF
