# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode status - which pipeline stages are done / partial / not started.

Light work: reads the link report, lists a handful of folders one level deep (plus one listing per
tilt-series folder under warp_tiltseries/tiltstack) and reads the *.log files in the work folder
(top level only). Never rescans the raw data.

Printed per stage: state, done/total and percent. Then the newest log file with its last line and
how old it is, and counts of known failure messages in all logs:
  'AreTomo failed'     - easymode AreTomo3 thread failed for a tilt series (must be 0,
                         otherwise ts_import_alignments may silently import OLD alignments)
  'error running'      - a WarpTools/AreTomo command run by easymode returned an error
  'Failed to process'  - WarpTools could not process a movie (one bad tilt is harmless)
"""

import os
import re
import time

from .common import Log
from .link import FRAMES_DIR, MDOC_DIR, read_report
from .tools import check_tools

FAILURE_PATTERNS = ('AreTomo failed', 'error running', 'Failed to process')
ANSI_RE = re.compile(r'\x1b\[[0-9;]*[A-Za-z]')
CHUNK = 4 * 1024 * 1024


ACTIVE_S = 20 * 60          # a denoise log written in the last 20 min: that step is running now
TQDM_RE = re.compile(r'(\d+)/(\d+) \[([0-9:]+)<([0-9:]+)')
EPOCH_RE = re.compile(r'Epoch (\d+)/(\d+)')


def _tail_text(path, max_bytes):
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as fh:
            fh.seek(max(0, size - max_bytes))
            return fh.read().decode('utf-8', errors='replace').replace('\r', '\n')
    except OSError:
        return ''


def denoise_steps(method):
    """[(log glob in the work folder, what it does, how to read its progress)] of a trained denoise method, in
    the order they run. how: 'epoch' (keras Epoch k/n), 'tqdm' (k/n [time<left]), 'files:<folder>' (tomograms
    written so far into that temporary folder) or ''."""
    steps = []
    if method in ('cryocare', 'cryocare_icecream', 'cryocare_iso'):
        steps += [('cryocare/extract.log', 'cryoCARE: preparing training data', ''),
                  ('cryocare/train.log', 'cryoCARE training', 'epoch'),
                  ('cryocare/predict.log', 'cryoCARE denoising', 'files:cryocare/predict_tmp')]
    if method == 'cryocare_icecream':
        steps += [('cryocare/predict_even.log', 'cryoCARE on the even halves', 'files:cryocare/halves_tmp'),
                  ('cryocare/predict_odd.log', 'cryoCARE on the odd halves', 'files:cryocare/halves_tmp')]
    if method in ('icecream', 'cryocare_icecream'):
        d = 'icecream' if method == 'icecream' else 'icecream_cc'
        steps += [(d + '/train.log', 'IceCream training', 'tqdm'),
                  (d + '/predict_gpu*.log', 'IceCream denoising', 'files:%s/predict_tmp' % d)]
    return steps


def denoise_now(work, method, total, now=None):
    """What a trained denoise method (cryocare, icecream, cryocare_icecream) is doing now, from the newest of its
    logs: (text, percent or None), or ('', None) when none was written in the last ACTIVE_S seconds. Reads only
    the tail of one log and lists at most one folder."""
    import glob
    now = time.time() if now is None else now
    steps = denoise_steps(method)
    best = None
    for i, (pat, what, how) in enumerate(steps):
        for f in glob.glob(os.path.join(work, pat)):
            try:
                t = os.path.getmtime(f)
            except OSError:
                continue
            if best is None or t > best[0]:
                best = (t, i, f)
    if best is None or now - best[0] > ACTIVE_S:
        return '', None
    _, i, f = best
    _, what, how = steps[i]
    step = 'step %d of %d' % (i + 1, len(steps))
    if how == 'tqdm':
        m = TQDM_RE.findall(_tail_text(f, 4096))
        if m:
            k, n, _, left = m[-1]
            k, n = int(k), int(n)
            pc = int(100.0 * k / n) if n else None
            return '%s %d/%d (%d%%), about %s left (%s)' % (what, k, n, pc, left, step), pc
    elif how == 'epoch':
        m = EPOCH_RE.findall(_tail_text(f, 262144))
        if m:
            k, n = int(m[-1][0]), int(m[-1][1])
            pc = int(100.0 * (k - 1) / n) if n else None
            return '%s: epoch %d/%d (%d%%) (%s)' % (what, k, n, pc, step), pc
    elif how.startswith('files:'):
        k = len([x for x in (_ls(os.path.join(work, how[6:])) or []) if x.endswith('.mrc')])
        if total:
            pc = int(100.0 * min(k, total) / total)
            return '%s: %d/%d tomograms (%d%%) (%s)' % (what, k, total, pc, step), pc
    return '%s (%s)' % (what, step), None


def _ls(path):
    try:
        return os.listdir(path)
    except OSError:
        return None


def _state(n, total):
    if total is None or total == 0:
        return 'unknown' if n else 'not started'
    if n == 0:
        return 'not started'
    if n >= total:
        return 'done'
    return 'partial'


def _progress(n, total):
    if not total:
        return '%d' % n
    return '%d/%d (%3.0f%%)' % (n, total, 100.0 * min(n, total) / total)


def last_line(path, max_bytes=65536):
    """Last non-empty line of a text file (reads only the tail; ANSI colour codes and \\r removed)."""
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as fh:
            fh.seek(max(0, size - max_bytes))
            tail = fh.read().decode('utf-8', errors='replace')
    except OSError:
        return ''
    # progress bars rewrite one line with \r; keep the last piece
    lines = [ANSI_RE.sub('', l.split('\r')[-1]).strip() for l in tail.split('\n')]
    lines = [l for l in lines if l]
    return lines[-1] if lines else ''


def count_patterns(path, patterns=FAILURE_PATTERNS):
    """Occurrences of each pattern in a file, read in large blocks."""
    counts = dict.fromkeys(patterns, 0)
    keep = max(len(p) for p in patterns) - 1
    prev = b''
    pats = [(p, p.encode()) for p in patterns]
    try:
        with open(path, 'rb') as fh:
            while True:
                block = fh.read(CHUNK)
                if not block:
                    break
                data = prev + block
                for p, pb in pats:
                    # count matches that end inside the new block only (no double counting)
                    start = 0
                    while True:
                        i = data.find(pb, start)
                        if i < 0:
                            break
                        if i + len(pb) > len(prev):
                            counts[p] += 1
                        start = i + 1
                prev = data[-keep:] if keep else b''
    except OSError:
        pass
    # easiermode recon 0.1.0 printed its own summary as '    AreTomo failed     0'; those lines are not failures
    summary = re.compile(r'^\s+(%s)\s+\d+\s*$' % '|'.join(re.escape(p) for p in patterns), re.M)
    try:
        with open(path, 'rb') as fh:
            for m in summary.finditer(fh.read().decode('utf-8', errors='replace')):
                counts[m.group(1)] -= 1
    except OSError:
        pass
    return counts


def _age(seconds):
    if seconds < 90:
        return '%d s ago' % seconds
    if seconds < 5400:
        return '%d min ago' % (seconds // 60)
    if seconds < 172800:
        return '%.1f h ago' % (seconds / 3600)
    return '%.1f days ago' % (seconds / 86400)


def best_tomograms(work, n=5):
    """The n best tilt series from <work>/validation/validation.csv: no flags, sorted by tilt-series CTF
    resolution, then by frame motion. Returns (rows, number of rows read) or (None, 0) without a report."""
    import csv
    path = os.path.join(work, 'validation', 'validation.csv')
    try:
        with open(path) as fh:
            rows = list(csv.DictReader(fh))
    except OSError:
        return None, 0

    def num(r, k):
        try:
            return float(r.get(k) or 'inf')
        except ValueError:
            return float('inf')
    good = [r for r in rows if not (r.get('flags') or '').strip() and num(r, 'ts_ctf_res') < float('inf')]
    good.sort(key=lambda r: (num(r, 'ts_ctf_res'), num(r, 'motion_med')))
    return good[:n], len(rows)


def missalignment_stage(cfg, work):
    """Stage row for MissAlignment (between steps 5 and 6): finished iterations of <work>/missalignment/
    and the tilt series done in the running one. One listing per iteration folder."""
    from .missalign import MA_DIR, ma_settings, ts_names
    try:
        m = ma_settings(cfg)
    except Exception as e:
        return ('MissAlignment', 'unknown', 'settings: %s' % e)
    if m['mode'] == 'off':
        return ('MissAlignment', 'skipped', 'off (missalignment.mode)')
    names = ts_names(work)
    madir = os.path.join(work, MA_DIR)
    if not names or not os.path.isdir(madir):
        return ('MissAlignment', 'not started', '%s, %d iterations -> %s/' % (m['mode'], m['n_iter'], MA_DIR))
    done, in_next = 0, 0
    for n in range(1, m['n_iter'] + 1):
        have = set(x[:-4] for x in (_ls(os.path.join(madir, 'iter%d' % n)) or []) if x.endswith('.xml'))
        k = sum(1 for t in names if t in have)
        if k < len(names):
            in_next = k
            break
        done = n
    frac = (done + (float(in_next) / len(names) if done < m['n_iter'] else 0)) / m['n_iter']
    state = 'done' if done >= m['n_iter'] else 'partial' if done or in_next else 'not started'
    detail = '%s: iterations %d/%d (%3.0f%%)' % (m['mode'], done, m['n_iter'], 100 * frac)
    if done < m['n_iter'] and (done or in_next):
        detail += ', iteration %d: TS %d/%d' % (done + 1, in_next, len(names))
    return ('MissAlignment', state, detail + ' -> %s/' % MA_DIR)


def post_stages(cfg, work, n_expected=None, run=None):
    """Stage rows for denoise and segment (easiermode post): files in their output folders against the
    tomograms they will use (before any tomogram exists: n_expected, the tilt series). Skipped when off.
    While an `easiermode post` run goes on: the settings of that run (its command-line choices, e.g. the Post
    tab's --segment-input, are not in easiermode.yaml; run: the settings of a post run, see postjob.py)."""
    from .post import _count, post_settings
    from .postjob import running_post
    if run is None:
        run = running_post(work)
    kw = {}
    if run:
        cfg = dict(cfg, denoise=run.get('denoise') or {}, segment=run.get('segment') or {})
        kw = dict((k, v) for k, v in (run.get('args') or {}).items() if k in ('denoise', 'segment', 'method', 'ts'))
    try:
        p = post_settings(cfg, **kw)
    except Exception as e:
        return [('denoise / segment', 'unknown', 'settings: %s' % e)]
    n = _count(work, p['raw_dir'], p['patterns']) or n_expected or 0
    rows = []
    d, g = p['denoise'], p['segment']
    if d['enabled']:
        for i, m in enumerate(d['methods']):           # several methods: one row each, in the order they run
            dm = d if i == 0 and len(d['methods']) == 1 else post_settings(cfg, **dict(kw, method=m))['denoise']
            k = len([x for x in (_ls(os.path.join(work, dm['output'])) or []) if x.endswith('.mrc')])
            state = _state(k, n)
            detail = 'tomograms %s -> %s/%s' % (_progress(k, n), dm['output'], '' if len(d['methods']) == 1 else
                                                ' (method %d of %d)' % (i + 1, len(d['methods'])))
            if state != 'done' and m in ('cryocare', 'icecream', 'cryocare_icecream', 'cryocare_iso'):
                now, pc = denoise_now(work, m, n)
                if now:                                  # training or halves: no tomogram yet, but running
                    state = 'running'
                    detail = 'now: %s; %s' % (now, detail)
            rows.append(('denoise (%s)' % m, state, detail))
    else:
        rows.append(('denoise', 'skipped', 'off (denoise.enabled)'))
    if g['enabled']:
        total = n * len(g['features'])
        k = len([x for x in (_ls(os.path.join(work, g['output'])) or []) if x.endswith('.mrc')])
        rows.append(('segment (%s)' % ', '.join(g['features']), _state(k, total),
                     'files %s -> %s/' % (_progress(k, total), g['output'])))
    else:
        rows.append(('segment', 'skipped', 'off (segment.enabled)'))
    return rows


def run_post_job(cfg):
    """easiermode status --post-job: only the stages of the last post job (postjob.py), in the same table."""
    from . import postjob
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    log = Log()
    log.header('status', None, config=cfg.get('_path', '?'), work=work)
    job, rows = postjob.rows(cfg, work)
    log('')
    if not job:
        log('No post job in this folder yet (easiermode post / destripe / level with --apply start one).')
        return 0
    log('Stages   (post job started %s)' % time.strftime('%Y-%m-%d %H:%M', time.localtime(float(job['started']))))
    for label, state, detail in rows:
        log('    %-34s %-12s %s' % (label if len(label) < 34 else label + ' ', state, detail))   # 2+ spaces: the GUI splits there
    log('')
    return 0


def run_status(cfg, tools=False, show=10):
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    log = Log()
    log.header('status', None, config=cfg.get('_path', '?'), work=work)

    rows = read_report(work)
    stages = []
    if rows is None:
        stages.append(('link (raw_frames + mdoc_clean)', 'not started', 'no easiermode_link_report.csv'))
        n_ts = n_movies = None
    else:
        used = [r for r in rows if r['status'] != 'SKIPPED']
        n_ts = len(used)
        n_movies = sum(int(r['frames_referenced']) for r in used)
        n_links = len(_ls(os.path.join(work, FRAMES_DIR)) or [])
        n_mdocs = len(_ls(os.path.join(work, MDOC_DIR)) or [])
        ok = n_links >= n_movies and n_mdocs == n_ts
        stages.append(('link (raw_frames + mdoc_clean)', 'done' if ok else 'partial',
                       '%d TS, links %s, mdocs %d' % (n_ts, _progress(n_links, n_movies), n_mdocs)))

    # Warp writes all movie XMLs at the start; the motion-corrected average appears when a movie is done
    fs = _ls(os.path.join(work, 'warp_frameseries', 'average')) or []
    n_fs = sum(1 for n in fs if n.endswith('.mrc'))
    stages.append(('1 motion + CTF (frame series)', _state(n_fs, n_movies), 'movies ' + _progress(n_fs, n_movies)))

    tomostar = _ls(os.path.join(work, 'tomostar')) or []
    n_star = sum(1 for n in tomostar if n.endswith('.tomostar'))
    stages.append(('2 ts_import (tomostar)', _state(n_star, n_ts), 'TS ' + _progress(n_star, n_ts)))

    ts_dir = os.path.join(work, 'warp_tiltseries')
    stack_root = os.path.join(ts_dir, 'tiltstack')
    n_st = n_aln = n_no_aln = 0
    locks = []
    for d in sorted(_ls(stack_root) or []):
        entries = _ls(os.path.join(stack_root, d))
        if entries is None:
            continue
        has_st = any(e.endswith('.st') for e in entries)
        has_aln = any(e.endswith('.aln') for e in entries)
        n_st += has_st
        n_aln += has_aln
        n_no_aln += has_st and not has_aln
        # easymode leaves .lock after a successful run too; only a lock without a result is suspicious
        if '.lock' in entries and not has_aln and not any(e.endswith('_Vol.mrc') for e in entries):
            locks.append(d)
    stages.append(('3 ts_stack (.st)', _state(n_st, n_ts), 'TS ' + _progress(n_st, n_ts)))
    stages.append(('4 AreTomo3 alignment (.aln)', _state(n_aln, n_ts), 'TS ' + _progress(n_aln, n_ts)))

    al = _ls(os.path.join(ts_dir, 'alignments')) or []
    stages.append(('5 alignments imported', _state(len(al), n_ts), 'TS ' + _progress(len(al), n_ts)))

    stages.append(missalignment_stage(cfg, work))

    rec = _ls(os.path.join(ts_dir, 'reconstruction')) or []
    n_rec = sum(1 for n in rec if n.endswith('Apx.mrc'))
    stages.append(('8 reconstruction', _state(n_rec, n_ts), 'tomograms ' + _progress(n_rec, n_ts)))
    stages.extend(post_stages(cfg, work, n_ts))

    from .recon import LOCK_NAME, read_lock
    lock = read_lock(work)
    if lock:
        alive = True
        if lock[1] == os.uname().nodename:
            try:
                os.kill(lock[0], 0)
            except OSError:
                alive = False
        stages.insert(0, ('easiermode recon', 'RUNNING' if alive else 'stopped?',
                          'pid %d on %s since %s%s' % (lock[0], lock[1], lock[2],
                                                       '' if alive else ' (process gone; remove %s)' % LOCK_NAME)))

    ma_mode = (cfg.get('missalignment') or {}).get('mode', 'off')
    log('')
    log('Stages   (MissAlignment mode: %s%s)' % (ma_mode, ' - skipped' if ma_mode == 'off' else ''))
    for label, state, detail in stages:
        log('    %-34s %-12s %s' % (label if len(label) < 34 else label + ' ', state, detail))   # 2+ spaces: the GUI splits there

    # ---- progress journal (where a run stopped) --------------------------------------------------
    from . import progress
    entries = progress.read(work)
    if entries:
        log('')
        log('Progress journal (%s, last %d of %d lines):' % (progress.JOURNAL, min(6, len(entries)), len(entries)))
        for t_, ev, name, detail in entries[-6:]:
            log('    %s  %-5s  %-7s  %s' % (t_, ev, name, detail))
        p = progress.plan(cfg, entries)
        if lock:
            log('    -> a recon may still be running (lock file, see the first stage line); if its job ended, '
                'continue with: easiermode resume --config %s --apply' % cfg.get('_path', '<easiermode.yaml>'))
        else:
            log('    -> %s' % p['reason'])
        if not lock and p['action'] not in ('nothing', 'none'):
            log('    -> continue with: easiermode resume --config %s --apply%s'
                % (cfg.get('_path', '<easiermode.yaml>'), '   (after fixing the cause: add --force)'
                   if p['action'] == 'refuse' else ''))

    # ---- best tomograms (from the validation report) ------------------------------------------
    best, n_rows = best_tomograms(work)
    if best:
        log('')
        log('Best tomograms (validation report: no flags; best tilt-series CTF first, then least motion):')
        log('    %-16s %8s %8s %7s %9s %8s' % ('tilt series', 'TS CTF', '0deg CTF', 'tilts', 'motion A', 'thick A'))
        for r in best:
            log('    %-16s %8s %8s %7s %9s %8s' % (r['tilt_series'], r.get('ts_ctf_res', ''), r.get('res_0deg', ''),
                                                  '%s/%s' % (r.get('used_tilts', ''), r.get('mdoc_tilts', '')),
                                                  r.get('motion_med', ''), r.get('thickness_A', '')))
        log('    (%d tilt series in %s; open a few in 3dmod before trusting the numbers)'
            % (n_rows, os.path.join(work, 'validation', 'validation.csv')))

    # ---- logs ---------------------------------------------------------------------------------
    logs = sorted((os.path.join(work, n) for n in (_ls(work) or []) if n.endswith('.log')),
                  key=lambda p: os.path.getmtime(p))
    log('')
    log('Logs (%d *.log files in the work folder)' % len(logs))
    total = dict.fromkeys(FAILURE_PATTERNS, 0)
    if logs:
        newest = logs[-1]
        age = time.time() - os.path.getmtime(newest)
        log('    newest   : %s (last written %s)' % (os.path.basename(newest), _age(age)))
        line = last_line(newest)
        log('    last line: %s' % (line[:150] + ('...' if len(line) > 150 else '')))
        for p in logs:
            c = count_patterns(p)
            for k in total:
                total[k] += c[k]
            bad = ', '.join('%s %d' % (k, v) for k, v in c.items() if v)
            if bad:
                log('    %s: %s' % (os.path.basename(p), bad))
    log('    failure messages in all logs:')
    for k in FAILURE_PATTERNS:
        flag = ''
        if total[k] and k == 'AreTomo failed':
            flag = '   <- must be 0; re-run alignment for these TS before importing'
        elif total[k] and k == 'error running':
            flag = '   <- a command failed; read the log around this line'
        log('      %-18s %d%s' % (k, total[k], flag))

    # ---- warnings -----------------------------------------------------------------------------
    log('')
    if locks:
        log('    WARNING: %d TS have a .lock but no AreTomo3 result (alignment stopped or still running): %s'
            % (len(locks), ', '.join(locks[:show])))
        log('             a new easymode run removes these locks at its start; easiermode engine ignores them')
    if n_no_aln:
        log('    note: %d stacks without .aln (not aligned yet, or AreTomo3 failed)' % n_no_aln)
    if not os.path.isdir(os.path.join(work, 'warp_frameseries')) and n_star:
        log('    WARNING: warp_frameseries/ is missing but later stages exist. Never delete warp_frameseries/.')

    if tools:
        log('')
        log('Tools:')
        n_fail, n_warn = check_tools(cfg, log)
        log('    tools: %d FAIL, %d WARN' % (n_fail, n_warn))
    return 0
