# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Fit the tilt series markers to the map picture.

The markers of the Maps tab are put on the map from stage positions (PACEtomo's *_tgts.txt). On some maps the
picture itself is off from the stage (e.g. the stage moved a little after the map was taken), so every marker is
off by the same amount (seen: 0.47 um). PACEtomo saves a picture of each target (<name>_tgt_NNN.mrc, the same place
as the tilt series' 0 degree image). fit() finds each target picture on the map near its marker and adds up the
match of all of them: the common shift is where the sum peaks. It is used only when enough target pictures agree;
otherwise the markers stay where the stage says.

Only reads files.
"""

import math
import os

SEARCH_UM = 1.0           # look this far (um) around each marker
AGREE_UM = 0.15           # a target picture "agrees" when its own best place is this close to the common shift
MIN_USED = 3              # at least this many target pictures agreeing, and ...
MAX_CHANCE = 1e-4         # ... so many that chance (each picture's best place at random) would give it this rarely
MAX_NM_PX = 30.0          # a coarser map (e.g. a whole grid) shows a target picture as a few pixels: not compared


def picture_name(ts):
    """PACEtomo's target picture of tilt series ts: TS_6_ts_004 -> TS_6_tgt_004.mrc ('' if the name has no _ts_)."""
    i = ts.rfind('_ts_')
    return '' if i < 0 else ts[:i] + '_tgt_' + ts[i + 4:] + '.mrc'


def chance(n, k, p):
    """How likely k or more of n pictures land on one place by chance (each with chance p): binomial tail."""
    p = min(max(p, 0.0), 1.0)
    return min(1.0, sum(math.comb(n, j) * p ** j * (1 - p) ** (n - j) for j in range(k, n + 1)))


def _mdoc_value(path, key):
    """The first value of key in an .mdoc (None if not there)."""
    try:
        with open(path, errors='replace') as fh:
            for line in fh:
                if '=' in line:
                    k, v = (s.strip() for s in line.split('=', 1))
                    if k == key:
                        return float(v.split()[0])
    except (OSError, ValueError):
        pass
    return None


def _band(a, lo, hi):
    """Band pass (difference of Gaussians, sigmas in pixels): keeps the shapes, drops the slow shading."""
    from scipy import ndimage as ndi
    return ndi.gaussian_filter(a - ndi.gaussian_filter(a, hi), lo)


def ncc(R, T, M):
    """Normalized cross-correlation of template T (with mask M) at every place inside R: array of
    (R rows - T rows + 1, R cols - T cols + 1); 1 = the same picture."""
    import numpy as np
    from numpy.fft import rfft2, irfft2
    s = [R.shape[0] + T.shape[0], R.shape[1] + T.shape[1]]
    n = M.sum()
    T = (T - T[M > 0].mean()) * M
    FR, FR2 = rfft2(R, s), rfft2(R * R, s)
    FM, FT = np.conj(rfft2(M, s)), np.conj(rfft2(T, s))
    num = irfft2(FR * FT, s)
    s1 = irfft2(FR * FM, s)
    s2 = irfft2(FR2 * FM, s)
    var = np.maximum(s2 - s1 * s1 / n, 1e-6) * max(float((T * T).sum()), 1e-6)
    return (num / np.sqrt(var))[:R.shape[0] - T.shape[0] + 1, :R.shape[1] - T.shape[1] + 1]


def template(path, nm_px):
    """A target picture as the map shows it: binned to nm_px nm per pixel, rows from the top (no turn: on the maps
    checked the target pictures lie on the map as they are). Returns (picture, mask) or None if it cannot be read."""
    import numpy as np
    import mrcfile
    from scipy import ndimage as ndi
    try:
        with mrcfile.open(path, permissive=True) as m:
            t = np.asarray(m.data, dtype=np.float32)
            apix = float(m.voxel_size.x)
    except Exception:
        return None
    if t.ndim == 3:
        t = t[0]
    if not apix or apix <= 1e-3 or apix == 1.0:
        apix = _mdoc_value(path + '.mdoc', 'PixelSpacing') or 0
    if not apix or t.ndim != 2:
        return None
    z = nm_px * 10.0 / apix
    if z < 1:
        return None
    t = ndi.zoom(ndi.gaussian_filter(t, z / 2.0), 1.0 / z, order=1)[::-1]   # file rows y up -> rows from the top
    if min(t.shape) < 8:                            # a few pixels on this map: nothing to compare
        return None
    return t, np.ones_like(t)


def fit(img, b, marks, item, folder, search_um=SEARCH_UM):
    """The common shift of the markers to the map picture.
    img: the map picture (raw values, 0 = no piece; binned b), marks: [(ts, column, row)] in it, item: the map's
    navigator item (its MapScaleMat gives the scale), folder: where the target pictures are.
    Returns {'ok': bool, 'dx', 'dy': shift in picture pixels (add to the markers), 'right_um', 'down_um',
    'used': target pictures matched, 'agree': of them agreeing, 'chance': how likely that agreement is by chance,
    'per': [(ts, right um, down um)] each picture's own best place, 'why': text}."""
    import numpy as np
    out = {'ok': False, 'dx': 0.0, 'dy': 0.0, 'right_um': 0.0, 'down_um': 0.0, 'used': 0, 'agree': 0, 'why': ''}
    try:
        m = [float(v) for v in item['MapScaleMat'].split()]
        px_um = math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) / float(b)       # picture pixels per um
    except (KeyError, ValueError):
        out['why'] = 'the map has no scale in the navigator'
        return out
    if px_um <= 0:
        out['why'] = 'the map has no scale in the navigator'
        return out
    nm_px = 1000.0 / px_um
    if nm_px > MAX_NM_PX:
        out['why'] = 'the map is too coarse (%.0f nm per pixel) to compare with the target pictures' % nm_px
        return out
    S = max(2, int(round(search_um * px_um)))
    lo, hi = max(0.6, 10.0 / nm_px), max(3.0, 120.0 / nm_px)                 # band pass: 10 nm .. 120 nm
    acc, per = None, []
    H, W = img.shape
    for ts, c, r in marks:
        name = picture_name(ts)
        path = os.path.join(folder, name) if name else ''
        if not path or not os.path.isfile(path):
            continue
        tm = template(path, nm_px)
        if tm is None:
            continue
        T, M = tm
        h2, w2 = T.shape[0] // 2, T.shape[1] // 2
        r0, c0 = int(round(r)), int(round(c))
        y0, x0 = r0 - h2 - S, c0 - w2 - S
        if y0 < 0 or x0 < 0 or y0 + T.shape[0] + 2 * S > H or x0 + T.shape[1] + 2 * S > W:
            continue                                # too near the edge of the map
        reg = img[y0:y0 + T.shape[0] + 2 * S, x0:x0 + T.shape[1] + 2 * S].astype(np.float32)
        if (reg == 0).mean() > 0.2:                 # mostly outside the montage pieces
            continue
        reg = np.where(reg == 0, reg[reg != 0].mean(), reg)
        c_ = ncc(_band(reg, lo, hi), _band(T, lo, hi) * M, M)[:2 * S + 1, :2 * S + 1]
        if not np.isfinite(c_).all():
            continue
        i = np.unravel_index(np.argmax(c_), c_.shape)
        per.append((i[1] - S, i[0] - S, ts))
        acc = c_ if acc is None else acc + c_
    out['used'] = len(per)
    if len(per) < MIN_USED:
        out['why'] = 'only %d target picture%s on this map (need %d)' % (len(per), '' if len(per) == 1 else 's',
                                                                         MIN_USED)
        return out
    i = np.unravel_index(np.argmax(acc), acc.shape)
    dx, dy = float(i[1] - S), float(i[0] - S)
    tol = AGREE_UM * px_um + 1
    agree = sum(1 for x, y, _ in per if math.hypot(x - dx, y - dy) <= tol)
    out.update(dx=dx, dy=dy, right_um=dx / px_um, down_um=dy / px_um, agree=agree,
               chance=chance(len(per), agree, math.pi * tol * tol / float((2 * S + 1) ** 2)),
               per=[(ts, x / px_um, y / px_um) for x, y, ts in per])
    if max(abs(dx), abs(dy)) >= S - 1:
        out['why'] = 'the best place is at the edge of the search (%.1f um): unsure' % search_um
    elif agree < MIN_USED or out['chance'] > MAX_CHANCE:
        out['why'] = 'only %d of %d target pictures agree on one place' % (agree, len(per))
    else:
        out['ok'] = True
    return out
