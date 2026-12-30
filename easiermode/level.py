# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode level: rotate finished tomograms so that a tilted lamella lies flat (correction after reconstruction).

A FIB lamella is often milled at an angle to the grid (pretilt), so in the tomogram it lies tilted about the tilt
axis. WarpTools' CTF step already measures the tilt of the sample plane: PlaneNormal in warp_tiltseries/<ts>.xml
(x, y, z in the tomogram; the tilt axis is along Y). This command turns each tomogram by that angle about the
tilt axis (Y), or with --both also about X, so that the plane normal points along Z.

Better, when you can: set the pretilt before reconstruction (Advanced: Lamella pretilt; recon.pretilt). Then the
lamella is reconstructed flat and nothing is interpolated. Leveling afterwards is fast (no GPU) but
  - the corners of the turned volume have no data (filled with the mean grey), and
  - every voxel is interpolated once (cubic spline: a little smoothing).

The tomograms are not changed: the result goes to <input folder>_leveled/ (raw: raw_leveled/), same file names, plus
level_angles.csv (the angle of each tomogram). CPU work: it reads and writes every tomogram once.

Checked on data (2026-12-24): a cow brain tomogram with Warp plane -19.9 deg: turned by +19.9 deg about the tilt
axis, a tilted layer becomes level. The second axis (--both) uses the same frame but has no such check yet.
"""

import csv
import glob
import math
import os
import re
import shutil
import time

import numpy as np

from .common import Log

MIN_DEG = 0.3          # smaller angles: the tomogram is copied as it is
ORDER = 3              # cubic spline interpolation


def plane_normal(xml_path):
    """(x, y, z) of Warp's PlaneNormal in <ts>.xml, or None if missing / unreadable."""
    try:
        with open(xml_path, encoding='utf-8', errors='replace') as fh:
            head = fh.read(20000)
    except OSError:
        return None
    m = re.search(r'PlaneNormal="([^"]+)"', head)
    if not m:
        return None
    try:
        n = [float(x) for x in m.group(1).split(',')]
    except ValueError:
        return None
    if len(n) != 3 or not any(n):
        return None
    return tuple(n)


def angles(n):
    """(tilt about the tilt axis Y, tilt about X) of the plane, in degrees (0, 0 = flat)."""
    x, y, z = n
    return math.degrees(math.atan2(x, z)), math.degrees(math.atan2(y, z))


def rotation(n, both=False):
    """3x3 rotation (x, y, z) that turns the plane normal n onto +Z (only its part about Y unless both)."""
    x, y, z = n
    v = np.array([x, y if both else 0.0, z], dtype=np.float64)
    v /= np.linalg.norm(v)
    if v[2] < 0:
        v = -v
    zt = np.array([0.0, 0.0, 1.0])
    k = np.cross(v, zt)
    s, c = np.linalg.norm(k), float(np.dot(v, zt))
    if s < 1e-12:
        return np.eye(3)
    k /= s
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + s * K + (1 - c) * K @ K          # Rodrigues


def level_array(vol, n, both=False, order=ORDER):
    """vol (Z, Y, X) turned so that n points along Z, same shape, float32; empty corners = the mean."""
    from scipy import ndimage
    R = rotation(n, both)
    P = np.array([[0, 0, 1], [0, 1, 0], [1, 0, 0]], dtype=np.float64)    # (x, y, z) <-> (z, y, x)
    M = P @ R.T @ P                                       # output index -> input index
    c = (np.array(vol.shape, dtype=np.float64) - 1) / 2
    v = np.asarray(vol, dtype=np.float32)
    fill = float(v.mean())
    return ndimage.affine_transform(v, M, offset=c - M @ c, order=order, mode='constant', cval=fill,
                                    output=np.float32)


def level_file(src, dst, n, both=False):
    """Write src leveled to dst (same data type and pixel size). Returns the angles turned (about Y, about X)."""
    import mrcfile
    ay, ax = angles(n)
    done = (ay, ax if both else 0.0)
    tmp = dst + '.part'
    if abs(done[0]) < MIN_DEG and abs(done[1]) < MIN_DEG:
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
        return 0.0, 0.0
    try:
        with mrcfile.mmap(src, mode='r', permissive=True) as m:
            out = level_array(m.data, n, both)
            dtype = m.data.dtype if m.data.dtype in (np.float16, np.float32) else np.float32
            with mrcfile.new(tmp, overwrite=True) as o:
                o.set_data(out.astype(dtype, copy=False))
                o.voxel_size = m.voxel_size
                o.header.origin = m.header.origin
    except BaseException:                    # stopped or failed: no half-written file left behind
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    os.replace(tmp, dst)
    return done


