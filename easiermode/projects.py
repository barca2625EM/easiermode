# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The projects (working folders) you used before: the list in ~/.easiermode/recent_projects.txt (newest first),
what each one is (name, raw data folder, last run, tomograms), and finding projects in a folder.

Only reads project folders; writes only the list. Removing a project from the list deletes nothing.
"""

import os
import time

RECENT = os.path.join('~', '.easiermode', 'recent_projects.txt')
MAX = 50
RECON = os.path.join('warp_tiltseries', 'reconstruction')


def _list_path(home=None):
    return os.path.join(home, '.easiermode', 'recent_projects.txt') if home else os.path.expanduser(RECENT)


def recent(home=None):
    """Project folders used before (newest first)."""
    try:
        with open(_list_path(home)) as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    out = []
    for l in lines:
        l = l.strip()
        if l and l not in out:
            out.append(l)
    return out


def _write(paths, home=None):
    p = _list_path(home)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + '.part'
        with open(tmp, 'w') as fh:
            fh.write(''.join(x + '\n' for x in paths[:MAX]))
        os.replace(tmp, p)
    except OSError:
        pass


def is_project(work):
    return bool(work) and os.path.isfile(os.path.join(work, 'easiermode.yaml'))


def add(work, home=None):
    """Put a project folder first in the list (only a folder with easiermode.yaml). Returns True if added."""
    work = os.path.abspath(os.path.expanduser(work or '')) if work else ''
    if not is_project(work):
        return False
    _write([work] + [p for p in recent(home) if p != work], home)
    return True


def remove(work, home=None):
    """Take a project out of the list (its folder stays as it is)."""
    _write([p for p in recent(home) if p != work], home)


def _yaml(work):
    try:
        import yaml
        with open(os.path.join(work, 'easiermode.yaml')) as fh:
            return yaml.safe_load(fh) or {}
    except Exception:
        return {}


def info(work):
    """{'work', 'name', 'src', 'last', 'tomograms', 'state'} of one project, from one look at its folder:
    last = time of the newest run log (or of easiermode.yaml), tomograms = .mrc files in the reconstruction.
    state: '' (fine), 'folder not found' or 'no easiermode.yaml'."""
    row = {'work': work, 'name': os.path.basename(work.rstrip('/')), 'src': '', 'last': None, 'tomograms': None,
           'state': ''}
    if not os.path.isdir(work):
        row['state'] = 'folder not found'
        return row
    if not is_project(work):
        row['state'] = 'no easiermode.yaml'
        return row
    proj = _yaml(work).get('project') or {}
    row['name'] = str(proj.get('name') or row['name'])
    row['src'] = str(proj.get('src') or '')
    times = []
    try:
        for n in os.listdir(work):
            if n == 'easiermode.yaml' or (n.startswith('easiermode_') and n.endswith('.log')):
                try:
                    times.append(os.path.getmtime(os.path.join(work, n)))
                except OSError:
                    pass
    except OSError:
        pass
    row['last'] = max(times) if times else None
    try:
        row['tomograms'] = len([n for n in os.listdir(os.path.join(work, RECON)) if n.endswith('.mrc')])
    except OSError:
        row['tomograms'] = 0
    return row


def when(t, now=None):
    """'today 14:05', 'yesterday', '2026-12-04' for a time stamp (None: '')."""
    if not t:
        return ''
    now = time.time() if now is None else now
    a, b = time.localtime(t), time.localtime(now)
    if a[:3] == b[:3]:
        return 'today %s' % time.strftime('%H:%M', a)
    if time.strftime('%Y-%m-%d', a) == time.strftime('%Y-%m-%d', time.localtime(now - 86400)):
        return 'yesterday'
    return time.strftime('%Y-%m-%d', a)


def find(folder):
    """Project folders in folder: folder itself and its subfolders one level down (one look at each; not
    deeper, so it stays quick on shared storage)."""
    folder = os.path.abspath(os.path.expanduser(folder))
    out = [folder] if is_project(folder) else []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for n in names:
        p = os.path.join(folder, n)
        if not n.startswith('.') and os.path.isdir(p) and is_project(p):
            out.append(p)
    return out
