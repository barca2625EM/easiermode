# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode video: a ChimeraX movie of one tomogram with its segmentations (the Video tab of easiermode gui).

  easiermode video --work <working folder> [--ts TS_1 TS_2 ...] [--like TS_1] [--apply]

The movie, in this order (each step can be left out in the settings):
  1. the tomogram as one slice (a plane) going up through Z (tomogram range z0 -> z1)
  2. going down again; below the top of the segmentation range the segmentations (surfaces) build up behind it
  3. the tomogram is hidden and the segmentations turn once around (360 degrees)
  4. the view moves to the end angle (with the bottom slice of the tomogram, or without)
  5. a clipping plane sweeps through the scene, then the whole scene again
ChimeraX makes it (UCSF ChimeraX, free for academic use; it must be installed, e.g. on the workstation): the movie
in a ChimeraX window that closes itself (drawn by the graphics card), the previews off screen on Linux (no window).
Without a screen (e.g. a compute node) the movie is drawn off screen by the CPU: about 20x slower. The ChimeraX
script (.cxc) is saved beside the movie: open it in ChimeraX to make the movie there again.

Settings of one tilt series (level, colour, step and dust of each segmentation, Z ranges, end angle, clip range,
size) are kept in <work>/export/video_settings/<tilt series>.json (written by the Video tab, Save). Segmentations:
those of easymode in <work>/segmented*/ (<tomogram>__<feature>.mrc), and any other .mrc added in the Video tab
(e.g. from Amira or AIS); one with another grid or pixel size than the tomogram is put on the tomogram's grid
(ChimeraX volume resample). Writes only into <work>/export/ (or --to); the tomograms are only read.
"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from . import tomoview as tv

COLORS = ('#e8a33d', '#4fc3f7', '#ff5fa2', '#7ee081', '#b388ff', '#ff8a3d')
SIZES = {'1920x1080': (1920, 1080), '1280x720': (1280, 720), '3840x2160': (3840, 2160)}
# frames of the fixed parts of the movie (30 frames = 1 s)
HOLD, SPIN, MOVE, CLIP, END = 15, 360, 90, 180, 45
PREVIEW = (960, 540)


# ---------------------------------------------------------------- ChimeraX

def chimerax():
    """The ChimeraX program: $EASIERMODE_CHIMERAX, else chimerax / ChimeraX on the PATH, else a Mac app in
    /Applications; None if none."""
    p = os.environ.get('EASIERMODE_CHIMERAX')
    if p and os.path.exists(p):
        return p
    for n in ('chimerax', 'ChimeraX'):
        q = shutil.which(n)
        if q:
            return q
    for q in sorted(glob.glob('/Applications/ChimeraX*.app/Contents/MacOS/ChimeraX'), reverse=True):
        return q
    return None


def has_screen():
    """True where ChimeraX can open a window (a Mac, or Linux with a desktop)."""
    if not sys.platform.startswith('linux'):
        return True
    return bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))


def run_chimerax(script, log, exe=None, stop=None, timeout=None, window=False):
    """Run a .cxc script. window=True (and a screen): in a ChimeraX window that closes itself, drawn by the
    graphics card (movies: about 20x faster than off screen); else off screen on Linux (no window, drawn by the
    CPU: fine for one picture, slow for a movie). A Mac has no off-screen mode: always a window. Returns
    (exit code, last lines of the log). stop(): True ends it early (exit code -1)."""
    exe = exe or chimerax()
    if not exe:
        raise RuntimeError('ChimeraX not found: install it (www.cgl.ucsf.edu/chimerax) or set EASIERMODE_CHIMERAX')
    off = sys.platform.startswith('linux') and not (window and has_screen())
    cmd = [exe] + (['--nogui', '--offscreen'] if off else []) + ['--exit', '--script', script]
    t0 = time.time()
    with open(log, 'w') as fh:
        p = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT)
        while p.poll() is None:
            if (stop and stop()) or (timeout and time.time() - t0 > timeout):
                p.kill()
                p.wait()
                return -1, _tail(log)
            time.sleep(0.2)
    return p.returncode, _tail(log)


