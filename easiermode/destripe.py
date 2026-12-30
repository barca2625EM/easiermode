# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode destripe: remove horizontal bands (slow brightness changes along Y, the tilt axis) from tomograms.

Some lamellae give tomograms with bright and dark bands, about 100-200 nm apart, the same in every Z slice. They
come from the tilt images, not from the sample in 3D: a brightness change that depends only on the position along
the tilt axis (Y) is at the same Y in every tilt, so it is reconstructed into every Z slice. FIB curtains (thickness
ripples along the milling direction, across the tilt axis) do exactly that. Denoising makes them much stronger,
because the bands are in both halves (signal for the denoiser) while the noise is gone. A band may be stronger on
one side of the image than on the other.

band_map(): for each (y, x) the median over the middle of Z (what is the same in every slice; a membrane fills only
a few slices and is ignored), then a running median along X over X_WINDOW_PX (bands are long along X; anything
narrower than half of that, such as a myelin sheath or an axon seen across, is ignored), then smoothed (Gaussian,
SIGMA_PX in Y, SIGMA_X_PX in X). That map is subtracted from every Z slice; it has no detail finer than about 20 nm,
so it cannot add structure. Membranes, myelin layers (17 nm) and anything that is not the same in every Z stay.
Checked on cow brain tomograms with strong bands (2026-12-25): the bands left after denoising went from about 0.6 to
about 0.15 of the tomogram's spread, with myelin and axons unchanged.

The tomograms are not changed: the result goes to <input folder>_destriped/ (same file names). Light CPU work (no
GPU), but it reads and writes every tomogram once. `easiermode post` runs it after denoising when
denoise.destripe is true.

