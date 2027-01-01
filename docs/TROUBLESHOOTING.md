# Troubleshooting

Common failure modes of the easymode / WarpTools / AreTomo3 / MissAlignment pipeline, and what easiermode does
about them. Most are checked automatically; this list explains the messages.

## Tool install (scripts/install_tools.sh)
- `STOP  no GPU found` or, in `warp.log`, `nothing provides __cuda needed by pytorch`: conda installs warp's
  CUDA build of PyTorch only where it sees a CUDA driver. Run the install on a GPU machine (HPC: an interactive
  GPU session). Only if you know the GPU nodes have a driver >= 570: `CONDA_OVERRIDE_CUDA=12.9 bash ...`.
- The install ended right after `== 1/5 warp` without a message: install_tools.sh before 0.3.0 did that on any
  error. Read the end of `<tools>/logs/warp.log`, or update easiermode (0.3.0 prints the last 40 log lines).
- `<tools> exists`: an earlier, unfinished install. With `--apply` in a terminal the script asks whether to
  delete it and start over; in a batch job, delete it by hand. A read-only (shared) install is never deleted.

## Raw data and mdocs (easiermode link)
- Only real tilt movies are linked (`*_tilt_*_angle_*.tif`); target, view and unsorted files are skipped.
- Only tilt-series mdocs (`*_ts_<number>.mrc.mdoc`) are kept. Windows paths in `SubFramePath` are reduced to the
  file name and Windows line endings are removed; both break parsing silently otherwise.
- Symlinks point directly at the raw files, never through another work folder (deleting that folder would
  break the links).
- Every frame an mdoc names must exist; `easiermode link --check` reports missing frames (must be 0).
- Tilt series with fewer than `link.min_tilts` tilts (default 10) are left out with a WARNING: these are
  aborted acquisitions (seen: 1 tilt each). AreTomo3 skips them (`Too few tilt images, skip`), and recon would stop
  at step 4. Set `link.min_tilts: 0` in easiermode.yaml to keep every tilt series.
- `.tif resolves outside raw-root`: the `--src` folder (or the movies in it) is made of symlinks, and the real
  files live elsewhere, so `link` refuses them. Seen when `--src` itself was a symlink to a temp folder whose
  movies and mdocs were again links to the instrument's real folder. Find where they really are, for one movie
  and one mdoc, with `readlink -f <file>` (and `ls -ld <src>` for the folder). If the movies and the mdocs
  resolve into one real folder, give that folder as `--src` and run the same command again. If they resolve
  into several folders, gather them first; `--src` takes one folder. Raw data is never changed by `link`.
  If the new run says `... is in mdoc_clean but not in this plan`, use a new working folder.

## Acquisition values (easiermode init)
- Pixel size: use the calibrated value of the frames; TIFF headers can be wrong.
- Dose is per TILT (one tilt image), not per frame and not total. `easiermode link` prints an estimate from the
  mdoc (dose rate x exposure / counting pixel^2). That estimate is the dose at the detector; the incident dose on
  lamellae or tissue is several times higher. Use your incident value; question it only if it is LOWER than the
  estimate.
- Raw-count (uint8) movies need a gain reference; `easiermode gain` converts a Gatan `.dm4`. The motion-correction
  log must not say `gain_path = null`. A gain given as `.mrc` also works (`--gain <file>.mrc`).
