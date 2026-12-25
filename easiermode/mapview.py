# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""SerialEM maps (grid and lamella montages) as one stitched picture, without IMOD.

A SerialEM montage is an MRC file whose sections are the pieces, and its .mdoc says where each piece goes:
PieceCoordinates (where the stage meant it), AlignedPieceCoords and AlignedPieceCoordsVS (where SerialEM placed it
after matching the overlaps; VS is the one SerialEM shows). A file can hold several montages ("sections"), e.g. one
per lamella in a polygon map: the third number of the coordinates says which. Only reads: the map files are never
changed.

  maps(folder)        the montage maps in a folder: [(file, number of montages)]
  pieces(mdoc)        {montage: [(piece z, x, y)]}, from the best coordinates the mdoc has
  stitch(mrc, ...)    one montage as a picture (uint8, y up as SerialEM and 3dmod show it), binned to max_size
  sections(mrc)       what a file holds: its montages, or (any other .mrc, e.g. a single view image) its slices
  picture(mrc, n)     montage n stitched, or slice n of a file that is not a montage
  finer(...), lay()   navigator maps with much finer pixels (e.g. PACEtomo's View pictures on a Search map), laid
                      on a map where the navigator puts them
"""

import os
import re

KEYS = ('AlignedPieceCoordsVS', 'AlignedPieceCoords', 'PieceCoordinates')
PACE_PICTURE = re.compile(r'_tgt_\d+(_view)?\.mrc$')     # PACEtomo's target and View pictures: not maps to list
PACE_TARGET = re.compile(r'_tgt_\d+\.mrc$')               # PACEtomo's target pictures (Record): not laid on maps
FINER = (0.8, 50.0)       # laid on a map: navigator maps with pixels as fine as the map's or up to 50 times finer
                          # (a View picture on a lamella map at View magnification: taken just before the tilt series)


def read_mdoc(path):
    """(header {key: value}, [(kind, number, {key: value})]) of a SerialEM .mdoc; kind is 'ZValue' or
    'MontSection'. Values are strings; a key that repeats keeps the last one."""
    head, blocks, cur = {}, [], None
    with open(path, errors='replace') as fh:
        for line in fh:
            line = line.strip()
            m = re.match(r'^\[(ZValue|MontSection)\s*=\s*(\d+)\]', line)
            if m:
                cur = {}
                blocks.append((m.group(1), int(m.group(2)), cur))
                continue
            if line.startswith('[') or '=' not in line:
                continue
            k, v = (s.strip() for s in line.split('=', 1))
            (cur if cur is not None else head)[k] = v
    return head, blocks


def is_montage(mrc):
    """True for a SerialEM montage (its .mdoc says Montage = 1)."""
    p = mrc + '.mdoc'
    if not os.path.isfile(p):
        return False
    try:
        with open(p, errors='replace') as fh:
            for i, line in enumerate(fh):
                if line.replace(' ', '').startswith('Montage=1'):
                    return True
                if line.startswith('[ZValue') or i > 40:
                    return False
    except OSError:
        return False
    return False


def maps(folder, nav=None):
    """[(file, number of montages)] of the montage maps directly in folder (one listing; the .mdoc of each map is
    read, nothing else). nav (nav_maps(folder)) given: also the single-picture maps the navigator has (e.g. one
    Search picture per grid square), with their number of slices; not PACEtomo's target and View pictures."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    out = []
    for n in names:
        p = os.path.join(folder, n)
        if n.endswith('.mrc') and n + '.mdoc' in names and is_montage(p):
            try:
                out.append((p, len(pieces(p + '.mdoc'))))
            except (OSError, ValueError):
                continue
    have = set(p for p, _ in out)
    for name in sorted(set(k[0] for k in (nav or {}))):
        p = os.path.join(folder, name)
        if p in have or PACE_PICTURE.search(name) or name not in names:
            continue
        try:
            out.append((p, len(sections(p)[1])))
        except Exception:
            continue
    return out


def pieces(mdoc, which=None):
    """{montage number: [(piece z, x, y)]} from the mdoc of a montage. which: one of KEYS, or None for the best
    the mdoc has (AlignedPieceCoordsVS, then AlignedPieceCoords, then PieceCoordinates)."""
    _, blocks = read_mdoc(mdoc)
    zs = [(n, b) for kind, n, b in blocks if kind == 'ZValue' and 'PieceCoordinates' in b]
    if not zs:
        raise ValueError('%s has no PieceCoordinates: not a montage' % mdoc)
    key = which or next((k for k in KEYS if all(k in b for _, b in zs)), 'PieceCoordinates')
    out = {}
    for n, b in zs:
        x, y, sec = (int(float(v)) for v in b[key].split()[:3])
        out.setdefault(sec, []).append((n, x, y))
    return out


def stage_info(mdoc):
    """{montage number: (stage x, stage y, pixel size in A)} from the [MontSection] blocks (or the first piece)."""
    head, blocks = read_mdoc(mdoc)
    out = {}
    for kind, n, b in blocks:
        if kind == 'MontSection' and 'StagePosition' in b:
            sx, sy = (float(v) for v in b['StagePosition'].split()[:2])
            out[n] = (sx, sy, float(b.get('PixelSpacing', head.get('PixelSpacing', 0)) or 0))
    return out


def _bin(a, b):
    if b <= 1:
        return a.astype('float32')
    h, w = a.shape[0] // b, a.shape[1] // b
    return a[:h * b, :w * b].astype('float32').reshape(h, b, w, b).mean(axis=(1, 3))


def stitch(mrc, section=0, max_size=3000, which=None, raw=False):
    """One montage of a SerialEM map file as a picture: the pieces at their coordinates (SerialEM's aligned ones
    when the mdoc has them), the overlaps blended smoothly, binned so the longest side is at most max_size.
    Returns (picture, binning): picture is uint8 (1-99.8 % contrast of the covered area; 0 where no piece is), rows
    from the top as SerialEM shows the map (MRC y up); raw=True gives the float32 sum instead (same rows)."""
    import numpy as np
    import mrcfile
    pcs = pieces(mrc + '.mdoc', which).get(section)
    if not pcs:
        raise ValueError('%s has no montage %d' % (mrc, section))
    with mrcfile.mmap(mrc, permissive=True, mode='r') as m:
        d = m.data
        if d.ndim == 2:
            d = d[None]
        ph, pw = d.shape[1], d.shape[2]
        x0, y0 = min(x for _, x, _ in pcs), min(y for _, _, y in pcs)
        W, H = max(x for _, x, _ in pcs) - x0 + pw, max(y for _, _, y in pcs) - y0 + ph
        b = max(1, -(-max(W, H) // max(1, int(max_size))))
        bh, bw = ph // b, pw // b
        acc = np.zeros((H // b + 2, W // b + 2), np.float32)
        wsum = np.zeros_like(acc)
        ramp = lambda n: np.minimum(np.arange(1, n + 1), np.arange(n, 0, -1)).astype(np.float32)
        wpc = np.minimum(np.outer(ramp(bh), ramp(bw)) / (0.08 * max(bh, bw)) ** 2, 1.0) + 1e-4
        for z, x, y in pcs:
            if z >= d.shape[0]:
                continue
            p = _bin(np.asarray(d[z]), b)
            r, c = (y - y0) // b, (x - x0) // b
            acc[r:r + bh, c:c + bw] += p * wpc
            wsum[r:r + bh, c:c + bw] += wpc
    img = np.where(wsum > 0, acc / np.maximum(wsum, 1e-6), 0)[:H // b, :W // b][::-1]
    if raw:
        return img, b
    cov = (wsum[:H // b, :W // b] > 0)[::-1]
    lo, hi = np.percentile(img[cov], (1, 99.8)) if cov.any() else (0, 1)
    out = (np.clip((img - lo) / max(hi - lo, 1e-6), 0, 1) * 254 + 1).astype(np.uint8)
    out[~cov] = 0
    return out, b


def region(mrc, n, box, b):
    """A part of what picture(mrc, n) shows, read again from the file at binning b (1 = full resolution), so a
    zoomed-in view is as sharp as the data. box = (left, top, right, bottom) in full-resolution pixels of the whole
    picture (columns from the left, rows from the top). Returns float32 (rows from the top; 0 where no piece is),
    about (bottom - top) / b x (right - left) / b. Montage pieces are blended as stitch() blends them."""
    import numpy as np
    import mrcfile
    l, t, r, btm = (int(v) for v in box)
    b = max(1, int(b))
    oh, ow = max(1, (btm - t) // b), max(1, (r - l) // b)
    with mrcfile.mmap(mrc, permissive=True, mode='r') as m:
        d = m.data if m.data.ndim == 3 else m.data[None]
        if not is_montage(mrc):
            a = d[max(0, min(d.shape[0] - 1, int(n)))]
            H, W = a.shape
            out = np.zeros((oh, ow), np.float32)
            u0, u1 = max(0, H - btm), min(H, H - t)            # file rows (y up) of the box
            c0, c1 = max(0, l), min(W, r)
            if u1 > u0 and c1 > c0:
                p = _bin(np.asarray(a[u0:u1, c0:c1])[::-1], b)
                rr, cc = (max(0, H - u1) - max(0, t)) // b, (c0 - l) // b
                hh, ww = min(p.shape[0], oh - rr), min(p.shape[1], ow - cc)
                out[rr:rr + hh, cc:cc + ww] = p[:hh, :ww]
            out[out == 0] = 1e-3                                  # real zeros are not "no piece"
            return out
        pcs = pieces(mrc + '.mdoc').get(n) or []
        ph, pw = d.shape[1], d.shape[2]
        x0, y0 = min(x for _, x, _ in pcs), min(y for _, _, y in pcs)
        H = max(y for _, _, y in pcs) - y0 + ph
        acc = np.zeros((oh + 2, ow + 2), np.float32)
        wsum = np.zeros_like(acc)
        edge = 0.08 * max(ph, pw)
        for z, x, y in pcs:
            if z >= d.shape[0]:
                continue
            px = x - x0
            top = H - (y - y0 + ph)                               # the piece's top row in the picture
            c0, c1 = max(0, l - px), min(pw, r - px)
            q0, q1 = max(0, t - top), min(ph, btm - top)          # rows of the turned-over piece
            if c1 <= c0 or q1 <= q0:
                continue
            c0 += (-(px + c0 - l)) % b                            # on the output grid
            q0 += (-(top + q0 - t)) % b
            if c1 - c0 < b or q1 - q0 < b:
                continue
            part = np.asarray(d[z][ph - q1:ph - q0, c0:c1])[::-1]  # file rows are y up
            p = _bin(part, b)
            ys = q0 + b * np.arange(p.shape[0]) + b / 2.0
            xs = c0 + b * np.arange(p.shape[1]) + b / 2.0
            wy = np.minimum(np.minimum(ys, ph - ys) / edge, 1.0)
            wx = np.minimum(np.minimum(xs, pw - xs) / edge, 1.0)
            w = np.outer(wy, wx) + 1e-4
            rr, cc = (top + q0 - t) // b, (px + c0 - l) // b
            hh, ww = min(p.shape[0], acc.shape[0] - rr), min(p.shape[1], acc.shape[1] - cc)
            if hh <= 0 or ww <= 0:
                continue
            acc[rr:rr + hh, cc:cc + ww] += p[:hh, :ww] * w[:hh, :ww]
            wsum[rr:rr + hh, cc:cc + ww] += w[:hh, :ww]
    return np.where(wsum > 0, acc / np.maximum(wsum, 1e-6), 0)[:oh, :ow].astype(np.float32)


def sections(mrc):
    """(kind, [numbers]) of what can be shown from a file: ('montage', montage numbers) for a SerialEM montage,
    else ('slice', 0 .. nz-1) (a single image, a stack)."""
    if is_montage(mrc):
        return 'montage', sorted(pieces(mrc + '.mdoc'))
    import mrcfile
    with mrcfile.mmap(mrc, permissive=True, mode='r') as m:
        nz = 1 if m.data.ndim == 2 else m.data.shape[0]
    return 'slice', list(range(nz))


def picture(mrc, n=0, max_size=3000, raw=False):
    """Montage n of a SerialEM montage (stitch()), or slice n of any other .mrc, binned to max_size, rows from the
    top as SerialEM shows it. Returns (picture, binning) as stitch() does."""
    if is_montage(mrc):
        return stitch(mrc, n, max_size, raw=raw)
    import numpy as np
    import mrcfile
    with mrcfile.mmap(mrc, permissive=True, mode='r') as m:
        d = m.data if m.data.ndim == 3 else m.data[None]
        a = np.asarray(d[max(0, min(d.shape[0] - 1, int(n)))])
    b = max(1, -(-max(a.shape) // max(1, int(max_size))))
    img = _bin(a, b)[::-1]
    if raw:
        return np.where(img == 0, 1e-3, img), b          # 0 means "no piece" in a montage: keep real zeros
    lo, hi = np.percentile(img, (1, 99.8))
    return (np.clip((img - lo) / max(hi - lo, 1e-6), 0, 1) * 254 + 1).astype(np.uint8), b


# ---------------- where the tilt series are ----------------

def read_nav(path):
    """The items of a SerialEM navigator file (.nav, autodoc format): [{key: value}], '_item' = the item's label."""
    items, cur = [], None
    with open(path, errors='replace') as fh:
        for line in fh:
            line = line.strip()
            m = re.match(r'^\[Item\s*=\s*(.*)\]$', line)
            if m:
                cur = {'_item': m.group(1)}
                items.append(cur)
            elif cur is not None and '=' in line:
                k, v = (s.strip() for s in line.split('=', 1))
                cur[k] = v
    return items


def nav_maps(folder):
    """{(map file name, montage number): navigator item} of the maps in the .nav files of folder (the file names
    only: SerialEM saves Windows paths such as X:\\DoseFractions\\...\\poly_map.mrc)."""
    out = {}
    try:
        navs = sorted(n for n in os.listdir(folder) if n.endswith('.nav'))
    except OSError:
        return out
    for n in navs:
        try:
            items = read_nav(os.path.join(folder, n))
        except OSError:
            continue
        for it in items:
            if it.get('Type') == '2' and it.get('MapFile') and it.get('MapScaleMat'):
                name = re.split(r'[\\\\/]', it['MapFile'])[-1]
                out[(name, int(it.get('MapSection', 0) or 0))] = it
    return out


def stage_to_map(item, sx, sy):
    """Stage position (um) -> map pixel (x, y) in the map file's own frame (the frame of PieceCoordinates: y up),
    with the navigator item of the map. MapScaleMat about the map's StageXYZ, at the middle of MapWidthHeight, gives
    SerialEM's image coordinates, whose y runs DOWN from the top of the map; the file frame has y up, so y is
    turned over. (Checked: a navigator point's PieceOn, the piece in file order, plus its XYinPc gives the same
    pixel.)"""
    m = [float(v) for v in item['MapScaleMat'].split()]
    cx, cy = (float(v) for v in item['StageXYZ'].split()[:2])
    w, h = (float(v) for v in item['MapWidthHeight'].split()[:2])
    dx, dy = sx - cx, sy - cy
    return m[0] * dx + m[1] * dy + w / 2.0, h / 2.0 - (m[2] * dx + m[3] * dy)


def frame(mrc, n=0, which=None):
    """(x0, y0, width, height) in the map file's frame of what picture(mrc, n) shows (before binning)."""
    if not is_montage(mrc):
        import mrcfile
        with mrcfile.mmap(mrc, permissive=True, mode='r') as m:
            return 0, 0, m.data.shape[-1], m.data.shape[-2]
    pcs = pieces(mrc + '.mdoc', which).get(n) or []
    head, _ = read_mdoc(mrc + '.mdoc')
    pw, ph = (int(v) for v in head['ImageSize'].split()[:2])
    x0, y0 = min(x for _, x, _ in pcs), min(y for _, _, y in pcs)
    return x0, y0, max(x for _, x, _ in pcs) - x0 + pw, max(y for _, _, y in pcs) - y0 + ph


def to_picture(mx, my, frm, b):
    """Map pixel (frame of the file, y up) -> (column, row) in the picture of picture() (binned b, rows from the
    top)."""
    x0, y0, w, h = frm
    return (mx - x0) / float(b), (y0 + h - my) / float(b)


def _scale(item):
    """Map pixels per um of a navigator map item."""
    m = [float(v) for v in item['MapScaleMat'].split()]
    return abs(m[0] * m[3] - m[1] * m[2]) ** 0.5


def map_to_stage(item, mx, my):
    """Map pixel (the map file's frame, y up) -> stage position (um): stage_to_map() turned back. Works on arrays."""
    m = [float(v) for v in item['MapScaleMat'].split()]
    cx, cy = (float(v) for v in item['StageXYZ'].split()[:2])
    w, h = (float(v) for v in item['MapWidthHeight'].split()[:2])
    u, v = mx - w / 2.0, h / 2.0 - my
    det = m[0] * m[3] - m[1] * m[2]
    return cx + (m[3] * u - m[1] * v) / det, cy + (-m[2] * u + m[0] * v) / det


def finer(nav, mrc, n, folder=None, ratio=FINER):
    """[(file, section, navigator item)] of the navigator maps whose middle lies on montage n of map mrc and whose
    pixels are ratio[0]..ratio[1] times finer than the map's (e.g. PACEtomo's View pictures on a Search picture of
    a grid square). Single pictures only (no montages: too much to read) and not PACEtomo's target pictures (Record
    magnification, as big as the tomogram). Only files that exist."""
    folder = folder or os.path.dirname(mrc)
    it = (nav or {}).get((os.path.basename(mrc), n))
    if not it:
        return []
    k = _scale(it)
    frm = frame(mrc, n)
    out = []
    for (name, s), vi in sorted((nav or {}).items(), key=lambda kv: [int(t) if t.isdigit() else t
                                                                         for t in re.split(r'(\d+)', kv[0][0])]):
        if (name, s) == (os.path.basename(mrc), n) or 'StageXYZ' not in vi or 'MapWidthHeight' not in vi or \
                PACE_TARGET.search(name) or vi.get('MapMontage', '0') not in ('0', ''):
            continue
        try:
            r = _scale(vi) / k
            sx, sy = (float(v) for v in (vi.get('RawStageXY') or vi['StageXYZ']).split()[:2])
        except (KeyError, ValueError, ZeroDivisionError):
            continue
        if not ratio[0] <= r <= ratio[1]:
            continue
        mx, my = stage_to_map(it, sx, sy)
        if not (frm[0] <= mx <= frm[0] + frm[2] and frm[1] <= my <= frm[1] + frm[3]):
            continue
        p = os.path.join(folder, name)
        if os.path.isfile(p):
            if vi.get('RawStageXY'):            # checked (cells on a grid square, View on Search): the stage the picture
                vi = dict(vi, StageXYZ=vi['RawStageXY'])   # was taken at fits within 0.5 um; StageXYZ was up to 3 um off
            out.append((p, s, vi))
    return out


def lay(src, bv, frmv, vitem, mitem, frm, b, cols, rows):
    """Where a finer map (src: its picture(), binned bv, frame frmv, navigator item vitem) falls on a map (item
    mitem, frame frm, picture binned b): its values at the map picture places (cols, rows) (arrays) and which of
    them it covers. Returns (values, inside) with the shape of cols."""
    import numpy as np
    from scipy import ndimage as ndi
    mx = frm[0] + np.asarray(cols, np.float64) * b
    my = frm[1] + frm[3] - np.asarray(rows, np.float64) * b
    sx, sy = map_to_stage(mitem, mx, my)
    vx, vy = stage_to_map(vitem, sx, sy)
    c, r = to_picture(vx, vy, frmv, bv)
    h, w = src.shape
    inside = (c >= 0) & (c <= w - 1) & (r >= 0) & (r <= h - 1)
    vals = ndi.map_coordinates(src, [np.clip(r, 0, h - 1).ravel(), np.clip(c, 0, w - 1).ravel()], order=1)
    return vals.reshape(np.shape(c)), inside & (src[np.clip(r, 0, h - 1).astype(int),
                                                    np.clip(c, 0, w - 1).astype(int)] != 0)


def outline(vitem, frmv, mitem, frm, b):
    """The 4 corners (column, row) of a finer map (navigator item vitem, frame frmv) on a map picture (item mitem,
    frame frm, binned b)."""
    out = []
    for x, y in ((0, 0), (frmv[2], 0), (frmv[2], frmv[3]), (0, frmv[3])):
        sx, sy = map_to_stage(vitem, frmv[0] + x, frmv[1] + y)
        out.append(to_picture(*stage_to_map(mitem, sx, sy), frm=frm, b=b))
    return out


TS_NUM_RE = re.compile(r'(?<![A-Za-z0-9])TS_(\d+)_')


def ts_key(name):
    """A tilt-series name without the zeros easiermode link may add to its TS number (the working folder has
    TS_05_ts_003 when the raw data has TS_5_ts_003 next to TS_10_...): the same key for both."""
    return TS_NUM_RE.sub(lambda m: 'TS_%d_' % int(m.group(1)), name)


def same_ts(ts, names):
    """The name in names for tilt series ts (the same name, or the same with / without padded zeros), or None."""
    if ts in names:
        return ts
    k = ts_key(ts)
    return next((n for n in names if ts_key(n) == k), None)


def targets(folder):
    """{tilt series: (stage x, stage y)} of the tilt series in folder. PACEtomo's <name>_tgts.txt files give each
    target's stage position (tsfile, stageX, stageY); tilt series without one get the StagePosition of their
    least tilted image from their .mdoc (exact for the first target; others are off by their image shift)."""
    out = {}
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for n in names:
        if not n.endswith('_tgts.txt'):
            continue
        cur = {}
        try:
            lines = open(os.path.join(folder, n), errors='replace').read().splitlines() + ['_tgt = end']
        except OSError:
            continue
        for line in lines:
            if '=' not in line:
                continue
            k, v = (s.strip() for s in line.split('=', 1))
            if k == '_tgt':
                if cur.get('tsfile') and 'stageX' in cur and 'stageY' in cur:
                    out[cur['tsfile'][:-4] if cur['tsfile'].endswith('.mrc') else cur['tsfile']] = (
                        float(cur['stageX']), float(cur['stageY']))
                cur = {}
            else:
                cur[k] = v
    for n in names:                                      # tilt series not in a targets file: their mdoc
        if not n.endswith('.mrc.mdoc') or n[:-9] in out or n[:-9].endswith('_unsorted'):
            continue
        if not re.search(r'_ts_\d+$', n[:-9]):
            continue
        try:
            _, blocks = read_mdoc(os.path.join(folder, n))
            zs = [b for kind, _, b in blocks if kind == 'ZValue' and 'StagePosition' in b and 'TiltAngle' in b]
            b0 = min(zs, key=lambda b: abs(float(b['TiltAngle'])))
            out[n[:-9]] = tuple(float(v) for v in b0['StagePosition'].split()[:2])
        except (OSError, ValueError, KeyError):
            continue
    return out


def where(folder, ts, nav=None, tgts=None, found=None):
    """(map file, montage number) of the finest map of folder that tilt series ts lies on (its lamella map rather
    than the grid map), or None. found: maps(folder, nav) when already listed."""
    nav = nav_maps(folder) if nav is None else nav
    tgts = targets(folder) if tgts is None else tgts
    ts = same_ts(ts, tgts)                     # TS_05_ts_003 of a working folder = TS_5_ts_003 of the raw data
    if ts is None:
        return None
    sx, sy = tgts[ts]
    files = set(os.path.basename(p) for p, _ in (found if found is not None else maps(folder, nav)))
    best = None
    for (name, n), it in nav.items():
        if name not in files:
            continue
        p = os.path.join(folder, name)
        try:
            frm = frame(p, n)
            mx, my = stage_to_map(it, sx, sy)
            k = _scale(it)
        except Exception:
            continue
        if frm[0] <= mx < frm[0] + frm[2] and frm[1] <= my < frm[1] + frm[3] and (best is None or k > best[0]):
            best = (k, p, n)
    return (best[1], best[2]) if best else None


def on_map(mrc, n, folder=None, nav=None, tgts=None, b=1):
    """[(tilt series, column, row)] of the tilt series that fall on montage n of map mrc, in picture() pixels
    (binned b). Needs the map in a .nav file of its folder; [] if it is not there."""
    folder = folder or os.path.dirname(mrc)
    nav = nav_maps(folder) if nav is None else nav
    it = nav.get((os.path.basename(mrc), n))
    if not it:
        return []
    tgts = targets(folder) if tgts is None else tgts
    frm = frame(mrc, n)
    out = []
    for ts, (sx, sy) in sorted(tgts.items()):
        c, r = to_picture(*stage_to_map(it, sx, sy), frm=frm, b=b)
        if 0 <= c < frm[2] / float(b) and 0 <= r < frm[3] / float(b):
            out.append((ts, c, r))
    return out
