# easiermode quick start: install, setup, run

Three steps. Steps 1 and 2 are done once per person, step 3 for each dataset. On the HPC or a workstation.
Details and all options: `USER_GUIDE.md`.

**Ask first (AI assistants: ask the user these, all at once):**
1. Did someone in your lab already install easiermode with its tools? Then use THAT easiermode folder (the one
   with `tools/` inside); do not copy it. If not, which folder will hold it (about 40 GB free)?
2. Does `conda --version` print a version? If not: `USER_GUIDE.md` 3a first.
3. HPC only: run in an **interactive GPU session** (you open it, watch it, one command does everything; stops
   at the session's time limit, then `resume`) or as **batch jobs** (sbatch; you may log out, a chain of jobs
   goes past the 24 h limit)? Interactive: nothing more to ask, go to 3a. Batch: which Slurm partition holds
   your GPU nodes (e.g. your lab's), and a particular node? Then 3b.
4. For each dataset: the raw data folder, a new working folder, pixel size, dose per tilt, and the options in
   the table of step 3.

Below, `<easiermode>` is the absolute path of the easiermode folder. Replace every `<...>` with real paths.

## 1. Install (once)
Get easiermode (skip this line if your lab already has an easiermode folder: use that one):
```bash
git clone https://github.com/barca2625EM/easiermode.git <easiermode>
```
Install everything: your conda env, the tools and connecting them (30-60 min; about 3 min when the tools are
already in `<easiermode>/tools`):
```bash
bash <easiermode>/scripts/easy_install.sh --apply
```
Or with buttons (a desktop, or an Open OnDemand desktop on an HPC): `bash <easiermode>/scripts/setup_gui.sh`,
then "Install everything (automatic)".
Expect at the end: `Done. easiermode is installed and connected to its tools.` Then go to step 3.
Without `--apply` it only shows the plan. After an error fix the cause and run the same line again (done steps
are skipped). Tools somewhere else (your lab's): add `--tools <tools folder>`.

Update later (your own clone; a lab's shared folder is updated by the person who installed it):
`git -C <easiermode> pull`. Your tools and settings stay; no reinstall. Single tools: Tools tab of
`easiermode gui` (Update / Install per tool).

The same steps one at a time (env, tools, setup): `USER_GUIDE.md` section 3.

Only to look at SerialEM maps and tomograms (no tools, no GPU): "Viewer only" in the Setup window, or
`bash <easiermode>/scripts/easy_install.sh --viewer-only --apply`, then `easiermode view <folder>` (a working folder, or the raw folder with the maps).

## 2. Setup (only after installing by hand; step 1 above already does it)
```bash
easiermode setup --apply
```
It uses the tools in `<easiermode>/tools` by default and writes `~/.easiermode/settings.yaml` (and your own
`~/easymode/settings.txt`). Expect: every tool line `OK`, `tools: 0 FAIL`, `RESULT: wrote`.
Only if your tools are somewhere else: add `--tools-root <tools folder>` (the folder with `VERSIONS.txt`).

## 3. Run (each dataset)
### 3a. Interactive GPU session (or a workstation)
In the terminal of your GPU session (or of the workstation), run it directly:
```bash
conda activate easiermode
easiermode run --src <raw data folder> --work <new working folder> --apix <A/px> --dose <e/A^2 per tilt> --apply
```
- `--src`: the folder with the `.mdoc` files and movies (only read, never changed).
- `--work`: a NEW folder in your own space (about 11 GB per tilt series).
- `--apix`: pixel size of the movie frames (Krios K3 super-resolution: `0.925`).
- `--dose`: exposure of ONE tilt image, not per frame, not total (e.g. `3.7`).

Optional (add before `--apply`):

| option | default | choices |
|---|---|---|
| `--thickness <A>` | 3000 (300 nm) | larger for thick samples |
| `--missalignment` | off | `pretrained` (refined alignment, +3 min per tilt series) |
| `--denoise` | off | `iso` (recommended), `ddw`, `n2n` |
| `--segment` | off | e.g. `membrane,ribosome` |
| `--keep <file>` | all | a text file with 2 tilt-series names: a quick test first |

Check in the output: the `gain reference` line (and any `WARN: gain:` line) names the right gain file; it ends
with `RESULT: easiermode run finished`. All GPUs of the session are used. Time: about 4 min per tilt series
per GPU for the reconstruction, plus about 3 min each for MissAlignment and denoising.

### 3b. Batch jobs (sbatch, HPC)
Once: tell easiermode the partition of your GPU nodes (setup inside a GPU session does this by itself):
```bash
easiermode setup --partition <GPU partition> --apply
```
Then, on the login (submit) node, the same `easiermode run ... --apply` command as in 3a. It does the light
steps, writes a chain of jobs (each a whole GPU node: `--exclusive`) and prints as its last line
`submit (on the HPC submit node):  bash <file>`: run that line. A particular node: add `--nodelist=<node>`
to the `sbatch` lines in that file (or `--exclude=<node>` to avoid one). Follow with
`easiermode status --config <working folder>/easiermode.yaml` (`squeue -u $USER` at most once a minute).

**If it stops** (session time limit, error, closed terminal):
```bash
conda activate easiermode
easiermode status --config <working folder>/easiermode.yaml
easiermode resume --config <working folder>/easiermode.yaml --apply     # 3a: in a new GPU session
easiermode sbatch resume --config <working folder>/easiermode.yaml --apply   # 3b: then submit the file it names
```
`resume` continues where it stopped; finished parts are not redone.

## Notes
- In every new terminal: `conda activate easiermode` first.
- Results: tomograms in `<working folder>/warp_tiltseries/reconstruction/`, the report in
  `<working folder>/validation/report.html`.
- Problems: `docs/TROUBLESHOOTING.md`. Asking someone (or an AI assistant) for help: give them the output of
  `easiermode status` and the last 30 lines of the newest `easiermode_recon_*.log` in the working folder.
- Batch jobs in detail (job size, chain length, a test job): `USER_GUIDE.md` 3f and 4g.
