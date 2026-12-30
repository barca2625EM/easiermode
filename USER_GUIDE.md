# USER_GUIDE.md — install and run easiermode (cryo-ET: raw movies -> tomograms)

**Short version: `QUICKSTART.md` (one page: install, setup, run).** Enough when your lab already installed
easiermode with its tools, and for most runs. This guide has every detail.

**Install (the normal way, everyone):**
```bash
git clone https://github.com/barca2625EM/easiermode.git <easiermode>
bash <easiermode>/scripts/easy_install.sh --apply
```
or, with buttons instead of the second line: `bash <easiermode>/scripts/setup_gui.sh`, then "Install everything
(automatic)". Details: section 3-easy. The rest of section 3 is the same, one step at a time.

One guide, three ways to use it:

1. **By hand.** Read it and copy the commands in order. Replace every `<...>` with your own value.
2. **With Claude chat** (claude.ai, any device). Upload this file and say:
   *"Read this guide. Ask me what you need, then give me the exact commands to copy, in as few blocks as possible."*
   Claude asks you questions, writes the commands with your values filled in, and checks the output you paste
   back. You run everything yourself.
3. **With Claude Code on your workstation.** Open Claude Code in the easiermode folder and say:
   *"Read USER_GUIDE.md, set up easiermode and run my first dataset."* Claude runs the commands itself and asks you
   only what it needs. (If your HPC does not allow AI agents, use 1 or 2 there.)

Words: **terminal** = the window where you type commands; **conda env** = a separate install space for one
program; **dry-run** = show what would happen, change nothing; **Slurm job** = a computation handed to the HPC.

---

## 0. Rules (everyone, every mode)

- Data must NOT be CUI or export-controlled. Confirm this for each dataset before anything touches it.
- Never write into the raw data folder, into another person's folders, or into a shared install.
- Every easiermode command that changes files only shows its plan first; it acts only with `--apply`. With
  `--apply` it still checks everything first and refuses (exit code not 0, nothing changed) when something is wrong,
  so commands can be chained with `&&`: the chain stops at the first problem.
- HPC: the submit node (where you log in) is for light work only (setup, init, link, gain, status, dry-runs).
  The tool install and heavy work (reconstruction, denoise, segment) run on a GPU node: either as a batch job
  (`sbatch`) or inside an interactive GPU session you already have (`salloc` / `srun --pty`, or a desktop session
  on a GPU node that your HPC itself provides, e.g. Open OnDemand; never set up remote access of your own). The
  user chooses which (section 2). Check jobs at most once a minute.
- Never type passwords or tokens into a chat or give them to an assistant.

---

## 1. For an AI assistant reading this file

You help a cryo-ET scientist who may be new to the terminal. Talk in their language, short and plain; explain a
technical word in one line the first time. Everything in sections 2-6 is the source of truth: use only the
commands and options written there, never invent options.
`~/easiermode` in the commands means the easiermode folder. If the user already has that folder (cloned, downloaded
or copied anywhere), use it where it is: never copy or move it, and write its absolute path wherever
`~/easiermode` appears. Its `tools/` subfolder is where the tools go by default.
If the user's lab already installed easiermode with its tools, follow `QUICKSTART.md` (it is enough for that case).
Do not make the user look up paths: `easiermode --version` prints the easiermode folder (and, after setup, the
tools folder). Never use paths from other users or examples as the user's own.

**Chat mode (you cannot run anything):**
- Ask the questions of section 2 first (all in ONE message; the user may answer in their own words, in any order).
  Ask again only about a missing or implausible answer.
- Then give as FEW blocks as possible: everything up to the next real stop in ONE code block, the commands
  joined with `&&` (so the block stops at the first failing command), every `<...>` replaced by the user's real
  values (absolute paths, no placeholders, no shell variables). Usually that is 3 blocks for the install (3b; 3c;
  3d+3e) and ONE command for a dataset (`easiermode run`, 4b-4g). A separate dry-run is not needed before `--apply`: `--apply` checks
  first and refuses on problems. Ask the user to paste the last 30 lines of the output and check them against
  the "expect" lines of every step in the block.
- Stop only for the reasons in the "Stop and ask" list below. Everything else (a `WARNING`, a `note`, a value
  that looks unusual) you mention in one line and go on.
- The user runs everything; you never get access to their machines.
- After `easiermode link` prints the number of tilt series, tell the user the cost (section 4) before the run step.
- Right before the run step, tell the user: "If the run stops before the end (time limit, node failure, error,
  closed terminal), paste the output of `easiermode status --config <work>/easiermode.yaml` and the last 30 lines
  of the newest `.out` / `.log` file here." With that, follow 4i: decide whether it was interrupted (continue
  with `easiermode resume`) or failed (find the cause first, section 6).
- If the user opens a new terminal or logs in again, give the "new terminal" lines of section 5 again.

