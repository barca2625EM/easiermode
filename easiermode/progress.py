# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Progress journal and resume: where did a run stop, and what has to run next.

Every `easiermode recon` / `easiermode post` run appends one line per event to <work>/easiermode_progress.log:

    2026-12-07 15:00:01  START  recon    steps=11111111 engine=easymode job=12345 host=compute1
    2026-12-07 15:00:02  START  steps    11110000
    2026-12-07 15:40:10  DONE   steps    11110000
    2026-12-07 15:40:11  START  axis
    ...
    2026-12-07 16:02:00  STOP   ma       code=130 (time limit, scancel or Ctrl+C)

START without a later DONE/FAIL/STOP means the process was killed (for example SIGKILL at the Slurm time
limit). STOP means it was interrupted (SIGTERM from Slurm, scancel, Ctrl+C). FAIL means a real error: resume
then refuses to continue on its own, because running it again would fail the same way.

The pipeline runs these items in order; starting an item makes it and every later item "not done":

    step1 step2 step3 step4 axis step5 ma step6 step7 step8 post

`easiermode resume` finds the first item that is not done and runs from there (with the values in
easiermode.yaml). The rules, from tested behaviour of the tools:
- steps 1-4: easymode/WarpTools reuse finished movies; AreTomo3 skips aligned tilt series -> rerun from there.
- axis (180-degree check): run the check alone, then steps 5-8.
- step 5: steps 5-8 (MissAlignment, if on, starts fresh, which is right: it needs the new import).
- ma: steps 6-8 only (MissAlignment resumes after its last finished iteration; step 5 must NOT run again).
- steps 6-8: steps 6-8 again (short; with MissAlignment on, its result is copied in again first).
- post: validate + denoise + segment again (`easiermode post`).
"""

import datetime
import json
import os
import signal
import socket

JOURNAL = 'easiermode_progress.log'
SNAPSHOT = 'easiermode_lastrun.json'   # settings of the last finished recon / post, for easiermode run again
ORDER = ['step1', 'step2', 'step3', 'step4', 'axis', 'step5', 'ma', 'step6', 'step7', 'step8', 'post']
INTERRUPT_CODES = (130, 143)          # Ctrl+C, SIGTERM


def journal_path(work):
    return os.path.join(work, JOURNAL)


def record(work, event, phase, detail=''):
    """Append one event line. Never raises (a full disk must not hide the real error)."""
    line = '%s  %-5s  %-7s  %s' % (datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), event, phase, detail)
    try:
        with open(journal_path(work), 'a') as fh:
            fh.write(line.rstrip() + '\n')
            fh.flush()
            os.fsync(fh.fileno())
    except OSError:
        pass


def where():
    return 'job=%s host=%s' % (os.environ.get('SLURM_JOB_ID', 'none'), socket.gethostname())


def phase(work, name, fn, detail=''):
    """Run fn() as one journal phase: START, then DONE / FAIL code / STOP. Returns fn's exit code."""
    record(work, 'START', name, detail)
    try:
        rc = fn()
    except KeyboardInterrupt:
        record(work, 'STOP', name, (detail + ' ' if detail else '') + 'code=130 (interrupted)')
        raise
    if rc == 0:
        record(work, 'DONE', name, detail)
    elif rc in INTERRUPT_CODES:
        record(work, 'STOP', name, (detail + ' ' if detail else '') + 'code=%d (interrupted)' % rc)
    else:
        record(work, 'FAIL', name, (detail + ' ' if detail else '') + 'code=%s' % rc)
    return rc


def _sigterm(signum, frame):
    raise KeyboardInterrupt


def catch_sigterm():
    """Slurm sends SIGTERM at the time limit (and on scancel) before SIGKILL: turn it into the same clean stop
    as Ctrl+C, so the journal gets a STOP line and the run lock is removed."""
    try:
        signal.signal(signal.SIGTERM, _sigterm)
    except (ValueError, OSError):      # not in the main thread
        pass


def read(work):
    """List of (time, event, phase, detail)."""
    out = []
    try:
        with open(journal_path(work)) as fh:
            for line in fh:
                parts = line.rstrip('\n').split(None, 4)
                if len(parts) >= 4:
                    out.append((parts[0] + ' ' + parts[1], parts[2], parts[3], parts[4] if len(parts) > 4 else ''))
    except OSError:
        pass
    return out


def _items(name, detail):
    """Journal phase -> pipeline items it covers."""
    if name == 'steps':
        bits = (detail.split() or [''])[0]
        return ['step%d' % (i + 1) for i, b in enumerate(bits[:8]) if b == '1']
    if name in ORDER:
        return [name]
    return []