def folders(cfg, inp, method=None):
    """(input folder, output folder, patterns), relative to the work folder. inp: raw | denoised (the newest
    denoised_<denoise.method>/) | a denoise method | a folder name."""
    from .post import DENOISE_METHODS, existing_denoised, post_settings, split_input
    from .destripe import folders as ds_folders
    p = post_settings(cfg, method=method)
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    if inp in DENOISE_METHODS or split_input(inp):    # also cryocare_destripe_first, iso_destriped ...
        src = existing_denoised(work, inp) or 'denoised_%s' % inp
    else:
        src = ds_folders(cfg, inp, method)[0]
    out = 'raw_leveled' if src == p['raw_dir'] else src.rstrip(os.sep) + '_leveled'
    return src, out, p['patterns']


def ts_name(file_name):
    """TS_1_ts_001_10.00Apx.mrc -> TS_1_ts_001."""
    return re.sub(r'_[0-9.]+Apx\.mrc$', '', file_name)


def _done_rows(work, out):
    """{file: row} of <out>/level_angles.csv ({} if none)."""
    path = os.path.join(work, out, 'level_angles.csv')
    try:
        with open(path, newline='') as fh:
            return {r['file']: r for r in csv.DictReader(fh)}
    except (OSError, KeyError):
        return {}


def todo(work, src, out, patterns, ts=None, both=False):
    """File names in src not leveled yet (missing, older than the input, or turned about other axes than asked
    now), and all file names in src (only these ts)."""
    import fnmatch
    names = sorted(set(os.path.basename(f) for x in patterns for f in glob.glob(os.path.join(work, src, x))))
    if ts:
        names = [n for n in names if any(fnmatch.fnmatchcase(ts_name(n), t) for t in ts)]
    rows = _done_rows(work, out)
    mode = 'both' if both else 'tilt_axis'
    left = [n for n in names if not os.path.isfile(os.path.join(work, out, n))
            or os.path.getmtime(os.path.join(work, out, n)) < os.path.getmtime(os.path.join(work, src, n))
            or (n in rows and (rows[n].get('axes') or 'tilt_axis') != mode)]
    return left, names


def normals(work, names):
    """{file name: plane normal or None} from warp_tiltseries/<ts>.xml."""
    return {n: plane_normal(os.path.join(work, 'warp_tiltseries', ts_name(n) + '.xml')) for n in names}


def _write_csv(path, rows):
    old = {}
    if os.path.isfile(path):
        with open(path, newline='') as fh:
            old = {r['file']: r for r in csv.DictReader(fh)}
    for r in rows:
        old[r['file']] = r
    with open(path + '.part', 'w', newline='') as fh:
        w = csv.DictWriter(fh, ['file', 'axes', 'plane_about_tilt_axis_deg', 'plane_about_x_deg',
                                'turned_about_tilt_axis_deg', 'turned_about_x_deg'], extrasaction='ignore')
        w.writeheader()
        for k in sorted(old):
            w.writerow(dict({'axes': 'tilt_axis'}, **old[k]))
    os.replace(path + '.part', path)


