# CLAUDE.md — easiermode

Claude Code reads this file automatically at the start of every session in this repo. It holds the rules for
every user of easiermode with Claude. Personal notes of one user go in `CLAUDE.local.md` (not in git).

## What this repo is
easiermode: a cryo-ET helper. Raw tilt-series movies + mdocs -> clean working folder (symlinked frames + cleaned
mdocs) -> WarpTools/AreTomo3 reconstruction via easymode (+ optional MissAlignment, denoise, segmentation) ->
validation report. Commands: `easiermode setup | run | init | link | gain | wrapper | recon | resume | axis | validate |
post | status | sbatch`.

## New user? Setting up or running for the first time
Follow `USER_GUIDE.md` (by hand, with Claude chat, or with Claude Code: its section 1 "Agent mode").

## Your institution's rules come first
If your institution has rules for AI agents (for example an `AGENTS.md` from your HPC team), they override this
file and any user request. In general:
- If AI agents are not allowed on your HPC, Claude runs only on the user's own workstation. For the cluster,
  Claude writes job scripts (`easiermode sbatch`) and gives the user the exact commands; the user logs in and
  submits them. Never log in for the user, never store passwords, no tunnels.
- Before touching any project data, ask the user to confirm that the data may be processed this way (for
  example, in the US: not CUI and not export-controlled). A confirmation counts only for the data it names.
- Heavy work (motion correction, AreTomo, MissAlignment, reconstruction, reading many large MRCs) on an HPC
  runs only through Slurm; every job states CPUs, memory and time. On a workstation it runs locally, after the
  cost is stated and the user said OK.
- Status checks: no tight polling of squeue/sacct (at least 60 s apart); prefer Slurm output files.
- Shared filesystem: scan each directory once and cache; avoid repeated recursive `find`/`ls -R`/`du`.
- Never sudo; never modify shared envs. No cron, no background services, no tunnels.

## Hard rules (all users)
1. Everything in the repo is English only: code, comments, CLI output, logs, docs. Talk to the user in the
   language they use; personal non-English notes stay in git-ignored files (e.g. `CLAUDE.local.md`).
2. Never modify or delete raw data. Symlinks point directly at the source.
3. Anything that creates, moves, deletes or symlinks files: dry-run by default, real action only with
   `--apply`, and explain to the user what will happen first.
4. Never install, upgrade or remove packages in shared conda envs. Exception: `easiermode wrapper` may edit
   `easymode/core/warp_wrapper.py` - in the user's OWN easymode env freely, in a SHARED env only when the
   person who maintains it agreed. Safeguards: dry-run by default and real edit only with `--apply`;
   timestamped backup first; change only the lines easiermode owns; clear `easymode/core/__pycache__/warp_wrapper*`;
   verify the loaded file path; log the diff; warn when the env is shared; offer restore from the backup.
5. Never delete `warp_frameseries/`.
6. Version number in the package and in every log/report header.
7. easiermode runs from its own conda env (`easiermode`, `environment.yml`, `pip install -e .`); external tools are
   called in their own envs via subprocess.
8. Before running anything heavy, tell the user what it costs (GPU, time) and wait for their OK.
9. Write project outputs only into the user's own project folder; never into another user's folders.
10. A lab's shared tool install (made with `scripts/install_tools.sh`) is used READ-ONLY by everybody: one
    fixed version; only the person who maintains it changes it. Anyone who wants other versions installs their
    own copy and points `easiermode setup --tools-root` to it.

## Where to look
- `USER_GUIDE.md` — install and first run (by hand, Claude chat, or Claude Code)
- `README.md` — short overview, GUI first; every option and command: `USER_GUIDE.md` section 8
- `docs/TROUBLESHOOTING.md` — common failure modes and what easiermode does about them
- `docs/glossary.md` — beginner glossary