def state(entries):
    """Replay the journal. Returns (done set, last closing event or None, open phase or None, engine)."""
    done = set()
    last_close = None
    open_phase = None
    engine = 'easymode'
    for t, ev, name, detail in entries:
        if name == 'recon' and ev == 'FAIL':
            open_phase = None
            last_close = (ev, name, detail)
            continue
        if name == 'recon' and ev == 'START':
            for word in detail.split():
                if word.startswith('engine='):
                    engine = word.split('=', 1)[1]
                if word.startswith('steps='):
                    bits = word.split('=', 1)[1]
                    first = bits.find('1')
                    if first > 0:               # steps before the first requested one count as done
                        for i in range(first):
                            done.add('step%d' % (i + 1))
            continue
        items = _items(name, detail)
        if not items:
            continue
        if ev == 'START':
            first = min(ORDER.index(i) for i in items)
            for later in ORDER[first:]:
                done.discard(later)
            open_phase = (name, detail)
        elif ev == 'DONE':
            done.update(items)
            open_phase = None
            last_close = (ev, name, detail)
        elif ev in ('FAIL', 'STOP'):
            open_phase = None
            last_close = (ev, name, detail)
    return done, last_close, open_phase, engine


def plan(cfg, entries=None, force=False):
    """Decide the next run. Returns dict: action (nothing|recon|axis+recon|post|refuse|none),
    steps, reason, engine, first (first item not done)."""
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    entries = read(work) if entries is None else entries
    if not any(n == 'recon' for _, _, n, _ in entries):
        return {'action': 'none', 'steps': None, 'engine': 'easymode', 'first': None,
                'reason': 'no easiermode recon run is recorded in %s: start one with easiermode recon' % JOURNAL}
    done, last_close, open_phase, engine = state(entries)
    ma_on = str((cfg.get('missalignment') or {}).get('mode', 'off')).strip().lower() not in ('off', 'false', 'none', '')
    axis_on = str((cfg.get('recon') or {}).get('fix_axis180', True)).strip().lower() in ('true', 'yes', 'on', '1')
    needed = [i for i in ORDER if (i != 'ma' or ma_on) and (i != 'axis' or axis_on)]
    todo = [i for i in needed if i not in done]
    res = {'engine': engine, 'first': todo[0] if todo else None}
    if not force and open_phase is None and last_close and last_close[0] == 'FAIL':
        res.update(action='refuse', steps=None,
                   reason='the last run FAILED in %s (%s): that is an error, not a time limit. Read the log, fix '
                          'the cause, then run easiermode resume --force' % (last_close[1], last_close[2]))
        return res
    if not todo:
        res.update(action='nothing', steps=None, reason='everything is done (%s)' % ', '.join(needed))
        return res
    first = todo[0]
    if first.startswith('step') and int(first[4:]) <= 4:
        k = int(first[4:])
        res.update(action='recon', steps='0' * (k - 1) + '1' * (9 - k),
                   reason='%s is not finished: run from step %d (finished movies and alignments are reused)'
                          % (first, k))
    elif first == 'axis':
        res.update(action='axis+recon', steps='00001111',
                   reason='the 180-degree axis check after AreTomo3 is not finished: run it, then steps 5-8')
    elif first == 'step5':
        res.update(action='recon', steps='00001111', reason='step 5 (import alignments) is not finished: steps 5-8')
    elif first == 'ma':
        res.update(action='recon', steps='00000111',
                   reason='MissAlignment is not finished: steps 6-8 (MissAlignment resumes after its last '
                          'finished iteration; step 5 is not run again)')
    elif first in ('step6', 'step7', 'step8'):
        res.update(action='recon', steps='00000111', reason='%s is not finished: steps 6-8 again (short)' % first)
    else:
        res.update(action='post', steps=None, reason='tomograms are done; validate/denoise/segment is not finished')
    return res