**Agent mode (Claude Code on the user's workstation; not on an HPC that forbids AI agents):**
- Same order and checks, but you run the commands. Before installing or downloading, say what and how big and
  wait for an OK. Before GPU work, state the cost (section 4) and wait for an OK (the form's GPU line counts).
- Your shell does not read `~/.bashrc`: start every command that needs conda with
  `source <conda>/etc/profile.d/conda.sh`, or use full paths (`<conda>/envs/easiermode/bin/easiermode`).
- Look at data only after the user's "not CUI" for that dataset. Run long commands in the background, do not
  poll; read the log when they finish.
- Follow `CLAUDE.md` in the repo and your institution's rules for AI agents; they override this file.

**Stop and ask the user only when:** a command ends with an exit code other than 0, `ERROR`, `FAIL`,
`problems found` or a stack trace (explain it in plain words, use section 6, give the fix); `easiermode link`
reports missing or ambiguous frames; `easiermode wrapper` warns that the
env is SHARED (a file other people use). Just mention, do not stop: the user's dose is higher than the estimate
`easiermode link` prints (normal: that estimate is the dose at the camera; real doses on lamellae are several
times higher; only a LOWER user value is suspicious), the mdoc pixel size differs from the user's (the mdoc value
is often uncalibrated).

---

## 2. The questions (ask all at once)

Installation (once per person). Ask these FIRST, before anything else:
- Is easiermode already installed (by you earlier, or by someone in your lab)? If yes: use THAT easiermode
  folder (the tools are in its `tools/`; do not copy it). `conda activate easiermode && easiermode --version`
  shows the folder if you already have the env. Then do 3-0 instead of a new install, and ask only the first
  question below (workstation or HPC). Do not ask for the tools folder: setup takes `<easiermode>/tools` by
  default; only if the user says the tools are elsewhere, use `--tools-root <folder>`.
- Where will you run it: your **workstation** or the **HPC**? HPC: ask which of the two the user wants (neither
  is the default; easiermode itself sees where it runs and acts accordingly):
  - **interactive GPU session** you open yourself (salloc / srun --pty, or an HPC-provided desktop session on a
    GPU node, e.g. Open OnDemand): you see the progress directly and one command does everything. It stops when the session ends: its
    time limit (at most 24 h); with salloc / srun also when the terminal or connection closes (a desktop
    session keeps running when you close the browser). Then `easiermode resume` continues in a new session.
  - **batch jobs** (sbatch): you may log out; a chain of jobs continues past the 24 h limit by itself. Best for
    long runs (many tilt series, MissAlignment `train`). Progress: the job's `.out` file and `easiermode status`.
  Then, by the answer: interactive: nothing more; the user runs `easiermode run` in that session (4).
  Batch: which Slurm partition holds the user's GPU nodes (`easiermode setup --partition <name> --apply`, 3f),
  and a particular node? Each batch job takes a whole node (`--exclusive`) and all its GPUs.
- Does `conda --version` print a version in a new terminal (conda installed AND loaded by your `~/.bashrc`)?
  If not: is conda installed somewhere (`ls -d ~/miniforge3 ~/miniconda3 ~/anaconda3`)? Then 3a.
- On the machine that will do the GPU work, does `nvidia-smi` show a GPU, and which driver version? (needs NVIDIA
  driver 570 or newer). Workstation: run it there. HPC interactive GPU session: run it inside that session, on the
  GPU node (not on the login node, which has no GPU). HPC batch jobs: not asked now; the probe job in 3f answers it.
- The tools (WarpTools, easymode, AreTomo3, MissAlignment) are always installed fresh, about 35 GB, by default
  into `tools/` inside the easiermode folder. Only ask whether the user wants another place (it must have
  about 35 GB free; on the HPC, storage the compute nodes see). Do not offer existing tool envs.

Each dataset (project):

| field | example | note |
|---|---|---|
| not CUI / not export-controlled | yes | required |
| raw data folder of THIS dataset | `/data/raw/20261116_x` | the folder with the .mdoc and movie files; differs per project |
| working folder (new) | `/scratch/<you>/proj1` | your own space, outside the raw data; created by `init`; about 11 GB per tilt series; on the HPC it must be on storage the compute nodes see |
| microscope and camera | Krios + Gatan K3, TIFF, SerialEM + PACEtomo | easiermode is built and tested for this only. Anything else (SerialEM without PACEtomo, Falcon, `.eer`/`.mrc` movies, Tomography 5 / EPU): say it is not tested |
| tilt axis | -84.2 / a number / measure | ALWAYS ask, with the choices below |
| pixel size of the frames (A/px) | 0.925 | example: Krios + K3 super-resolution |
| exposure per TILT (e/A^2) | 3.7 | dose of ONE tilt image, not per frame, not total |
| tomogram thickness (A) | 3000 (default) | ask: the default is 3000 A = 300 nm; what should it be? See the choices below |
| gain reference | found automatically, or none | a Gatan `*Ref*.dm4` in the raw folder or its parent; if there are several (e.g. the next user saved one into the same folder), the one in use when the data was collected, by date, with a `WARN: gain:` line; ask only if the user wants another file or none |
| hot camera pixels | automatic, do not ask | `acquisition.defects: auto`: recon finds hot/dead camera pixels in 40 movies at step 1 and gives WarpTools a defect map (`gain/defects.mrc`); without it a hot pixel makes a line of bright dots in every tomogram slice |
| scope | test / all / test then all | see the choices below |
| MissAlignment | off / pretrained / train | see the choices below |
| denoise | off / iso / ddw / n2n / cryocare | see the choices below |
| segment | off / membrane, ribosome, ... | see the choices below |
| output folders | default | only if wanted: other folders for denoised / segmented |
| run on the GPU | yes | cost in section 4 |

Not asked: the frames per tilt (read from the mdocs).

**When asking, show the choices below with one line each on what they do and their pros and cons** (in the
user's language), so the user can choose without knowing the tools. Then recommend, and let the user decide.

Scope:
- `test`: 2 tilt series only. Fast (about 10-25 min), shows whether settings, gain and alignment are right. Not the
  final data.
- `all`: the whole dataset in one run. Use when the settings are already known to work for this kind of data.
- `test then all` (recommended for new data): the test first; if it ends without errors, the whole dataset.

MissAlignment (refines the tilt-series alignment after AreTomo3):
- `off` (default): AreTomo3 alignment only. Fastest, simplest; fine for most first looks.
- `pretrained`: uses the ready-made easymode models, no training. About +3 min per tilt series. Can help when
  AreTomo3 alignment is imperfect; the gain depends on the data, so compare a few tomograms with `off` before
  relying on it.
- `train`: trains new models on this dataset first. Best fit to the data in principle, but about 46 h of GPU (8
  iterations), needs several HPC jobs. Not for a first run.

Denoise (on the finished tomograms; about 3 min per tomogram with tta 4; easymode, pretrained, no training):
- `off` (default): raw tomograms only.
- `iso` (recommended): distilled IsoNet2 model; removes noise AND partly fills the missing wedge (less elongation
  along z). Good for viewing and for segmentation.
- `ddw`: distilled DeepDeWedge model; also fills the missing wedge. An alternative to `iso`; compare if unsure.
- `n2n`: noise2noise from the odd/even half maps; removes noise only (no wedge filling), stays closest to the data.
- `cryocare`: cryoCARE, a noise2noise network TRAINED on this dataset's odd/even half tomograms (up to 5 tilt
  series), then used on all. Removes noise only (no wedge filling). About 1 h of GPU once per project for the
  training, then about 2-3 min per tomogram; later runs reuse the model. Clearly sharper than the pretrained
  methods on thick brain lamellae (test, 2026-12). Needs the cryoCARE env (scripts/install_cryocare.sh,
  part of a new install_tools.sh install) and `recon.halfmaps: true` (the default). To train on the tilt series
  that show what you care about (e.g. myelin), list them in easiermode.yaml on one line:
  `cryocare_train: [TS_6_ts_004, TS_6_ts_008]` under `denoise:`; a changed list trains a new model.
- `icecream`: IceCream, TRAINED on this dataset's odd/even half tomograms and Warp's tilt angles (up to 5 tilt
  series, picked like cryoCARE's; or `icecream_train: [...]`). Removes noise AND fills the missing wedge: the
  sharpest membranes and the best XZ view of all methods here. But it also smooths away part of the real fine
  detail (cytoplasm), so use it for viewing and figures and cryoCARE for anything quantitative (test on thick
  brain lamellae, 2026-12). Slow: training 20000 iterations about 4.6 h on one GPU (it uses every GPU; 2 GPUs
  about half), then about 11-14 min per tomogram per GPU, 5 tomograms per call: each group of 5 is in the output
  folder when it is done (a stopped job keeps them). Needs the IceCream env (scripts/install_icecream.sh).
  Two options, also for cryocare_icecream (Post tab, Advanced card of the Project tab, `easiermode post
  --icecream-iterations N --icecream-crop 72`, or `denoise.icecream_iterations` / `denoise.icecream_crop` in
  easiermode.yaml): the training iterations (default 20000; on a brain lamella models after 5000-20000 looked
  alike and better than after 1000; 50000 is about 11.5 h; a model already trained is kept) and the predict cube
  (default 144; IceCream's own 72 is about 3x faster but leaves a faint patch pattern every 36 voxels).
- `cryocare_iso`: cryoCARE first (its model and `denoised_cryocare/`, as `cryocare`), then the pretrained `iso`
  on those cryoCARE-denoised tomograms -> `denoised_cryocare_iso/`. Less noise than `iso` alone and more of the
  missing wedge filled than either alone (brain lamella, 2026-12-28: wedge fill 0.019, against iso 0.010 and
  cryoCARE 0.006), with no second training: the cost of cryoCARE plus about 3-5 min per tomogram. Needs the
  cryoCARE env and half tomograms.
Denoised maps are for viewing, picking and segmentation; do subtomogram averaging on the raw tomograms.

Horizontal bands (bright and dark stripes across the image, about 100-200 nm apart, the same in every Z slice;
seen on some lamellae, much stronger after denoising) come from the tilt images, not from the sample: often FIB
curtains (thickness ripples across the tilt axis), which are at the same Y in every tilt.
`easiermode destripe --config <work>/easiermode.yaml --apply` writes copies without them to
`denoised_<method>_destriped/` (`--input raw` for the reconstructions -> `raw_destriped/`); with
`destripe: true` under `denoise:` it runs after every denoising. CPU only, about 1 min per tomogram. It removes only
what is the same in every Z slice, long along X (a band may be stronger on one side) and smooth (nothing finer than
about 20 nm), so it adds nothing; membranes, myelin layers and axons stay.
Or destripe BEFORE denoising: "Destripe first" (Project tab under Denoise, or the Post tab; `destripe_first: true`
under `denoise:`, or `easiermode post --destripe-first`) removes the bands from the tomograms and their even/odd
halves (-> `recon_destripe_first/`, a few s per file) and denoises those into `denoised_<method>_destripe_first/`
(cryocare_icecream: also `denoised_cryocare_destripe_first/` and `cryocare_halves_destripe_first/`). These names
never meet `denoised_<method>/` or `<folder>_destriped/`, so the results stay apart. The cryoCARE / IceCream models
are used as they are (cow brain, 2026-12-25: the old model on destriped halves looked the same as a model retrained
on them, and both about the same as destriping after denoising).
Only some tomograms have bands? Look at them in the Tomograms tab: in the large view of a denoised version
(shown first, or beside the reconstruction; a menu picks one when several are shown),
"Destripe this" writes only that tomogram to `denoised_<method>_destriped/` (about 1 min; the tomogram itself is not
changed) and, when it is done, shows it beside at once; later pick it in "+ add a version to compare" (it is
`denoised_<method>_destriped`). The command above later skips the ones done.

A FIB lamella that lies tilted in finished tomograms (reconstructed without `recon.pretilt`) can be turned flat
afterwards: `easiermode level --config <work>/easiermode.yaml --apply` (Post tab: Level card) turns each tomogram by
the lamella angle WarpTools measured in its CTF step (`PlaneNormal` in `warp_tiltseries/<ts>.xml`) about the tilt
axis (`--both`: also about X). `--input raw` (default) writes `raw_leveled/`, `--input <method>` levels
`denoised_<method>/` into `denoised_<method>_leveled/`; the angles go to `level_angles.csv` there. CPU only, about
1 min and 5 GB of memory per tomogram; the tomograms are not changed. The corners of the turned volume have no data
(mean grey) and every voxel is interpolated once, so setting the pretilt before reconstruction is better when you
can rerun it.

Segment (on the tomograms; about 1-3 min per tomogram per feature; pretrained easymode networks; writes one 3D
mask per feature and tomogram). Any of: `membrane`, `ribosome`, `microtubule`, `actin`, `intermediate_filament`,
`mitochondrion`, `mitochondrial_granule`, `nucleus`, `nuclear_envelope`, `npc` (nuclear pore), `chromatin`,
`cytoplasm`, `cytoplasmic_granule`, `lipid_droplet`, `atp_synthase`, `proteasome`, `tric`, `prohibitin`, `vault`,
`ferritin`, `mip` (microtubule inner protein), `hfimpdh`, `ice_particle`, `void` (list from easymode 1.2.7;
`easymode list` shows the current one).
- Pros: quick overview of where things are, no training, a starting point for picking.
- Cons: each feature adds time; masks for features that are rare or unlike the training data (e.g. ribosomes in
  dense tissue) can be weak or empty: always look at them. More features = longer run.
- `off` (default) if not needed now; it can be run later on the same tomograms (`easiermode post`).

Tilt axis (`--tilt-axis`): the direction, in the image, of the axis the stage tilts around. It is set by the
microscope, magnification and camera (not by the acquisition scheme, e.g. PACEtomo), and AreTomo3 gets it fixed
for every tilt series. Ask: "Which tilt axis should AreTomo3 use?"
- `-84.2` (default): the Krios + Gatan K3 easiermode was built on. Only for that microscope and camera.
- a number: the value your facility gives for AreTomo3 at this magnification and camera (often NOT the mdoc
  value: on the Krios + K3 the mdoc says 84.3 and AreTomo3 needs -84.2).
- `measure` (recommended when unknown): motion correction and tilt stacks first, then AreTomo3 searches the axis
  on 5 tilt series (about 1 min each) and easiermode drops values more than 10 degrees from 90 (failed searches; tilt axes are near 90),
  averages the rest and stops. Show the user
  the table and the value, then run the same command again with `--tilt-axis <value>` (the motion correction is
  kept). Measure once per microscope, magnification and camera; again after a service or camera change.
`init`/`run` stop with an `ERROR` about the tilt axis when the mdocs look like another microscope and no
`--tilt-axis` was given.

Tomogram thickness (`--thickness`, in A; 10 A = 1 nm): the height (z) of the reconstructed volume. Ask: "The
default is 3000 A (300 nm). What thickness do you want?"
- `3000` (default): fits many FIB lamellae (often about 150-250 nm thick).
- Larger (e.g. `4000`-`6000`): thicker samples, or lamellae with a large milling angle (the lamella lies tilted by
  its pretilt in the tomogram, which needs about 200 nm more at 15 degrees, unless `recon.pretilt` corrects it;
  section 8b, docs/TROUBLESHOOTING.md), or to be sure both lamella surfaces are inside the volume
  (a tilted or uneven lamella needs more room than its thickness). Cons: bigger files and a slower
  reconstruction, about in proportion.
- Smaller (e.g. `2000`): thin samples; smaller and faster, but anything above or below is cut off.
Not sure: keep `3000`; after the test, look at a side (XZ) view of a tomogram. If the sample touches the top or
bottom, run the test again with a larger value in a NEW working folder (finished tomograms are not redone in
the old one). The validation report also lists the thickness AreTomo3 measured (`AreTomo thickness (A)`).

Output folders: by default everything goes into the working folder; other folders only if the user wants them.

---

## 3. Install (once per person)

**3-easy. Beginners: one command does all of section 3** (the easiest way; an AI assistant should offer this
first). With conda working (3a) and the easiermode folder cloned (first line of 3b):
```bash
bash ~/easiermode/scripts/easy_install.sh            # checks and shows the plan, changes nothing
bash ~/easiermode/scripts/easy_install.sh --apply    # does it: 3b env, 3c tools, 3d+3e setup
```
It makes the `easiermode` conda env (or re-links an existing one), installs the tools into
`~/easiermode/tools` with `install_tools.sh` (skipped when `tools/VERSIONS.txt` exists; 30-60 min; no GPU needed:
without one conda is told CUDA 12.9, and the GPU machines that run the tools need driver >= 570) and runs `easiermode setup --apply`. A tool install that exists elsewhere (your lab's): add
`--tools <tools folder>` to both lines; nothing big is installed then (about 3 min). Steps already done are
skipped, so after an error fix the cause and run the same line again. Expect at the end `Done. easiermode is
installed and connected to its tools.` Then `conda activate easiermode` and `easiermode gui` (or section 4).
HPC batch-job users still do 3f once. The sections below are the same steps one by one.
The same with buttons, in a window (a desktop, or an Open OnDemand interactive desktop): `bash
~/easiermode/scripts/setup_gui.sh`: press "Install everything (automatic)" (it checks, asks once, then installs;
or "Check", then "Install"; each step's progress below). It needs only conda. Its top card shows each tool's
installed and tested version, with an Update / Install button per tool (terminal: `bash
<easiermode>/scripts/install_tools.sh --root <tools folder> --only <tool>`, a dry-run; add `--apply`). There you give the easiermode folder: a new folder gets easiermode cloned into it, your lab's easiermode
folder is used as it is (terminal: `--folder <folder>`). Later it is also the Tools tab of `easiermode gui`.

On the HPC first log in: `ssh <user name>@<cluster login host>`.

**3-0. Already installed (yours or your lab's)?** Do not install again. With `<folder>` = that easiermode
folder (the one with `tools/` inside):
```bash
conda env create -f <folder>/environment.yml -y       # only if you have no easiermode env yet
conda activate easiermode && pip install -e <folder>   # only together with the line above
easiermode --version
easiermode setup --apply
```
Expect: `easiermode folder : <folder>`, every tool line `OK`, `tools: 0 FAIL`, `RESULT: wrote` (or `already
identical`). setup takes `<folder>/tools`, makes your own `~/easymode/settings.txt` use that AreTomo3 and finds
the MissAlignment models. Tools somewhere else: `easiermode setup --tools-root <tools folder> --apply`. Then go
to section 4; write `<folder>` instead of `~/easiermode` everywhere. (`easiermode run` without any setup does
this setup by itself.)
- No `VERSIONS.txt` in the tools folder, or a tool line `FAIL` for an env or AreTomo3: the tools are
  incomplete; do 3c.

**3a. conda** (only if `conda --version` does not work):
- conda is installed but not loaded: load it now and in every new terminal (or add this line to `~/.bashrc`):
  ```bash
  source <conda folder>/etc/profile.d/conda.sh
  ```
- no conda at all (HPC: first check `module avail 2>&1 | grep -i -E "conda|miniforge"` and ask the HPC team):
  ```bash
  cd ~ && curl -L -O https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-x86_64.sh
  bash ~/Miniforge3-Linux-x86_64.sh -b -p ~/miniforge3
  source ~/miniforge3/etc/profile.d/conda.sh
  ```
Expect: `conda --version` prints a version.

**3b. easiermode and its env** (about 1 GB, 3 min). Already have the easiermode folder somewhere? Use it where it
is (do not copy it) and write its path instead of `~/easiermode` everywhere below. Otherwise get it with `git clone`.
On the HPC put it on storage with about 40 GB free (the tools go inside it, 3c), not in a small home folder.
```bash
git clone https://github.com/barca2625EM/easiermode.git ~/easiermode
conda env create -f ~/easiermode/environment.yml -y
conda activate easiermode
pip install -e ~/easiermode
easiermode --version
```
Expect: `easiermode 1.1.0` (or newer) and the line `easiermode folder : <its path>`. In every new terminal:
`conda activate easiermode`.
(Packages you once installed with `pip install --user` live in `~/.local` and are ignored by easiermode and its
tools on purpose: the env sets `PYTHONNOUSERSITE=1`. A pip line `Requirement already satisfied ... ~/.local` is
harmless for easiermode itself.)

**3c. The tools** (WarpTools, easymode, AreTomo3, MissAlignment; about 35 GB, 30-60 min, needs internet).
easiermode always uses its own fresh install with tested versions; existing warp / easymode / AreTomo3 /
miss-alignment envs are not used and not changed. Default place: `tools/` inside the easiermode folder
(the dry-run shows the free disk there). Run it on a machine with a GPU: a workstation, or on the HPC an
interactive GPU session (`nvidia-smi -L` lists a GPU). Without a GPU it stops at once and says why (conda checks
for a CUDA driver before it installs warp's PyTorch).
```bash
bash ~/easiermode/scripts/install_tools.sh            # dry-run: shows the plan and checks disk, conda, internet
bash ~/easiermode/scripts/install_tools.sh --apply    # installs (keep the terminal open)
```
HPC users who chose batch jobs can install as a job instead (on the submit node; only if the compute nodes have
internet, which the script checks first; output in `easiermode_install_<jobid>.out` in the folder you submit from):
`sbatch --gres=gpu:1 ~/easiermode/scripts/install_tools.sh --apply`. If Slurm refuses the GPU request, use an
interactive GPU session for the install (docs/TROUBLESHOOTING.md).
Another place: add `--root <new folder>` to both lines (and `--tools-root <same folder>` in 3d).
After `== 1/5 warp` the screen stays quiet for 10-20 min (the output goes to `tools/logs/`); that is normal.
If a step fails, it stops with `ERROR: the install stopped because of an error in step ...` and the last 40
lines of that step's log. Fix the cause and run the same `--apply` line again: it asks whether to delete the
unfinished `tools/` folder and start over (`y`).
Expect: `Installation complete` and the versions warp 2.0.0dev41, easymode 1.2.7, AreTomo3 2.2.2,
miss-alignment 0.3.0.
(A lab can also share one install, made once by one person: section 7. Then skip 3c and give its folder in 3d.)

**3d + 3e. Setup: write your settings** (finds `~/easiermode/tools` by itself and also points your own
`~/easymode/settings.txt` at its AreTomo3; `easiermode run` does this by itself if you skip it):
```bash
easiermode setup --apply
```
Expect: every tool line `OK`, `tools: 0 FAIL`, and `~/.easiermode/settings.yaml` written (`already
identical` when nothing changed; changed settings are written and the old file is kept as `.bak`).

**3f. HPC batch jobs only, first time: which GPUs does a job get?** (two tiny jobs, about 1 min each; in an
interactive GPU session `nvidia-smi -L` there already answered this)
Ask the user which **partition** their GPU jobs use (their lab's GPU nodes; inside a running GPU session
`scontrol show job $SLURM_JOB_ID | grep Partition` shows it; else ask the HPC team).
```bash
cd ~ && sbatch --partition=<GPU partition> ~/easiermode/scripts/hpc_gpu_probe.sbatch
sbatch --partition=<GPU partition> --gres=gpu:1 ~/easiermode/scripts/hpc_gpu_probe.sbatch
cat ~/easiermode_gpu_probe_*.out          # after a minute
```
Expect: `nvidia-smi -L` lists GPUs and the driver is 570 or newer. easiermode remembers the partition when
`easiermode setup --apply` (or the first `easiermode run`) runs inside a GPU session; else
`easiermode setup --partition <GPU partition> --apply`. A project's `slurm.partition` overrides it.
Jobs written by `easiermode sbatch` ask for a whole node (`--exclusive`, `slurm.exclusive: true`): this Slurm
does not count GPUs, so on a shared node two jobs could use the same GPU. The job waits until a node is free,
then uses all its GPUs. Set `slurm.exclusive: false` only if your nodes must be shared. If the `--gres` job worked, you may also ask for N GPUs
with `slurm.gres: "gpu:<N>"`. If it was refused (the cluster has no GPU GRES), leave `gres: null`: the job then
sees every GPU of its node, which is fine on your own lab's node; on a node shared with other people, ask your
HPC team. (easiermode adds no `--constraint` by default: many clusters define no GPU feature and refuse it.)

**A specific node** (for example the one with 4 GPUs, or not the one your other run uses). Options given on the
command line win over the lines in the script:
```bash
sbatch --nodelist=<node> <working folder>/slurm/easiermode_recon_<time>.sbatch    # only this node
sbatch --exclude=<node> <working folder>/slurm/easiermode_recon_<time>.sbatch     # any node but this one
sbatch --partition=<other partition> <working folder>/slurm/easiermode_recon_<time>.sbatch
```
An interactive GPU session on a chosen node: `salloc --partition=<GPU partition> --nodelist=<node> --exclusive
--time=24:00:00` (or pick the node in your HPC's desktop-session form). Node names: `sinfo -p <GPU partition> -N`.

Installation is complete when 3b, 3c, 3d (0 FAIL) and 3e are done (or 3-0 ended with 0 FAIL and the setup `--apply`).

---

## 4. Run a dataset

**Cost** (measured on one RTX 6000 Ada): reconstruction about 4 min per tilt series (37 tilt series: 2.5 h);
MissAlignment pretrained +3 min per tilt series; denoise about 3 min per tomogram (tta 4, measured on an L40S); segment 1-3 min per
tomogram per feature. Disk about 11 GB per tilt series. HPC jobs may run at most 24 h.

**4a. Test scope only: pick 2 tilt series.** List the tilt-series names and put two of them in a text file
(if the data mixes TS numbers with 1 and 2 digits, pick one of each, e.g. TS_1_ts_001 and
TS_10_ts_001, so the test covers it):
```bash
ls <raw> | grep -E '_ts_[0-9]+\.mrc\.mdoc$' | sed 's/\.mrc\.mdoc$//' | head -40
printf '<name1>\n<name2>\n' > <work>.keep_2ts.txt      # e.g. TS_1_ts_001
```

**4b-4g in ONE command: `easiermode run`.** It does init, link, link check, gain, wrapper and the
reconstruction in order. Each step checks first; `run` stops at the first real problem and says at which step.
Steps already done (same project file, links there, gain written, easymode patched) are fine, so after a fix the
same command can simply be run again. For a test add `--keep <work>.keep_2ts.txt`. The gain reference is found
automatically (`--gain <file>` for another one, `--gain none` if the movies need none). Several gain files: it
takes the one in use when the tilt series were collected (SerialEM puts the time it was first used in the name,
e.g. `..._Oct16_11.04.53.dm4`; compared with `DateTime` in the mdocs) and prints `WARN: gain:` with its choice;
check it. If the gain changed DURING the dataset, the warning says so: split it into two projects (new working
folders) with `--keep` and `--gain`.
```bash
easiermode run --src <raw> --work <work> --apix <apix> --dose <dose> --tilt-axis <-84.2|deg|measure> --thickness <A, default 3000> \
     --missalignment <off|pretrained|train> --denoise <off|iso|ddw|n2n|cryocare> --segment <membrane,ribosome> --apply
```
Where it runs:
- **Workstation, or an HPC interactive GPU session** (`salloc` / `srun --pty` or an HPC-provided desktop session on a GPU
  node; `echo $SLURM_JOB_ID` prints a number and `nvidia-smi -L` lists a GPU): all steps, the reconstruction
  included (keep the session running; about the time in "Cost" above).
- **HPC submit node** (site hpc, not inside a Slurm job): the light steps, then it writes a chain of batch jobs
  for the reconstruction (`--chain 3` by default, see 4g) and prints on its last lines
  `submit (on the HPC submit node):  bash <file>`: run that line. easiermode never submits jobs itself.
  If you chose an interactive session instead: do not submit; open the GPU session and run the same command there
  (finished steps are skipped).
Without `--apply` it only shows the project file it would write.
GPUs: automatic. With `compute.gpus: null` (the default in `easiermode.yaml`) every run, and every
`easiermode resume`, counts the GPUs it sees (`nvidia-smi -L`; inside a Slurm job only the GPUs Slurm gave the
job) and uses all of them: AreTomo3 aligns one tilt series per GPU at the same time, and MissAlignment gets all
of them. So an interactive session with 2 GPUs uses both, and a later session with 1 GPU simply continues with
one. The `GPUs :` line of the recon output shows which are used (e.g. `[0, 1]`). Only a fixed list such as
`gpus: [0, 1]` in the project file overrides this (then those GPUs must exist in every session). Batch jobs:
each job takes a whole node (`--exclusive`, see 3f) and so all its GPUs.

What each step does and what to expect:
- **4b. init** writes the project file `<work>/easiermode.yaml`. Leave out `--denoise` / `--segment` if not
  wanted. The `gain reference` line says which file it found. Optional: `--denoise-out <folder>`, `--segment-out <folder>`.
  Expect: `tools: 0 FAIL`, your values under `[3]`, `RESULT: wrote`. Run again with other values, it rewrites
  the file (the old one is kept as `easiermode.yaml.bak_<time>`); with the same values it says `already identical`.
- **4c. link** links the raw movies and cleans the mdocs (the raw data is never changed). Expect: the number of
  tilt series, `frames per tilt` (information only: motion correction always uses 20 time points, also for
  datasets that mix 20 and 51 frames), a dose estimate (see the stop rule in
  section 1), `RESULT: done`, then `link folder is valid`.
  If the TS numbers have different digit counts (TS_1 ... TS_22), the working folder uses padded names
  (`TS_01_ts_001`) so that TS_1 and TS_10 can never be confused; the raw files keep their names. The `names:`
  line says so, and `easiermode_link_report.csv` lists both names (`ts`, `raw_name`).
  A working folder that has clean mdocs from an earlier link with other names or another keep list is refused:
  use a new working folder.
- **4d. gain** (only with a gain reference) converts the .dm4 to `gain/gain.mrc` as stored (orientation
  `none`, right for the Krios K3 data so far). Expect: `wrote .../gain.mrc`, `RESULT: done` (a gain that is
  already there is kept: `already exists: kept`).
  (`--orientation test` sums some movies and picks the orientation that fits them.)
- **4e. wrapper** patches easymode once per tool install (skip with a shared install, patched already). Expect:
  a backup path and `RESULT: done`, or `already patched`. Undo: `easiermode wrapper --config
  <work>/easiermode.yaml --restore --apply`.
- **4f. recon** without `--apply` checks the whole run without running it. Expect: a `Settings` block with your
  values and `RESULT: dry-run`. `warp_wrapper.py is not patched` -> 4e.

Wrong value in the project (e.g. the dose)? Run init again with `--src`, `--work` and just that option (values
and edits by hand you do not give again are kept and listed), or edit that line in `<work>/easiermode.yaml`.
From here on the commands below use `$P` for `<work>/easiermode.yaml` (by hand: `P=<work>/easiermode.yaml`;
in chat mode write the full path instead).

**4g. Run it** (only needed by hand when you did not use `easiermode run`, or to run the reconstruction again).
Workstation (keep the terminal open; also logged to `<work>/easiermode_recon_<time>.log`):
```bash
easiermode recon --config $P --apply
```
HPC, interactive GPU session (`salloc` / `srun --pty`, or an HPC-provided desktop session on a GPU node): check that you
are inside the GPU job (`echo $SLURM_JOB_ID` prints a number, `nvidia-smi -L` lists a GPU), then run it as on a workstation: `easiermode recon --config $P --apply`. Keep the session open; when the
session's time is over the run stops and `easiermode resume` (4i) continues it in a new session.

HPC, batch jobs (you may log out). Each job asks for 16 CPUs, 128 GB memory, 12 h and a GPU node; change these in the `slurm:`
section of `<work>/easiermode.yaml` if needed (`time_recon`, at most 24 h). Jobs can be stopped by the time limit
or a node failure, so submit a **chain**: job 1 runs the reconstruction; jobs 2..N wait and start only if the job
before did not finish, and continue exactly where it stopped (`easiermode resume`). Waiting jobs that are not
needed are removed by Slurm. `--chain 2` is enough for most runs; MissAlignment `train` (about 46 h): set
`time_recon: "23:00:00"` and use `--chain 4`.
```bash
easiermode sbatch recon --config $P --chain 2 --apply
```
It prints on its last line `submit (on the HPC submit node):  bash <file>`: run that line. Then:
```bash
squeue -u $USER                                # at most once a minute
easiermode status --config $P
```
The run does everything in order: motion/CTF, AreTomo3 alignment, tilt-axis check, MissAlignment (if on),
tomograms, validation, denoise and segment (if on). Expect at the end: exit code 0.

**4h. Progress and results:**
```bash
easiermode status --config $P
```
- tomograms: `<work>/warp_tiltseries/reconstruction/*_10.00Apx.mrc`
- validation report: `<work>/validation/report.html`; good tilt series: `<work>/validation/pass_list.txt`
- denoised: `<work>/denoised_<method>/`; segmentations: `<work>/segmented/` of the raw tomograms,
  `<work>/segmented_<method>/` of a denoise method's tomograms (or your output folders)
- denoise / segment / destripe / level run later on a finished project (`easiermode post`, `destripe`,
  `level`; the Post tab): `easiermode status --config $P --post-job` shows only the last such job, step by
  step, with the options of that run (e.g. `--segment-input`). The Post tab's progress card shows the same.

Look at one tomogram (IMOD `3dmod`, napari) before using the rest.
The Projects tab of `easiermode gui` (it opens there) lists the projects you worked on, newest first, with the
last run, the number of tomograms and the raw data folder; double-click one and the Project, Post, Maps and
Tomograms tabs all use it (its raw data folder comes from its `easiermode.yaml`). Projects made before, or on
another computer: "Add a project..." (one working folder) or "Look for projects in a folder..." (that folder and
one level down). "Remove from the list" only takes it out of the list; nothing is deleted. The list is
`~/.easiermode/recent_projects.txt`.
"Size..." shows how much space a project takes, per folder (click a folder to see what is in it), with a short
note on what each big folder is. It measures only when you click "Measure now" (it reads the file list, never the
files; links to the raw movies are not counted); on a network disk a big project (tens of thousands of files)
takes a few minutes. The last result stays in the "Size (measured)" column with its date
(`~/.easiermode/folder_sizes.json`); nothing in the project is changed.
"Copy for viewing..." (or `easiermode copy-view --work <working folder> --to <folder> --apply`) copies what the
viewer needs to a place you choose (your laptop's disk: much faster to look at than over the network): the
tomograms, the denoised versions and segmentations you tick, the validation report and thumbnails; not the movies,
frames, tilt stacks, half tomograms or models (about 0.5-1.3 GB per tomogram per version, against more than 10 GB
per tilt series for the whole project). It shows the size and the free space first; copying again copies only what
is new. The copy is marked in its `easiermode.yaml` (`viewer_copy:`): it opens in the Tomograms tab, and
`run`/`post` refuse it (they work on the original). Keep/exclude ticked on a copy stays in the copy. The SerialEM
maps are not copied: the Maps tab reads them from the raw data folder, also when that share is mounted under
another path (e.g. `/Volumes/<share>` on a Mac). The Export tab has the same "Copy for viewing..." button.
The **Export tab** (also in `easiermode view`; or `easiermode export --work <working folder> --format mp4 --apply`)
makes one file per tomogram of a version, to show them to people who have no viewer: **MP4** (a short movie through
Z, H.264: opens on a Mac in QuickTime and Keynote, on Windows, in PowerPoint, browsers and chats; about 3x smaller
than a GIF), **MOV** (the same movie for QuickTime), **GIF** (opens anywhere; bigger, 64 gray levels), **PNG** (one
picture: the middle) or **TIF** (the frames as a stack for Fiji / ImageJ). "Beside them" puts another version next
to it (e.g. the reconstruction). Each frame shows the whole XY field and is the mean of 5 slices: the whole tomogram
from bottom to top, every 4th slice (a GIF goes up and down again). Quality: Small (400 px), Standard (800 px, default) or Full
size (the tomogram's own size, sharpest; at 400 px fine layers such as myelin blur). All can be changed. It shows the plan first (how many files, about how many MB), leaves out the
tilt series excluded in the Tomograms tab, keeps files that exist, and writes only into a sub-folder per version and
format of the folder you choose (default `<work>/export/`, e.g. `export/denoised_cryocare_mp4/`; easy to hand on
as a whole). Each tomogram is read whole once (about 1 GB; 5-30 s on a local disk), so run it where
the data are; on the HPC that is a Slurm job (an interactive desktop counts), not the submit node. The movies use
ffmpeg from `imageio-ffmpeg` in the easiermode env; an env made earlier gets it when you run
`scripts/easy_install.sh --apply` again (or `pip install imageio-ffmpeg` in it).
The **Video tab** (also in `easiermode view`; or `easiermode video --work <working folder> --apply`) makes a
ChimeraX movie of one tomogram with its segmentations: the tomogram as one slice going up through Z, then down again
while the segmentations (surfaces) build up behind it, the tomogram hidden and the segmentations turned once around,
a move to an end angle and a clipping plane sweeping through. It needs **ChimeraX** (free for academic use) on the
computer that makes it, e.g. a workstation: the movie is drawn in a ChimeraX window that closes itself (graphics
card: a 40 s movie at 1920x1080 in about 2.5 min); without a screen ChimeraX draws on the CPU, about 20x slower.
Set the looks while watching a preview (ChimeraX draws it off screen in 1-3 s): the tomogram's contrast, step and Z
range; the easymode segmentations of that tilt series (every `segmented*/` folder, e.g. `segmented_cryocare_iso/`)
are listed by themselves, also ones made after its settings were saved; for each segmentation level (easymode's
are 0-255: about 128), colour, dust size and step ("Add a
segmentation file..." takes others, e.g. from AIS or Amira; another grid or pixel size is put on the tomogram's
grid); the end angle and the clip range. "Work on a copy on this computer" first copies the tomogram and the
segmentations of that tilt series to a local folder (default `~/easiermode_video_cache/`; a file that is there is
not copied again): much faster than reading them over a network share. "Make movie" saves the settings in
`<work>/export/video_settings/<tilt series>.json` and writes `<work>/export/<version>_video/<tilt series>_<version>.mp4`
with its ChimeraX script (`.cxc`: open it in ChimeraX to make the movie there again). `easiermode video` makes the
movies of the tilt series with saved settings (`--ts` names others, `--like <tilt series>` uses one's settings for
all).
With a desktop, the Tomograms tab of `easiermode gui` shows the central slice of every tomogram (or of one
denoised version, picked in "Show") with its validation numbers; "also:" under a picture names the other versions
of that tomogram. Tomograms written while the tab is open (a denoising still running) appear when you open the
tab again, open the "+ add a version" menu, or when a Run / Post of this window ends (these only look at the
folders' change times; nothing runs in the background). "Refresh" always reads the lists, the validation numbers,
keep/exclude and the segmentations again (folder times are not reliable on a network share) and says what it found:
new tomograms, ones written again under the same name (their pictures are made again), ones gone. The large view's pictures grow and
shrink with its window. Double-click one for a large view; there "+ add a version to compare" puts more versions (for
example the reconstruction next to two denoising methods, up to 5 pictures) side by side at the same Z, and the
small x next to a name takes it away again; when easymode segmented this tilt series (`<work>/segmented*/`),
"Segmentation on top" paints each ticked feature in its own colour on every picture (XY at the slider's Z and
XZ); the mouse wheel zooms in (all pictures together, full resolution), drag moves, double-click shows all;
"Average" sets how many slices each XY picture is the mean of (1 to 51, default 5; the line next to it gives the
slab thickness in nm; `[` and `]` change it): more slices = less noise, so thin layers such as myelin stand out,
but things thinner than the slab blur together (the GIF below uses the same number);
"Play" next to the Z slider runs through Z and back (about 33 pictures each way, 0.12 s apart; Space starts and
stops it, Up / Down or the slider stop it);
"Save GIF..." writes a looping GIF through Z (all versions side by side when comparing) to `<work>/gifs/`, e.g.
for a talk. Untick "keep" for the bad ones: they
are written to `<work>/tomogram_choice.txt` and `easiermode post` skips them. The "rating" menu under each
picture (Trash, Bad, Fine, Good, Important; also in the large view) is saved at once in
`<work>/tomogram_rating.txt`; Trash also unticks "keep" (excluded), and changing a Trash to another rating ticks
it again. "Show rated" under Show picks which ratings are shown (All:
every one), and Sort "best rated first" puts Important first. Need disk space? Its "Tidy up" card
MOVES the files of excluded tilt series, or a whole `denoised_*/` version you compared and do not need, to
`<work>/_excluded/` (it shows what and how many GB first; "Put everything back" undoes it). Delete `_excluded/`
by hand only when you are sure.

The Maps tab (before Tomograms) shows the SerialEM maps of the raw dataset folder (`project.src`; or type any
folder, or "Open a file..." for one `.mrc`): the grid map (`full.mrc`) and the lamella maps (`poly_map.mrc`, one
montage per lamella) stitched as SerialEM shows them, without IMOD. With the navigator (`.nav`) in that folder,
each tilt series is a circle where it was taken (from PACEtomo's `*_tgts.txt`, else from the least tilted image
of its `.mdoc`): green = the project has a tomogram of it, yellow = not yet. Click a circle or a name in the list
to find it; double-click (or "View tomogram") opens its tomogram in a window of its own (the map stays). The
other way round, "Show on map" in a tomogram's window opens a map window on the finest map its tilt series lies on
(its lamella or grid-square map), with it in the middle. Mouse wheel zooms, drag
moves, "Save PNG..." writes what is shown (with the circles when "Tilt series" is ticked), e.g. for a figure.
"Fit to map" (on by default): on some maps the picture is a little off from the stage (seen: up to about 0.6 um),
so all circles sit off their real place by the same amount. PACEtomo saves a picture of each target
(`*_tgt_NNN.mrc`); the tab looks for each of them on the map near its circle (a second or two per map) and, when
enough of them agree on one shift, moves all circles by it. The line under the list says by how much (grey dots:
where the stage says), or why the circles were not moved (too few target pictures, they do not agree, or a grid map
too coarse to compare). Untick it to see the stage positions.
Maps of single pictures that the navigator knows (e.g. `maps.mrc`: one Search picture per grid square, for cells
spread on the squares) are listed too, slice by slice; PACEtomo's own target and View pictures are not listed.
"View pictures" (off by default): cells are hard to see on a Search picture, but PACEtomo also takes a View picture
of each area (`TS_N_tgt_001_view.mrc`, about 10 times finer). Tick it and every navigator picture with pixels as
fine as the map shown or finer (up to 50 times) is laid on the map where the navigator puts it (within about 0.5 um),
outlined in blue, its contrast matched to the map; on the grid map the Search pictures are laid too. They are read
when the box is ticked (about 1 to 3 s per map the first time) and the line under the list says how many; a lamella
map (at View magnification itself) gets the View picture of each of its areas, as the lamella was just before
the tilt series.
The "Maps (SerialEM)..." button of the Tomograms tab goes there too.

Only want to look, without the tools (another lab, a laptop)? "Viewer only" in the Setup window
(`bash scripts/setup_gui.sh`), or `bash scripts/easy_install.sh --viewer-only --apply`, installs just the
easiermode env (about 1 GB, 3 min). Then "Open the viewer" there, or `easiermode view <working folder or raw folder>`, opens the Maps,
Tomograms and Export tabs alone, and `easiermode maps <folder or .mrc>` only the map viewer. They only read (the
Tomograms tab writes its thumbnails, `tomogram_choice.txt`, `tomogram_rating.txt` and GIFs into the working folder; Export writes into the
folder you choose).

**On a Mac** (Apple or Intel chip; the viewer only: making tomograms needs Linux and an NVIDIA GPU):
1. Install Miniforge for macOS (https://github.com/conda-forge/miniforge, the `arm64` installer for an Apple chip,
   `x86_64` for Intel), and `git` (macOS asks to install the command line tools the first time you type `git`).
2. In Terminal: `git clone https://github.com/barca2625EM/easiermode.git ~/easiermode`, then
   `bash ~/easiermode/scripts/setup_gui.sh` and press "Viewer only" (or
   `bash ~/easiermode/scripts/easy_install.sh --apply`: on a Mac it installs the viewer only by itself). On a
   Mac the env is made without the Linux font build of Tk and without `ncempy` (it only reads dm4 gain files).
3. Connect the server where the data are: Finder, Go > Connect to Server (Cmd+K), `smb://<server>/<share>` (ask
   your IT for the address; off site you may need the VPN). The share appears as `/Volumes/<share>`.
4. `conda activate easiermode`, then `easiermode view /Volumes/<share>/<path to the working folder>`; or
   "Add a project..." in the Projects tab. A project made on Linux keeps its Linux paths in `easiermode.yaml`;
   the viewer looks for the same folders under `/Volumes/<share>` by itself. For speed, "Copy for viewing..."
   puts the tomograms on the Mac's own disk.

**4i. If a run stopped before the end** (time limit, node failure, Ctrl+C, closed terminal, an error).
Every run writes one line per stage to `<work>/easiermode_progress.log` (START / DONE / STOP / FAIL), so where it
stopped is known. Look first:
```bash
easiermode status --config $P          # stages, the last journal lines, and what to do next
easiermode resume --config $P          # dry-run: says where it stopped and what it will run
tail -n 30 $(ls -t <work>/easiermode_recon_*.log | head -1)   # what the newest run did last
```
These only read; they are fine on a submit node. Read the answer like this:
- every stage `done`, the journal ends with `DONE recon code=0` and resume says `nothing to do`: the run finished
  (also when the session ran out later, at the prompt). `Failed to process 2` in the status is a few bad movies,
  left out on purpose (see below), not a failure.
- STOP, or a START without an end (time limit, node failure, scancel, Ctrl+C): continue. Workstation or
  interactive GPU session: `easiermode resume --config $P --apply`. HPC: `easiermode sbatch resume --config $P --apply` and submit the
  file it prints (or `--chain 2` and run the printed `bash` line).
  In the GUI (Project tab), when the window was closed or Stop was pressed during a run: open the project again;
  the line above the output box says where it stopped and **Continue** runs the same `easiermode resume`. The GUI
  asks twice before it closes during a run, and it does not open another project while a run goes on in it (its
  log and progress belong to that project; use a second easiermode window to look at another one).
- FAIL: an error, not a time limit. `resume` refuses on purpose: read the log around the error (section 6), fix
  it, then `easiermode resume --config $P --force --apply`. `--force` repeats the whole failed stage (for a
  failure in motion + CTF: hours). If `status` shows that stage `done` anyway (all its files are there), start
  at the next step instead, e.g. `easiermode recon --config $P --steps 01111111 --apply` (from step 2).
- A few bad movies or tilts: WarpTools marks them unselected and exits with 1 even for 2 of 4000. easiermode
  then writes `WARNING: step N ...: X of Y items failed and were marked as unselected` and goes on; it stops
  only when more than 10% failed.
Finished work is kept: motion-corrected movies, aligned tilt series and finished MissAlignment iterations are
reused, and MissAlignment continues after its last finished iteration.

**Scope "test then all":** when the test ends with exit code 0, run `easiermode run` again with a new working folder
(e.g. `<work>_all`) and without `--keep`.

**Two main commands:** `easiermode run` (everything from the raw data; again after a change) and `easiermode post`
(validate, denoise, segment on the tomograms that exist; the reconstruction is not touched).
**Later:** denoise or segment again on existing tomograms: `easiermode post --config $P --apply` (workstation) or
`easiermode sbatch post --config $P --apply` and `sbatch` the file (HPC; `--method cryocare` etc. as in post).
Another denoise method, e.g. cryoCARE trained on this dataset: `easiermode post --config $P --denoise --method
cryocare --apply` (output in `<work>/denoised_cryocare/`). One tilt series:
`easiermode post --config $P --denoise --method n2n --ts TS_14_ts_001 --apply` (output in
`<work>/denoised_n2n/`); several: `--ts TS_14_ts_001 TS_11_ts_001`; the N best of the validation report (the list
`easiermode status` shows): `--best 5`. Restart from a step by hand:
`--steps 00011111` (from AreTomo3), see `easiermode recon --help` (normally `easiermode resume` chooses for you).

---

## 5. conda in two minutes

**New terminal or new login** (HPC: `ssh` first) - run these again before continuing:
```bash
conda activate easiermode
P=<work>/easiermode.yaml
```

- `conda activate easiermode` = use the easiermode env in this terminal; the prompt starts with `(easiermode)`.
  `conda: command not found` = conda is not loaded: `source <conda folder>/etc/profile.d/conda.sh` (3a).
- easiermode calls the tool envs itself; you never activate them.
- Never `conda install` into an env you did not make, and never into a shared install.

---

## 6. When something goes wrong

| message | what to do |
|---|---|
| `conda: command not found` | `source <conda folder>/etc/profile.d/conda.sh` (3a) |
| `easiermode: command not found` | `conda activate easiermode` (new terminal) |
| `no user settings file` / `no tools in` | 3c, then 3d |
| `WARN easymode settings` / `ARETOMO3_PATH` | 3d + 3e |
| `src is not a folder` / `Permission denied` | wrong path or no access to that data; ask the data owner |
| `work is inside the raw-data root` | choose a working folder outside the raw data |
| `... is in mdoc_clean but not in this plan` | the working folder has an earlier link: use a new working folder |
| `warp_wrapper.py is not patched` | 4e |
| `... do not run it on a submit node` | correct on the HPC: use `easiermode sbatch recon` (4g) |
| `nvidia-smi` fails / no GPU | workstation: driver problem, ask IT (no sudo); HPC: the job did not get a GPU (3f) |
| job stopped (time limit, node failure) | 4i: `easiermode resume` continues where it stopped |
| `X of Y items failed and were marked as unselected` | a few bad movies/tilts, left out; nothing to do (4i) |
| don't know where a run stopped | 4i: `easiermode status` + `easiermode resume` (dry-run) + the last log lines |
| `the last run FAILED` (from resume) | an error, not a time limit: fix the cause, then `easiermode resume --force --apply` (4i) |
| anything else | send the last 30 lines of the log or `.out` file and `easiermode status --config $P` to your HPC team or lab |

Common failure modes and their fixes: `docs/TROUBLESHOOTING.md`.

---

## 7. Optional: one shared tool install for a whole lab

One person installs the tools once in a folder everybody can read, patches easymode once, then makes it
read-only. Everybody else skips 3c and 4e and gives that folder in 3d.
```bash
bash ~/easiermode/scripts/install_tools.sh --root <shared folder> --apply
easiermode setup --site hpc --tools-root <shared folder> --apply
```
Then 3e with `<shared folder>` instead of `~/easiermode/tools`, one project (4b) and 4e, then
`chmod -R a-w,a+rX <shared folder>`. Simplest for users: install the tools inside a shared easiermode folder
(`install_tools.sh` without `--root`); users then follow `QUICKSTART.md` with that folder and need no paths.
Tools elsewhere: users add `--tools-root <shared folder>` to setup (it finds the MissAlignment models next to it;
elsewhere: `--models <folder>`).


## 8. Reference: options, results, re-runs, cleaning up, all commands

For looking things up (people and AI assistants). In the commands, `<working folder>` is the project's working
folder and `<easiermode>` the folder you cloned.

### 8a. Limits

- **Tested only with tilt series collected with SerialEM + PACEtomo on a Gatan K3 camera (super-resolution,
  TIFF movies, `.dm4` gain).** Everything else is not tested in this version:
  - SerialEM without PACEtomo: making tomograms should work (it reads the `.mdoc` files), but this was not tried.
    In the Maps tab the tilt series are placed from their `.mdoc` (no `*_tgts.txt`), and "Fit to map" and
    "View pictures" need PACEtomo's target and View pictures.
  - Thermo Fisher Tomography 5 / EPU: other file names, gain files and metadata, and no SerialEM navigator (`.nav`),
    so linking the movies may fail and the Maps tab cannot place the tilt series.
  - Falcon `.mrc` or `.eer` movies: easiermode warns when it sees them; the gain, pixel binning, EER frame grouping
    and tilt axis may then be wrong.
  The tilt axis differs between microscopes: for other data easiermode stops and asks for `--tilt-axis <degrees>`.
- **Not for people who already use easymode on their own** (in the same user account). easymode keeps its
  settings in `~/easymode/settings.txt`, and easiermode sets the AreTomo3 there to its own; your own easymode
  runs would then use a different AreTomo3 without telling you. Use easymode directly instead, or easiermode
  from another user account.

### 8b. `run` options

The same command as the first run, in a new working folder, without `--keep`, and with the options you want, without `--keep`, and with the options you want:

```bash
easiermode run --src <raw data folder> --work <working folder> --apix 0.925 --dose 3.7 --denoise iso --apply
```

| Option | Default | What it does |
|---|---|---|
| `--thickness <A>` | 3000 | tomogram thickness (e.g. 2000 for a thin lamella, 5000 for a thick sample). A lamella lies tilted by its pretilt and needs extra room unless `--set recon.pretilt=auto` (below): check an XZ slice |
| `--denoise iso` | off | denoise after the reconstruction: `iso` (distilled from IsoNet2, fills the missing wedge; recommended), `ddw` (distilled from DeepDeWedge, also fills the wedge), `n2n` (noise2noise, denoising only) or `cryocare` (cryoCARE trained on this dataset's half tomograms: about 1 h of GPU once (training on one GPU; denoising runs on every GPU at once, each on its share of the tomograms), sharper on thick samples; needs the cryoCARE env, `scripts/install_cryocare.sh`) or `icecream` (IceCream trained on this dataset: also fills the missing wedge, sharpest membranes, but smooths away part of the fine detail; about 11.5 h of GPU once on 1 GPU, half on 2; needs `scripts/install_icecream.sh`) or several with commas (`--denoise icecream,cryocare_icecream`: one after the other, each into its own `denoised_<method>/`; segment with input denoised uses the first) or `cryocare_iso` (cryoCARE, then the pretrained `iso` on the cryoCARE-denoised tomograms: more of the missing wedge filled, no second training; also writes `denoised_cryocare/`) or `cryocare_icecream` (cryoCARE first, then IceCream trained on the cryoCARE-denoised halves: the cleanest, highest-contrast membranes, good to see and segment, but it removes the most real signal, so measure on `cryocare`; it also writes the cryoCARE-only tomograms to `denoised_cryocare/`, to compare and to use them if IceCream on top is not better (`denoise.cryocare_full: false` skips them); needs both envs; cost of both, plus about 5 min per tomogram for cryoCARE on each half) |
| `--missalignment pretrained` | off | better tilt-series alignment with MissAlignment (+ about 3 min per tilt series) |
| `--segment membrane,ribosome` | off | segment these easymode features after the reconstruction; on the raw tomograms, or with `--set segment.input=<method>` (gui: "Segment on the tomograms of") on those of one denoise method, into `segmented_<method>/` |
| `--tilt-axis <deg>` | -84.2 (Krios + K3) | needed for data from another microscope or camera: ask your facility, or use `--tilt-axis measure` (AreTomo3 measures it on a few tilt series, prints it and stops; then run again with that value). `init`/`run` stop and ask for it when the mdocs look like another microscope |
| `--gain <file>` | found automatically | the gain reference, if the automatic choice is wrong |
| `--set <section.key>=<value>` | - | an Advanced setting (below); give it once per setting, e.g. `--set recon.pretilt=auto --set recon.m_grid=3x3x20` |
| `--defects auto` | auto (new projects) | hot/dead camera pixels go into a defect map for WarpTools (`none` = no map, or give a map file). On a project that ran without a map, `--defects auto` looks for them first and, if it finds any, redoes everything from motion correction |

Advanced settings (`--set`, or the folded "Advanced" card of `easiermode gui`; written into `easiermode.yaml`, kept
on the next `init`/`run`; the defaults suit most data):
- `recon.pretilt` (0): lamella pretilt in degrees. `auto` reads it from each tilt series: the angle of the first
  tilt taken (PACEtomo starts at the pretilt, e.g. -15), so the tilt angles are shifted by +15 before AreTomo3 and
  the lamella lies flat in the tomogram. 0 = no correction (holey carbon, or tilt series started at 0). Or a
  number (the stage angle at which the lamella is flat, e.g. -15). Changing it redoes steps 2-8.
- `recon.m_grid` (1x1x20) / `recon.c_grid` (2x2x1): WarpTools motion and CTF models (patches X x Y x time
  points); e.g. `3x3x20` corrects local motion in thick samples (slower). `recon.defocus_min` / `defocus_max`
  (empty / 8 um), `recon.ctf_res` (empty = 2 x pixel size, in A): CTF search range and highest resolution used.
- `recon.min_intensity` (0.3), `recon.aretomo_axis`, `recon.fix_axis180`, `recon.tilt_cor`, `recon.aretomo_atbin`,
  `recon.bin`, `recon.tomo_apix`, `recon.halfmaps`, `compute.gpus` (e.g. `0,1`): the same as in `easiermode.yaml`,
  where each line has a comment.
A changed setting reruns only the steps it affects (motion/CTF settings: everything from motion correction).
The easymode engine (`recon.engine: easymode`) does not take pretilt, defocus_min or c_grid; use the default engine.

Time: about 4 min per tilt series per GPU for the reconstruction, plus about 3 min each for MissAlignment and
denoising. All GPUs of the machine are used.

Tilt series that cannot be used are left out by themselves, with a WARNING that names them: aborted
acquisitions with fewer than 10 tilts (at linking), and tilt series AreTomo3 cannot align (at most 10 % of
them; more than that stops the run, because it points to a wrong setting).

### 8c. Results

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
| `segmented/`, `segmented_<method>/` | segmentations (with `--segment`) of the raw / of the `<method>`-denoised tomograms |
| `validation/report.html` | a report per tilt series; `validation/pass_list.txt` lists the ones that passed every check |
| `easiermode_recon_<time>.log` | the full log of each run |

### 8d. Change something and run again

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

### 8e. Denoise or segment tomograms you already have

```bash
easiermode post --config <working folder>/easiermode.yaml --denoise --method cryocare --apply
```

`post` works on the finished tomograms only (validate, denoise, segment); the reconstruction is not touched.
Use it to try another denoising method (`--method iso|ddw|n2n|cryocare|icecream|cryocare_icecream|cryocare_iso`, each into its
own `denoised_<method>/`; several with commas, e.g. `--method icecream,cryocare_icecream`, run one after the
other in that order, and a method that fails does not stop the next; in the gui tick several boxes, the numbers
show the order), a few tilt series only (`--ts TS_14_ts_001 TS_11_ts_001`), or segmentation
(`--segment`; `--features membrane,mitochondrion` segments several features in one run, `--segment-input
raw|<method>` picks the tomograms: raw, or those of one denoise method such as `cryocare_icecream` (`denoised` =
the first method); the result goes to `segmented/` for raw and `segmented_<method>/` otherwise, so they do not
overwrite each other; both override easiermode.yaml for this run only). To segment tomograms denoised in an
earlier run, leave denoise off (`--no-denoise`, gui: "Denoise now" unticked) and pick their method under
`--segment-input` (gui "Segment on" lists every method whose `denoised_<method>/` has tomograms). Destriped
folders are offered too, by their name after `denoised_`: `cryocare_destripe_first` (destriped before denoising),
`iso_destriped` (destriped after); the result goes to `segmented_<that name>/`. On an HPC cluster:
`easiermode sbatch post --config <working folder>/easiermode.yaml --apply` writes the job script to submit.

### 8f. Cleaning up (free disk space)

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

### 8g. Updating

```bash
git -C <easiermode> pull
```

Your tools, settings and projects stay as they are; nothing to reinstall. (A lab's shared folder is updated by
the person who installed it.)

### 8h. Removing easiermode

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

### 8i. All commands

Two commands are all most people need:

| Main command | What it does |
|---|---|
| `run` | everything from the raw data: settings, links, gain, reconstruction, validation, then denoise/segment if asked; run it again after a change and it redoes only what the change needs |
| `post` | on tomograms that exist: validate, denoise (`--method` iso, ddw, n2n, cryocare, icecream, cryocare_icecream, cryocare_iso, or several with commas, one after the other), segment; skips the tilt series marked "exclude" in `<work>/tomogram_choice.txt` (the gui's Tomograms tab) unless `--ts`/`--best` name tilt series |
| `gui` | the window: Tools, Projects, Project, Post, Maps, Tomograms, Export and Video tabs (see the README and section 4); needs a desktop, e.g. an Open OnDemand interactive desktop on an HPC; `--work <folder>` opens a project |
| `view` | only the viewers, no tools needed (install with `scripts/easy_install.sh --viewer-only`): the Maps, Tomograms, Export and Video tabs of `gui`; `easiermode view <working folder>` opens Tomograms, `easiermode view <raw folder or .mrc>` opens Maps |
| `copy-view` | copy what the viewer needs of a project (tomograms, denoised, segmentation, report) to another place, e.g. a laptop: `--work <working folder> --to <folder>`, `--what` to pick versions; dry-run unless `--apply` |
| `export` | one movie (`--format mp4` default, `mov`), `gif`, picture (`png`, the middle) or TIFF stack (`tif`) per tomogram, to show them without a viewer: `--work <working folder>`, `--version`, `--compare <other version>` beside it, `--to <folder>` (default `<work>/export`; the files go into a sub-folder `<version>[_vs_<other>]_<format>` there), `--quality small|standard|full`, `--slices` (only N slices around the middle; default all), `--every`, `--height`, `--ms`; skips excluded tilt series (`--all` takes them) and files that exist (`--redo`); dry-run unless `--apply` |
| `video` | a ChimeraX movie of a tomogram with its segmentations (slice up through Z, segmentations build up, turn, end angle, clip sweep) with the settings saved in the Video tab: `--work <working folder>`, `--ts` (default: the tilt series with saved settings), `--like <tilt series>` (its settings for the others), `--version`, `--to`; needs ChimeraX; dry-run unless `--apply` |
| `maps` | only the map viewer: `easiermode maps <folder where SerialEM wrote the maps, or one .mrc>` |
| `destripe` | remove horizontal bands (slow brightness changes along Y, the same in every Z) from denoised or raw tomograms into `<folder>_destriped/` (CPU) |
| `level` | turn finished tomograms so that a tilted lamella lies flat (angle from WarpTools' CTF plane) into `raw_leveled/` or `denoised_<method>_leveled/` (CPU) |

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

Every command: `easiermode <command> --help`.

### 8j. Tests

```bash
conda activate easiermode
python -m pytest -q <repo>/tests
```
