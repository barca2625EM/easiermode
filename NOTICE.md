# easiermode - copyright, license and third-party notices

Copyright (C) 2026 Van Andel Institute

easiermode is free software: you can redistribute it and/or modify it under the terms of the GNU General Public
License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any
later version (SPDX: `GPL-3.0-or-later`). The full license text is in `LICENSE`.

easiermode is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied
warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for details.

Release approved for academic sharing under GPL-3.0 by the Van Andel Institute (2026-12-11).

## Source code

easiermode is plain Python and shell scripts; this repository is the complete source. There are no compiled parts.

## Third-party software

easiermode does not contain the tools below. `scripts/install_tools.sh` (with `scripts/install_cryocare.sh` and
`scripts/install_icecream.sh`) downloads each one from its own source, together with its own copyright notices and
license texts, which stay as they are. Their licenses apply to them.

| Tool | License | Copyright notice (from the tool) | How easiermode uses it |
|---|---|---|---|
| easymode | GPL-3.0-or-later | Copyright (C) 2026 Mart G. F. Last | runs it; `easiermode wrapper` MODIFIES one of its files (below) |
| Warp / WarpTools | GPL-3.0 | see the Warp distribution | runs it (command line) |
| AreTomo3 | BSD-3-Clause | see the AreTomo3 distribution | runs it (command line) |
| MissAlignment | BSD-3-Clause | see the MissAlignment distribution | runs it (command line) |
| cryoCARE (with CSBDeep) | BSD-3-Clause | Copyright (c) 2020, juglab | runs it (command line; denoise methods `cryocare`, `cryocare_icecream`, `cryocare_iso`) |
| IceCream | MIT | Copyright (c) 2025 swing-research | runs it (command line; denoise methods `icecream`, `cryocare_icecream`) |

Optional programs, used only when they are installed on the computer (easiermode does not install them; each is
under its own license): UCSF ChimeraX (Video tab; free for noncommercial use) and IMOD's 3dmod ("Open in 3dmod").
The Export tab writes movies with the ffmpeg build of the Python package `imageio-ffmpeg`, installed by
`scripts/easy_install.sh` from PyPI with its own license.

Names of the authors and organizations of these tools (in particular of the BSD-3-Clause tools AreTomo3,
MissAlignment and cryoCARE) are used in this repository only to name and cite their tools. They do not endorse or promote
easiermode, and easiermode is not part of, or made by the authors of, any of these tools.

The pretrained easymode MissAlignment models (HuggingFace `mgflast/easymode-v2`) are not included, neither the
weights nor their configuration file: `scripts/install_tools.sh` downloads them from their source into
`models/missalignment/`. `models/missalignment/MANIFEST.txt` records the source and the checksums.

## Modifications to GPL-3.0 code (record of changes)

`easiermode wrapper --apply` edits `easymode/core/warp_wrapper.py` (easymode 1.2.7, GPL-3.0-or-later) in an easymode
installation on the user's own machine, so that `easymode reconstruct` reads easiermode settings. The code of
that edit is in `easiermode/wrapper.py` (`HELPER`, `EDITS`).

- Every changed line ends with `# EASIERMODE`; the added block is between `# >>> EASIERMODE` and `# <<< EASIERMODE`
  and states that the file was modified by easiermode and on which date.
- A dated backup of the original file is written first (`warp_wrapper.py.easiermode_bak_<date_time>`); the diff is
  logged to `~/.easiermode/wrapper_patch.log`; `easiermode wrapper --restore --apply` puts the original back.
- The modified file stays under GPL-3.0-or-later.

| Date | Change to easymode `warp_wrapper.py` |
|---|---|
| 2026-12-04 | First version: settings_extra (create_settings), c_range_max + motion_extra (fs_motion_and_ctf), AreTomo3 -TiltCor / -AtBin / extra options / fixed tilt axis, alignment_angpix (ts_import_alignments) |
| 2026-12-11 | Added the dated "modified by easiermode" notice to the patched file |