- Hot camera pixels: a horizontal line of bright dots at the same Y in every XY slice of a tomogram (in XZ at
  that Y: a fan of straight streaks through one point), in the raw tomogram and the denoised one. Cause: one
  camera pixel counts far too much in every frame, at the same place in every tilt image. WarpTools removes
  such pixels only when they are in a defect map; the SerialEM `defects_*.txt` lists only the bad rows at the
  camera edges, and hot pixels can come and go during a session. The gain does not fix it (a gain value is
  only a factor near 1). AreTomo/MotionCor-type motion correction (e.g. AreTomoLive) finds hot pixels itself,
  so its tomograms do not show the line. easiermode: `acquisition.defects: auto` (the default for new
  projects) finds them in 40 movies when recon step 1 starts and writes `gain/defects.mrc`; it is passed to
  WarpTools with `--defects_path`. Projects that ran without a map: the same `easiermode run`
  command with `--defects auto` added (in a GPU session, not on an HPC submit node). It looks for the pixels
  first and, if it finds any, redoes everything from motion correction; the folder stays as it is. WarpTools applies the map upside down relative to the TIFF rows (tested 2026-12-16), so
  `defects.mrc` is stored that way; `defects.csv` lists the pixels in TIFF rows.
- `CONFLICT: <TS>.mrc.mdoc is in .../mdoc_clean but not in this plan` for 1-tilt (aborted) series, when a project
  linked by an older easiermode is run again: since link.min_tilts (default 10) such series are left out, and older
  versions had written their clean mdocs. easiermode now moves those to `mdoc_clean_left_out/` (and their tomostar
  to `tomostar_left_out/`) with `--apply` instead of stopping; just run the same command again.
  Their tilt stacks and Warp XMLs from the older run stay on disk but are no longer counted (AreTomo3, the axis
  check and validate skip them; older versions reported them as "AreTomo failed").
- `Image dimensions don't match those of the defect map` from WarpTools `fs_motion_and_ctf`, every movie failed:
  the motion correction is redone with a defect map while the old averages are still in
  `warp_frameseries/average/` (tested 2026-12-16). `easiermode recon` moves that folder to
  `warp_frameseries/average_before_<date>` by itself before step 1 when the defect map changed; delete that folder
  after checking the new tomograms (it is as large as all motion-corrected movies).
- Tilt axis: easiermode passes a fixed axis to AreTomo3 (default -84.2 for a Krios + K3; set yours with
  `--tilt-axis`). Without a fixed axis AreTomo3 can choose a different axis per tilt series and distort tomograms.
  Data from another microscope: `init`/`run` stop and ask for `--tilt-axis`. Unknown? Measure it once per
  microscope, magnification and camera: `easiermode run ... --tilt-axis measure` makes the tilt stacks, lets
  AreTomo3 search the axis on 5 tilt series (in `axis_measure/`), drops values more than 10 degrees from 90 (failed searches), prints the mean of the rest and stops;
  run the same command again with `--tilt-axis <that value>` (the motion correction is kept). Measure again after
  a change of magnification or camera, or a service of the microscope. `recon.aretomo_axis` in `easiermode.yaml`:
  `fixed` (default, tested), `refine` (AreTomo3 refines the given axis per tilt series; not tested) or `search`
  (full search per tilt series; easiermode engine only).
- Running `easiermode init` (or `easiermode run`) again on an existing project keeps what you set before: every
  value whose option you do not give again, and your edits by hand in `easiermode.yaml` (for example
  `segment: input`, `slurm: partition`). The line `[4] kept from the existing config` lists them; the old file is
  kept as `.bak_<time>`. To change a value, give its option (`--segment off`, `--thickness 3000`, ...). Before
  this fix (2026-12-14) init reset them (keep list, hand edits): check the yaml of projects re-initialised before that.

## Alignment (AreTomo3)
- AreTomo3 can pick the 180-degree direction for some tilt series even with a fixed axis, so part of the dataset
  is mirrored. `easiermode recon` detects this after alignment and rotates those back (`recon.fix_axis180`);
  `easiermode axis` does the same by hand.
- `-TiltCor 1` for lamellae / pretilted samples, `0` for flat holey carbon (`recon.tilt_cor` in `easiermode.yaml`;
  default 1). For holey-carbon grids set it to 0 by hand.