def run_level(cfg, inp='raw', apply=False, method=None, both=False, ts=None):
    """easiermode level: dry-run by default."""
    log = Log()
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    src, out, patterns = folders(cfg, inp, method)
    log.header('level', 'APPLY' if apply else 'DRY-RUN', config=cfg.get('_path', '?'), work=work,
               input=os.path.join(work, src), output=os.path.join(work, out))
    log('')
    if str(cfg.get('site', '')).strip() == 'hpc' and not os.environ.get('SLURM_JOB_ID'):
        log('ERROR: level reads and writes every tomogram: not on an HPC submit node. Run it in an interactive '
            'session (srun / salloc) or in a job.')
        return 1
    left, names = todo(work, src, out, patterns, ts, both)
    if not names and not apply and src.startswith('denoised_'):
        log('WARNING: no tomograms in %s/ yet. Fine if the denoising of this same Run makes them; otherwise check '
            'the input.' % src)
        log('RESULT: dry-run. Nothing was written. Now you can run the same command with --apply.')
        return 0
    if not names:
        log('ERROR: no tomograms %s in %s' % (' '.join(patterns), os.path.join(work, src)))
        return 1
    if not left:
        log('level: all %d tomograms are already in %s/ (turned about %s)' % (len(names), out,
                                                                            'both axes' if both else 'the tilt axis'))
        log('RESULT: nothing to do.')
        return 0
    nm = normals(work, left)
    log('tomograms in %s/: %d; to do: %d (the others are in %s/ already)' % (src, len(names), len(left), out))
    log('turned about the tilt axis%s, by the plane Warp measured (warp_tiltseries/<ts>.xml PlaneNormal):'
        % (' and about X' if both else ' only'))
    for n in left:
        if nm[n] is None:
            log('    %-34s no PlaneNormal in warp_tiltseries/%s.xml: SKIPPED' % (n, ts_name(n)))
        else:
            ay, ax = angles(nm[n])
            log('    %-34s plane %+6.1f deg about the tilt axis, %+6.1f deg about X%s'
                % (n, ay, ax, '' if both else ' (not turned)'))
    log('cost: CPU only, about 1-3 min and a few GB of memory per tomogram; %s/ is not changed' % src)
    log('note: the corners of the turned volume have no data (mean grey) and every voxel is interpolated once; '
        'correcting the pretilt before reconstruction avoids both (Advanced: Lamella pretilt).')
    if not apply:
        log('RESULT: dry-run. Nothing was written. Now you can run the same command with --apply.')
        return 0
    os.makedirs(os.path.join(work, out), exist_ok=True)
    from . import postjob, progress
    progress.catch_sigterm()                 # Stop button / scancel: a clean stop like Ctrl+C
    step = postjob.begin(work, 'level', {'src': src, 'out': out, 'patterns': list(patterns), 'ts': ts, 'both': both})
    try:
        rc = _level_all(work, src, out, left, nm, both, log)
    except KeyboardInterrupt:
        log('STOPPED (Stop button, Ctrl+C or scancel). Run the same command again to continue; finished '
            'tomograms are kept.')
        rc = 130
    postjob.end(work, step, rc)
    return rc


def _level_all(work, src, out, left, nm, both, log):
    """Level the files of left that have a plane; log and level_angles.csv. Returns an exit code."""
    t0 = time.time()
    rows, bad = [], 0
    todo_n = [n for n in left if nm[n] is not None]
    for i, n in enumerate(todo_n, 1):
        t1 = time.time()
        try:
            ty, tx = level_file(os.path.join(work, src, n), os.path.join(work, out, n), nm[n], both)
        except Exception as e:          # one bad file does not stop the others
            log('    %s: FAILED (%s)' % (n, e))
            bad += 1
            continue
        ay, ax = angles(nm[n])
        rows.append({'file': n, 'axes': 'both' if both else 'tilt_axis', 'plane_about_tilt_axis_deg': '%.2f' % ay, 'plane_about_x_deg': '%.2f' % ax,
                     'turned_about_tilt_axis_deg': '%.2f' % (0.0 - ty), 'turned_about_x_deg': '%.2f' % (0.0 - tx)})
        log('    [%d/%d] %s  turned %+.1f deg about the tilt axis%s (%.1f min)'
            % (i, len(todo_n), n, -ty, ', %+.1f about X' % -tx if both else '', (time.time() - t1) / 60))
    if rows:
        _write_csv(os.path.join(work, out, 'level_angles.csv'), rows)
    log('level: %d of %d done in %.1f min -> %s/' % (len(rows), len(left), (time.time() - t0) / 60, out))
    log.append_to(os.path.join(work, 'easiermode_level_%s.log' % time.strftime('%Y%m%d_%H%M%S')))
    skipped = len(left) - len(todo_n)
    log('RESULT: %s' % ('done' if not bad and not skipped else
                        '%d failed, %d without a plane (see above)' % (bad, skipped)))
    return 1 if bad or skipped else 0
