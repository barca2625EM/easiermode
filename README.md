# easiermode

easiermode was made to make [easymode](#built-on) easier to use: from raw cryo-ET tilt-series movies to
denoised tomograms with **one command**.

```
raw movies + .mdoc  ->  clean working folder  ->  motion/CTF, AreTomo3 alignment  ->  (MissAlignment)
                    ->  tomograms  ->  validation report  ->  (denoise)  ->  (segmentation)
```

easiermode drives [easymode](#built-on), WarpTools, AreTomo3 and MissAlignment for you: it links your raw data
(never changing it), writes the settings, runs every step, checks every result, and tells you in plain words
what went wrong and what to do. It is an independent helper; it is not part of easymode or made by its authors.

- Every command that writes files only **shows its plan** unless you add `--apply`.
- Your raw data is only read, never changed or moved.
- Stopped runs continue where they stopped; finished work is not redone.

## Beginners: the easiest way to install (one command)

New to conda and the terminal? This is the easiest way. It needs nothing installed first: if conda is missing,
Miniforge is installed for you (into `~/miniforge3`). Then it makes your easiermode env, installs the tools into
`tools/` inside the easiermode folder, and connects the two. You need internet and about 40 GB. No GPU is needed to
install (the machines that later run the tools need an NVIDIA GPU with driver 570 or newer).

From nothing, in one line (a plan only, until you add `--apply`):

```bash
curl -fsSL https://raw.githubusercontent.com/asav9/easiermode/main/scripts/bootstrap.sh | bash -s -- --apply
```

(it first shows the folders for easiermode, a new conda and the tools, lets you change them and asks before installing; `--yes` skips this;
`--conda-dir <folder>`, `--tools-root <folder>`, `--folder <folder>` (instead of `~/easiermode`) set them up front; `--gui` opens the Setup window instead of installing in the
terminal; `--repo-url <url>` clones another fork or the upstream project.) Or step by step:

```bash
git clone https://github.com/asav9/easiermode.git ~/easiermode
bash ~/easiermode/scripts/easy_install.sh
bash ~/easiermode/scripts/easy_install.sh --apply
```

The second line only checks and shows the plan; the third does it (up to about 1 h, keep the terminal open).
Prefer a window (a desktop, or an Open OnDemand interactive desktop on an HPC)? After the `git clone` line,
`bash ~/easiermode/scripts/setup_gui.sh` opens the same install with buttons: a first-time user presses only
"Install everything (automatic)" (it checks, asks once, then installs and connects everything; "Check" and
"Install" do the same in two steps) and sees each step's progress; it needs only conda, nothing else installed
yet. Its top card lists each tool with its installed version and the version easiermode was tested with, with an
Update / Install button per tool (`scripts/install_tools.sh --root <tools> --only <tool>`; the old one is kept as
`<its folder>.bak_<date>` and put back if the update fails; read-only for users of a lab's shared install). There you give the easiermode
folder: a new folder gets easiermode cloned into it (and its tools), your lab's easiermode folder is used as it is.
In the terminal the same is `--folder <folder>`.
Your lab already has a tool install? Add `--tools <its tools folder>` to both lines: then it takes about 3
minutes and installs nothing big. Steps already done are skipped, so after an error fix the cause and run the
same line again. When it says `Done`, start with:

```bash
conda activate easiermode
easiermode gui
```

## Start here: let an AI assistant guide you (recommended)

easiermode is made to be used together with an AI assistant (an LLM such as Claude). The assistant must
**read the guide first**, then it asks you what it needs and gives or runs the exact commands. You do not need
to know the terminal well.

**With Claude Code** (it runs the commands on your workstation): clone easiermode (Step 1 below), open Claude
Code in that folder and paste:

> Read USER_GUIDE.md first and follow it. Then set up easiermode and run my first dataset. Ask me what you need.

**With Claude chat or another chat assistant** (you run the commands yourself, also on an HPC where AI agents
are not allowed): upload `USER_GUIDE.md` (from this repository) and paste:

> Read this guide first and follow it. Ask me what you need, then give me the exact commands to copy, in as
> few blocks as possible. I will paste the output back.

Already set up and something went wrong? Give the assistant `docs/TROUBLESHOOTING.md` too, with the output of
`easiermode status` and the last 30 lines of the newest log.

**Using an AI agent (such as Claude Code)? Then, after the clone in Step 1, you do not need the rest of this page:** the agent reads the
guide and does the steps below for you. The rest is for doing it by hand, and for looking things up.

## What you need

- Linux with an NVIDIA GPU: a workstation, or an HPC cluster with Slurm.
- `conda` (Miniforge or Miniconda). Check: `conda --version` prints a version.
- About 40 GB free for easiermode and its tools, and about 11 GB per tilt series for the results.
- Raw data from SerialEM: one `.mdoc` per tilt series and its TIFF movies, plus the gain reference (found
  automatically).
- **Built and tested for a Gatan K3 camera (super-resolution, TIFF movies) with SerialEM.** Other cameras and
  formats (Falcon `.mrc` or `.eer`, Thermo Fisher Tomography 5) are not tested yet: easiermode warns when it
  sees them, and the gain, pixel binning, EER frame grouping and tilt axis may then be wrong. The tilt axis
  differs between microscopes: for other data easiermode stops and asks for `--tilt-axis <degrees>`.
- **Not for people who already use easymode on their own** (in the same user account). easymode keeps its
  settings in `~/easymode/settings.txt`, and easiermode sets the AreTomo3 there to its own; your own easymode
  runs would then use a different AreTomo3 without telling you. Use easymode directly instead, or easiermode
  from another user account.

## Step by step

In the commands below, replace every `<...>` with a real path. `<easiermode>` is the folder you clone into.

### Step 1. Get easiermode (once)

Your lab already has an easiermode folder with its tools installed? Use that one and go to Step 2.

```bash
git clone https://github.com/asav9/easiermode.git <easiermode>
```

### Step 2. Make your conda environment (once per person, about 3 min)

```bash
conda env create -f <easiermode>/environment.yml -y
conda activate easiermode
pip install -e <easiermode>
easiermode --version
```

Expect `easiermode 0.1.0` (or newer) and the folder you cloned into.

### Step 3. Install the tools (once per install, 30-60 min, about 35 GB)

Skip this if your lab's easiermode folder already has a `tools/` folder. Otherwise, on a machine with a GPU:

```bash
bash <easiermode>/scripts/install_tools.sh            # shows the plan, installs nothing
bash <easiermode>/scripts/install_tools.sh --apply    # installs WarpTools, easymode, AreTomo3, MissAlignment
```

The tools go into `<easiermode>/tools`. Details and other places: `USER_GUIDE.md` section 3c.

### Step 4. Try it on two tilt series first (recommended, about 15 min)

Write the names of two tilt series into a text file (one per line, e.g. `TS_1` and `TS_2`), then:

```bash
easiermode run --src <raw data folder> --work <new working folder> --apix <A per pixel> --dose <e/A^2 per tilt> --keep <file> --apply
```

- `--src`: the folder with the `.mdoc` files and movies (only read).
- `--work`: a NEW, empty folder in your own space.
- `--apix`: pixel size of the movie frames (Krios K3 super-resolution: `0.925`).
- `--dose`: exposure of ONE tilt image (not per frame, not the total), e.g. `3.7`.

The first run also sets up your personal settings (`~/.easiermode/settings.yaml`) by itself.
It ends with `RESULT: easiermode run finished`. Open the tomograms (Step 6) and check that they look right.

### Step 5. Run the whole dataset

Prefer a window to typing? `easiermode gui` asks for the folders and options and writes the commands below for
you to copy; its Project tab can also run them (Dry-run, then Run after you confirm) and its Post tab runs
denoising on finished tomograms.

The same command in a new working folder, without `--keep`, and with the options you want:

```bash
easiermode run --src <raw data folder> --work <working folder> --apix 0.925 --dose 3.7 --denoise iso --apply
```

| Option | Default | What it does |
|---|---|---|
| `--thickness <A>` | 3000 | tomogram thickness (e.g. 2000 for a thin lamella, 5000 for a thick sample). Lamella pretilt is not corrected, so a lamella lies tilted and needs extra room: check an XZ slice |
| `--denoise iso` | off | denoise after the reconstruction: `iso` (distilled from IsoNet2, fills the missing wedge; recommended), `ddw` (distilled from DeepDeWedge, also fills the wedge), `n2n` (noise2noise, denoising only) or `cryocare` (cryoCARE trained on this dataset's half tomograms: about 1 h of GPU once, sharper on thick samples; needs the cryoCARE env, `scripts/install_cryocare.sh`) or `icecream` (IceCream trained on this dataset: also fills the missing wedge, sharpest membranes, but smooths away part of the fine detail; about 11.5 h of GPU once on 1 GPU, half on 2; needs `scripts/install_icecream.sh`) or `cryocare_icecream` (cryoCARE first, then IceCream trained on the cryoCARE-denoised halves: the cleanest, highest-contrast membranes, good to see and segment, but it removes the most real signal, so measure on `cryocare`; it also writes the cryoCARE-only tomograms to `denoised_cryocare/`, to compare and to use them if IceCream on top is not better (`denoise.cryocare_full: false` skips them); needs both envs; cost of both, plus about 5 min per tomogram for cryoCARE on each half) |
| `--missalignment pretrained` | off | better tilt-series alignment with MissAlignment (+ about 3 min per tilt series) |
| `--segment membrane,ribosome` | off | segment these easymode features after the reconstruction |
| `--tilt-axis <deg>` | -84.2 (Krios + K3) | needed for data from another microscope or camera: ask your facility, or use `--tilt-axis measure` (AreTomo3 measures it on a few tilt series, prints it and stops; then run again with that value). `init`/`run` stop and ask for it when the mdocs look like another microscope |
| `--gain <file>` | found automatically | the gain reference, if the automatic choice is wrong |
| `--defects auto` | auto (new projects) | hot/dead camera pixels go into a defect map for WarpTools (`none` = no map, or give a map file). On a project that ran without a map, `--defects auto` looks for them first and, if it finds any, redoes everything from motion correction |

Time: about 4 min per tilt series per GPU for the reconstruction, plus about 3 min each for MissAlignment and
denoising. All GPUs of the machine are used.

Tilt series that cannot be used are left out by themselves, with a WARNING that names them: aborted
acquisitions with fewer than 10 tilts (at linking), and tilt series AreTomo3 cannot align (at most 10 % of
them; more than that stops the run, because it points to a wrong setting).

### Step 6. Look at the results

```bash
easiermode status --config <working folder>/easiermode.yaml
```

| Folder in `<working folder>` | What is in it |
|---|---|
| `warp_tiltseries/reconstruction/` | the tomograms (`<tilt series>_10.00Apx.mrc`) |
| `denoised_iso/` | denoised tomograms (with `--denoise iso`) |
| `cryocare/` | with `--denoise cryocare`: the trained model (`model/cryocare.tar.gz`, reused by later runs), its settings and logs |
| `cryocare_halves/`, `icecream_cc/` | with `--denoise cryocare_icecream`: the cryoCARE-denoised half tomograms (twice the size of the tomograms; delete when the project is done) and the IceCream model trained on them |
| `icecream/` | with `--denoise icecream`: the trained model (`model/`, checkpoints every 5000 iterations), tilt angles (`angles/*.tlt`), settings and logs |
| `segmented/` | segmentations (with `--segment`) |
| `validation/report.html` | a report per tilt series; `validation/pass_list.txt` lists the ones that passed every check |
| `easiermode_recon_<time>.log` | the full log of each run |

### Step 7. Change something and run again

Run the same `easiermode run` command again with the option changed. easiermode compares with the last finished
run and redoes only what the change needs:

| You changed | What runs again |
|---|---|
| nothing | nothing (`Nothing to run`) |
| a run that stopped (time limit, error, closed terminal) | it continues where it stopped |
| `--missalignment` | import, MissAlignment, CTF, tomograms, then denoise |
| `--thickness` | the tomograms, then denoise |
| `--denoise`, `--segment` | only denoise / segmentation |
| `--apix`, `--dose`, `--gain`, `--tilt-axis` | everything |
| `--defects auto` on a project that ran without a defect map | everything, when hot/dead pixels are found (nothing otherwise) |

Earlier denoised tomograms are kept: when the tomograms were remade, the new ones go to `denoised_iso_2/`,
then `_3`, ..., so you can compare. Without `--apply`, `run` only says what it would redo.

### Step 8. Denoise or segment tomograms you already have

```bash
easiermode post --config <working folder>/easiermode.yaml --denoise --method cryocare --apply
```

`post` works on the finished tomograms only (validate, denoise, segment); the reconstruction is not touched.
Use it to try another denoising method (`--method iso|ddw|n2n|cryocare|icecream|cryocare_icecream`, each into its
own `denoised_<method>/`), a few tilt series only (`--ts TS_14_ts_001 TS_11_ts_001`), or segmentation
(`--segment`; `--features membrane,mitochondrion` segments several features in one run, `--segment-input
raw|denoised` picks the tomograms; both override easiermode.yaml for this run only). On an HPC cluster:
`easiermode sbatch post --config <working folder>/easiermode.yaml --apply` writes the job script to submit.

## On an HPC cluster

- **Interactive GPU session** (simplest): open a session on a GPU node, `conda activate easiermode`, and run the
  same `easiermode run ... --apply` as above. If the session ends before the run does, open a new one and run the
  same command again: it continues.
- **Batch jobs** (you can log out): once, tell easiermode your GPU partition with
  `easiermode setup --partition <partition> --apply`. Then run `easiermode run ... --apply` on the login node: it
  does the light steps, writes a chain of Slurm jobs and prints the one line to submit them. easiermode never
  submits jobs by itself. Follow with `easiermode status` (please run `squeue` at most once a minute).

Details: `QUICKSTART.md` (one page) and `USER_GUIDE.md` (everything). With an AI assistant: give it
`USER_GUIDE.md`; it asks what it needs and writes the exact commands for you.

## If something goes wrong

1. `easiermode status --config <working folder>/easiermode.yaml` says how far it got.
2. The last lines of the newest `easiermode_recon_*.log` say why it stopped and what to do.
3. `docs/TROUBLESHOOTING.md` lists known problems and their fixes.

Asking someone for help? Send them the output of `easiermode status` and the last 30 lines of that log.

## Cleaning up (free disk space)

A finished project uses about 11 GB per tilt series. Your raw data is never part of it (only links). Measured
per tilt series of about 35 tilts, 300 nm thick:

| Where in `<working folder>` | Size | Delete? |
|---|---|---|
| `warp_frameseries/` | ~5.5 GB | **Keep.** Motion-corrected tilts; every later step reads them and remaking them takes hours. |
| `warp_tiltseries/reconstruction/*.mrc` | ~0.5 GB | **Keep.** Your tomograms. |
| `warp_tiltseries/*.xml`, `easiermode.yaml`, the logs, `mdoc_clean/`, `raw_frames/`, `tomostar/` | small | **Keep.** The record of how everything was made (`raw_frames/` holds only links). |
| `warp_tiltseries/tiltstack/<TS>/<TS>.st` and `<TS>_Vol.mrc` | ~4 GB | When the tomograms are final. Keep the `.aln` file and the `_Imod/` folder next to them. Only a run that aligns again (`--apix`, `--dose`, `--gain`, `--tilt-axis` changed) needs them, and then remakes them by itself (about 20 s per tilt series). |
| `warp_tiltseries/reconstruction/even/` and `odd/` | ~1 GB | Half tomograms. Needed by `--denoise cryocare` (it trains on them) and for your own denoiser training; the easymode methods (iso, ddw, n2n) denoise the full tomogram. |
| `missalignment_old_<time>/`, `warp_tiltseries/xml_before_missalignment_<time>/` | small to medium | Backups that easiermode made before a newer run; delete when you are happy with the new results. |
| `denoised_iso_2/`, `_3/`, ... | ~1 GB | Earlier denoised versions you kept for comparison; delete the ones you do not need. |

Check the size first, then delete (example for the stacks; `<working folder>` as in the steps above):

```bash
du -ch <working folder>/warp_tiltseries/tiltstack/*/*.st <working folder>/warp_tiltseries/tiltstack/*/*_Vol.mrc | tail -1
rm <working folder>/warp_tiltseries/tiltstack/*/*.st <working folder>/warp_tiltseries/tiltstack/*/*_Vol.mrc
```

Deleting is final. Never delete inside your raw data folder, and never delete `warp_frameseries/`.

## Updating

```bash
git -C <easiermode> pull
```

Your tools, settings and projects stay as they are; nothing to reinstall. (A lab's shared folder is updated by
the person who installed it.)

## Removing easiermode

Your projects (working folders) and raw data are separate and stay; delete a project folder by hand when you no
longer need it. To remove easiermode itself:

```bash
conda env remove -n easiermode -y      # your easiermode conda environment
rm -r ~/.easiermode                    # your personal settings
rm -r <easiermode>                     # the folder you cloned, with its tools/ (about 35 GB)
```

- Using your lab's shared easiermode folder? Run only the first two lines; the shared folder belongs to the person
  who installed it.
- easiermode also wrote your `~/easymode/settings.txt` (which AreTomo3 easymode uses): `rm -r ~/easymode`
  removes it, together with the easymode models it downloaded.

## All commands

Two commands are all most people need:

| Main command | What it does |
|---|---|
| `run` | everything from the raw data: settings, links, gain, reconstruction, validation, then denoise/segment if asked; run it again after a change and it redoes only what the change needs |
| `post` | on tomograms that exist: validate, denoise (`--method` iso, ddw, n2n or cryocare), segment; skips the tilt series marked "exclude" in `<work>/tomogram_choice.txt` (the gui's Tomograms tab) unless `--ts`/`--best` name tilt series |
| `gui` | a window: fill in the folders, optics, denoise and segmentation, and it writes the `run`/`post` commands to copy; tabs in order: Tools (the tools in use; installs and connects them; also alone before anything is installed: `bash scripts/setup_gui.sh`), Project (writes the `run` command, or runs it here: "Dry-run" shows the plan, "Run" starts it after you confirm, with the cost, and "Stop" stops it; while it runs, a blue line over the output says the step, items done, the step's total time, time left and when it ends (from the tool's own estimate), and the whole run so far; on an HPC login node `run --apply` does the light steps and writes the Slurm job for the reconstruction, with the line to submit it), Post (dry-runs and then runs denoise / segment / destripe on a finished project, after you confirm), Tomograms (central slices of a project's tomograms or of one denoised version with the validation numbers; "also:" under each picture names its other versions; click one for XY with a Z slider, XZ and "open in 3dmod", and "Compare with" to see a second version (e.g. reconstruction vs a denoised one) side by side at the same Z (the slider is smooth once the tomogram is read, a few seconds; mouse wheel on the picture zooms in up to 8x at full resolution, drag moves, double-click shows all, Up/Down step through Z); "Save GIF..." writes a looping GIF through Z (of one or both versions) to `<work>/gifs/`; untick "keep" to exclude a tilt series, saved in `<work>/tomogram_choice.txt`, which `easiermode post` then skips unless `--ts`/`--best` name tilt series; "Tidy up" MOVES the files of excluded tilt series or a whole `denoised_*/` version to `<work>/_excluded/`, after showing what and how many GB, and "Put everything back" undoes it; nothing is deleted there; never raw data, `warp_frameseries/` or models); each tab shows its progress in percent at the bottom; a tab scrolls (bar on the right) when the window is smaller than its content, and the output boxes have their own scroll bars ( needs a desktop, e.g. an Open OnDemand interactive desktop on an HPC; `--work <folder>` opens a project) |
| `destripe` | remove horizontal bands (slow brightness changes along Y, the same in every Z) from denoised or raw tomograms into `<folder>_destriped/` (CPU) |

The other commands are the parts of `run`; you need them only to do one part by hand.

| Command | What it does |
|---|---|
| `setup` | your personal settings: where the tools are, Slurm partition (`run` does it the first time) |
| `init` | writes the project config `<work>/easiermode.yaml` (run again to change options; other values stay) |
| `link` | links raw movies and cleaned `.mdoc` files into the working folder (`--check` to verify) |
| `gain` | prepares the gain reference |
| `defects` | finds hot/dead camera pixels in the movies and writes a defect map for WarpTools (`recon` does it by itself at step 1 while `acquisition.defects: auto`, the default) |
| `wrapper` | lets easymode read the easiermode settings (once per easymode install; backup first) |
| `recon` | the reconstruction: motion/CTF, alignment, MissAlignment, tomograms, then validate/denoise/segment (`--steps 00011111` to start at a given step) |
| `resume` | continues a stopped reconstruction |
| `axis` | checks for tilt series recorded 180 degrees rotated, and fixes them; `--measure`: measures an unknown tilt axis with AreTomo3 |
| `validate` | the validation report |
| `status` | progress of a project (`--tools`: checks the tools and GPUs too) |
| `sbatch` | writes Slurm job scripts (`recon`, `post`, `resume`) for you to submit |

Every command: `easiermode <command> --help`. Rules for AI assistants working on this repo: `CLAUDE.md`.

## Tests

```bash
conda activate easiermode
python -m pytest -q <repo>/tests
```

## License

Copyright (C) 2026 Van Andel Institute. easiermode is free software under the GNU General Public License,
version 3 or (at your option) any later version (`GPL-3.0-or-later`); full text in `LICENSE`. It comes with NO
WARRANTY. Third-party notices and the record of the changes easiermode makes to easymode's `warp_wrapper.py` are in
`NOTICE.md`.

## Built on

easiermode was developed with the help of Claude Code (Anthropic), an AI coding assistant.

easiermode only drives these tools; it does not include them (they are downloaded from their own sources, with
their own licenses and notices). The tools' authors do not endorse easiermode; their names appear here only to
cite their work. Please cite them when you publish results made with easiermode.

| Tool | License | Cite |
|---|---|---|
| Warp / WarpTools | GPL-3.0 | Tegunov D, Cramer P. Real-time cryo-electron microscopy data preprocessing with Warp. *Nat Methods* 16, 1146-1152 (2019). [doi:10.1038/s41592-019-0580-y](https://doi.org/10.1038/s41592-019-0580-y) |
| | | Tegunov D, Xue L, Dienemann C, Cramer P, Mahamid J. Multi-particle cryo-EM refinement with M visualizes ribosome-antibiotic complex at 3.5 A in cells. *Nat Methods* 18, 186-193 (2021). [doi:10.1038/s41592-020-01054-7](https://doi.org/10.1038/s41592-020-01054-7) |
| AreTomo3 | BSD-3-Clause | Peck A, Yu Y, Paraan M, et al., Zheng S. AreTomoLive: automated reconstruction of comprehensively corrected and denoised cryo-electron tomograms in real time and at high throughput. *Nat Methods* 23, 1121-1125 (2026). [doi:10.1038/s41592-026-03093-y](https://doi.org/10.1038/s41592-026-03093-y) |
| | | Zheng S, Wolff G, Greenan G, et al., Agard DA. AreTomo: An integrated software package for automated marker-free, motion-corrected cryo-electron tomographic alignment and reconstruction. *J Struct Biol X* 6, 100068 (2022). [doi:10.1016/j.yjsbx.2022.100068](https://doi.org/10.1016/j.yjsbx.2022.100068) |
| easymode | GPL-3.0-or-later | So-Last MGF, Hale T, Burt A, Allegretti M. Easymode: general pretrained networks for cellular cryo-ET enable flexible approaches to subtomogram averaging. *bioRxiv* (2026). [doi:10.64898/2026.05.19.726344](https://doi.org/10.64898/2026.05.19.726344) |
| easymode denoiser `--denoise iso` | (part of easymode) | Distilled from IsoNet2; easymode asks to cite it when you use these tomograms: Liu YT, Fan H, Jih J, Tran L, Zhang X, Zhou ZH. IsoNet2 determines cellular structures at submolecular resolution without averaging. *bioRxiv* (2025). [doi:10.64898/2025.12.09.693325](https://doi.org/10.64898/2025.12.09.693325) |
| easymode denoiser `--denoise ddw` | (part of easymode) | Distilled from DeepDeWedge; easymode asks to cite it: Wiedemann S, Heckel R. A deep learning method for simultaneous denoising and missing wedge reconstruction in cryogenic electron tomography. *Nat Commun* 15, 8255 (2024). [doi:10.1038/s41467-024-51438-y](https://doi.org/10.1038/s41467-024-51438-y) |
| MissAlignment | BSD-3-Clause | Chaillet ML, van Loenhout J, Leung MR, Burt A, Tegunov D. MissAlignment teaches itself better cryo-ET tilt-series alignment by making it worse. *bioRxiv* (2026). [doi:10.64898/2026.04.29.721716](https://doi.org/10.64898/2026.04.29.721716) |

Preprints may since have been published in a journal; check the tool's own page for its current citation.