- Lamella pretilt: a FIB lamella is tilted by its milling angle (e.g. 15 degrees) against the stage. By default
  (`recon.pretilt: 0`) easiermode does not correct this, so the lamella lies tilted in the tomogram. That is a valid
  reconstruction (microscope frame), but it needs more Z: about (tomogram width across the tilt axis) x
  tan(pretilt), e.g. 760 nm x tan 15 = about 200 nm more. Check an XZ slice; if the lamella ends are cut, raise
  `--thickness` (only step 8 runs again). To correct it, set `recon.pretilt: auto` (gui: Advanced card; or
  `--set recon.pretilt=auto`): the angle of the first tilt collected (PACEtomo starts at the pretilt, e.g. -15)
  is taken per tilt series, and the tilt angles are shifted by minus that (-15 -> +15) before AreTomo3, which
  passes them on to the WarpTools import. Or give the angle yourself (`-15`). Changing it redoes steps 2-8.
  Why not AreTomo3's own estimate (`-TiltCor 1`, alpha0): on low-signal tissue lamellae (all milled at
  15 degrees) it gave +9..+21 for two thirds but negative values for 7 of 37, even within one lamella; and
  AreTomo3 2.2.2 ignores a given offset (`-TiltCor 1 15`) without its CTF step. Holey-carbon grids have no
  pretilt: keep 0.
  Already reconstructed and no time to rerun: `easiermode level` (Post tab: Level) turns the finished tomograms
  by the angle WarpTools measured (CTF plane) into `<folder>_leveled/`; the corners get no data and the voxels
  are interpolated once.
- Dark tilts are kept (`-DarkTol 0.01`), else the tilt count no longer matches on import.
- `AreTomo failed` in the log must be 0: a failed tilt series could otherwise import an OLD alignment.
  easiermode stops before import when it sees failures.
  If the AreTomo3 output of a failed tilt series says `Too few tilt images, skip`, it has only a few tilts (linked
  before `link.min_tilts` existed, 2026-12-15). Continue without it: `easiermode recon --config <work>/easiermode.yaml
  --engine easiermode --steps 00011111 --allow-failed --apply` (finished alignments are not repeated).
- Re-aligning: AreTomo skips tilt series that already have a volume or a stale `.lock` file.

## easymode and warp_wrapper.py
- easymode runs `easymode/core/warp_wrapper.py` from its own env. `easiermode wrapper` patches it so easymode uses
  the easiermode settings (for example the gain reference). After an edit, `__pycache__` must be cleared or the edit
  is ignored; `easiermode wrapper` does both and keeps a backup.
- In a shared env the file is used by everyone: patch it only once, as the person who maintains the install.

## GPUs
- WarpTools `cuFFT CUFFT_INTERNAL_ERROR`: use one process per GPU (`--perdevice 1`) and check that no earlier
  copy of the run is still alive.
- easymode's AreTomo3 step uses every GPU that `nvidia-smi` shows; inside Slurm only the job's GPUs are visible.
- AreTomo3 says `libcuda.so.1` cannot be found: that is the GPU driver library, the one library not bundled in
  `<tools>/AreTomo3/lib`. Some clusters keep it outside the system path (found only after a module load). The
  wrapper `<tools>/AreTomo3/AreTomo3` looks in common driver folders; otherwise set `EASIERMODE_CUDA_DRIVER_DIR`
  to the folder that holds it.

## MissAlignment
- It must start from tilt-series XMLs that already hold the AreTomo3 alignment, and the final steps must NOT
  re-import AreTomo3 (that would overwrite the refined alignment). `easiermode recon` runs the right step order.
- Inside Slurm, `SLURM_NTASKS` makes Lightning try a distributed run; easiermode unsets it.
- Training (`train` mode) takes about 5-6 h per iteration on one modern GPU, 8 iterations by default: split it
  over several jobs; it resumes.

## Reconstruction and after
- A run that ends fast without an error: easymode and WarpTools can exit 0 without having done anything (a
  wrong path, a tool that could not start). After every step `easiermode recon` checks the files the step
  must leave (motion-corrected movies, tilt-series XMLs, stacks, `.aln`, tomograms) and stops with
  `ERROR: output check failed` if they are missing. For the alignment it also checks that each `.aln` is newer
  than its stack and has non-zero shifts, and after step 5 that every tilt in the tilt-series XML holds the
  AreTomo3 rotation and shifts (shift x stack pixel size). That XML check holds only right after step 5:
  MissAlignment later refines those values on purpose.
