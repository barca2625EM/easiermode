# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode destripe: remove horizontal bands (slow brightness changes along Y, the tilt axis) from tomograms.

Some lamellae give tomograms with bright and dark bands across the whole image, about 1-2 um apart, the same in
every Z slice. They come from the tilt images (a brightness change along the tilt axis, e.g. uneven lamella
thickness), not from the sample in 3D; denoising makes them more visible because the noise is gone.

For each Y row the median over the middle of X and Z is taken (the median ignores structures that fill less than
half of a row, such as a myelin sheath); only its slow part is kept (Gaussian, SIGMA_PX pixels: changes over more
than about 60 nm at 10 A/px) and subtracted from every voxel of that row. Membranes, myelin layers (17 nm) and
anything that differs along X or Z stay as they are.

The tomograms are not changed: the result goes to <input folder>_destriped/ (same file names). Light CPU work (no
GPU), but it reads and writes every tomogram once. `easiermode post` runs it after denoising when
denoise.destripe is true. The Tomograms tab's "Destripe this" (one(): only the tomogram you look at) is for when only
some tomograms have bands; the command later skips the ones already done.
"""

import glob
import os
import time

import numpy as np

from .common import Log

SIGMA_PX = 10.0          # smoothing of the row profile along Y, in pixels
X_MARGIN = 0.1           # fraction of X left out on each side (edges of the reconstruction)
Z_KEEP = (0.125, 0.875)  # middle part of Z used for the profile
STEP = 2                 # every 2nd X and Z voxel is enough for the median


def row_profile(vol):
    """Median over (middle Z, middle X) for each Y row of vol (Z, Y, X). Works on a memory map."""
    nz, ny, nx = vol.shape
    z0, z1 = int(nz * Z_KEEP[0]), max(int(nz * Z_KEEP[1]), int(nz * Z_KEEP[0]) + 1)
    x0, x1 = int(nx * X_MARGIN), max(int(nx * (1 - X_MARGIN)), int(nx * X_MARGIN) + 1)
    out = np.empty(ny, dtype=np.float64)
    for y0 in range(0, ny, 64):                     # in blocks of rows, to keep memory small
        blk = np.asarray(vol[z0:z1:STEP, y0:y0 + 64, x0:x1:STEP], dtype=np.float32)
        out[y0:y0 + blk.shape[1]] = np.median(blk.transpose(1, 0, 2).reshape(blk.shape[1], -1), axis=1)
    return out


def trend(profile, sigma=SIGMA_PX):
    """The slow part of the row profile, around 0 (the mean of the tomogram stays)."""
    from scipy import ndimage
    t = ndimage.gaussian_filter1d(np.asarray(profile, dtype=np.float64), sigma, mode='nearest')
    return t - t.mean()


def destripe_file(src, dst):
    """Write src minus its band trend to dst (float32, same pixel size). Returns (band std, std of the tomogram)."""
    import mrcfile
    with mrcfile.mmap(src, mode='r', permissive=True) as m:
        vol = m.data
        t = trend(row_profile(vol)).astype(np.float32)
        tmp = dst + '.part'
        if os.path.exists(tmp):
            os.remove(tmp)
        with mrcfile.new_mmap(tmp, shape=vol.shape, mrc_mode=2, overwrite=True) as o:
            for z in range(vol.shape[0]):
                o.data[z] = np.asarray(vol[z], dtype=np.float32) - t[:, None]
            o.voxel_size = m.voxel_size
            o.header.origin = m.header.origin
            o.update_header_stats()
            sd = float(o.header.rms)
    os.replace(tmp, dst)
    return float(t.std()), sd


def folders(cfg, inp, method=None):
    """(input folder, output folder, patterns), folders relative to the work folder. inp: denoised | raw | a
    folder name. denoised: the newest denoised_<method>[_N]/ that exists (method: denoise.method if not given)."""
    from .post import post_settings
    p = post_settings(cfg, method=method)
    if inp in (None, '', 'denoised'):
        base = (p['denoise']['asked_output'] or 'denoised_%s' % p['denoise']['method']).rstrip(os.sep)
        work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
        have = [n for n in [base] + ['%s_%d' % (base, k) for k in range(2, 100)] if os.path.isdir(os.path.join(work, n))]
        src = have[-1] if have else base
    elif inp == 'raw':
        src = p['raw_dir']
    else:
        src = str(inp).rstrip(os.sep)
    out = 'raw_destriped' if src == p['raw_dir'] else src + '_destriped'
    return src, out, p['patterns']


def todo(work, src, out, patterns):
    """File names in src that have no up-to-date result in out yet; and all file names in src."""
    names = sorted(set(os.path.basename(f) for x in patterns for f in glob.glob(os.path.join(work, src, x))))
    left = [n for n in names if not os.path.isfile(os.path.join(work, out, n))
            or os.path.getmtime(os.path.join(work, out, n)) < os.path.getmtime(os.path.join(work, src, n))]
    return left, names


def run_folder(work, src, out, patterns, say):
    """Destripe every tomogram of src not done yet into out. Returns an exit code."""
    left, names = todo(work, src, out, patterns)
    if not names:
        say('ERROR: destripe: no tomograms %s in %s' % (' '.join(patterns), os.path.join(work, src)))
        return 1
    if not left:
        say('destripe: all %d tomograms are already in %s/' % (len(names), out))
        return 0
    os.makedirs(os.path.join(work, out), exist_ok=True)
    say('destripe: %d tomograms %s/ -> %s/' % (len(left), src, out))
    t0 = time.time()
    for i, n in enumerate(left, 1):
        try:
            band, sd = destripe_file(os.path.join(work, src, n), os.path.join(work, out, n))
        except Exception as e:          # one bad file does not stop the others
            say('    %s: FAILED (%s)' % (n, e))
            continue
        say('    [%d/%d] %s  band strength %.1f%% of the tomogram std' % (i, len(left), n, 100 * band / (sd or 1)))
    done = todo(work, src, out, patterns)[0]
    say('destripe: %d of %d done in %.1f min' % (len(names) - len(done), len(names), (time.time() - t0) / 60))
    return 1 if done else 0


def why_not(work, src):
    """'' if one tomogram of <work>/<src>/ may be destriped from the GUI now, else the reason (short text)."""
    if not src.startswith('denoised_'):
        return 'destripe works on a denoised version: put one on screen ("+ add a version to compare" above)'
    if src.endswith('_destriped'):
        return 'this is already a destriped version'
    try:
        import yaml
        with open(os.path.join(work, 'easiermode.yaml')) as fh:
            if (yaml.safe_load(fh) or {}).get('viewer_copy'):
                return 'this is a copy for viewing: destripe in the original project'
    except Exception:
        pass
    from .config import detect_site
    if detect_site() == 'hpc' and not os.environ.get('SLURM_JOB_ID'):
        return 'not on an HPC submit node: open the GUI in an interactive session (srun / salloc)'
    return ''


def out_path(work, src, name):
    """Where destripe puts <work>/<src>/<name>: <work>/<src>_destriped/<name>."""
    return os.path.join(work, src.rstrip(os.sep) + '_destriped', name)


def is_done(work, src, name):
    """True if the destriped tomogram exists and is newer than the tomogram."""
    o = out_path(work, src, name)
    return os.path.isfile(o) and os.path.getmtime(o) >= os.path.getmtime(os.path.join(work, src, name))


def one(work, src, name):
    """Destripe one tomogram <work>/<src>/<name> into <src>_destriped/ (the Tomograms tab's "Destripe this").
    The tomogram is not changed. Writes easiermode_destripe_<time>.log. Returns (output path, band strength in % of
    the tomogram std); raises on an error (also logged)."""
    log = Log()
    work = os.path.abspath(os.path.expanduser(work))
    srcp, dst = os.path.join(work, src, name), out_path(work, src, name)
    log.header('destripe (one tomogram, from the Tomograms tab)', 'APPLY', work=work, input=srcp, output=dst)
    t0 = time.time()
    try:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        band, sd = destripe_file(srcp, dst)
        pc = 100 * band / (sd or 1)
        log('%s  band strength %.1f%% of the tomogram std (%.1f min)' % (name, pc, (time.time() - t0) / 60))
        log('RESULT: done')
        return dst, pc
    except Exception as e:
        log('RESULT: FAILED (%s)' % e)
        raise
    finally:
        log.append_to(os.path.join(work, 'easiermode_destripe_%s.log' % time.strftime('%Y%m%d_%H%M%S')))


def run_destripe(cfg, inp=None, apply=False, method=None):
    """easiermode destripe: dry-run by default."""
    log = Log()
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    src, out, patterns = folders(cfg, inp, method)
    log.header('destripe', 'APPLY' if apply else 'DRY-RUN', config=cfg.get('_path', '?'), work=work,
               input=os.path.join(work, src), output=os.path.join(work, out))
    log('')
    if str(cfg.get('site', '')).strip() == 'hpc' and not os.environ.get('SLURM_JOB_ID'):
        log('ERROR: destripe reads and writes every tomogram: not on an HPC submit node. Run it in an interactive '
            'session (srun / salloc) or in a job.')
        return 1
    left, names = todo(work, src, out, patterns)
    if not names:
        log('ERROR: no tomograms %s in %s' % (' '.join(patterns), os.path.join(work, src)))
        return 1
    log('tomograms in %s/: %d; to do: %d (the others are in %s/ already)' % (src, len(names), len(left), out))
    log('cost: CPU only, about 1 min per tomogram (reads and writes each once); %s/ is not changed' % src)
    if not apply:
        log('RESULT: dry-run. Nothing was written. Now you can run the same command with --apply.')
        return 0
    rc = run_folder(work, src, out, patterns, log)
    log.append_to(os.path.join(work, 'easiermode_destripe_%s.log' % time.strftime('%Y%m%d_%H%M%S')))
    log('RESULT: %s' % ('done' if rc == 0 else 'some tomograms failed (see above)'))
    return rc
