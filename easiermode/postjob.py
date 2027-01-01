# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The post job: what the last `easiermode post` / `destripe` / `level` run(s) on a finished project do, and how far
they are. Shown alone in the Post tab's progress card (`easiermode status --post-job`), apart from the stages of
the whole project.

<work>/easiermode_post_job.json holds one job: the commands planned (the Post tab runs several one after the other
and writes them first, with an id it passes to each command in EASIERMODE_POST_JOB) and, for each command that
started, its settings (what it reads and writes; command-line choices such as --segment-input included, which
easiermode.yaml does not have), process, start and end. A command started without that id (by hand) begins a new
job of its own. Progress is counted from the output folders at the time of asking (listings only).

A running command writes a heartbeat ('beat') into its step every BEAT_S seconds. On the same computer the
process id says whether it still runs; for a command on another computer (a Slurm node) a heartbeat older than
LOST_S means it is gone (killed by Slurm or out of memory, node down), so the card does not say running forever.
With each heartbeat it also notes the newest time any log was written ('active': the run's own easiermode_*.log,
which gets the tools' live output, and the tool logs in LOG_DIRS; one listing of those few folders per heartbeat).
A process that still runs but has written nothing for STALL_S is shown as running with a warning: it may hang
(seen 2026-12-31: IceCream prediction alive for hours with empty logs).
"""

import json
import os
import socket
import threading
import time

JOB_FILE = 'easiermode_post_job.json'
ENV = 'EASIERMODE_POST_JOB'
KINDS = ('post', 'destripe', 'level')
BEAT_S = 60          # heartbeat of a running command
LOST_S = 5 * 60      # no heartbeat for this long: the command on another computer is gone
try:                 # running, but no log written for this long: maybe stuck (EASIERMODE_STALL_MIN minutes)
    STALL_S = max(1.0, float(os.environ.get('EASIERMODE_STALL_MIN') or 30)) * 60
except ValueError:
    STALL_S = 30 * 60
LOG_DIRS = ('', 'cryocare', 'icecream', 'icecream_cc')     # folders (in the work folder) with the logs of a run
_beats = {}          # step number -> threading.Event that stops its heartbeat


def _path(work):
    return os.path.join(work, JOB_FILE)


def read(work):
    """The job (dict) or None."""
    try:
        with open(_path(work)) as fh:
            job = json.load(fh)
        return job if isinstance(job, dict) and isinstance(job.get('steps'), list) else None
    except (OSError, ValueError):
        return None


def _write(work, job):
    """Atomic write. Never raises (a full disk must not stop the run)."""
    p = _path(work)
    try:
        with open(p + '.part', 'w') as fh:
            json.dump(job, fh, default=str, indent=1)
        os.replace(p + '.part', p)
    except (OSError, TypeError, ValueError):
        pass


def kind_of(command):
    """'easiermode destripe --config ...' -> 'destripe' (None for other commands)."""
    words = command.split()
    return words[1] if len(words) > 1 and words[0] == 'easiermode' and words[1] in KINDS else None


def plan(work, commands):
    """A new job with these commands (Post tab, before it runs them with --apply). Returns its id."""
    job_id = '%.6f' % time.time()
    _write(work, {'id': job_id, 'started': time.time(), 'planned': [kind_of(c) or '?' for c in commands],
                  'steps': []})
    return job_id


def begin(work, kind, info):
    """A command of the job starts (on --apply). Returns the step number, for end()."""
    job = read(work)
    job_id = os.environ.get(ENV, '')
    if not job or not job_id or job.get('id') != job_id:
        job = {'id': job_id or '%.6f' % time.time(), 'started': time.time(), 'planned': [kind], 'steps': []}
    job['steps'].append({'kind': kind, 'info': info, 'started': time.time(), 'ended': None, 'code': None,
                         'pid': os.getpid(), 'host': socket.gethostname()})
    _write(work, job)
    i = len(job['steps']) - 1
    ev = _beats[i] = threading.Event()
    threading.Thread(target=_beat, args=(work, i, ev), daemon=True).start()
    return i


def last_log_time(work):
    """Newest modification time of the .log files in LOG_DIRS (0 if none). Never raises."""
    t = 0.0
    for d in LOG_DIRS:
        try:
            with os.scandir(os.path.join(work, d)) as it:
                for e in it:
                    if e.name.endswith('.log'):
                        try:
                            t = max(t, e.stat().st_mtime)
                        except OSError:
                            pass
        except OSError:
            pass
    return t


def _beat(work, i, ev):
    """Every BEAT_S seconds until ev is set: the step's 'beat' = now and 'active' = newest log time (only while it
    is this process's step)."""
    while not ev.wait(BEAT_S):
        active = last_log_time(work)
        job = read(work)
        if not job or not 0 <= i < len(job['steps']):
            return
        s = job['steps'][i]
        if s.get('pid') != os.getpid() or s.get('ended') is not None or ev.is_set():
            return
        s['beat'] = time.time()
        if active:
            s['active'] = active
        _write(work, job)


def quiet_min(step, now=None):
    """Minutes since the running step last wrote a log (counted from its start before the first heartbeat), or
    None while that is under STALL_S."""
    last = max(float(step.get('active') or 0), float(step.get('started') or 0))
    q = (now or time.time()) - last
    return int(q // 60) if last and q >= STALL_S else None


def end(work, i, code):
    """The command of step i ended with this exit code."""
    ev = _beats.pop(i, None)
    if ev:
        ev.set()
    job = read(work)
    if job and 0 <= i < len(job['steps']) and job['steps'][i].get('pid') == os.getpid():
        job['steps'][i].update(ended=time.time(), code=code)
        _write(work, job)


def alive(step):
    """True while the step's process runs (on another computer: while its heartbeat is recent)."""
    if step.get('ended') is not None:
        return False
    if step.get('host') != socket.gethostname():
        return time.time() - float(step.get('beat') or step.get('started') or 0) < LOST_S
    try:
        os.kill(int(step.get('pid')), 0)
    except (OSError, TypeError, ValueError):
        return False
    return True


def running_post(work):
    """The settings ('info') of the `easiermode post` that runs now, or None."""
    job = read(work)
    for s in (job or {}).get('steps', [])[::-1]:
        if s.get('kind') == 'post' and alive(s):
            return s.get('info')
    return None


def _count_rows(work, step):
    """(label, state, detail) of a destripe / level step: tomograms written against those it reads."""
    from .status import _progress, _state
    info = step.get('info') or {}
    src, out = info.get('src', '?'), info.get('out', '?')
    name = 'raw' if src.rstrip('/') == 'warp_tiltseries/reconstruction' else src       # short label
    try:
        if step['kind'] == 'destripe':
            from .destripe import todo
            left, names = todo(work, src, out, info.get('patterns') or ['*.mrc'])
        else:
            from .level import todo
            left, names = todo(work, src, out, info.get('patterns') or ['*.mrc'], info.get('ts'),
                               bool(info.get('both')))
    except Exception as e:
        return [('%s (%s)' % (step['kind'], name), 'unknown', 'could not count: %s' % e)]
    k, n = len(names) - len(left), len(names)
    return [('%s (%s)' % (step['kind'], name), _state(k, n), 'tomograms %s -> %s/' % (_progress(k, n), out))]


def rows(cfg, work):
    """(job or None, [(label, state, detail)]): the stages of the job, in the order they run. States: done,
    partial, running, not started, failed, stopped, not run (planned, but the job ended before it)."""
    from .status import post_stages
    job = read(work)
    if not job:
        return None, []
    out = []
    steps = job['steps']
    for i, s in enumerate(steps):
        if s.get('kind') == 'post':
            r = [x for x in post_stages(cfg, work, run=s.get('info') or {}) if x[1] != 'skipped']
        else:
            r = _count_rows(work, s)
        live = alive(s)
        code = s.get('code')
        first = True                         # only the first stage not done is where the command is (or stopped)
        for label, state, detail in r:
            if state != 'done' and first:
                first = False
                if live:
                    state = 'running'
                    q = quiet_min(s)
                    if q is not None:
                        detail = '%s (no new log output for %d min: maybe stuck; look at its log, Stop and run ' \
                                 'it again if nothing moves)' % (detail, q)
                elif code not in (None, 0):
                    state = 'stopped' if code in (130, 143) else 'failed'
                    detail = '%s (exit code %s)' % (detail, code)
                elif code is None:
                    state = 'stopped'
                    if s.get('host') != socket.gethostname():
                        last = float(s.get('beat') or s.get('started') or 0)
                        detail = '%s (no sign of it on %s for %d min: killed or out of memory?)' % (
                            detail, s.get('host'), (time.time() - last) // 60)
                    else:
                        detail = '%s (the process is gone)' % detail
            out.append((label, state, detail))
    last = steps[-1] if steps else None
    over = last is not None and not alive(last) and last.get('code') != 0     # the job stopped before these
    for kind in job.get('planned', [])[len(steps):]:
        out.append((kind, 'not run', 'the step before it did not finish') if over
                   else (kind, 'not started', 'waits for the steps before it'))
    return job, out
