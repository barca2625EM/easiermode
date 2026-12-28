# Glossary — computer and coding terms for easiermode users

Plain one-line explanations for cryo-ET people who are new to programming. Add new terms here (English only).

## Reading the terminal prompt
`(base) user@MACHINE:~$`
- `(base)`: the conda environment that is active now
- `user`: the account you are logged in as
- `MACHINE`: the computer's name
- `~`: where you are now (your home folder)
- `$`: the terminal is waiting for a command

## Computer basics
- **OS (operating system)**: the base software that runs the whole computer (Windows, macOS, Linux)
- **Linux / Ubuntu**: Linux is a kind of OS; Ubuntu is one distribution of it
- **kernel**: two meanings
  - OS kernel: the core of the OS, between hardware and programs
  - Jupyter/Python kernel: the engine that runs your code and remembers earlier variables
- **GUI vs CLI**: GUI = clicking with the mouse; CLI = typing commands
- **terminal / shell / command**: the terminal is the text window, the shell (bash) reads what you type, `ls` and `cd` are commands
- **path / directory**: a directory is a folder; a path is a file's address, like `/home/user/data/la11`
- **PATH**: the list of folders the shell searches when you type a command; the first match wins
- **sudo / root**: root is the administrator account; `sudo` runs one command as administrator (not allowed for us)
- **keyring**: an encrypted safe for passwords (e.g. GNOME Keyring)

## Installing and environments
- **package / library**: ready-made code written by others (like a kit)
- **apt**: Ubuntu's system-wide installer (needs sudo; we do not use it)
- **pip / conda**: Python package installers; conda also manages Python versions and non-Python programs
- **conda environment (env)**: a separate install space per tool, like a separate buffer per experiment, so versions do not clash; lives in your home, no sudo needed
- **source .../conda.sh**: loads conda into the current terminal; needed when `conda` is "command not found"
- **conda activate**: switches a terminal to one env (`conda activate easiermode`); the name in brackets in the prompt changes
- **conda run**: runs one program inside an env without activating it (`conda run -n miss-alignment miss-alignment ...`)
- **environment.yml**: the recipe of a conda env; `conda env create -f environment.yml` rebuilds the same env anywhere
- **pip install -e . (editable install)**: installs a package by linking its folder; code changes take effect without reinstalling
- **dependency**: another package your code needs to run
- **environment variable**: a setting that programs read (e.g. `PATH`, `CUDA_VISIBLE_DEVICES`)
- **~/.bashrc**: a settings file each new terminal reads; `conda init` adds a block there so `conda` works in new terminals

## Managing code
- **script**: a single code file (`.py`) meant to be run directly
- **module**: one `.py` file inside a package, one part of its features
- **package**: modules bundled with install information (`pyproject.toml`) so `pip install` can install them; easiermode is one package with one command, `easiermode`
- **import**: using features of another module or package (`import numpy`)
- **pyproject.toml**: the file with a package's name, version, dependencies and command names
- **CLI command (entry point) / subcommand**: the terminal command a package installs; in `easiermode link`, `easiermode` is the command and `link` the subcommand
- **config file**: values such as paths and pixel size kept outside the code (easiermode: `easiermode.yaml`)
- **YAML**: an easy-to-read config format made of lines like `apix: 0.925`
- **subprocess**: Python starting another program (easymode, WarpTools, AreTomo3, ...)
- **wrapper**: code that calls another program for you; easymode's `warp_wrapper.py` wraps WarpTools
- **dry-run**: shows what would happen without changing anything; easiermode does this unless you add `--apply`
- **license**: the rules for how others may use public code (MIT, GPL, ...)
- **git**: version control; keeps a history of changes like a lab notebook
- **repo (repository)**: a project folder managed by git
- **commit**: "save this state + a note"; you can always go back to it
- **branch**: a separate line of changes, leaving the original untouched
- **push / pull**: upload your commits to GitHub / download others' commits from GitHub
- **GitHub**: a website that stores git repos
- **clone**: download a copy of a repo (`git clone <url>`)
- **vibe coding**: you describe what you want, the AI writes the code, you steer and check results; for science code, checking the results is always the human's job
- **test (pytest)**: small automatic checks on fake data that the code does what it should; `python -m pytest`
- **exit code**: the number a program leaves when it ends; 0 = success, 1 or more = a problem