- `ERROR: output check failed ... step 2 (ts_import): N of N imported tilt series missing, e.g.
  warp_tiltseries/<name>.xml`, right after motion correction, although WarpTools printed `Successfully parsed N
  MDOC files, 0 failed`: a bug of easiermode before 2026-12-14. WarpTools `ts_import` writes only
  `tomostar/<name>.tomostar`; the tilt-series XMLs appear with step 3 (`ts_stack`). Fixed: step 2 now checks the
  `.tomostar` files. After updating easiermode, continue at step 2 (motion correction is not repeated). A run
  started with `easiermode run` (`engine=easiermode` in `easiermode_progress.log`):
  `easiermode resume --config <work>/easiermode.yaml --force --apply`. With `engine=easymode`, `resume --force`
  would start at step 1; use `easiermode recon --config <work>/easiermode.yaml --steps 01111111 --apply` instead.
- `Warning: data directory .../tomostar not found` in the log before step 2: harmless; the folder is made by the
  import.
- `Failed to process ... marked as unselected` (for example `System.OverflowException` in the CTF fit of one
  movie): WarpTools leaves that movie out and exits with 1 even when only 2 of 4000 failed. easiermode reads
  `Finished: N processed, M failed`, accepts up to 10% failed with a WARNING and goes on; more stops the run.
  The left-out tilts are simply missing from that tilt series.
- Tomograms from the easiermode engine (`easiermode run`) made before 2026-12-15 have X and Y swapped: on a K3
  (11520 x 8184 movies) they are 1066 x 758 px at 10 A instead of 758 x 1066, cropped by ~30% along the tilt axis,
  with empty bands at both sides. The tomogram X x Y must be the movie height x width, as easymode passes it.
  `easiermode recon` now refuses to go on with such a project and prints the fix: import again from step 2
  (motion correction is kept), `easiermode recon --config <work>/easiermode.yaml --engine easiermode --steps
  01111111 --force-align --apply`. MissAlignment reads the volume size from the tilt-series XMLs, so it runs again.
- Check the handedness (`easiermode validate` reports it). Wrong handedness makes tomograms look like noise.
- Never delete `warp_frameseries/`: rebuilding it means hours of motion correction, and later steps
  (re-extraction, M) need it.
