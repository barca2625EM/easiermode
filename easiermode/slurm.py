# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode sbatch - write a Slurm job script for the heavy commands (recon, post). It never submits.

Cluster rules: heavy work only through Slurm; every job states CPUs, memory and time; one
node; no partition or constraint unless needed; 24 h per job. The script runs the same command as on the
workstation (`easiermode recon ... --apply` or `easiermode post ... --apply`) on the compute node, so the
logs, resume logic and checks are identical. You submit it yourself: sbatch <script>.

Values come from the slurm: section of easiermode.yaml (defaults below). Light work (init, link, gain dry
runs, status, validate, axis) stays on the submit node and needs no job.
"""

import datetime
import os
import re
import shlex
import sys

from . import __version__
from .common import Log

SLURM_DEFAULTS = {
    'cpus': 16,
    'mem': '128G',
    'time_recon': '12:00:00',   # e.g. 37 tilt series on 1 RTX 6000 Ada: about 2.5 h tomograms + about 2 h MissAlignment
    'time_post': '04:00:00',
    'gres': None,               # e.g. "gpu:2" if the cluster has GPU GRES configured (CHECK with the HPC team)
    'constraint': None,         # only if your cluster defines a GPU node feature (many do not: then it is refused)
    'partition': None,          # leave null unless needed
    'exclusive': True,          # whole node for the job: where Slurm does not count GPUs, a shared node can mean shared GPUs
}
MAX_HOURS = 24.0
SLURM_DIR = 'slurm'


def _hours(t):
    """Slurm time -> hours, or None. Formats: MM, MM:SS, HH:MM:SS, D-HH, D-HH:MM, D-HH:MM:SS."""
    m = re.fullmatch(r'(?:(\d+)-)?(\d+(?::\d+){0,2})', str(t).strip())
    if not m:
        return None
    v = [int(x) for x in m.group(2).split(':')]
    if m.group(1) is not None:                     # with days: HH[:MM[:SS]]
        v += [0] * (3 - len(v))
        return int(m.group(1)) * 24 + v[0] + v[1] / 60.0 + v[2] / 3600.0
    if len(v) == 1:                                # MM
        return v[0] / 60.0
    if len(v) == 2:                                # MM:SS
        return v[0] / 60.0 + v[1] / 3600.0
    return v[0] + v[1] / 60.0 + v[2] / 3600.0


def _yes(v):
    return str(v).strip().lower() in ('true', 'yes', 'on', '1')


def slurm_settings(cfg):
    """slurm block of the project config; partition null -> slurm_partition of the user settings (easiermode setup)."""
    s = dict(SLURM_DEFAULTS)
    s.update({k: v for k, v in (cfg.get('slurm') or {}).items()})
    s['_partition_from'] = 'project config' if s.get('partition') else None
    if not s.get('partition'):
        try:
            from .settings import load_settings
            s['partition'] = load_settings().get('slurm_partition')
        except Exception:                       # no or incomplete settings: no partition
            s['partition'] = None
        if s['partition']:
            s['_partition_from'] = 'your settings (easiermode setup)'
    return s


def easiermode_exe():
    """Absolute path of this easiermode (the env it runs in), so the job uses the same install."""
    exe = os.path.join(os.path.dirname(sys.executable), 'easiermode')
    return exe if os.path.isfile(exe) else sys.executable + ' -m easiermode.cli'


def job_command(job, cfg_path, steps=None, denoise=None, segment=None, method=None):
    parts = [easiermode_exe(), job, '--config', shlex.quote(cfg_path)]
    if job == 'resume':
        return ' '.join(parts + ['--apply'])
    if job == 'recon' and steps:
        parts += ['--steps', steps]
    if denoise is not None:
        parts.append('--denoise' if denoise else '--no-denoise')
    if segment is not None:
        parts.append('--segment' if segment else '--no-segment')
    if job == 'post' and method:
        parts += ['--method', method]
    return ' '.join(parts + ['--apply'])


def script_text(cfg, job, sl, command, stamp):
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    name = re.sub(r'[^A-Za-z0-9_.-]', '_', str((cfg.get('project') or {}).get('name') or os.path.basename(work)))
    lines = ['#!/bin/bash',
             '#SBATCH --job-name=easiermode_%s_%s' % (job, name),
             '#SBATCH --nodes=1',
             '#SBATCH --ntasks=1',
             '#SBATCH --cpus-per-task=%d' % int(sl['cpus']),
             '#SBATCH --mem=%s' % sl['mem'],
             '#SBATCH --time=%s' % sl['time_%s' % _time_key(job)]]
    if sl.get('gres'):
        lines.append('#SBATCH --gres=%s' % sl['gres'])
    if sl.get('constraint'):
        lines.append('#SBATCH --constraint=%s' % sl['constraint'])
    if sl.get('partition'):
        lines.append('#SBATCH --partition=%s' % sl['partition'])
    if _yes(sl.get('exclusive')):
        lines.append('#SBATCH --exclusive')
    lines += ['#SBATCH --output=%s/%s/%%x_%%j.out' % (work, SLURM_DIR),
              '',
              '# Written by easiermode %s on %s (easiermode sbatch %s). Submit with: sbatch <this file>' % (
                  __version__, stamp, job),
              '# Rules: one node, CPUs/memory/time stated, no tight squeue polling (>= 60 s);',
              '# follow progress in the .out file above and in %s/easiermode_%s_<time>.log' % (work, job),
              '',
              'echo "easiermode %s job ${SLURM_JOB_ID:-none} on $(hostname) start $(date)"' % __version__,
              'echo "CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES:-unset}"',
              'nvidia-smi -L || echo "WARNING: nvidia-smi failed (no GPU on this node?)"',
              'export PYTHONIOENCODING=utf-8    # progress bars as characters in the logs (not \\u2588)',
              'cd %s || exit 1' % shlex.quote(work),
              command,
              'rc=$?',
              'echo "end $(date) exit code $rc"',
              'exit $rc',
              '']
    return '\n'.join(lines)


def _time_key(job):
    return 'recon' if job == 'resume' else job


def chain_text(first, resume, n, stamp):
    """Shell script that submits `first`, then n-1 copies of `resume`, each only if the one before did not finish
    (afternotok: time limit, node failure, error); a job whose dependency can no longer be met is removed."""
    lines = ['#!/bin/bash',
             '# Written by easiermode %s on %s (easiermode sbatch --chain %d). Run: bash <this file>' % (
                 __version__, stamp, n),
             '# Job 1 runs the first script; jobs 2..%d run `easiermode resume` and start only if the job before' % n,
             '# did not finish (time limit, node failure). When a job finishes the run, the waiting jobs are removed.',
             'set -e',
             'j=$(sbatch --parsable %s | cut -d";" -f1)' % shlex.quote(first),
             'echo "job 1/%d: $j  (%s)"' % (n, os.path.basename(first))]
    for k in range(2, n + 1):
        lines += ['j=$(sbatch --parsable --dependency=afternotok:$j --kill-on-invalid-dep=yes %s | cut -d";" -f1)'
                  % shlex.quote(resume),
                  'echo "job %d/%d: $j  (resume; waits for the job before, starts only if it did not finish)"' % (k, n)]
    lines += ['echo "check (at most once a minute): squeue -u $USER"', '']
    return '\n'.join(lines)


def run_sbatch(cfg, job='recon', apply=False, steps='11111111', denoise=None, segment=None, chain=1, method=None):
    """Print (dry-run) or write (--apply) <work>/slurm/easiermode_<job>_<time>.sbatch. Never submits.
    chain > 1: also a resume script and a submit script for a chain of jobs."""
    log = Log()
    work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    path = os.path.join(work, SLURM_DIR, 'easiermode_%s_%s.sbatch' % (job, stamp))
    cfg_path = os.path.abspath(cfg.get('_path') or os.path.join(work, 'easiermode.yaml'))
    log.header('sbatch', 'APPLY' if apply else 'DRY-RUN', config=cfg_path, work=work, job=job,
               script=path if apply else '(dry-run: no file written)')
    problems = []
    sl = slurm_settings(cfg)
    if job == 'recon':
        from .recon import parse_steps
        try:
            parse_steps(steps)
        except ValueError as e:
            problems.append(str(e))
    tk = _time_key(job)
    h = _hours(sl['time_%s' % tk])
    if h is None:
        problems.append('slurm.time_%s %r is not a Slurm time such as 12:00:00' % (tk, sl['time_%s' % tk]))
    elif h > MAX_HOURS:
        problems.append('slurm.time_%s is %.1f h; the cluster allows %d h per job. Use a shorter time and '
                        '--chain N (jobs that continue each other).' % (tk, h, MAX_HOURS))
    if chain < 1 or chain > 20:
        problems.append('--chain must be 1-20')
    try:
        int(sl['cpus'])
    except (TypeError, ValueError):
        problems.append('slurm.cpus must be a number')
    if method and job != 'post':
        problems.append('--method is for sbatch post only (for recon, set denoise.method in easiermode.yaml)')
    command = job_command(job, cfg_path, steps if job == 'recon' else None, denoise, segment, method)
    text = script_text(cfg, job, sl, command, stamp)
    log('')
    log('Job script:')
    for line in text.rstrip('\n').split('\n'):
        log('    ' + line)
    log('')
    if chain > 1:
        log('Chain of %d jobs: job 1 = this script; jobs 2..%d = `easiermode resume --apply`, each started only if '
            'the job before did not finish (Slurm afternotok), each up to %s.' % (chain, chain, sl['time_%s' % tk]))
        log('')
    if sl.get('partition'):
        log('partition: %s (from %s)' % (sl['partition'], sl.get('_partition_from') or 'project config'))
    if not (sl.get('gres') or sl.get('partition') or sl.get('constraint')):
        log('NOTE: nothing in this script picks a GPU node (slurm.gres, slurm.partition and slurm.constraint are '
            'null). Run easiermode setup --apply once inside a GPU session (it remembers that partition), or set '
            'slurm.partition in %s; else the job may land on a node without a GPU (recon then stops at once and says '
            'so).' % cfg.get('_path', 'easiermode.yaml'))
    if _yes(sl.get('exclusive')):
        log('NOTE: --exclusive: the job waits for a whole free node and uses all its GPUs; no other job joins it. '
            'To share nodes instead, set slurm.exclusive: false in %s.' % cfg.get('_path', 'easiermode.yaml'))
    elif not sl.get('gres'):
        log('NOTE: no --gres line and not exclusive: the job sees every GPU of its node and uses them all, also GPUs '
            'that other jobs on that node use. Check the GPU list at the top of the .out file.')
    for p in problems:
        log('ERROR: %s' % p)
    if problems:
        log('RESULT: problems found. Nothing was written.')
        return 1
    if not apply:
        log('RESULT: dry-run. Nothing was written. Now you can run the same command with --apply to write the script.')
        return 0
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as fh:
        fh.write(text)
    os.chmod(path, 0o755)
    log('RESULT: written %s' % path)
    if chain == 1:
        log('submit (on the HPC submit node):  sbatch %s' % path)
        return 0
    rpath = os.path.join(work, SLURM_DIR, 'easiermode_resume_%s.sbatch' % stamp)
    with open(rpath, 'w') as fh:
        fh.write(script_text(cfg, 'resume', sl, job_command('resume', cfg_path), stamp))
    os.chmod(rpath, 0o755)
    cpath = os.path.join(work, SLURM_DIR, 'easiermode_chain_%s.sh' % stamp)
    with open(cpath, 'w') as fh:
        fh.write(chain_text(path, rpath, chain, stamp))
    os.chmod(cpath, 0o755)
    log('         %s  (jobs 2..%d: easiermode resume)' % (rpath, chain))
    log('         %s  (submits all %d jobs)' % (cpath, chain))
    log('up to %d x %s; a later job starts only if the one before stopped, and continues where it stopped.'
        % (chain, sl['time_%s' % tk]))
    log('submit (on the HPC submit node):  bash %s' % cpath)
    return 0


def hpc_guard(cfg, what):
    """Error text when heavy work is started outside Slurm on the HPC (site: hpc), else None."""
    if str(cfg.get('site', '')).strip() == 'hpc' and not os.environ.get('SLURM_JOB_ID'):
        return ('%s is heavy GPU work and site is hpc: do not run it on a submit node. Write a job '
                'script with: easiermode sbatch %s --config %s --apply   then submit it with sbatch.'
                % (what, what, cfg.get('_path', '<easiermode.yaml>')))
    return None
