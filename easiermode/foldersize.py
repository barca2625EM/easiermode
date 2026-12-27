# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""How much space a project (working folder) takes, per folder: only when you ask (Projects tab, "Size...").

One walk through the folder; it reads only the file list and sizes, never the files. Links (the raw frames)
are counted but not followed, so the raw data is not in the total. On a shared or network disk a big project
(tens of thousands of files) can take a few minutes, so it is never done on its own: the last result is kept in
~/.easiermode/folder_sizes.json (with the time it was measured) and shown until you measure again.
Nothing in the project folder is written or changed.
"""

import json
import os
import time

CACHE = os.path.join('~', '.easiermode', 'folder_sizes.json')

# What a folder is, for the "note" next to its size. Only what is sure; nothing here deletes anything.
NOTES = {
    'warp_frameseries': 'keep: motion correction and CTF of every tilt (needed to reconstruct again)',
    'warp_frameseries/average': 'keep: the frame averages Warp reconstructs from',
    'warp_tiltseries/tiltstack': 'tilt stacks for alignment (AreTomo, MissAlignment); Warp reconstructs from the frame averages',
    'warp_tiltseries/reconstruction': 'the tomograms (and their even/odd halves)',
    'warp_tiltseries/reconstruction/even': 'half tomograms: needed only to train / run cryoCARE or IceCream',
    'warp_tiltseries/reconstruction/odd': 'half tomograms: needed only to train / run cryoCARE or IceCream',
    'cryocare_halves': 'in-between step of cryocare_icecream (cryoCARE run on the halves); made again from the model',
    'recon_destripe_first': 'destriped copies for Destripe first; made again in about a minute',
    'icecream_cc': 'IceCream model (and its training files)',
    'icecream': 'IceCream model (and its training files)',
    'cryocare': 'cryoCARE model (and its training files)',
    'missalignment': 'MissAlignment results',
    'raw_frames': 'links to the raw movies (the raw data is not counted)',
}


def gb(n):
    """Bytes as text: 512 MB, 3.4 GB, 2.45 TB."""
    if n is None:
        return '?'
    if n >= 1e12:
        return '%.2f TB' % (n / 1e12)
    if n >= 1e9:
        return '%.1f GB' % (n / 1e9)
    if n >= 1e6:
        return '%.0f MB' % (n / 1e6)
    return '%.0f kB' % (n / 1e3)


def note(path):
    """The note for a folder ('a' or 'a/b'), '' if none. denoised_* folders get theirs from the name."""
    if path in NOTES:
        return NOTES[path]
    top = path.split('/')[0]
    if '/' not in path and top.startswith('denoised_'):
        return 'denoised tomograms (a result)'
    if '/' not in path and top.startswith('segmented'):
        return 'segmentations (a result)'
    return ''


def measure(work, progress=None, stop=None, every=2000):
    """Walk work once. Returns {'work', 'total', 'files', 'links', 'seconds', 'when', 'stopped', 'folders':
    [{'name', 'size', 'files', 'sub': [{'name', 'size', 'files'}]}] (biggest first)}. Files right in work are
    summed as one row '(files in the folder itself)'. progress(files_so_far) is called now and then; stop() True
    ends the walk early ('stopped': True, the sizes so far)."""
    work = os.path.abspath(os.path.expanduser(work))
    t0 = time.time()
    top, sub = {}, {}
    n = links = 0
    stopped = False

    def walk(path, rel):
        nonlocal n, links, stopped
        try:
            it = os.scandir(path)
        except OSError:
            return
        with it:
            for e in it:
                if stopped:
                    return
                r = e.name if not rel else rel + '/' + e.name
                try:
                    if e.is_symlink():
                        links += 1
                        continue
                    if e.is_dir(follow_symlinks=False):
                        walk(e.path, r)
                        continue
                    size = e.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
                n += 1
                parts = r.split('/')
                k = parts[0] if len(parts) > 1 else ''
                s = top.setdefault(k, [0, 0])
                s[0] += size
                s[1] += 1
                if len(parts) > 2:
                    s2 = sub.setdefault(k, {}).setdefault(parts[1], [0, 0])
                    s2[0] += size
                    s2[1] += 1
                if n % every == 0:
                    if progress:
                        progress(n)
                    if stop and stop():
                        stopped = True
                        return

    walk(work, '')
    folders = []
    for k, (size, files) in top.items():
        subs = sorted(({'name': a, 'size': b[0], 'files': b[1]} for a, b in sub.get(k, {}).items()),
                      key=lambda x: -x['size'])
        folders.append({'name': k or '(files in the folder itself)', 'size': size, 'files': files, 'sub': subs})
    folders.sort(key=lambda x: -x['size'])
    return {'work': work, 'total': sum(f['size'] for f in folders), 'files': n, 'links': links,
            'seconds': round(time.time() - t0, 1), 'when': time.time(), 'stopped': stopped, 'folders': folders}


def _cache_path(home=None):
    return os.path.join(home, '.easiermode', 'folder_sizes.json') if home else os.path.expanduser(CACHE)


def _read(home=None):
    try:
        with open(_cache_path(home)) as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def saved(work, home=None):
    """The last result for this project, or None."""
    return _read(home).get(os.path.abspath(os.path.expanduser(work)))


def save(result, home=None):
    """Keep a result (a stopped walk is not kept: its sizes are too small)."""
    if result.get('stopped'):
        return
    d = _read(home)
    d[result['work']] = result
    p = _cache_path(home)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + '.part', 'w') as fh:
            json.dump(d, fh)
        os.replace(p + '.part', p)
    except OSError:
        pass


def when(t):
    """Time of a measurement as text: 12-26 14:30."""
    return time.strftime('%m-%d %H:%M', time.localtime(t)) if t else ''


def short(result):
    """'2.45 TB (12-26 14:30)' for the project list, '' if never measured."""
    return '%s (%s)' % (gb(result['total']), when(result['when'])) if result else ''
