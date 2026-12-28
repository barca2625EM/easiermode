# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode export: a movie or picture of every tomogram of a project, in one go, to show them to people who
have no viewer (the Export tab of easiermode gui does the same).

  easiermode export --work <working folder> [--format mp4] [--version denoised_cryocare]
                    [--compare reconstruction] [--to <folder>] [--apply]

One file per tilt series, <to>/<version>[_vs_<other>]_<format>/<tilt series>_<version>[_vs_<other>].<format>
(default <to>: <work>/export/; one sub-folder per version and format, easy to hand on as a whole):
  mp4   a short movie through Z (H.264): opens on a Mac (QuickTime, Keynote), Windows, PowerPoint, browsers,
        chats; about 3x smaller than a GIF. Needs ffmpeg (the easiermode env has it: imageio-ffmpeg).
  mov   the same movie in a QuickTime file.
  gif   the same through Z as a GIF: opens anywhere, but 3x bigger and 64 gray levels.
  png   one picture: the middle of the tomogram.
  tif   the frames through Z (up only) as an 8-bit TIFF stack: for Fiji / ImageJ.
The frames are those of "Save GIF..." in the large view of the Tomograms tab: the whole XY field, each the mean of
5 slices, the whole tomogram from bottom to top (--slices N: only N slices around the middle), every 4th slice (a
GIF goes up and down again); --quality small (400 px), standard (800 px, default) or full (the tomogram's own size,
sharpest); --compare puts another version beside it. Tilt series excluded in the Tomograms tab
(tomogram_choice.txt) are left out unless --all. Files that exist are kept (--redo makes them again). Without --apply it only shows the plan. The tomograms are only read:
each is read whole once (about 1 GB), so run it where the data are (on the HPC in a Slurm job, not on a submit
node); through a network share it is slow.
"""

import os
import shutil
import subprocess
import time

from . import tomoview as tv

FORMATS = ('mp4', 'mov', 'gif', 'png', 'tif')
WHAT = {'mp4': 'movie (MP4, H.264): Mac, Windows, PowerPoint, browsers', 'mov': 'movie (QuickTime MOV)',
        'gif': 'GIF: opens anywhere, 3x bigger', 'png': 'one picture: the middle (PNG)',
        'tif': 'TIFF stack through Z (Fiji / ImageJ)'}
DEFAULTS = {'half': 0, 'step': 4, 'size': 800, 'ms': 80, 'depth': 5, 'both_ways': True, 'crf': 18}
# Quality: picture height (longest side, px; 0 = the tomogram's own size, no binning) and the movie's crf (lower =
# better, bigger). Tested on a 1066 x 758 tomogram: at 400 px the myelin layers blur; the height matters far more
# than the crf. MP4 of 98 frames, one panel: small 3 MB, standard 12 MB, full 31 MB.
QUALITY = {'small': (400, 23), 'standard': (800, 18), 'full': (0, 14)}


def options(opts=None):
    """DEFAULTS with opts; opts['quality'] (small / standard / full) sets size and crf unless they are given."""
    opts = dict(opts or {})
    q = opts.pop('quality', None)
    o = dict(DEFAULTS)
    if q:
        if q not in QUALITY:
            raise ValueError('quality %s: one of %s' % (q, ', '.join(QUALITY)))
        o['size'], o['crf'] = QUALITY[q]
    o.update(opts)
    return o


def size_for(o, path):
    """The picture size: o['size'], or the tomogram's longest side when it is 0 (full)."""
    return o['size'] or max(tv.shape(path)[1:])


def ffmpeg():
    """The ffmpeg program: the one of imageio-ffmpeg (in the easiermode env), else one on the PATH; None if none."""
    try:
        import imageio_ffmpeg
        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and os.path.exists(p):
            return p
    except Exception:
        pass
    return shutil.which('ffmpeg')


def pick_version(work, version=None):
    """The version label to use: the one asked for, else the first denoised_* folder, else the reconstruction."""
    labels = [lab for lab, _ in tv.sources(work)]
    if version:
        if version not in labels:
            raise ValueError('%s: no tomograms in %s (there are: %s)' % (version, work, ', '.join(labels) or 'none'))
        return version
    den = [lab for lab in labels if lab.startswith('denoised_')]
    if den:
        return den[0]
    if labels:
        return labels[0]
    raise ValueError('no tomograms in %s' % work)