## Remote computing
- **local vs remote**: the computer in front of you vs another computer reached over the network
- **SSH**: a secure way to log in to a remote computer (`ssh <user>@<cluster login host>`)
- **HPC / node / job**: HPC = a cluster of many computers; a node = one of them; a job = one computation
- **scheduler (Slurm)**: the HPC manager that queues jobs and assigns nodes
- **sbatch script**: the file you submit to Slurm (CPUs, memory, GPUs, time limit, command to run)
- **partition / constraint / gres (Slurm)**: ways to get GPU nodes; `--partition` picks a group of nodes (often how GPU nodes are reached), `--constraint` picks nodes with a feature (only if the cluster defines one), `--gres=gpu:N` reserves N GPUs (only if the cluster has GPU GRES)
- **exclusive (Slurm)**: `--exclusive` gives a job a whole node; no other job runs there while it runs. Used by easiermode sbatch jobs because this cluster does not count GPUs per job.
- **GPU / CUDA**: a GPU is a chip for parallel computing; CUDA is NVIDIA's software for using it (Warp, AreTomo3, RELION)
- **NVIDIA driver**: the system software that lets programs use the GPU; easiermode's tools need version 570 or newer

## Cryo-ET processing terms used by easiermode
- **gain reference**: an image that corrects the different sensitivity of each camera pixel; raw-count movies are multiplied by it
- **hot pixel / dead pixel**: a camera pixel that counts far too much (hot) or never counts (dead), at the same place in every image; a hot pixel makes a line of bright dots at one Y in every slice of a tomogram
- **defect map (easiermode defects)**: an image the size of a movie frame, 1 at bad camera pixels; WarpTools replaces those pixels by their neighbours before motion correction
- **orientation**: a gain image can be stored flipped relative to the movies: none / flipx (left-right) / flipy (up-down) / rot180
- **correlation**: how similar two patterns are (-1 to 1); with the right orientation the raw average and 1/gain look alike
- **binning (bin2)**: averaging 2x2 pixels into one; turns super-resolution pixels into counting pixels
- **dose weighting**: down-weighting high-resolution information of tilts recorded after more electron dose (radiation damage); the dose value sets how strong it is, it does not change brightness
- **incident dose / detector dose**: electrons sent onto the sample vs electrons that reach the camera; thick samples (with an energy filter) let fewer through
- **Thon rings**: rings in the power spectrum caused by defocus; their spacing gives the defocus
- **easymode iso denoise**: a pretrained network distilled from IsoNet2; removes noise and partly fills the missing wedge, no training needed
- **segmentation (easymode segment)**: a pretrained network marks where one kind of structure is (membrane, ribosome, microtubule, ...) and writes a 3D mask per tomogram
- **tta (test-time augmentation)**: the network looks at rotated/flipped copies and averages them; smoother but slower
- **easiermode post**: runs the optional stages (validate, denoise, segment) on tomograms that already exist
- **MissAlignment pretrained vs train**: pretrained uses the 8 easymode models as they are (minutes per tilt series); train fits new models to this dataset first (about 2 days)
- **Tilt axis**: the direction, in the image, of the axis the stage tilts around. Set by the microscope, magnification and camera (not by the acquisition scheme, e.g. PACEtomo). `easiermode run --tilt-axis measure` measures it with AreTomo3
- **180-degree axis flip**: AreTomo3 sometimes reports the tilt axis as tilt_axis+180 for some tilt series; those tomograms come out mirrored. `easiermode axis` finds and rotates them back
- **easiermode sbatch**: writes a Slurm job script for `recon` or `post`; you submit it with `sbatch <file>` on the HPC submit node
- **job chain (`--chain N`)**: N Slurm jobs in a row; each later job starts only if the one before did not finish (Slurm `--dependency=afternotok`) and continues the run
- **progress journal (`easiermode_progress.log`)**: one line per stage (START / DONE / STOP / FAIL) in the work folder, so it is known where a run stopped
- **easiermode resume**: reads the progress journal and continues a stopped run after its last finished stage
- **SIGTERM**: the "please stop" signal; Slurm sends it at the time limit or on `scancel`, shortly before killing the job
- **user settings (`~/.easiermode/settings.yaml`)**: written once by `easiermode setup`: where your tools are (the raw data folder is given per project); `easiermode init` will not run without it
- **cryoCARE (`denoise.method: cryocare`)**: a denoising network trained on THIS dataset: it learns from the two half tomograms (odd/even frames), which show the same sample with independent noise, so it removes noise without a pretrained model; about 1 h of GPU once per project
- **destripe**: removes bright/dark bands across the tomogram, the same in every Z slice (a brightness change along the tilt axis in the tilt images, e.g. FIB curtains); writes copies to `<folder>_destriped/`; "destripe first" does it to the tomograms and their halves before denoising (`recon_destripe_first/` -> `denoised_<method>_destripe_first/`)
- **IceCream (`denoise.method: icecream`)**: a network trained on THIS dataset from the half tomograms and the tilt angles; it removes noise and also fills in the missing wedge (less stretching along z). Slower to train than cryoCARE (hours) and it smooths away some fine detail
- **half tomograms (odd/even)**: two tomograms made from the odd and from the even movie frames of every tilt; same sample, independent noise; used for noise2noise training and for measuring resolution (FRC)
- **FRC (Fourier ring correlation)**: how well the two half tomograms agree at each spatial frequency; where it drops, the data holds no more detail (e.g. about 35 A for thick lamellae)
- **montage (SerialEM map)**: a large map made of many overlapping camera images (pieces); the `.mdoc` next to the `.mrc` says where each piece goes, and the Maps tab puts them together (stitches them) like SerialEM shows them
- **MP4 (H.264)**: the common short-movie file; it opens on a Mac (QuickTime), on Windows, in PowerPoint, browsers and chats, and is much smaller than a GIF of the same frames. easiermode makes it with **ffmpeg**, a free program that writes movies (in the easiermode env through the Python package imageio-ffmpeg)
- **ChimeraX**: UCSF's free (for academic use) program for 3D maps and models; the Video tab has it draw the movies. A tomogram is shown as one **plane** (a slice, image style) and a segmentation as a **surface** drawn where the value is above the **level**; **step** 2 or 4 draws every 2nd or 4th voxel (faster, coarser); **dust** hides small pieces; **clip** cuts away what is in front of a plane
- **slab average (Average in the Tomograms tab)**: showing the mean of several neighbouring Z slices instead of one; noise goes down (layers like myelin show better), but the slab is thicker, so small things above each other blur together
- **navigator (`.nav`)**: SerialEM's list of maps and points; for each map it stores where it is on the stage and how stage positions turn into map pixels, which is how the Maps tab knows where each tilt series was taken
- **PACEtomo targets (`*_tgts.txt`)**: the file PACEtomo writes per lamella with the stage position of each tilt series (target) it collected
- **target picture (`*_tgt_NNN.mrc`)**: the picture PACEtomo takes of each target before its tilt series, at the same place as the 0 degree image; the Maps tab's "Fit to map" finds them on the map to correct a small offset of the map picture
- **View picture (`*_tgt_001_view.mrc`)**: the picture PACEtomo takes at View magnification (low dose, about 10 nm per pixel) of the area of a targets file; the Maps tab's "View pictures" lays it on a map (e.g. a Search picture of a grid square, or the lamella map)
- **Search picture**: a low-dose picture at Search magnification (about 76 nm per pixel), e.g. one per grid square to find cells; coarser than View, finer than the grid map
- **network share (SMB)**: a folder on a server that a computer mounts over the network: on a Mac with Finder, Go > Connect to Server, `smb://<server>/<share>`, then it is `/Volumes/<share>`; on a Linux desktop it shows under `/run/user/<id>/gvfs/`. The same data then have a different path on each computer, and easiermode looks for a project's folders on the mounted share by its name
- **level (easiermode level)**: turns finished tomograms so that a tilted lamella lies flat, by the plane WarpTools measured in its CTF step (`PlaneNormal`); writes `<folder>_leveled/`. The other way is the pretilt before reconstruction (better, no interpolation)
- **pretilt (lamella pretilt)**: the angle between a FIB lamella and the grid, from the milling angle; PACEtomo collects around it (e.g. starts at -15 degrees). `recon.pretilt: auto` shifts the tilt angles by it before AreTomo3 so the lamella lies flat in the tomogram
- **motion model grid (`recon.m_grid`, e.g. 1x1x20)**: how finely WarpTools corrects beam-induced motion: patches across X and Y, and time points through the frames; 1x1 = one motion for the whole image
- **CTF grid (`recon.c_grid`, e.g. 2x2x1)**: in how many patches WarpTools fits the defocus across each image (a tilted or uneven sample has a different defocus in each part)
- **Advanced card**: the folded card of `easiermode gui` with the settings most people never change (pretilt, motion/CTF models, defocus range, GPUs, ...); each becomes `--set section.key=value`