def run_resume(cfg, apply=False, force=False, show=12):
    """easiermode resume: read the journal, say where the last run stopped, and continue from there."""
    from .common import Log
    log = Log()
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    log.header('resume', 'APPLY' if apply else 'DRY-RUN', config=cfg.get('_path', '?'), work=work)
    entries = read(work)
    log('')
    log('Progress journal %s (last %d of %d lines):' % (JOURNAL, min(show, len(entries)), len(entries)))
    for t, ev, name, detail in entries[-show:]:
        log('    %s  %-5s  %-7s  %s' % (t, ev, name, detail))
    if not entries:
        log('    (empty)')
    p = plan(cfg, entries)
    if p['action'] == 'refuse' and force:
        log('')
        log('--force: the earlier failure is ignored (you fixed its cause)')
        p = plan(cfg, entries, force=True)
    log('')
    log('Decision: %s' % p['reason'])
    if p['action'] in ('none', 'refuse'):
        log('RESULT: nothing was run.')
        return 1
    if p['action'] == 'nothing':
        log('RESULT: nothing to do.')
        return 0
    if p['action'] == 'post':
        cmd = 'easiermode post --config %s --apply' % cfg.get('_path', '<easiermode.yaml>')
    elif p['action'] == 'axis+recon':
        cmd = ('easiermode axis --config <cfg> --apply, then easiermode recon --config <cfg> --steps %s --apply'
               ).replace('<cfg>', cfg.get('_path', '<easiermode.yaml>')) % p['steps']
    else:
        cmd = 'easiermode recon --config %s --steps %s --engine %s --apply' % (
            cfg.get('_path', '<easiermode.yaml>'), p['steps'], p['engine'])
    log('Next     : %s' % cmd)
    if not apply:
        log('RESULT: dry-run. Nothing was run. Now you can run the same command with --apply to continue.')
        return 0
    log('')
    from .recon import run_recon
    if p['action'] == 'post':
        from .post import run_post
        return run_post(cfg, apply=True)
    if p['action'] == 'axis+recon':
        from .axis import auto_fix
        stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        axis = float((cfg.get('acquisition') or {}).get('tilt_axis'))
        rc = phase(work, 'axis', lambda: auto_fix(work, axis, 2.0, stamp, print) or 0)
        if rc:
            return rc
    return run_recon(cfg, apply=True, steps=p['steps'], engine=p['engine'])


# ---- easiermode run again: what changed since the last finished run? ------------------------------------------
# Each group: config values -> what has to run again when one of them changed (tested 2026-12-15):
#   full : everything from step 1 (pixel size, dose, gain, tilt axis, WarpTools/AreTomo options)
#   ma   : missalignment.mode -> steps 5-8 (step 5 re-imports the AreTomo3 alignment; MissAlignment starts fresh)
#   tomo : thickness, tomogram pixel -> step 8 only (WarpTools takes the size at reconstruction)
#   post : denoise / segment -> easiermode post (denoise goes to a new <out>_2 folder, see post.fresh_output)
_NOT_FULL = {('acquisition', 'thickness'), ('recon', 'tomo_apix')}
# settings added later: a snapshot written before them counts as having the default
_LATER_DEFAULTS = {'recon.aretomo_axis': 'fixed', 'acquisition.defects': 'auto', 'recon.m_grid': '1x1x20',
                   'recon.c_grid': '2x2x1', 'recon.defocus_max': 8, 'recon.min_intensity': 0.3, 'recon.pretilt': 0}
# (recon.defocus_min and recon.ctf_res: null by default, the same as missing)
# 'full' values that do not change the motion correction (step 1): changing only these redoes steps 2-8
_FROM_IMPORT = {'acquisition.tilt_axis', 'recon.aretomo_axis', 'recon.pretilt', 'recon.tilt_cor', 'recon.aretomo_atbin',
                'recon.min_intensity', 'recon.fix_axis180'}


def snapshot_values(cfg):
    acq, rec = dict(cfg.get('acquisition') or {}), dict(cfg.get('recon') or {})
    full = {'acquisition.' + k: v for k, v in acq.items() if ('acquisition', k) not in _NOT_FULL}
    full.update({'recon.' + k: v for k, v in rec.items() if ('recon', k) not in _NOT_FULL})
    pick = lambda sec, keys: {k: (cfg.get(sec) or {}).get(k) for k in keys}
    return {'full': full,
            'ma': {'mode': str((cfg.get('missalignment') or {}).get('mode', 'off'))},
            'tomo': {'thickness': acq.get('thickness'), 'tomo_apix': rec.get('tomo_apix')},
            'post': {'denoise': pick('denoise', ('enabled', 'method', 'tta', 'cryocare_train', 'icecream_train', 'icecream_iterations', 'icecream_crop', 'cryocare_full',
                                                 'destripe_first')),
                     'segment': pick('segment', ('enabled', 'features', 'input', 'tta'))}}


def _jsonable(v):
    return json.loads(json.dumps(v, default=str))


