# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Tomograms tab of easiermode gui: look at a project's tomograms, keep or exclude them, tidy up.

  sources     the reconstructions (warp_tiltseries/reconstruction/) and every denoised_*/ folder with tomograms
  thumbnails  the central XY slice (mean of 9 slices, 2-98 % contrast, y up as in 3dmod) as a PNG in
              <work>/thumbnails/<source>/; made once (one slice is read, not the whole file), remade when the
              tomogram is newer
  choice      <work>/tomogram_choice.txt: one tilt series per line, "keep" or "exclude". easiermode post skips
              the excluded ones (unless --ts or --best names tilt series)
  rating      <work>/tomogram_rating.txt: one tilt series per line and its evaluation (RATINGS: Trash, Bad, Fine,
              Good, Important): which tomograms to look at, show or use. The Tomograms tab also excludes the
              ones rated Trash (in tomogram_choice.txt); nothing else reads this file
  move away   files of excluded tilt series, or a whole denoised_*/ folder, are MOVED (not deleted) to
              <work>/_excluded/ with the same relative path; "put back" moves them back. Raw data,
              warp_frameseries/, motion/CTF results and trained models are never touched. Delete _excluded/ by
              hand when you are sure.
"""

import csv
import os
import re
import shutil
import time

RECON = os.path.join('warp_tiltseries', 'reconstruction')
CHOICE = 'tomogram_choice.txt'
RATING = 'tomogram_rating.txt'
RATINGS = ('Trash', 'Bad', 'Fine', 'Good', 'Important')     # worst to best
UNRATED = 'not rated'
TRASH = RATINGS[0]           # the Tomograms tab also excludes a tomogram rated Trash
THUMBS = 'thumbnails'
EXCLUDED = '_excluded'
NAME_RE = re.compile(r'^(?P<ts>.+?)_\d+\.\d+Apx\.mrc$')
# intermediate files made from one denoised version (they can be made again); moved together with it
EXTRAS = {'denoised_cryocare_icecream': ['cryocare_halves']}


def ts_name(filename):
    """Tilt series name of a tomogram file (TS_6_ts_004_10.00Apx.mrc -> TS_6_ts_004)."""
    m = NAME_RE.match(filename)
    return m.group('ts') if m else filename[:-4] if filename.endswith('.mrc') else filename


def _mrcs(folder):
    try:
        return sorted(f for f in os.listdir(folder) if f.endswith('.mrc') and not f.startswith('.'))
    except OSError:
        return []


def raw_names(work):
    """{working-folder tilt-series name: its name in the raw data} from easiermode_link_report.csv (written by
    easiermode link; it can rename, e.g. TS_5_ts_003 -> TS_05_ts_003). Only names that differ; {} without it."""
    import csv
    try:
        with open(os.path.join(work, 'easiermode_link_report.csv'), newline='', errors='replace') as fh:
            return {r['ts']: r['raw_name'] for r in csv.DictReader(fh)
                    if r.get('ts') and r.get('raw_name') and r['ts'] != r['raw_name']}
    except (OSError, KeyError, csv.Error):
        return {}


def sources(work):
    """[(label, folder relative to work)]: reconstruction first, then raw_leveled/ (easiermode level) and the
    denoised_*/ folders with tomograms."""
    out = [('reconstruction', RECON)] if _mrcs(os.path.join(work, RECON)) else []
    if _mrcs(os.path.join(work, 'raw_leveled')):
        out.append(('raw_leveled', 'raw_leveled'))
    try:
        names = sorted(os.listdir(work))
    except OSError:
        return out
    for n in names:
        if n.startswith('denoised_') and os.path.isdir(os.path.join(work, n)) and _mrcs(os.path.join(work, n)):
            out.append((n, n))
    return out


def tomograms(work, rel):
    """[(tilt series, file path)] in <work>/<rel>, sorted by name."""
    d = os.path.join(work, rel)
    return sorted((ts_name(f), os.path.join(d, f)) for f in _mrcs(d))


def versions(work):
    """{label: {tilt series: file path}} for every source of sources(work), in the same order."""
    return {label: dict(tomograms(work, rel)) for label, rel in sources(work)}


def short(label):
    """Short name of a source for small text: 'recon', 'iso', 'cryocare_icecream', ..."""
    if label == 'reconstruction':
        return 'recon'
    return label[len('denoised_'):] if label.startswith('denoised_') else label


SEG_RE = re.compile(r'^(?P<tomo>.+)__(?P<feature>[A-Za-z0-9_\-]+)\.mrc$')
SEG_COLORS = ((255, 196, 0), (0, 200, 255), (255, 70, 160), (80, 230, 90), (190, 120, 255), (255, 120, 40))


def segmentations(work):
    """{tilt series: {name: file}} of the easymode segmentations in <work>/segmented*/ (files
    <tomogram name>__<feature>.mrc). name is the feature, or 'feature (folder)' for a folder other than segmented/."""
    out = {}
    try:
        names = sorted(os.listdir(work))
    except OSError:
        return out
    for d in names:
        if not d.startswith('segmented') or not os.path.isdir(os.path.join(work, d)):
            continue
        for f in _mrcs(os.path.join(work, d)):
            m = SEG_RE.match(f)
            if not m:
                continue
            name = m.group('feature') if d == 'segmented' else '%s (%s)' % (m.group('feature'), d)
            out.setdefault(ts_name(m.group('tomo') + '.mrc'), {})[name] = os.path.join(work, d, f)
    return out


def other_versions(vers, ts, shown):
    """Short names of the other sources that have this tilt series (not `shown`)."""
    return [short(lab) for lab, d in vers.items() if lab != shown and ts in d]


def z_in(z, nz_from, nz_to):
    """Slice z of a tomogram with nz_from slices, as the same height in one with nz_to slices."""
    if nz_from <= 1 or nz_to <= 1:
        return 0
    return max(0, min(nz_to - 1, int(round(z * (nz_to - 1) / float(nz_from - 1)))))


def metrics(work):
    """{tilt series: row of validation/validation.csv} ({} if there is no report)."""
    p = os.path.join(work, 'validation', 'validation.csv')
    try:
        with open(p, newline='') as fh:
            return {r['tilt_series']: r for r in csv.DictReader(fh) if r.get('tilt_series')}
    except (OSError, csv.Error, KeyError):
        return {}


def metric_text(row):
    """Short line for a tomogram card: CTF resolution, thickness, used tilts, flags."""
    if not row:
        return 'no validation report'
    parts = []
    if row.get('ts_ctf_res'):
        parts.append('CTF %s A' % row['ts_ctf_res'])
    if row.get('thickness_A'):
        try:
            parts.append('%d nm' % round(float(row['thickness_A']) / 10))
        except ValueError:
            pass
    if row.get('used_tilts'):
        parts.append('%s/%s tilts' % (row['used_tilts'], row.get('mdoc_tilts') or '?'))
    if row.get('flags'):
        parts.append('flag: %s' % row['flags'])
    return ', '.join(parts)


# ---------------- keep / exclude ----------------

def read_choice(work):
    """{tilt series: 'keep' | 'exclude'} from <work>/tomogram_choice.txt ({} if none)."""
    got = {}
    try:
        lines = open(os.path.join(work, CHOICE)).read().splitlines()
    except OSError:
        return got
    for l in lines:
        w = l.split('#', 1)[0].split()
        if len(w) >= 2 and w[1] in ('keep', 'exclude'):
            got[w[0]] = w[1]
    return got


def write_choice(work, choice):
    """Write <work>/tomogram_choice.txt (only the excluded ones matter; keep is the default)."""
    p = os.path.join(work, CHOICE)
    lines = ['# easiermode: keep or exclude per tilt series (the Tomograms tab of easiermode gui writes this).',
             '# easiermode post skips the excluded ones. Written %s.' % time.strftime('%Y-%m-%d %H:%M')]
    lines += ['%s %s' % (k, v) for k, v in sorted(choice.items())]
    tmp = p + '.tmp'
    with open(tmp, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    os.replace(tmp, p)
    return p


def excluded(work):
    return sorted(k for k, v in read_choice(work).items() if v == 'exclude')


def read_rating(work):
    """{tilt series: one of RATINGS} from <work>/tomogram_rating.txt ({} if none)."""
    got = {}
    try:
        lines = open(os.path.join(work, RATING)).read().splitlines()
    except OSError:
        return got
    low = {r.lower(): r for r in RATINGS}
    for l in lines:
        w = l.split('#', 1)[0].split()
        if len(w) >= 2 and w[1].lower() in low:
            got[w[0]] = low[w[1].lower()]
    return got


def write_rating(work, rating):
    """Write <work>/tomogram_rating.txt (tilt series without a rating are left out)."""
    p = os.path.join(work, RATING)
    lines = ['# easiermode: evaluation per tilt series (%s; the Tomograms tab of easiermode gui writes this).'
             % ', '.join(RATINGS), '# Written %s.' % time.strftime('%Y-%m-%d %H:%M')]
    lines += ['%s %s' % (k, v) for k, v in sorted(rating.items()) if v in RATINGS]
    tmp = p + '.tmp'
    with open(tmp, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    os.replace(tmp, p)
    return p


def rated_as(rating, ts):
    """The rating of ts, or UNRATED."""
    return rating.get(ts) or UNRATED


# ---------------- pictures ----------------

def _norm(a):
    import numpy as np
    a = np.asarray(a, dtype=np.float32)
    lo, hi = np.percentile(a, (2, 98))
    if hi <= lo:
        hi = lo + 1
    return (np.clip((a - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)


def _image(a, size):
    """uint8 picture of a 2D array, y up (as 3dmod), longest side <= size."""
    from PIL import Image
    im = Image.fromarray(_norm(a)[::-1])
    im.thumbnail((size, size))
    return im


def shape(path):
    """(nz, ny, nx) of a tomogram, read from its header."""
    import mrcfile
    with mrcfile.mmap(path, permissive=True, mode='r') as m:
        return tuple(int(x) for x in m.data.shape)


def xy(path, z=None, size=700, depth=5):
    """PIL picture of the XY slice z (default: the middle), the mean of `depth` slices around it."""
    import mrcfile
    with mrcfile.mmap(path, permissive=True, mode='r') as m:
        nz = m.data.shape[0]
        z = nz // 2 if z is None else max(0, min(nz - 1, int(z)))
        a, b = max(0, z - depth // 2), min(nz, z + depth // 2 + 1)
        return _image(m.data[a:b].astype('float32').mean(axis=0), size)


def xz(path, size=700, depth=5):
    """PIL picture of the XZ slice through the middle of y (z up)."""
    import mrcfile
    with mrcfile.mmap(path, permissive=True, mode='r') as m:
        ny = m.data.shape[1]
        a, b = max(0, ny // 2 - depth // 2), min(ny, ny // 2 + depth // 2 + 1)
        return _image(m.data[:, a:b, :].astype('float32').mean(axis=1), size)


def _levels(d, depth=1):
    """Contrast (2 and 98 %) of a tomogram array (z, y, x): of the central 9 slices, or (depth > 1) of the mean of
    the central `depth` slices, for pictures that are such a mean (less noise: a narrower range)."""
    import numpy as np
    nz = d.shape[0]
    if depth > 1:
        a = max(0, nz // 2 - depth // 2)
        c = d[a:min(nz, a + depth), ::4, ::4].astype('float32').mean(axis=0)
    else:
        c = d[max(0, nz // 2 - 4):nz // 2 + 5, ::4, ::4].astype('float32')
    lo, hi = np.percentile(c, (2, 98))
    return float(lo), float(hi) if hi > lo else float(lo) + 1


def levels(path, depth=1):
    """(lo, hi) contrast of a tomogram, the same one stack() uses; depth > 1: for the mean of depth slices."""
    import mrcfile
    with mrcfile.mmap(path, permissive=True, mode='r') as m:
        return _levels(m.data, depth)


def stack_levels(vol, depth):
    """(lo, hi) of a stack() for pictures that are the mean of depth slices (stack_image(..., lv=))."""
    return _levels(vol, depth)


def apix(path):
    """Pixel size in A of a tomogram: from its name (..._10.00Apx.mrc), else its header; None if unknown."""
    m = re.search(r'_(\d+(?:\.\d+)?)Apx', os.path.basename(path))
    if m:
        return float(m.group(1))
    try:
        import mrcfile
        with mrcfile.open(path, permissive=True, header_only=True) as f:
            a = float(f.voxel_size.z)
        return a if a > 0 else None
    except Exception:
        return None


def zoom_image(path, z, size, zoom, u, v, lv, depth=5):
    """PIL picture of slice z at full resolution, zoomed in: the part of width/height 1/zoom around (u, v)
    (0-1, from the left and from the top of the picture as shown, y up as xy()), drawn as big as xy(path, size).
    lv: (lo, hi) from levels(). Returns (picture, u, v) with u, v moved inside the tomogram if needed."""
    import numpy as np
    import mrcfile
    from PIL import Image
    with mrcfile.mmap(path, permissive=True, mode='r') as m:
        d = m.data
        nz, ny, nx = d.shape
        k = float(size) / max(ny, nx)
        W, H = max(1, int(nx * k)), max(1, int(ny * k))
        zoom = max(1.0, float(zoom))
        u = min(max(u, 0.5 / zoom), 1 - 0.5 / zoom)
        v = min(max(v, 0.5 / zoom), 1 - 0.5 / zoom)
        cw, ch = max(2, int(round(nx / zoom))), max(2, int(round(ny / zoom)))
        x0 = min(max(0, int(round(u * nx - cw / 2.0))), nx - cw)
        r0 = min(max(0, int(round(v * ny - ch / 2.0))), ny - ch)       # rows from the top as shown
        y0 = ny - r0 - ch                                              # the same rows in the array (y up)
        z = max(0, min(nz - 1, int(z)))
        depth = max(1, int(depth))
        a = max(0, min(z - depth // 2, nz - depth))
        sl = d[a:min(nz, a + depth), y0:y0 + ch, x0:x0 + cw].astype('float32').mean(axis=0)
    lo, hi = lv
    g = (np.clip((sl - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)[::-1]
    im = Image.fromarray(g).resize((W, H), Image.BILINEAR)
    return im, u, v


def stack(path, size, chunk=32):
    """The whole tomogram as uint8 (z, y, x), binned so its longest side is about `size`, y flipped (as xy()), one
    contrast for all slices (2-98 % of the central slices). For smooth scrolling: about 80 MB for 400 x 1066 x 758
    at size 620, read in a few seconds."""
    import numpy as np
    import mrcfile
    with mrcfile.mmap(path, permissive=True, mode='r') as m:
        d = m.data
        nz, ny, nx = d.shape
        b = max(1, -(-max(ny, nx) // max(1, int(size))))     # ceil: never more pixels than needed
        lo, hi = _levels(d)
        h, w = ny // b, nx // b
        out = np.empty((nz, h, w), np.uint8)
        for z0 in range(0, nz, chunk):
            a = d[z0:z0 + chunk, :h * b, :w * b].astype('float32')
            if b > 1:
                a = a.reshape(a.shape[0], h, b, w, b).mean(axis=(2, 4))
            out[z0:z0 + chunk] = (np.clip((a - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)[:, ::-1]
    return out


def stack_image(vol, z, size, depth=5, lv=None):
    """PIL picture of slice z of a stack() (mean of `depth` slices around it), longest side = size (as xy()).
    lv: (lo, hi) from stack_levels(vol, depth) to stretch the mean again (else as it is)."""
    import numpy as np
    from PIL import Image
    nz = vol.shape[0]
    z = max(0, min(nz - 1, int(z)))
    depth = max(1, int(depth))
    a = max(0, z - depth // 2)
    a = max(0, min(a, nz - depth))                       # a whole slab also at the top and bottom
    m = vol[a:min(nz, a + depth)].mean(axis=0)
    if lv:
        m = np.clip((m - lv[0]) / (lv[1] - lv[0]), 0, 1) * 255
    im = Image.fromarray(m.astype('uint8'))
    k = float(size) / max(vol.shape[1], vol.shape[2])
    return im.resize((max(1, int(vol.shape[2] * k)), max(1, int(vol.shape[1] * k))), Image.BILINEAR)


def seg_stack(path, size, chunk=32):
    """A segmentation as uint8 (z, y, x) probability 0-255, binned like stack() (longest side about `size`), y
    flipped. Float files (0-1) and 0-255 / 0-127 integer files are all brought to 0-255."""
    import numpy as np
    import mrcfile
    with mrcfile.mmap(path, permissive=True, mode='r') as m:
        d = m.data
        nz, ny, nx = d.shape
        if d.dtype.kind in 'iu':                         # easymode integer formats: 0-255 (int8: 0-127)
            scale = 127.0 if d.dtype.itemsize == 1 and d.dtype.kind == 'i' else 255.0
        else:                                            # float: 0-1, or 0-255 written as float
            scale = 1.0 if float(np.max(d[::4, ::4, ::4])) <= 1.5 else 255.0
        b = max(1, -(-max(ny, nx) // max(1, int(size))))
        h, w = ny // b, nx // b
        out = np.empty((nz, h, w), np.uint8)
        for z0 in range(0, nz, chunk):
            a = d[z0:z0 + chunk, :h * b, :w * b].astype('float32')
            if b > 1:
                a = a.reshape(a.shape[0], h, b, w, b).mean(axis=(2, 4))
            out[z0:z0 + chunk] = (np.clip(a / scale, 0, 1) * 255).astype(np.uint8)[:, ::-1]
    return out


def seg_image(vol, z, wh, zoom=1.0, u=0.5, v=0.5):
    """PIL picture (mode L, 0-255) of slice z of a seg_stack(), resized to wh = (width, height) of the tomogram
    picture it goes on; zoomed in like zoom_image() (the part 1/zoom around u, v)."""
    from PIL import Image
    nz = vol.shape[0]
    im = Image.fromarray(vol[max(0, min(nz - 1, int(z)))])
    if zoom > 1:
        W, H = im.size
        im = im.crop((int((u - 0.5 / zoom) * W), int((v - 0.5 / zoom) * H), int(round((u + 0.5 / zoom) * W)),
                      int(round((v + 0.5 / zoom) * H))))
    return im.resize(wh, Image.BILINEAR)


def seg_xz(vol, wh, depth=5):
    """PIL picture (mode L) of the XZ slice through the middle of Y of a seg_stack() (the most likely of `depth`
    rows), z up, resized to wh = the size of the xz() picture it goes on."""
    from PIL import Image
    h = vol.shape[1]
    a, b = max(0, h // 2 - depth // 2), min(h, h // 2 + depth // 2 + 1)
    return Image.fromarray(vol[:, a:b, :].max(axis=1)[::-1]).resize(wh, Image.BILINEAR)


def overlay(gray, layers, alpha=0.6, low=0.3):
    """RGB picture: the gray tomogram picture with each segmentation layer [(seg picture L 0-255, (r, g, b))]
    painted in its colour. Below `low` probability nothing is painted; at 1 the colour covers `alpha` of it."""
    import numpy as np
    from PIL import Image
    out = np.repeat(np.asarray(gray.convert('L'), np.float32)[:, :, None], 3, axis=2)
    for seg, rgb in layers:
        p = np.asarray(seg, np.float32) / 255.0
        a = (np.clip((p - low) / (1 - low), 0, 1) * alpha)[:, :, None]
        out = out * (1 - a) + np.array(rgb, np.float32)[None, None, :] * a
    return Image.fromarray(out.astype(np.uint8), 'RGB')


def gif_frames(panels, z_from, z_to, step=2, size=400, labels=None, both_ways=False, depth=None):
    """Pictures (PIL, mode L) for a GIF through Z. panels: [(stack(), nz of that tomogram)]; z counts in the first
    one (the others follow at the same height, z_in). Several panels go side by side, 6 px apart; labels: a name
    over each panel; every frame says its Z. depth: each picture the mean of that many slices, contrast set for
    it (as the large view); None: 5 slices as they are."""
    from PIL import Image, ImageDraw, ImageFont
    nz0 = panels[0][1]
    z_from, z_to = max(0, min(z_from, z_to)), min(nz0 - 1, max(z_from, z_to))
    zs = list(range(z_from, z_to + 1, max(1, int(step))))
    if both_ways and len(zs) > 2:
        zs = zs + zs[-2:0:-1]
    try:
        font = ImageFont.load_default(size=14)
    except TypeError:                                    # Pillow < 10.1
        font = ImageFont.load_default()
    head, gap = 20, 6
    lvs = [stack_levels(vol, depth) if depth else None for vol, _ in panels]
    frames = []
    for z in zs:
        pics = [stack_image(vol, z_in(z, nz0, n), size, depth or 5, lvs[i]) for i, (vol, n) in enumerate(panels)]
        w = sum(p.size[0] for p in pics) + gap * (len(pics) - 1)
        h = max(p.size[1] for p in pics) + head
        f = Image.new('L', (w, h), 255)
        d = ImageDraw.Draw(f)
        x = 0
        for i, p in enumerate(pics):
            f.paste(p, (x, head))
            if labels:
                d.text((x + 2, 2), labels[i], fill=0, font=font)
            x += p.size[0] + gap
        txt = 'Z %d/%d' % (z + 1, nz0)
        d.text((w - 8 * len(txt) - 4, 2), txt, fill=0, font=font)
        frames.append(f)
    return frames


def gif_mb(shapes, size, n_frames):
    """Rough GIF size in MB (noisy tomograms: about 0.7 byte per pixel per frame). shapes: (nz, ny, nx) per panel."""
    w = sum(size * nx / float(max(ny, nx)) for _, ny, nx in shapes) + 6 * (len(shapes) - 1)
    h = max(size * ny / float(max(ny, nx)) for _, ny, nx in shapes) + 20
    return 0.7 * w * h * n_frames / 1e6


def save_gif(frames, path, ms=80):
    """Write the frames as a looping GIF (ms per frame, 64 gray levels); returns the size in MB."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + '.part'
    frames = [f.point(lambda v: (v // 4) * 4 + 2) for f in frames]   # 64 gray levels: a third smaller, same look
    frames[0].save(tmp, format='GIF', save_all=True, append_images=frames[1:], duration=int(ms), loop=0)
    os.replace(tmp, path)
    return os.path.getsize(path) / 1e6


def thumb_path(work, rel, ts):
    label = 'reconstruction' if rel == RECON else rel
    return os.path.join(work, THUMBS, label, ts + '.png')


def thumbnail(work, rel, ts, path, size=220):
    """The PNG of the central XY slice of one tomogram; made if missing or older than the tomogram."""
    out = thumb_path(work, rel, ts)
    if os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(path):
        return out
    os.makedirs(os.path.dirname(out), exist_ok=True)
    im = xy(path, size=size, depth=9)
    tmp = out + '.tmp.png'
    im.save(tmp)
    os.replace(tmp, out)
    return out


# ---------------- move away (reversible) ----------------

def _size(p):
    if os.path.isfile(p) or os.path.islink(p):
        return os.path.getsize(p) if os.path.isfile(p) else 0
    n = 0
    for d, _, fs in os.walk(p):
        for f in fs:
            fp = os.path.join(d, f)
            if os.path.isfile(fp) and not os.path.islink(fp):
                n += os.path.getsize(fp)
    return n


def files_of(work, names):
    """[(relative path, bytes)] of the files made for these tilt series that may be moved away: the
    reconstruction (with its even/odd halves, ctf volume and PNG), every denoised_*/, segmented*/ and raw_leveled/
    copy, the destriped copies of Destripe first (recon_destripe_first/ with its halves) and the cryoCARE halves
    (cryocare_halves*/, also _destripe_first). Never raw data, warp_frameseries/, tilt-series processing or trained models."""
    # <ts>_<apix>Apx then . or _ (TS_1_ts_01 must not catch TS_1_ts_010)
    pat = re.compile(r'^(%s)_\d+\.\d+Apx[._]' % '|'.join(re.escape(n) for n in names)) if names else None
    out = []
    dirs = [RECON] + [os.path.join(RECON, s) for s in ('even', 'odd', 'ctf')]
    try:
        top = sorted(os.listdir(work))
    except OSError:
        top = []
    dirs += [n for n in top if (n.startswith('denoised_') or n.startswith('segmented') or n == 'raw_leveled')
             and os.path.isdir(os.path.join(work, n))]
    for n in top:          # destriped copies (Destripe first) and cryoCARE halves, each with even/ and odd/
        if n == 'recon_destripe_first' or n.startswith('cryocare_halves'):
            dirs += [n] + [os.path.join(n, s) for s in ('even', 'odd')]
    for rel in dirs:
        d = os.path.join(work, rel)
        try:
            fs = sorted(os.listdir(d))
        except OSError:
            continue
        for f in fs:
            fp = os.path.join(d, f)
            if pat and os.path.isfile(fp) and pat.match(f):
                out.append((os.path.join(rel, f), os.path.getsize(fp)))
    return out


def folder_items(work, folder):
    """[(relative path, bytes)] to move when a whole denoised_*/ version is put away (with its intermediate
    files, e.g. cryocare_halves/ for denoised_cryocare_icecream/)."""
    if not folder.startswith('denoised_') or '/' in folder or folder in ('.', '..'):
        raise ValueError('only a denoised_*/ folder of the project can be put away, not %r' % folder)
    out = []
    for rel in [folder] + EXTRAS.get(folder, []):
        p = os.path.join(work, rel)
        if os.path.isdir(p):
            out.append((rel, _size(p)))
    return out


def gb(items):
    return sum(b for _, b in items) / 1e9


def move_away(work, items):
    """Move these (relative paths) to <work>/_excluded/<same path>. Returns the number moved. Logged in
    <work>/_excluded/MOVED.txt."""
    root = os.path.join(work, EXCLUDED)
    n = 0
    with_log = []
    for rel, _ in items:
        rel = os.path.normpath(rel)
        if rel.startswith('..') or os.path.isabs(rel) or rel.split(os.sep)[0] in (
                EXCLUDED, 'warp_frameseries', 'raw_frames', 'mdoc_clean', 'gain', 'tomostar'):
            raise ValueError('refusing to move %s' % rel)
        src, dst = os.path.join(work, rel), os.path.join(root, rel)
        if not os.path.exists(src):
            continue
        if os.path.exists(dst):
            dst = dst + '.' + time.strftime('%Y%m%d_%H%M%S')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(src, dst)
        with_log.append('%s  moved  %s -> %s' % (time.strftime('%F %T'), rel, os.path.relpath(dst, work)))
        n += 1
    if with_log:
        with open(os.path.join(root, 'MOVED.txt'), 'a') as fh:
            fh.write('\n'.join(with_log) + '\n')
    return n


def excluded_items(work):
    """[(relative path inside _excluded/, bytes)] of what was moved away (MOVED.txt not counted)."""
    root = os.path.join(work, EXCLUDED)
    out = []
    for d, ds, fs in os.walk(root):
        for f in fs:
            fp = os.path.join(d, f)
            rel = os.path.relpath(fp, root)
            if rel != 'MOVED.txt' and os.path.isfile(fp):
                out.append((rel, os.path.getsize(fp)))
    return out


def put_back(work):
    """Move everything in <work>/_excluded/ back where it was (a file that exists there again is left in
    _excluded/). Returns (moved, left)."""
    root = os.path.join(work, EXCLUDED)
    moved, left = 0, []
    log = []
    for rel, _ in excluded_items(work):
        dst = os.path.join(work, rel)
        if os.path.exists(dst):
            left.append(rel)
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(os.path.join(root, rel), dst)
        log.append('%s  put back  %s' % (time.strftime('%F %T'), rel))
        moved += 1
    for d, ds, fs in sorted(os.walk(root), key=lambda x: -len(x[0])):     # empty folders left behind
        if d != root and not os.listdir(d):
            os.rmdir(d)
    if log:
        with open(os.path.join(root, 'MOVED.txt'), 'a') as fh:
            fh.write('\n'.join(log) + '\n')
    return moved, left
