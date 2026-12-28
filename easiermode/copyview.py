# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode copy-view: copy what the viewer needs of a project to another place (e.g. your laptop), so looking at
the tomograms is fast there.

  easiermode copy-view --work <working folder> --to <folder> [--what reconstruction,denoised_iso,...] [--apply]

Copied into <folder>/<project folder name>/: the tomograms (warp_tiltseries/reconstruction/*.mrc), the denoised
versions (denoised_*/*.mrc), the segmentations (segmented*/*.mrc), validation/, thumbnails/, tomogram_choice.txt
and easiermode.yaml (marked as a copy: `viewer_copy:`; easiermode commands refuse to run on a copy). NOT copied:
movies, motion-corrected frames, tilt stacks, half tomograms, models, SerialEM maps (the Maps tab reads them from the
raw data folder, which stays as in the original). Without --apply it only shows the plan (what, how many GB, free
space). The original is only read. Files already copied (same size) are skipped, so running it again copies only
what is new.
"""

import os
import shutil
import time

RECON = os.path.join('warp_tiltseries', 'reconstruction')
SMALL = ('validation', 'thumbnails')                  # folders copied whole (small)
SMALL_FILES = ('tomogram_choice.txt',)
MARK = 'viewer_copy'


def _mrcs(folder):
    try:
        return sorted(f for f in os.listdir(folder) if f.endswith('.mrc') and not f.startswith('.')
                      and os.path.isfile(os.path.join(folder, f)))
    except OSError:
        return []


def _yaml(path):
    import yaml
    with open(path) as fh:
        return yaml.safe_load(fh) or {}


def copy_of(work):
    """The original working folder if work is a copy for viewing, else ''."""
    try:
        return str((_yaml(os.path.join(work, 'easiermode.yaml')).get(MARK) or {}).get('from_work') or '')
    except Exception:
        return ''


def groups(work):
    """[(group, [relative file paths])] of what can be copied: 'reconstruction', each 'denoised_*', 'segmentation',
    and 'report' (easiermode.yaml, validation/, thumbnails/, tomogram_choice.txt; always copied)."""
    out = []
    rec = [os.path.join(RECON, f) for f in _mrcs(os.path.join(work, RECON))]
    if rec:
        out.append(('reconstruction', rec))
    try:
        names = sorted(os.listdir(work))
    except OSError:
        names = []
    for n in names:
        if n.startswith('denoised_') and os.path.isdir(os.path.join(work, n)):
            f = [os.path.join(n, x) for x in _mrcs(os.path.join(work, n))]
            if f:
                out.append((n, f))
    seg = []
    for n in names:
        if n.startswith('segmented') and os.path.isdir(os.path.join(work, n)):
            seg += [os.path.join(n, x) for x in _mrcs(os.path.join(work, n))]
    if seg:
        out.append(('segmentation', seg))
    rep = []
    for d in SMALL:
        top = os.path.join(work, d)
        for base, dirs, files in os.walk(top):
            dirs.sort()
            rep += [os.path.relpath(os.path.join(base, f), work) for f in sorted(files)]
    rep += [f for f in SMALL_FILES if os.path.isfile(os.path.join(work, f))]
    out.append(('report', rep))
    return out


def target_of(work, to):
    """The copy's folder: <to>/<name of work>, or <to> itself when <to> is already a copy of this project."""
    to = os.path.abspath(os.path.expanduser(to))
    if os.path.realpath(copy_of(to) or '/nonexistent') == os.path.realpath(work):
        return to
    return os.path.join(to, os.path.basename(os.path.abspath(work).rstrip('/')))


def _inside(a, b):
    a, b = os.path.realpath(a), os.path.realpath(b)
    return a == b or a.startswith(b.rstrip('/') + '/')


def free_bytes(folder):
    """Free space where folder is (or would be made), None if unknown."""
    p = os.path.abspath(folder)
    while p and not os.path.exists(p):
        p = os.path.dirname(p)
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return None


def plan(work, to, what=None):
    """{'work', 'target', 'groups': [(group, n files, bytes, bytes to copy)], 'files': [(src, dst, size)],
    'todo': bytes to copy, 'free': free bytes there, 'problems': [text]}. what: groups to copy (None = all);
    'report' is always copied."""
    work = os.path.abspath(os.path.expanduser(work))
    target = target_of(work, to)
    problems = []
    if not os.path.isfile(os.path.join(work, 'easiermode.yaml')):
        problems.append('%s is not a working folder (no easiermode.yaml)' % work)
    if copy_of(work):
        problems.append('%s is itself a copy for viewing; copy from the original (%s)' % (work, copy_of(work)))
    if _inside(target, work) or _inside(work, target):
        problems.append('the copy must go somewhere else, not into the project folder itself (%s)' % target)
    try:
        src = str(((_yaml(os.path.join(work, 'easiermode.yaml')).get('project') or {}).get('src')) or '')
    except Exception:
        src = ''
    if src and (_inside(target, src) or _inside(src, target)):
        problems.append('the copy must not go into the raw data folder (%s)' % src)
    if os.path.exists(target) and os.listdir(target) and not copy_of(target):
        problems.append('%s exists and is not a copy of this project: choose another place' % target)
    rows, files, todo = [], [], 0
    for g, rels in (groups(work) if os.path.isdir(work) else []):
        if what is not None and g != 'report' and g not in what:
            continue
        n = size = need = 0
        for rel in rels:
            s, d = os.path.join(work, rel), os.path.join(target, rel)
            try:
                b = os.path.getsize(s)
            except OSError:
                continue
            n += 1
            size += b
            if not (os.path.isfile(d) and os.path.getsize(d) == b):
                need += b
                files.append((s, d, b))
        rows.append((g, n, size, need))
        todo += need
    free = free_bytes(target)
    if free is not None and todo > free - 1e9:
        problems.append('not enough space at %s: %s to copy, %s free' % (target, gb(todo), gb(free)))
    return {'work': work, 'target': target, 'groups': rows, 'files': files, 'todo': todo, 'free': free,
            'problems': problems}


def gb(b):
    return '%.1f GB' % (b / 1e9) if b >= 1e8 else '%.0f MB' % (b / 1e6)


def plan_text(p):
    lines = ['Copy for viewing: %s' % p['work'], '  into : %s' % p['target']]
    for g, n, size, need in p['groups']:
        lines.append('  %-30s %5d files  %9s%s' % (g, n, gb(size), '' if need == size else
                                                  '  (%s still to copy)' % gb(need)))
    lines.append('  to copy now: %s; free there: %s' % (gb(p['todo']), gb(p['free']) if p['free'] is not None
                                                       else 'unknown'))
    lines.append('  not copied: movies, frames, tilt stacks, half tomograms, models, SerialEM maps (read from the '
                 'raw data folder)')
    for x in p['problems']:
        lines.append('  PROBLEM: %s' % x)
    return '\n'.join(lines)


def _write_yaml(p):
    import yaml
    cfg = _yaml(os.path.join(p['work'], 'easiermode.yaml'))
    proj = dict(cfg.get('project') or {})
    proj['work'] = p['target']
    cfg['project'] = proj
    cfg[MARK] = {'from_work': p['work'], 'made': time.strftime('%Y-%m-%d %H:%M'),
                 'note': 'a copy for viewing (easiermode copy-view); easiermode commands run on the original'}
    out = os.path.join(p['target'], 'easiermode.yaml')
    with open(out + '.part', 'w') as fh:
        fh.write('# easiermode copy for viewing of %s\n' % p['work'])
        yaml.safe_dump(cfg, fh, sort_keys=False)
    os.replace(out + '.part', out)


def copy(p, progress=None, stop=None):
    """Do the plan. progress(done bytes, all bytes, file name) after each file; stop(): True to stop between
    files. Returns (files copied, bytes, [errors]). Each file goes to <name>.part first, then is renamed."""
    if p['problems']:
        raise ValueError(p['problems'][0])
    os.makedirs(p['target'], exist_ok=True)
    _write_yaml(p)                                      # first: the folder is marked as a copy at once
    done = n = 0
    errors = []
    for s, d, b in p['files']:
        if stop and stop():
            break
        try:
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copyfile(s, d + '.part')
            shutil.copystat(s, d + '.part')
            os.replace(d + '.part', d)
            n += 1
        except OSError as e:
            errors.append('%s: %s' % (s, e))
            try:
                os.remove(d + '.part')
            except OSError:
                pass
        done += b
        if progress:
            progress(done, p['todo'], os.path.basename(s))
    return n, done, errors


def run_copy_view(work, to, what=None, apply=False):
    """The command: show the plan; with apply copy, with a line per 5 % and the result."""
    p = plan(work, to, what)
    print(plan_text(p))
    if p['problems']:
        print('RESULT: not copied (see PROBLEM above).')
        return 2
    if not apply:
        print('RESULT: dry-run. Nothing was copied. Add --apply to copy.')
        return 0
    last = [-1]

    def progress(done, total, name):
        pct = int(100 * done / total) if total else 100
        if pct // 5 != last[0]:
            last[0] = pct // 5
            print('  %3d %%  %s / %s  %s' % (pct, gb(done), gb(total), name), flush=True)
    n, done, errors = copy(p, progress)
    for e in errors:
        print('ERROR: %s' % e)
    print('RESULT: copied %d files (%s) to %s%s' % (n, gb(done), p['target'],
                                                     '; %d failed (see ERROR above)' % len(errors) if errors else ''))
    try:
        from . import projects
        projects.add(p['target'])
    except Exception:
        pass
    return 1 if errors else 0