def write_snapshot(work, cfg, groups=('full', 'ma', 'tomo', 'post')):
    """After a finished recon (all groups; without 'post' when --denoise/--segment overrode the config) or a
    finished post (groups=('post',))."""
    path = os.path.join(work, SNAPSHOT)
    snap = read_snapshot(work) or {}
    new = snapshot_values(cfg)
    snap.update({g: new[g] for g in groups})
    snap['written'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with open(path, 'w') as fh:
        json.dump(_jsonable(snap), fh, indent=1, sort_keys=True)


def read_snapshot(work):
    try:
        with open(os.path.join(work, SNAPSHOT)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _changes(old, new):
    """Names of the values that differ between two snapshot groups."""
    keys = sorted(set(old) | set(new))
    out = []
    for k in keys:
        a, b = old.get(k), new.get(k)
        if isinstance(a, dict) or isinstance(b, dict):
            out += ['%s.%s' % (k, x) for x in _changes(a or {}, b or {})]
        elif a != b:
            out.append(k)
    return out


def rerun_plan(cfg):
    """easiermode run on a project that has run before: what to do now. Returns dict: action (recon|axis+recon|
    post|nothing), steps, force_align, reason."""
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    entries = read(work)
    if not any(n == 'recon' for _, _, n, _ in entries):
        return {'action': 'recon', 'steps': '11111111', 'force_align': False, 'reason': 'first reconstruction'}
    old = read_snapshot(work)
    as_run = cfg
    if old is not None:      # judge 'unfinished' with the MissAlignment mode of the last run, not a new one
        as_run = dict(cfg, missalignment=dict(cfg.get('missalignment') or {}, mode=(old.get('ma') or {}).get('mode',
                                                                                                          'off')))
    # Did the last recon finish (DONE)? Then the settings decide, not the journal: phases a short run adds after
    # it (e.g. MissAlignment results copied in again before step 8) must not make earlier steps look unfinished.
    rec = [(i, ev) for i, (_, ev, n, _) in enumerate(entries) if n == 'recon']
    last_i, last_ev = rec[-1]
    finished = last_ev == 'DONE'
    if finished and old is not None:
        posts = [ev for _, ev, n, _ in entries[last_i + 1:] if n == 'post']
        if posts and posts[-1] != 'DONE':
            return {'action': 'post', 'steps': None, 'force_align': False,
                    'reason': 'the last denoise/segment run did not finish: denoise/segment again'}
        p = {'action': 'nothing'}
    else:
        p = plan(as_run, entries, force=True)
    if p['action'] not in ('nothing', 'none'):
        p['force_align'] = False
        p['reason'] = 'the last run did not finish: ' + p['reason']
        return p
    if old is None:
        return {'action': 'nothing', 'steps': None, 'force_align': False,
                'reason': 'everything is done (no record of the settings it used, %s: made before this feature; '
                          'to redo a part, use easiermode recon --steps)' % SNAPSHOT}
    new = _jsonable(snapshot_values(cfg))
    of, nf = old.setdefault('full', {}), new.setdefault('full', {})
    if of.get('acquisition.defects') is None and str(nf.get('acquisition.defects', '')).lower() in ('auto', 'none'):
        of['acquisition.defects'] = nf['acquisition.defects']   # made before defect maps: no map was used either way
    for snap in (old, new):
        full = snap.setdefault('full', {})
        for k, v in _LATER_DEFAULTS.items():
            if full.get(k) is None:
                full[k] = v
    ch = {g: _changes(old.get(g) or {}, new[g]) for g in ('full', 'ma', 'tomo', 'post')}
    if ch['full'] and set(ch['full']) <= _FROM_IMPORT:
        return {'action': 'recon', 'steps': '01111111', 'force_align': True,
                'reason': 'changed since the last run: %s -> steps 2-8 again with a new alignment (the motion '
                          'correction is kept)' % ', '.join(ch['full'])}
    if ch['full']:
        return {'action': 'recon', 'steps': '11111111', 'force_align': True,
                'reason': 'changed since the last run: %s -> everything again (finished movies are redone too)'
                          % ', '.join(ch['full'])}
    if ch['ma']:
        return {'action': 'recon', 'steps': '00001111', 'force_align': False,
                'reason': 'MissAlignment changed (%s -> %s) -> steps 5-8 again (import, MissAlignment, CTF, '
                          'handedness, tomograms), then denoise/segment' % (old['ma'].get('mode'), new['ma']['mode'])}
    if ch['tomo']:
        return {'action': 'recon', 'steps': '00000001', 'force_align': False,
                'reason': 'changed: %s -> step 8 (tomograms) again, then denoise/segment' % ', '.join(ch['tomo'])}
    if ch['post']:
        return {'action': 'post', 'steps': None, 'force_align': False,
                'reason': 'changed: %s -> denoise/segment again' % ', '.join(ch['post'])}
    return {'action': 'nothing', 'steps': None, 'force_align': False,
            'reason': 'everything is done and no setting changed since the last run'}