def zs(nz, o, movie=True):
    """The slice numbers of the frames (0-based)."""
    a, b = (0, nz) if o['half'] <= 0 else (max(0, nz // 2 - o['half']), min(nz, nz // 2 + o['half']))  # 0: all
    z = list(range(a, b, max(1, int(o['step']))))
    if movie and o['both_ways'] and len(z) > 2:           # GIFs: up and down again (a movie player can scrub)
        z = z + z[-2:0:-1]
    return z


def plan(work, fmt='mp4', version=None, compare=None, to=None, all_ts=False, redo=False, opts=None):
    """{'format', 'version', 'compare', 'to', 'jobs': [(ts, [paths], out)], 'skip_exist', 'skip_excluded',
    'missing', 'mb', 'ffmpeg'}. to: the sub-folder <to or <work>/export>/<version>[_vs_<other>]_<format>."""
    o = options(opts)
    fmt = fmt.lower().lstrip('.')
    if fmt == 'tiff':
        fmt = 'tif'
    if fmt not in FORMATS:
        raise ValueError('format %s: one of %s' % (fmt, ', '.join(FORMATS)))
    work = os.path.abspath(os.path.expanduser(work))
    version = pick_version(work, version)
    vers = tv.versions(work)
    if compare in ('', 'none', '(none)'):
        compare = None
    if compare:
        if compare not in vers:
            raise ValueError('compare %s: no tomograms of that version in %s' % (compare, work))
        if compare == version:
            compare = None
    exe = ffmpeg() if fmt in ('mp4', 'mov') else None
    if fmt in ('mp4', 'mov') and not exe:
        raise ValueError('a movie needs ffmpeg, which is not found (update the easiermode env: USER_GUIDE.md; '
                         'or choose gif)')
    tag = version + ('_vs_' + compare if compare else '')
    q = '' if o['size'] == DEFAULTS['size'] else '_full' if not o['size'] else '_%dpx' % o['size']
    base = os.path.abspath(os.path.expanduser(to)) if to else os.path.join(work, 'export')
    to = os.path.join(base, '%s_%s%s' % (tag, fmt, q))       # one sub-folder per version, format (and size)
    ex = set() if all_ts else set(tv.excluded(work))
    out = {'format': fmt, 'version': version, 'compare': compare, 'to': to, 'jobs': [], 'skip_exist': [],
           'skip_excluded': [], 'missing': [], 'mb': 0.0, 'ffmpeg': exe, 'opts': o}
    for ts, p in sorted(vers[version].items()):
        if ts in ex:
            out['skip_excluded'].append(ts)
            continue
        paths = [p]
        if compare:
            q = vers[compare].get(ts)
            if not q:
                out['missing'].append(ts)
                continue
            paths.append(q)
        f = os.path.join(to, '%s_%s.%s' % (ts, tag, fmt))
        if os.path.exists(f) and not redo:
            out['skip_exist'].append(ts)
            continue
        out['jobs'].append((ts, paths, f))
    if out['jobs']:
        shapes = [tv.shape(p) for p in out['jobs'][0][1]]
        n = 1 if fmt == 'png' else len(zs(shapes[0][0], o, movie=fmt == 'gif'))
        one = tv.gif_mb(shapes, size_for(o, out['jobs'][0][1][0]), n) / 0.7   # bytes per pixel per frame
        movie = 0.2 * 2 ** ((20 - o['crf']) / 6.0)                # MP4 of noisy tomograms: bytes per pixel (measured)
        per = {'gif': 0.7, 'mp4': movie, 'mov': movie, 'png': 0.7, 'tif': 1.0}[fmt]
        out['mb'] = one * per * len(out['jobs'])
    return out


def frames_of(ts, paths, labels, fmt, o):
    size = size_for(o, paths[0])
    panels = [(tv.stack(p, size), tv.shape(p)[0]) for p in paths]
    nz = panels[0][1]
    z = zs(nz, o, movie=fmt == 'gif')
    if fmt == 'png':
        z0 = z1 = nz // 2
        step, both = 1, False
    else:
        z0, z1, step, both = z[0], max(z), o['step'], fmt == 'gif' and o['both_ways']
    return tv.gif_frames(panels, z0, z1, step, size, labels=['%s  %s' % (ts, labels[0])] + labels[1:],
                         both_ways=both, depth=o['depth'])


def write_movie(frames, path, ms, exe, crf=20):
    """Gray PIL frames -> H.264 movie (yuv420p, even size, faststart: plays everywhere). Returns MB."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    w, h = frames[0].size
    tmp = path + '.part' + os.path.splitext(path)[1]
    cmd = [exe, '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', '%dx%d' % (w, h),
           '-r', '%.3f' % (1000.0 / ms), '-i', '-', '-vf', 'pad=ceil(iw/2)*2:ceil(ih/2)*2:color=white',
           '-c:v', 'libx264', '-preset', 'slow', '-pix_fmt', 'yuv420p', '-crf', str(crf),
           '-movflags', '+faststart', tmp]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for f in frames:
            pr.stdin.write(f.convert('L').tobytes())
        pr.stdin.close()
    except BrokenPipeError:
        pass
    err = pr.stderr.read().decode(errors='replace').strip()
    if pr.wait() != 0 or not os.path.exists(tmp):
        if os.path.exists(tmp):
            os.remove(tmp)
        raise RuntimeError('ffmpeg failed: %s' % (err.splitlines()[-1] if err else 'code %s' % pr.returncode))
    os.replace(tmp, path)
    return os.path.getsize(path) / 1e6


def write(frames, path, fmt, o, exe=None):
    """Write frames in format fmt; returns MB."""
    if fmt in ('mp4', 'mov'):
        return write_movie(frames, path, o['ms'], exe, o['crf'])
    if fmt == 'gif':
        return tv.save_gif(frames, path, o['ms'])
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + '.part'
    if fmt == 'png':
        frames[0].save(tmp, format='PNG')
    else:
        import numpy as np
        import tifffile
        tifffile.imwrite(tmp, np.stack([np.asarray(f.convert('L')) for f in frames]), photometric='minisblack')
    os.replace(tmp, path)
    return os.path.getsize(path) / 1e6


def run(p, progress=None, stop=None):
    """Make the files of plan p. progress(i, n, ts, text) after each; stop() True ends after the current one.
    Returns (made, failed [(ts, error)], stopped)."""
    labels = [tv.short(p['version'])] + ([tv.short(p['compare'])] if p['compare'] else [])
    made, failed = 0, []
    n = len(p['jobs'])
    for i, (ts, paths, out) in enumerate(p['jobs'], 1):
        if stop and stop():
            return made, failed, True
        t0 = time.time()
        try:
            mb = write(frames_of(ts, paths, labels, p['format'], p['opts']), out, p['format'], p['opts'],
                       p['ffmpeg'])
            made += 1
            text = '%s: %.1f MB, %.0f s' % (os.path.basename(out), mb, time.time() - t0)
        except Exception as e:                       # one bad file must not stop the others
            failed.append((ts, str(e)))
            text = '%s: FAILED: %s' % (ts, e)
        if progress:
            progress(i, n, ts, text)
    return made, failed, False


def describe(p):
    """The plan as lines of text."""
    what = p['version'] + (' beside ' + p['compare'] if p['compare'] else '')
    lines = ['%s of %s: %d to make into %s (about %.0f MB in all).' % (
        p['format'].upper(), what, len(p['jobs']), p['to'], p['mb'])]
    if p['skip_exist']:
        lines.append('  %d already there (kept; redo makes them again).' % len(p['skip_exist']))
    if p['skip_excluded']:
        lines.append('  %d excluded in the Tomograms tab, left out: %s' % (
            len(p['skip_excluded']), ', '.join(p['skip_excluded'][:8]) + (' ...' if len(p['skip_excluded']) > 8
                                                                         else '')))
    if p['missing']:
        lines.append('  %d without %s, left out: %s' % (len(p['missing']), p['compare'],
                                                        ', '.join(p['missing'][:8])))
    return lines


def run_export(work, fmt='mp4', version=None, compare=None, to=None, all_ts=False, redo=False, apply=False,
               opts=None):
    """The CLI command."""
    try:
        p = plan(work, fmt, version, compare, to, all_ts, redo, opts)
    except ValueError as e:
        print('ERROR: %s' % e)
        return 1
    for line in describe(p):
        print(line)
    if not p['jobs']:
        print('Nothing to make.')
        return 0
    if not apply:
        print('Dry-run: nothing written. Add --apply to make them (each tomogram is read whole once, about '
              '5-30 s each on a local disk).')
        return 0

    def say(i, n, ts, text):
        print('  [%d/%d] %s' % (i, n, text), flush=True)
    made, failed, _ = run(p, say)
    print('Done: %d files in %s%s' % (made, p['to'], ', %d FAILED' % len(failed) if failed else ''))
    return 1 if failed else 0