- Post tab card `POST JOB MAYBE STUCK` / `no new log output for N min: maybe stuck`: the post job still runs (its
  heartbeat is recent), but for 30 minutes nothing wrote a log: not its own `easiermode_post_<time>.log` (which
  gets the tools' live output) nor the tool logs in `cryocare/`, `icecream/`, `icecream_cc/`. Seen once with
  IceCream prediction: alive for hours with empty `icecream_cc/predict_gpu*.log`. Look at the newest of those
  logs; if nothing moves, press Stop (or `scancel`) and run the same command again: finished tomograms and trained
  models are kept. Another limit in minutes: `export EASIERMODE_STALL_MIN=60` before starting the GUI or the job.
- IceCream prediction on several GPUs at 5000% CPU per process for hours, logs still empty: each process started
  one CPU thread per CPU of the node (4 processes: 4x too many), and the CPU parts of predict (loading, rotation
  table, padding) crawled. easiermode now gives each process its share (`OMP_NUM_THREADS`, printed as `icecream: N
  CPU threads for each process`); a value you set in `OMP_NUM_THREADS` yourself is kept. A few minutes of CPU
  before the progress bar appears are normal.
- Per-movie CTF numbers can all sit at the fit limit; the tilt-series CTF resolution in the XML is the useful one.
- Denoise: run iso, n2n and ddw separately on the same reconstruction and compare; do not chain them. Use the
  raw (not denoised) tomograms for subtomogram averaging.
- Segmentation input: `segment: input:` in `easiermode.yaml` is `raw` (default) or `denoised`. For small particles
  in noisy tomograms `denoised` is worth trying; the easymode examples also
  segment from the denoised folder. Change it with `sed -i '/^segment:/,/^compute:/ s/input: raw/input: denoised/'
  <work>/easiermode.yaml` (a later `init` keeps it).
- To add segmentation to tomograms you already have: `easiermode init` again with `--src`, `--work` and
  `--segment <feature>` (everything else is kept), then `easiermode post --config <work>/easiermode.yaml --apply` (as a Slurm job on the
  HPC). Denoising is not redone when `denoise.overwrite: false` and the denoised files exist.

## Cluster
- Wall-time limit: submit a chain (`easiermode sbatch recon --chain N`). Every stage is logged in
  `<work>/easiermode_progress.log`; `easiermode resume` continues after the last finished stage (finished movies,
  alignments and MissAlignment iterations are reused). On SIGTERM (time limit, scancel) easiermode stops its tools
  too, so no GPU stays busy.
- No GUIs and no `nohup ... &` on compute nodes; run in the foreground inside the job.
- Share project folders with your lab's group (setgid), not a domain-wide group.
- `ERROR: post is heavy GPU work and site is hpc: do not run it on a submit node` on a node that clearly has GPUs
  (`nvidia-smi -L` works): the terminal is on a compute node (an `ssh` or desktop session) but not inside a
  Slurm job. Check with `echo ${SLURM_JOB_ID:-none}`; `none` means easiermode treats it as a submit node, even
  though `squeue` lists your own session. Run it as a batch job: `easiermode sbatch post --config <yaml> --apply`
  (or `sbatch recon`), then submit the script it writes. `easiermode run` on such a terminal does the light
  steps and writes the job scripts. Do not set `SLURM_JOB_ID` by hand to get past the check.
- Generated job scripts name no partition: the NOTE easiermode prints says so, and the job may land on a node
  without a GPU. Run `easiermode setup --apply` once inside a GPU session (it remembers that session's partition),
  or `easiermode setup --partition <name> --apply`, or set `slurm.partition: <name>` in `easiermode.yaml` (the
  partition your GPU nodes are in, see `sinfo`). A node cannot be part of the partition name
  (`<partition>:<node>` is invalid); for one node submit with `sbatch --nodelist=<node> <script>`.
- `slurm.exclusive` defaults to `true` (`#SBATCH --exclusive`: a whole free node, all its
  GPUs). On a node where you already have a session, or for a 2-tomogram test, set `exclusive: false` in the yaml
  first. When GPUs are not a Slurm resource (`sinfo` shows GRES `null`) `slurm.gres` stays `null`.
- Patching a generated script with `sed`: a line added by `sed '/pattern/a text'` is not matched by a later
  command in the same `sed` call, so chained `-e '/^#SBATCH --nodelist/a ...'` never fires. Use one `sed` call per
  added line, and check the headers (`grep '^#SBATCH' <script>`) before submitting. Each `easiermode run` /
  `easiermode sbatch` writes a NEW timestamped set of scripts (`..._<time>.sbatch` and `easiermode_chain_<time>.sh`);
  older sets stay in `slurm/`, so patch, check and submit one set only.
- `squeue` reason column (`%r`): for a waiting job it says why (`Resources`, `Priority`, `Dependency`). `None`
  means nothing is holding the job back (running, or about to be scheduled). Resume jobs in a chain wait with
  `Dependency` and are cancelled or end with "nothing to do" when job 1 finished.
- A chain whose first job fails within a second (state `FAILED`, elapsed 00:00:00): read the first job's `.out` in
  `<work>/slurm/`. Seen once without a determined cause; the next chain of the same project, submitted a few
  minutes later, ran fine.

## Calling easymode / WarpTools directly (segment, pick, export)
Everything easiermode starts runs in the right env. When you call a tool yourself, the env is not set up for you.
- `/bin/sh: ais: command not found` followed by `error running ais segment ...`: `easymode segment` and
  `easymode pick` call `ais` through the shell. Called by its full path from outside the env,
  `<tools>/envs/easymode/bin` is not on the PATH, and easymode still exits with code 0, so a following `&&` goes
  on and no output folder exists. Put the env first on the PATH for that one command only:
  `PATH=<tools>/envs/easymode/bin:$PATH easymode segment ...`. Do not `export` it into the terminal: `python`,
  `pip` and `which` then come from the easymode env (`ModuleNotFoundError: No module named 'easiermode'`).
  Better: let `easiermode post` do the segmentation.
- Picking from the masks: `easymode pick <feature> --data segmented (or segmented_<method>) --output coordinates/<feature> --spacing <A>
  --size <A^3>` (options also: `--threshold` default 128 on 0-255, `--binning`, `--filament`, `--twist`,
  `--centroid`, `--min_particles`). It writes one `<ts>_10.00Apx__<feature>_coords.star` per tomogram and prints
  `found N particles in total`. Start values for a small, densely packed complex (about 15 nm): `--spacing 100 --size 300000`, scaled from
  the easymode ribosome example (`--size 2000000 --spacing 250`). Tune `--size` / `--spacing` / `--threshold` on your
  own data; look at the masks over a denoised tomogram first (3dmod or napari).
- Export for RELION, from the working folder, with WarpTools run in its own env:
  `conda run -p <tools>/envs/warp --no-capture-output WarpTools ts_export_particles --settings
  warp_tiltseries.settings --input_directory coordinates/<feature> --coords_angpix 10.0 --output_star
  relion/<feature>/particles.star --output_angpix 5.0 --box 64 --diameter 180 --relative_output_paths --3d`.
  `relion/<feature>/` then holds only `particles.star`: the images are in `<work>/warp_tiltseries/subtomo/<ts>/`
  (`<ts>_<n>_5.00A.mrc` plus `..._ctf_5.00A.mrc`), and the star file refers to them as
  `../../warp_tiltseries/subtomo/...`. Keep `relion/` and `warp_tiltseries/` together at the same relative
  positions. A box of 64 at 5 A is a 320 A box. A particle of about 15 nm is only about 15 voxels wide at 10 A/px, so
  for refinement export again at a finer pixel size.
- 3dmod `could not open file`: wrong path (the tomograms are in `warp_tiltseries/reconstruction/` and
  `denoised_<method>/`, not in the work folder itself). Open with the full path.

## Python, conda and updating easiermode
- `python -c "import easiermode ..."` can print `TypeError: expected str ... not NoneType` (`__file__` is `None`)
  when the current folder holds a folder named `easiermode`: Python then imports that folder as a plain namespace
  package instead of the installed one (the repo is often `.../easiermode/easiermode`). Run from another folder
  and ignore the current directory: `cd ~ && python -I -c "import easiermode; print(easiermode.__file__)"`. For the
  editable install, `pip show easiermode` prints `Editable project location`.
- `which python` pointing into a tool env: the PATH was changed in this terminal (see above). Open a new terminal.
- Updating easiermode: a `git clone` is updated with `git -C <easiermode> pull`; `git -C <easiermode> log -1`
  shows which version you have. From a tarball (`easiermode-<version>-<date>.tar.gz`, root `easiermode/`): the version
  number changes only with a release (e.g. `1.1.0`), so `easiermode --version` may not tell. Check that the update is applied with
  `diff -rq -x __pycache__ -x '*.egg-info' <unpacked>/easiermode <your repo>`: no lines about differing files means
  it is applied. Make a backup first without `tools/` and `models/`. The update copies files over the repo
  and keeps `tools/` and `models/`.
- A conda env can live outside `~/miniforge3` (the `conda env list` entry shows the path, for example in a lab
  conda folder); activate it by name as usual.