Before denoising instead (denoise.destripe_first: true, run_first()): the tomograms AND their even/odd halves go to
recon_destripe_first/ (+ even/, odd/), the denoiser reads them from there and writes denoised_<method>_destripe_first/
(cryocare_icecream: halves in cryocare_halves_destripe_first/). These names never meet the ones of destripe after
denoising (<folder>_destriped/) or of plain denoising, so the results stay apart. Each copy gets the time stamp of
the file it was made from: the checks "is the model / output older than its tomograms" then work as on Warp's files,
and a tomogram that is reconstructed again is destriped again. The existing cryoCARE / IceCream models are used as
they are (checked 2026-12-25: the old model on destriped halves looked the same as a model retrained on them). The Tomograms tab's "Destripe this" (one(): only the tomogram you look at) is for when only
some tomograms have bands; the command later skips the ones already done.
"""

import glob
import os
import time

import numpy as np

from .common import Log

SIGMA_PX = 10.0          # smoothing along Y, in pixels
X_WINDOW_PX = 301        # running median along X, in pixels (about 300 nm at 10 A/px)
SIGMA_X_PX = 40.0        # then smoothing along X, in pixels
Z_KEEP = (0.125, 0.875)  # middle part of Z used for the map
STEP = 2                 # every 2nd Z slice is enough for the median
FIRST_DIR = 'recon_destripe_first'   # destripe before denoising: tomograms + even/ odd/ halves
FIRST_SUFFIX = '_destripe_first'     # denoised_<method>_destripe_first/ (and cryocare_halves_destripe_first/)


def z_median(vol):
    """(Y, X) median over the middle Z of vol (Z, Y, X). Works on a memory map, in blocks of rows."""
    nz, ny, nx = vol.shape
    z0, z1 = int(nz * Z_KEEP[0]), max(int(nz * Z_KEEP[1]), int(nz * Z_KEEP[0]) + 1)
    out = np.empty((ny, nx), dtype=np.float32)
    for y0 in range(0, ny, 64):
        blk = np.asarray(vol[z0:z1:STEP, y0:y0 + 64, :], dtype=np.float32)
        out[y0:y0 + blk.shape[1]] = np.median(blk, axis=0)
    return out


def band_map(vol):
    """(Y, X) map of the bands (see the module text), around 0: the mean of the tomogram stays."""
    from scipy import ndimage
    zm = z_median(vol)
    w = min(X_WINDOW_PX, 2 * (zm.shape[1] // 2) + 1)
    m = ndimage.median_filter(zm, size=(1, w), mode='reflect')
    m = ndimage.gaussian_filter(m, (SIGMA_PX, SIGMA_X_PX), mode='nearest')
    return (m - m.mean()).astype(np.float32)


def destripe_file(src, dst, keep_time=False):
    """Write src minus its band map to dst (float32, same pixel size). Returns (band std, std of the tomogram).
    keep_time: dst gets the modification time of src (it stands for src; see run_first)."""
    import mrcfile
    with mrcfile.mmap(src, mode='r', permissive=True) as m:
        vol = m.data
        t = band_map(vol)
        sd = float(np.asarray(vol[::4, ::4, ::4], dtype=np.float32).std())   # of the tomogram as it was
        tmp = dst + '.part'
        if os.path.exists(tmp):
            os.remove(tmp)
        try:
            with mrcfile.new_mmap(tmp, shape=vol.shape, mrc_mode=2, overwrite=True) as o:
                for z in range(vol.shape[0]):
                    o.data[z] = np.asarray(vol[z], dtype=np.float32) - t
                o.voxel_size = m.voxel_size
                o.header.origin = m.header.origin
                o.update_header_stats()
        except BaseException:                # stopped or failed: no half-written file left behind
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
    os.replace(tmp, dst)
    if keep_time:
        st = os.stat(src)
        os.utime(dst, (st.st_atime, st.st_mtime))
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


def first_todo(work, raw_dir, patterns):
    """Destripe before denoising: [(source, destination)] not done yet (missing, or not made from the file as it is
    now: other time stamp), and the tomogram file names. Sources: <raw_dir>/<name> and <raw_dir>/even|odd/<name>."""
    names = sorted(set(os.path.basename(f) for x in patterns for f in glob.glob(os.path.join(work, raw_dir, x))))
    jobs = []
    for n in names:
        for sub in ('', 'even', 'odd'):
            s = os.path.join(work, raw_dir, sub, n)
            if not os.path.isfile(s):
                continue
            d = os.path.join(work, FIRST_DIR, sub, n)
            if not os.path.isfile(d) or os.path.getmtime(d) != os.path.getmtime(s):
                jobs.append((s, d))
    return jobs, names


def run_first(work, raw_dir, patterns, say):
    """Destripe the tomograms of raw_dir and their even/odd halves into FIRST_DIR (see the module text). Returns an
    exit code (1 if any file failed: then nothing should be denoised from a half-made folder)."""
    jobs, names = first_todo(work, raw_dir, patterns)
    if not names:
        say('ERROR: destripe: no tomograms %s in %s' % (' '.join(patterns), os.path.join(work, raw_dir)))
        return 1
    if not jobs:
        say('destripe: the %d tomograms (and their halves) are up to date in %s/' % (len(names), FIRST_DIR))
        return 0
    say('destripe before denoising: %d files (tomograms and even/odd halves) %s/ -> %s/' % (len(jobs), raw_dir,
                                                                                         FIRST_DIR))
    t0, bad = time.time(), 0
    for i, (s, d) in enumerate(jobs, 1):
        rel = os.path.relpath(s, os.path.join(work, raw_dir))
        try:
            os.makedirs(os.path.dirname(d), exist_ok=True)
            band, sd = destripe_file(s, d, keep_time=True)
        except Exception as e:
            say('    %s: FAILED (%s)' % (rel, e))
            bad += 1
            continue
        say('    [%d/%d] %s  band strength %.1f%% of the tomogram std' % (i, len(jobs), rel, 100 * band / (sd or 1)))
    say('destripe: %d of %d done in %.1f min' % (len(jobs) - bad, len(jobs), (time.time() - t0) / 60))
    return 1 if bad else 0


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
    from . import postjob, progress
    progress.catch_sigterm()                 # Stop button / scancel: a clean stop like Ctrl+C
    step = postjob.begin(work, 'destripe', {'src': src, 'out': out, 'patterns': list(patterns)})
    try:
        rc = run_folder(work, src, out, patterns, log)
    except KeyboardInterrupt:
        log('STOPPED (Stop button, Ctrl+C or scancel). Run the same command again to continue; finished '
            'tomograms are kept.')
        rc = 130
    postjob.end(work, step, rc)
    log.append_to(os.path.join(work, 'easiermode_destripe_%s.log' % time.strftime('%Y%m%d_%H%M%S')))
    log('RESULT: %s' % ('done' if rc == 0 else 'stopped' if rc == 130 else 'some tomograms failed (see above)'))
    return rc
