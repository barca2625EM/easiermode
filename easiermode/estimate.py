# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""How long a Run will take: the text of the GUI's "Start?" question.

Measured on one full run (2026-12-22..24: 139 tilt series of 41 tilts, 20 frames per tilt, K3, 4000 A thick at
10 A/px, 2 GPUs): reconstruction 8.2 h, MissAlignment (pretrained) 4.5 h, cryoCARE + IceCream 33 h. The rates
below are GPU minutes per tilt series from that run (divided by the number of GPUs: the steps share the tilt series
out over the GPUs). More tilts, more frames or thicker tomograms take longer.

Only reads (the source folder's file names, one level).
"""

import os

RECON = 7.0              # motion + CTF, stacks, AreTomo, reconstruction (steps 1-8)
MA_PRETRAINED = 3.9
CRYOCARE_TRAIN_H = 1.0   # once per project, one GPU
CRYOCARE = 5.4           # one tomogram
CRYOCARE_HALVES = 11.0   # its even and odd halves (cryocare_icecream)
ICECREAM = 5.3           # IceCream predict, one tomogram, 72-voxel cubes
ICECREAM_144 = 12.0      # the same with 144-voxel cubes (the default): 11-14 min measured on a GPU shared with training
PRETRAINED = 3.0         # iso, ddw, n2n (tta 4): not measured on a large run
SEGMENT = 2.0            # per feature (about 1-3 min)


def count_tilt_series(src, keep=''):
    """Tilt series mdocs (<name>_ts_NNN.mrc.mdoc) in the top level of src, fewer with a keep list.
    None if src cannot be read or has none there."""
    from .link import classify_mdoc, read_keep_list
    try:
        names = [n for n in os.listdir(src) if n.endswith('.mdoc') and classify_mdoc(n)[0]]
    except OSError:
        return None
    if not names:
        return None
    if keep and os.path.isfile(keep):
        try:
            return len(read_keep_list(keep, [n[:-len('.mrc.mdoc')] for n in names]))
        except OSError:
            pass
    return len(names)


def _h(minutes):
    h = minutes / 60.0
    return 'about %d min' % max(1, round(minutes)) if h < 1 else 'about %.1f h' % h if h < 10 else 'about %d h' % round(h)


def where():
    """'workstation', 'job' (inside a Slurm job or interactive session) or 'login' (HPC submit node)."""
    if os.environ.get('SLURM_JOB_ID'):
        return 'job'
    from .config import detect_site
    return 'login' if detect_site() == 'hpc' else 'workstation'


def text(n_ts, n_gpu, ma='off', methods=(), n_features=0, place='workstation', icecream_iterations=None,
         icecream_crop=None):
    """Lines for the "Start?" question: each stage, the total, and where it runs."""
    from . import icecream
    g = max(1, int(n_gpu or 0))
    if not n_ts:
        return ['Time: unknown (no tilt series mdocs found in the top level of the source folder).']
    lines = []
    total = 0.0

    def add(name, minutes, note=''):
        nonlocal total
        total += minutes
        lines.append('  %-18s %s%s' % (name, _h(minutes), note))
    add('reconstruction', n_ts * RECON / g)
    if ma == 'pretrained':
        add('MissAlignment', n_ts * MA_PRETRAINED / g)
    ice_h = icecream.iterations(g, int(icecream_iterations or icecream.ITERATIONS)) * 11.5 / 50000   # measured rate
    ice = ICECREAM if int(icecream_crop or icecream.CROP) == 72 else ICECREAM_144
    for m in methods:
        if m == 'cryocare':
            add('cryocare', CRYOCARE_TRAIN_H * 60 + n_ts * CRYOCARE / g, ' (with 1 h training)')
        elif m == 'icecream':
            add('icecream', ice_h * 60 + n_ts * ice / g, ' (with %.1f h training)' % ice_h)
        elif m == 'cryocare_icecream':
            add('cryocare_icecream', CRYOCARE_TRAIN_H * 60 + ice_h * 60 + n_ts * (CRYOCARE + CRYOCARE_HALVES + ice) / g,
                ' (with %.1f h training)' % (CRYOCARE_TRAIN_H + ice_h))
        elif m == 'cryocare_iso':
            add('cryocare_iso', CRYOCARE_TRAIN_H * 60 + n_ts * (CRYOCARE + PRETRAINED) / g, ' (with 1 h training)')
        else:
            add(m, n_ts * PRETRAINED / g)
    if n_features:
        add('segment', n_ts * SEGMENT * n_features / g, ' (%d feature%s)' % (n_features, '' if n_features == 1 else 's'))
    head = 'Time for %d tilt series on %d GPU%s (measured on a run of 41 tilts, 4000 A thick; more tilts or thicker ' \
           'take longer):' % (n_ts, g, '' if g == 1 else 's')
    out = [head] + lines + ['  %-18s %s' % ('total', _h(total))]
    if ma == 'train':
        out.append('  + MissAlignment training: DAYS of GPU')
    if place == 'login':
        out.append('This is an HPC login node: only the light steps run here; the reconstruction becomes a Slurm job '
                   'for you to submit (the times above are then on the job\'s node).')
    elif place == 'job':
        out.append('This runs here, inside your Slurm job / interactive session: give it enough time, or it stops '
                   'when the session ends (finished steps are kept).')
    return out
