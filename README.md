# easiermode

> With deep respect, and a properly brewed cup of tea, to the authors of [easymode](https://github.com/mgflast/easymode) (M.G.F. So-Last,
> T. Hale, A. Burt and M. Allegretti). They did the hard bit; we merely added some buttons and, admittedly, a
> rather cheeky name. "easiermode" is not a claim to be better than easymode. Sorry about the name.

![Comic. Left: a sweating cryo-ET user juggling many programs on three monitors. Right: a very muscular cat, the easymode frog on its thigh, clicks a mouse once with its foot.](docs/images/easiermode_comic.webp)

easiermode makes [easymode](https://github.com/mgflast/easymode) easier to use: from raw cryo-ET tilt-series movies to denoised (and
segmented) tomograms, **in one window**.

```
raw movies + .mdoc  ->  clean working folder  ->  motion/CTF, AreTomo3 alignment  ->  (MissAlignment)
                    ->  tomograms  ->  validation report  ->  (denoise)  ->  (segmentation)
```

It is an independent helper; it is not part of easymode or made by its authors.

## What it does

- **Reconstruction**: motion and CTF correction (WarpTools), tilt-series alignment (AreTomo3), optionally
  improved by MissAlignment, then tomograms; gain reference and hot/dead camera pixels found by themselves.
- **Validation report**: checks every tilt series and tomogram and says which ones passed.
- **Denoising**: easymode's iso / ddw / n2n, or cryoCARE and IceCream trained on your own data.
- **Segmentation**: easymode's pretrained features (membrane, ribosome, mitochondrion, ...).
- **Maps**: SerialEM grid and lamella maps, stitched, showing where each tilt series was taken.
- **Tomogram viewer**: compare versions side by side, average slices, segmentation on top, GIFs, keep/exclude.
- **Safe**: raw data is only read; nothing is written before you confirm; a stopped run continues where it
  stopped; a re-run redoes only what a change needs.

## What you need

Linux with an NVIDIA GPU (workstation or HPC), `conda`, about 40 GB, plus about 11 GB per tilt series.

**Tested data (this version): only tilt series collected with SerialEM + PACEtomo on a Gatan K3 camera (TIFF
movies).** Other data (SerialEM without PACEtomo, Thermo Fisher Tomography 5 / EPU, Falcon `.eer` or `.mrc`
movies) is not tested and may not work; `USER_GUIDE.md` 8a says what to expect. Already using easymode yourself in
the same account? Read `USER_GUIDE.md` 8a first.

## Install (once)

```bash
git clone https://github.com/barca2625EM/easiermode.git <folder>/easiermode
bash <folder>/easiermode/scripts/setup_gui.sh
```

Press **"Install everything (automatic)"** (30-60 min), or **"Viewer only"** (1 GB, 3 min) to only look at
maps and tomograms, e.g. on a laptop. Without a desktop:
`bash <folder>/easiermode/scripts/easy_install.sh --apply`.

On a Mac only the viewer can be installed (the same two lines; it picks "Viewer only" by itself). Connect the
server first (Finder: Go > Connect to Server, `smb://<server>/<share>`); the viewer finds the data under
`/Volumes/<share>`. `USER_GUIDE.md` 4 has the details.

## Use it

```bash
conda activate easiermode
easiermode gui
```

| Tab | |
|---|---|
| **Tools** | the tools in use; install or update them |
| **Projects** | the projects you worked on; double-click one to continue it (all tabs use it); "Copy for viewing..." copies its tomograms to e.g. a laptop |
| **Project** | raw data folder, new working folder, pixel size, dose, options; **Dry-run**, then **Run** |
| **Post** | denoise, segment, destripe or level (turn a tilted lamella flat) finished tomograms |
| **Maps** | SerialEM maps with the tilt series on them |
| **Tomograms** | look at the results, keep or exclude, GIFs, tidy up |
| **Export** | an MP4 movie, GIF, PNG or TIFF of every tomogram, to show them without a viewer; Copy for viewing |
| **Video** | a ChimeraX movie of one tomogram with its segmentations (slice through Z, surfaces build up, turn, clip), set while watching a preview; needs ChimeraX |

Viewer only: the Setup window's **"Open the viewer"**, or `easiermode view <working folder>`.

## Prefer the command line? Give the guide to your AI assistant

Everything in the window is also a command. Give **`USER_GUIDE.md`** to an AI assistant (an LLM such as
Claude) and it writes or runs the commands for you.

- **Claude Code** (runs the commands on your workstation): open it in the easiermode folder and paste
  > Read USER_GUIDE.md first and follow it. Then set up easiermode and run my first dataset. Ask me what you need.
- **Claude chat or another chat assistant** (you run the commands; also on an HPC where AI agents are not
  allowed): upload `USER_GUIDE.md` and paste
  > Read this guide first and follow it. Ask me what you need, then give me the exact commands to copy, in as
  > few blocks as possible. I will paste the output back.

Problems: also give it `docs/TROUBLESHOOTING.md`, the output of `easiermode status` and the end of the newest log.

## More

- `USER_GUIDE.md`: every detail; section 8 = all options and commands, cleaning up, removing.
- `QUICKSTART.md`: install and run on one page.
- Update: `git -C <folder>/easiermode pull`.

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
| cryoCARE (`--denoise cryocare`, `cryocare_icecream`, `cryocare_iso`) | BSD-3-Clause | Buchholz TO, Jordan M, Pigino G, Jug F. Cryo-CARE: Content-Aware Image Restoration for Cryo-Transmission Electron Microscopy Data. *2019 IEEE 16th International Symposium on Biomedical Imaging (ISBI 2019)*, 502-506 (2019). [doi:10.1109/ISBI.2019.8759519](https://doi.org/10.1109/ISBI.2019.8759519) |
| | | Buchholz TO, Krull A, Shahidi R, Pigino G, Jekely G, Jug F. Content-aware image restoration for electron microscopy. *Methods Cell Biol* 152, 277-289 (2019). [doi:10.1016/bs.mcb.2019.05.001](https://doi.org/10.1016/bs.mcb.2019.05.001) |
| IceCream (`--denoise icecream`, `cryocare_icecream`) | MIT | Kishore V, Debarnot V, Righetto RD, Engel BD, Dokmanic I. ICECREAM: high-fidelity equivariant cryo-electron tomography. *Acta Crystallogr D Struct Biol* 82, 295-313 (2026). [doi:10.1107/S2059798326001622](https://doi.org/10.1107/S2059798326001622) |

Optional programs that easiermode uses only when they are installed on the computer (it does not install them):

| Program | Used for | Cite |
|---|---|---|
| UCSF ChimeraX | Video tab, `easiermode video` | Meng EC, Goddard TD, Pettersen EF, Couch GS, Pearson ZJ, Morris JH, Ferrin TE. UCSF ChimeraX: Tools for structure building and analysis. *Protein Sci* 32, e4792 (2023). [doi:10.1002/pro.4792](https://doi.org/10.1002/pro.4792). ChimeraX also asks for an acknowledgment sentence in publications that use its images (see its credits page). |
| IMOD (3dmod) | "Open in 3dmod" in the Tomograms tab | Kremer JR, Mastronarde DN, McIntosh JR. Computer visualization of three-dimensional image data using IMOD. *J Struct Biol* 116, 71-76 (1996). [doi:10.1006/jsbi.1996.0013](https://doi.org/10.1006/jsbi.1996.0013) |

Preprints may since have been published in a journal; check the tool's own page for its current citation.