def _tail(log, n=6):
    try:
        with open(log, errors='replace') as fh:
            lines = [x.rstrip() for x in fh if x.strip()]
    except OSError:
        return ''
    errs = [i for i, x in enumerate(lines) if x.startswith('ERROR') or 'Error' in x]
    if errs:
        i = errs[0]
        return '\n'.join(lines[i:i + 4])
    return '\n'.join(lines[-n:])


def _q(path):
    return '"%s"' % path.replace('"', '\\"')


# ---------------------------------------------------------------- data

def header(path):
    """(nz, ny, nx), pixel size in A, the largest value of a few slices (for a segmentation's level)."""
    import mrcfile
    import numpy as np
    with mrcfile.mmap(path, permissive=True, mode='r') as m:
        d = m.data
        a = float(m.voxel_size.x) or tv.apix(path) or 1.0
        nz = d.shape[0]
        top = float(np.max(d[::max(1, nz // 12)]))
        return tuple(int(x) for x in d.shape), a, top


def default_level(top):
    """A surface level for a segmentation whose largest value is top: 0.5 for 0-1 maps, else half of the top
    (easymode writes 0-255)."""
    return 0.5 if top <= 1.0 else round(top / 2.0)


def seg_range(path, level, nz_tomo=None, least=0.02):
    """(first, last) slice where the segmentation (voxels >= level) has at least `least` of the voxels of its
    fullest slice (a few stray voxels at the top and bottom do not count), as slices of a tomogram with nz_tomo
    slices; None if empty."""
    import mrcfile
    import numpy as np
    with mrcfile.mmap(path, permissive=True, mode='r') as m:
        d = m.data
        nz = d.shape[0]
        n = [int(np.count_nonzero(d[z, ::2, ::2] >= level)) for z in range(nz)]
    top = max(n) if n else 0
    zs = [z for z in range(nz) if top and n[z] >= max(1, least * top)]
    if not zs:
        return None
    if nz_tomo and nz_tomo != nz:
        return tv.z_in(zs[0], nz, nz_tomo), tv.z_in(zs[-1], nz, nz_tomo)
    return zs[0], zs[-1]


def segmentation(path, i=0, name=None):
    """Settings of one segmentation file, with defaults."""
    shp, a, top = header(path)
    return {'name': name or os.path.basename(path)[:-4], 'path': path, 'on': True, 'level': default_level(top),
            'color': COLORS[i % len(COLORS)], 'dust': 100 if i else 200, 'step': 1}


def settings_path(work, ts):
    return os.path.join(work, 'export', 'video_settings', ts + '.json')


def defaults(work, ts, version=None):
    """Settings of a tilt series: the tomogram of `version` (default: first denoised, else the reconstruction),
    its easymode segmentations, Z ranges from where the segmentations are, a tilted end view, a clip sweep."""
    from . import export
    version = export.pick_version(work, version)
    rel = dict(tv.sources(work))[version]
    tomo = dict(tv.tomograms(work, rel)).get(ts)
    if not tomo:
        raise ValueError('%s: no tomogram of %s in %s' % (ts, version, work))
    segs = [segmentation(p, i, n) for i, (n, p) in enumerate(sorted(tv.segmentations(work).get(ts, {}).items()))]
    s = {'ts': ts, 'version': version, 'tomo': tomo, 'step': 1, 'segs': segs,
         'end': {'x': -60, 'y': 0, 'z': 0, 'zoom': 1.3, 'tomo': True},
         'spin': True, 'clip': {'on': True}, 'size': '1920x1080', 'supersample': 3, 'fps': 30, 'per_slice': 1}
    auto(s)
    return s


def auto(s, what=('contrast', 'z', 'clip')):
    """Fill in the automatic values of settings s: contrast of the tomogram, Z ranges, clip range."""
    shp, a, _ = header(s['tomo'])
    nz = shp[0]
    s['shape'], s['apix'] = list(shp), a
    if 'contrast' in what:
        lo, hi = tv.levels(s['tomo'])
        s['contrast'] = [lo, hi]
    if 'z' in what:
        rs = [seg_range(g['path'], g['level'], nz) for g in s['segs'] if g.get('on')]
        rs = [r for r in rs if r]
        if rs:
            s0, s1 = min(r[0] for r in rs), max(r[1] for r in rs)
            s['seg_z'] = [s0, s1]
            s['tomo_z'] = [max(0, s0 - 40), min(nz - 1, s1 + 40)]
        else:
            s['seg_z'] = [nz // 4, nz * 3 // 4]
            s['tomo_z'] = [nz // 8, nz - 1 - nz // 8]
    if 'clip' in what:
        half = 0.5 * a * (shp[0] ** 2 + shp[1] ** 2 + shp[2] ** 2) ** 0.5
        s['clip'].update({'from': -round(0.45 * half), 'to': round(0.45 * half)})
    return s


def load(work, ts, add_new=True):
    """The saved settings of a tilt series, or None. add_new: the easymode segmentations of this tilt series made
    after the settings were saved (e.g. by a later easiermode post) are added, shown, with default level and
    colour; their names are in s['added'] (not saved). Older ones not in the settings were removed on purpose and
    stay out."""
    p = settings_path(work, ts)
    try:
        with open(p) as fh:
            s = json.load(fh)
    except (OSError, ValueError):
        return None
    if add_new:
        s['added'] = add_segmentations(work, s, os.path.getmtime(p))
    return s


def add_segmentations(work, s, since=None):
    """Add to s the easymode segmentations of s['ts'] (in <work>/segmented*/) that it does not have yet and that were
    made after `since` (a time; None: all). Returns their names."""
    have = set(g.get('src', g['path']) for g in s['segs'])
    added = []
    for name, f in sorted(tv.segmentations(work).get(s['ts'], {}).items()):
        if f in have:
            continue
        try:
            if since is not None and os.path.getmtime(f) <= since:
                continue
            s['segs'].append(segmentation(f, len(s['segs']), name))
        except (OSError, ValueError):
            continue
        added.append(name)
    return added


def save(work, s):
    s = original(s)
    p = settings_path(work, s['ts'])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + '.part', 'w') as fh:
        json.dump(s, fh, indent=1)
    os.replace(p + '.part', p)
    return p


def like(work, ts, other):
    """Settings for ts made like those of `other` (levels, colours, steps, dust, angles, size), with its own
    tomogram, segmentations and Z ranges."""
    o = load(work, other)
    if not o:
        raise ValueError('%s has no saved video settings' % other)
    s = defaults(work, ts, o.get('version'))
    by = {g['name']: g for g in o['segs']}
    for g in s['segs']:
        if g['name'] in by:
            g.update({k: by[g['name']][k] for k in ('on', 'level', 'color', 'dust', 'step')})
    for k in ('step', 'end', 'spin', 'size', 'supersample', 'fps', 'per_slice'):
        s[k] = o[k]
    s['clip'] = dict(o['clip'])
    return auto(s, ('contrast', 'z'))


LOCAL = os.path.join(os.path.expanduser('~'), 'easiermode_video_cache')


def local_files(s):
    """The files a movie of settings s reads: the tomogram and the segmentations shown."""
    return [s['tomo']] + [g['path'] for g in s['segs'] if g.get('on')]


def local_copy(s, dest=None, say=None, stop=None):
    """Copy the files of settings s to this computer (dest, default ~/easiermode_video_cache/<tilt series>/), so
    that previews and the movie read them from the local disk instead of a network share. A file already there
    with the same size is not copied again. Returns a copy of s that points at the local files; the original path
    of each file is kept in 'src' (s['tomo_src'], seg['src']) and s['local'] is the folder."""
    import copy
    d = os.path.join(dest or LOCAL, s['ts'])
    os.makedirs(d, exist_ok=True)
    t = copy.deepcopy(s)
    t['local'] = d
    t.setdefault('tomo_src', t['tomo'])
    items = [(t, 'tomo_src', 'tomo')] + [(g, 'src', 'path') for g in t['segs'] if g.get('on')]
    for obj, sk, pk in items:
        src = obj.setdefault(sk, obj[pk])
        q = os.path.join(d, os.path.basename(src))
        if not (os.path.exists(q) and os.path.getsize(q) == os.path.getsize(src)):
            if stop and stop():
                raise RuntimeError('stopped')
            if say:
                say('Copying %s (%.0f MB) to %s ...' % (os.path.basename(src), os.path.getsize(src) / 1e6, d))
            shutil.copyfile(src, q + '.part')
            os.replace(q + '.part', q)
        obj[pk] = q
    return t


def original(s):
    """Settings s with the original (not the local) file paths, for saving."""
    import copy
    t = copy.deepcopy(s)
    t.pop('local', None)
    t.pop('added', None)
    if 'tomo_src' in t:
        t['tomo'] = t.pop('tomo_src')
    for g in t['segs']:
        if 'src' in g:
            g['path'] = g.pop('src')
    return t


# ---------------------------------------------------------------- the ChimeraX script

def _setup(s, size):
    """Commands that open the tomogram (#1) and the segmentations shown (#2, #3, ...), set their looks and the
    two views v1 (straight on, from the top) and v2 (the end angle). Returns (lines, model ids of the segs)."""
    nz, ny, nx = s['shape']
    lo, hi = s['contrast']
    L = ['windowsize %d %d' % tuple(size), 'open %s' % _q(s['tomo']), 'set bgColor black', 'graphics silhouettes false',
         'volume #1 style image step %d planes z,%d level %g,0 level %g,1' % (s['step'], s['tomo_z'][0], lo, hi)]
    ids = []
    for g in [g for g in s['segs'] if g.get('on')]:
        k = len(ids) + 2
        shp, a, _ = header(g['path'])
        L.append('open %s' % _q(g['path']))
        if list(shp) != list(s['shape']) or abs(a - s['apix']) > 1e-3:
            # another grid: put it on the tomogram's grid
            L += ['volume resample #%d onGrid #1 modelId #%d' % (k, 100 + k), 'close #%d' % k,
                  'rename #%d id #%d' % (100 + k, k)]
        L += ['volume #%d style surface step %d level %g color %s' % (k, g['step'], g['level'], g['color']),
              'surface dust #%d size %g' % (k, g['dust'])]
        ids.append(k)
    e = s['end']
    L += ['view orient', 'view', 'view name v1']
    for ax in ('x', 'y', 'z'):
        if e.get(ax):
            L.append('turn %s %g' % (ax, e[ax]))
    if e.get('zoom', 1) != 1:
        L.append('zoom %g' % e['zoom'])
    L += ['view name v2', 'view v1']
    return L, ids


def _models(ids):
    """ChimeraX model list: [2, 3] -> '#2,3'."""
    return '#' + ','.join(str(i) for i in ids)


def _region(ids, nx, ny, z, top):
    return ' ; '.join('volume #%d region 0,0,%s,%d,%d,%d' % (k, z, nx - 1, ny - 1, top) for k in ids)


def _sweep(cmd, a, b, n):
    """perframe over a -> b (integers) in n frames, then wait for it."""
    if n <= 0:
        return []
    return ['perframe "%s" range %d,%d frames %d format %%d' % (cmd, a, b, n), 'wait %d' % n]


def movie_script(s, out):
    """The whole ChimeraX script that records the movie to `out` (.mp4)."""
    nz, ny, nx = s['shape']
    W, H = SIZES.get(s['size'], (1920, 1080))
    L, ids = _setup(s, (W, H))
    z0, z1 = s['tomo_z']
    s0, s1 = s['seg_z']
    s0, s1 = max(z0, s0), min(z1, s1)
    k = max(1, int(s.get('per_slice', 1)))
    seg_on = _models(ids)
    L += ['movie stop', 'clip off', 'view v1', 'volume #1 show', 'volume #1 planes z,%d' % z0]
    if ids:
        L += ['hide %s models' % seg_on, _region(ids, nx, ny, s1, s1)]
    L += ['movie record size %d,%d supersample %d' % (W, H, s.get('supersample', 3)),
          'wait %d' % HOLD]
    L += _sweep('volume #1 planes z,$1', z0, z1, (z1 - z0 + 1) * k) + ['wait %d' % HOLD]
    if ids and s1 >= s0:
        L += _sweep('volume #1 planes z,$1', z1, s1 + 1, (z1 - s1) * k)
        L += ['show %s models' % seg_on]
        L += _sweep('volume #1 planes z,$1 ; %s' % _region(ids, nx, ny, '$1', s1), s1, s0, (s1 - s0 + 1) * k)
        L += _sweep('volume #1 planes z,$1', s0 - 1, z0, (s0 - z0) * k)
    else:
        L += _sweep('volume #1 planes z,$1', z1, z0, (z1 - z0 + 1) * k)
    if ids and s.get('spin', True):
        L += ['volume #1 hide', 'turn y 1 %d' % SPIN, 'wait %d' % SPIN]
    L += ['volume #1 show' if s['end'].get('tomo', True) or not ids else 'volume #1 hide',
          'view v2 %d' % MOVE, 'wait %d' % (MOVE + HOLD * 2)]
    c = s.get('clip') or {}
    if c.get('on'):
        L += ['clip near %d' % c['from']] + _sweep('clip near $1', c['from'], c['to'], CLIP) + \
             ['wait %d' % (HOLD * 2), 'clip off']
    L += ['wait %d' % END, 'movie encode output %s quality highest framerate %d' % (_q(out), s.get('fps', 30)),
          'exit']
    return '\n'.join(L) + '\n'


def frames(s):
    """Number of frames of the movie (to say how long it is)."""
    z0, z1 = s['tomo_z']
    k = max(1, int(s.get('per_slice', 1)))
    has = any(g.get('on') for g in s['segs'])
    n = HOLD * 2 + (z1 - z0 + 1) * k * 2 + MOVE + HOLD * 2 + END
    if has and s.get('spin', True):
        n += SPIN
    if (s.get('clip') or {}).get('on'):
        n += CLIP + HOLD * 2
    return n


SCENES = ('stack', 'segments', 'end', 'clip')
SCENE_TEXT = {'stack': 'the slice at Z with the segmentations above it (as when going down)',
              'segments': 'the segmentations alone, from the top', 'end': 'the end angle',
              'clip': 'the end angle, clipped at the clip position'}


def preview_script(s, png, scene='stack', z=None, clip=None, size=PREVIEW):
    """A script that saves one picture of the scene: stack (the slice at z and the segmentations above it, as in
    the movie going down), segments (only the segmentations, straight on), end (the end view), clip (the end view
    clipped at `clip`)."""
    nz, ny, nx = s['shape']
    L, ids = _setup(s, size)
    z = s['tomo_z'][0] if z is None else int(z)
    s1 = s['seg_z'][1]
    if scene == 'stack':
        L.append('volume #1 planes z,%d' % z)
        if ids:
            L.append(_region(ids, nx, ny, min(z, s1), s1) if z <= s1 else 'hide %s models' % _models(ids))
    elif scene == 'segments':
        L.append('volume #1 hide')
    else:
        L.append('volume #1 planes z,%d' % z)
        if not s['end'].get('tomo', True) and ids:
            L.append('volume #1 hide')
        L.append('view v2')
        if scene == 'clip':
            L.append('clip near %d' % (s['clip'].get('from', 0) if clip is None else clip))
    W, H = size
    L += ['save %s width %d height %d supersample 2' % (_q(png), W, H), 'exit']
    return '\n'.join(L) + '\n'


def preview(s, png, scene='stack', z=None, clip=None, stop=None, quick=False):
    """Make the preview picture; returns (ok, message). quick: the surfaces at step 2 at least (about 2x faster;
    a little coarser than the movie)."""
    if quick:
        import copy
        s = copy.deepcopy(s)
        for g in s['segs']:
            g['step'] = max(2, int(g.get('step', 1)))
    d = tempfile.mkdtemp(prefix='easiermode_video_')
    try:
        cx = os.path.join(d, 'preview.cxc')
        with open(cx, 'w') as fh:
            fh.write(preview_script(s, png + '.part.png', scene, z, clip))
        code, tail = run_chimerax(cx, os.path.join(d, 'preview.log'), stop=stop, timeout=300)
        if code == 0 and os.path.exists(png + '.part.png'):
            os.replace(png + '.part.png', png)
            return True, ''
        return False, tail or 'ChimeraX ended with code %s' % code
    finally:
        shutil.rmtree(d, ignore_errors=True)


def out_dir(work, s, to=None):
    return os.path.join(to or os.path.join(work, 'export'), '%s_video' % s['version'])


def make(work, s, to=None, stop=None, window=True):
    """Record the movie; returns (ok, path or message). The .cxc script is kept beside it. window: in a ChimeraX
    window where there is a screen (fast), else off screen (slow, about 1 frame per second)."""
    d = out_dir(work, s, to)
    os.makedirs(d, exist_ok=True)
    base = os.path.join(d, '%s_%s' % (s['ts'], s['version']))
    out, part = base + '.mp4', base + '.part.mp4'
    cx = base + '.cxc'
    with open(cx, 'w') as fh:
        fh.write(movie_script(s, part))
    if window and has_screen():
        # a ChimeraX window shows its messages only in the window: check the commands off screen first (the
        # surfaces at step 4, without recording, a few seconds), so a mistake is reported here
        import copy
        q = copy.deepcopy(s)
        q['step'] = 4
        for g in q['segs']:
            g['step'] = 4
        m = movie_script(q, part)
        chk = base + '.check.cxc'
        with open(chk, 'w') as fh:
            fh.write(m[:m.index('movie record')] + 'exit\n')
        code, tail = run_chimerax(chk, base + '.check.log', stop=stop, timeout=600)
        os.remove(chk)
        if code != 0:
            return False, 'stopped' if code == -1 else 'the ChimeraX commands failed:\n%s' % tail
        os.remove(base + '.check.log')
    code, tail = run_chimerax(cx, base + '.log', stop=stop, window=window)
    if code == 0 and os.path.exists(part):
        os.replace(part, out)
        with open(cx, 'w') as fh:          # the kept script writes the final name
            fh.write(movie_script(s, out))
        return True, out
    if os.path.exists(part):
        os.remove(part)
    return False, 'stopped' if code == -1 else (tail or 'ChimeraX ended with code %s' % code)


# ---------------------------------------------------------------- command line

def run_video(work, ts_list=None, like_ts=None, version=None, to=None, apply=False, out=print):
    """easiermode video. Returns an exit code."""
    work = os.path.abspath(work)
    saved = sorted(f[:-5] for f in os.listdir(os.path.join(work, 'export', 'video_settings'))
                   if f.endswith('.json')) if os.path.isdir(os.path.join(work, 'export', 'video_settings')) else []
    ts_list = list(ts_list or saved)
    if not ts_list:
        out('No tilt series given and no saved video settings in %s (save them in the Video tab of easiermode '
            'gui, or give --ts).' % os.path.join(work, 'export', 'video_settings'))
        return 1
    exe = chimerax()
    out('ChimeraX: %s' % (exe or 'NOT FOUND (install it, or set EASIERMODE_CHIMERAX)'))
    plans = []
    for ts in ts_list:
        try:
            if like_ts and ts != like_ts:
                s, how = like(work, ts, like_ts), 'like %s' % like_ts
            else:
                s = load(work, ts)
                how = 'saved settings'
                if s and s.get('added'):
                    how += ' + new segmentations %s' % ', '.join(s['added'])
                if s is None:
                    s, how = defaults(work, ts, version), 'default settings'
        except (ValueError, OSError) as e:
            out('  %s: %s' % (ts, e))
            continue
        n = frames(s)
        segs = ', '.join('%s (level %g)' % (g['name'], g['level']) for g in s['segs'] if g.get('on')) or 'none'
        out('  %s: %s, %s; tomogram Z %d-%d, segmentations Z %d-%d: %s; about %d s of movie -> %s' % (
            ts, how, s['version'], s['tomo_z'][0], s['tomo_z'][1], s['seg_z'][0], s['seg_z'][1], segs, n // 30,
            out_dir(work, s, to)))
        plans.append(s)
    if not apply:
        out('Dry run: nothing made. Add --apply to make the movies.')
        return 0
    if not exe:
        return 1
    bad = 0
    for s in plans:
        t0 = time.time()
        ok, what = make(work, s, to)
        out('  %s: %s (%.0f s)' % (s['ts'], what if ok else 'FAILED: ' + what, time.time() - t0))
        bad += not ok
    return 1 if bad else 0
