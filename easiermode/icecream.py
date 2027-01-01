# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""denoise.method icecream: IceCream (self-supervised denoising AND missing-wedge filling) trained on THIS dataset,
from Warp's odd/even half tomograms and the tilt angles Warp used.

  1. angles    <work>/icecream/angles/<TS>.tlt from warp_tiltseries/<TS>.xml (Angles of the tilts in use)
  2. train     icecream train: <work>/icecream/model/ (config.json + model/model_iteration_*.pt), on up to
               TRAIN_MAX tilt series picked like cryoCARE's (validation/pass_list.txt first, spread over the list)
               or the ones in denoise.icecream_train. All GPUs at once (IceCream's own DDP); the iterations are
               divided by the number of GPUs, as the IceCream authors recommend (20000 on 1 GPU = 10000 on 2).
  3. predict   icecream predict, one process per GPU, each on its share of the tomograms not denoised yet, in
               groups of GROUP tomograms (IceCream keeps every input and result of one call in memory and writes
               the results only at its end: with groups the memory stays small and each group's tomograms are in
               the output folder as soon as the group is done, so a stopped job keeps them)
               -> <work>/denoised_icecream/<same file name as the tomogram>. Run through <work>/icecream/
               predict_smooth.py (SMOOTH_SCRIPT), with cubes of CROP voxels (denoise.icecream_crop; IceCream's own
               is 72). IceCream predicts 72-voxel cubes every 36 voxels and keeps only
               the central half of each cube, so every voxel comes from one cube and the cube borders show as a
               36-voxel mosaic (brightness steps every 36 slices in Z). The script gives each cube a smooth sin^2
               weight instead (the weights add up to 1), so neighbouring cubes blend; same cubes, same time.
               Measured on TS_6_ts_004: Z steps 2.4x -> 1.1x the background, content unchanged (corr 0.995).
               The tomograms that icecream train denoises at its end use IceCream's own window: not used.

Cost, measured on 10 A tomograms of thick brain lamellae (400 x 1066 x 758): training 50000 iterations about
11.5 h on one RTX 6000 Ada (the default 20000: about 4.6 h); predict about 4 min per tomogram per GPU with
72-voxel cubes, about 11-14 min with 144 (measured while the GPU was shared). cryoCARE is about 10x faster to train.
Defaults (2026-12-28, TS_6_ts_004): models after 5000-20000 iterations looked alike and better than after 1000;
20000 is kept as a margin. 72-voxel cubes, even with the smooth window, leave a faint patch pattern every 36
voxels (power at that period up to 840x the background); 144-voxel cubes remove it (up to 40x).
Test (2026-12-19, even/odd half test): IceCream gives the sharpest membranes and the best XZ view, but it also
removes part of the real signal in the cytoplasm (over-smoothing); cryoCARE removes only noise.
Runs in its own env (envs.icecream in easiermode.yaml; default: the icecream env next to the easymode env, as
scripts/install_icecream.sh makes it).
"""

import glob
import json
import os
import shlex
import shutil
import time
import xml.etree.ElementTree as ET

from .cryocare import _tail, chosen_files, halves, parallel_command, read_pass_list, split, tomograms, train_set  # noqa: F401,E501 (re-exported)

DIR = 'icecream'
TRAIN_KEY = 'icecream_train'
ITERATIONS = 20000            # on one GPU; divided by the number of GPUs (denoise.icecream_iterations)
CROP = 144                    # predict cube size (denoise.icecream_crop); IceCream's own is 72
BATCH = 8                     # per GPU
SAVE_EVERY = 5000
GROUP = 5                     # tomograms per icecream predict call (memory: about 4 GB each, inputs + result)
EXE = 'icecream'
SMOOTH_NAME = 'predict_smooth.py'
SMOOTH_SCRIPT = '''# Written by easiermode (icecream.py). Runs "icecream predict" with a smooth blending window.
# IceCream keeps only the central half of each predicted cube (hard borders -> 36-voxel mosaic). Here each cube is
# weighted with sin^2 along each axis; with IceCream's stride (half the cube) the weights add up to 1.
import sys
import numpy as np
import torch
from icecream.trainer import base_trainer


def smooth_window(self, n):
    x = np.sin(np.pi * (np.arange(n) + 0.5) / n) ** 2
    w = x[:, None, None] * x[None, :, None] * x[None, None, :]
    return torch.tensor(w, dtype=torch.float32, device=self.device)


base_trainer.BaseTrainer.initialize_window = smooth_window
from icecream.cli import app  # noqa: E402
sys.argv[0] = 'icecream'
app()
'''
COST = ('IceCream about 4.6 h training on 1 GPU (about half on 2; if needed) + about 11-14 min per tomogram per GPU '
        '(144-voxel cubes; about 4 min with 72)')


def cost(n_gpus, total=None):
    """Cost text for the plan, with the training time of the iterations asked for (denoise.icecream_iterations)."""
    if not total:
        return COST
    return 'IceCream training %s (if needed) + about 11-14 min per tomogram per GPU (144-voxel cubes; about 4 ' \
        'min with 72)' % (train_time(n_gpus, total).replace('; once per project', ''))


def train_time(n_gpus, total=ITERATIONS):
    """Plan text: iterations and the expected training time (measured: 50000 in about 11.5 h on one GPU)."""
    it = iterations(n_gpus, total)
    return '%d iterations on %d GPU(s), about %.1f h; once per project' % (it, max(1, n_gpus), it * 11.5 / 50000)


def find_env(cfg, resolve_env):
    """IceCream env: envs.icecream if set, else <dir of the easymode env>/icecream. Returns (path or None, asked)."""
    envs = cfg.get('envs') or {}
    asked = envs.get('icecream')
    if not asked:
        em = resolve_env(envs.get('easymode'))
        asked = os.path.join(os.path.dirname(em.rstrip(os.sep)), 'icecream') if em else None
    env = resolve_env(asked) if asked else None
    if env and not os.path.isfile(os.path.join(env, 'bin', EXE)):
        env = None
    return env, asked


def half_paths(work, raw_dir, name, hroot=None):
    """(even, odd) halves IceCream uses for the tomogram file <name>: Warp's halves, or the ones in <work>/<hroot>/even|odd
    (e.g. cryoCARE-denoised halves, easiermode/chain.py)."""
    if hroot:
        return (os.path.join(work, hroot, 'even', name), os.path.join(work, hroot, 'odd', name))
    return halves(work, raw_dir, name)


def model_dir(work, d=DIR):
    return os.path.join(work, d, 'model')


def model_path(work, d=DIR):
    """The file that marks a finished training: written by easiermode after icecream train succeeded."""
    return os.path.join(work, d, 'trained_on.json')


def model_state(work, raw_dir, d=DIR, hroot=None):
    """('missing' | 'stale' | 'ok', names it was trained on). stale: a training tomogram is newer than the model."""
    m = model_path(work, d)
    if not (os.path.isfile(m) and os.path.isfile(os.path.join(model_dir(work, d), 'config.json'))
            and glob.glob(os.path.join(model_dir(work, d), 'model', '*.pt'))):
        return 'missing', []
    try:
        with open(m) as fh:
            names = json.load(fh)['tomograms']
    except (OSError, ValueError, KeyError):
        return 'missing', []
    for n in names:
        for f in half_paths(work, raw_dir, n, hroot):
            if os.path.isfile(f) and os.path.getmtime(f) > os.path.getmtime(m):
                return 'stale', names
    return 'ok', names


def ts_name(tomo_file):
    """TS_6_ts_004_10.00Apx.mrc -> TS_6_ts_004"""
    return tomo_file.rsplit('_', 1)[0]


def angles_from_xml(xml_path):
    """Tilt angles (degrees, as text) of the tilts Warp used (UseTilt True), in the order of the XML."""
    root = ET.parse(xml_path).getroot()
    ang = (root.findtext('Angles') or '').split()
    use = (root.findtext('UseTilt') or '').split()
    if not ang:
        raise ValueError('no <Angles> in %s' % xml_path)
    if len(use) != len(ang):
        use = ['True'] * len(ang)
    return [a for a, u in zip(ang, use) if u.strip().lower() in ('true', '1')]


def write_angles(work, raw_dir, names, d=DIR):
    """<work>/icecream/angles/<TS>.tlt for each tomogram file name. Returns {name: path}, [(name, problem)]."""
    xml_dir = os.path.join(work, 'warp_tiltseries')       # also when the halves are read from another folder
    out = os.path.join(work, d, 'angles')
    os.makedirs(out, exist_ok=True)
    paths, bad = {}, []
    for n in names:
        ts = ts_name(n)
        try:
            a = angles_from_xml(os.path.join(xml_dir, ts + '.xml'))
        except (OSError, ValueError, ET.ParseError) as e:
            bad.append((n, str(e)))
            continue
        p = os.path.join(out, ts + '.tlt')
        with open(p, 'w') as fh:
            fh.write('\n'.join(a) + '\n')
        paths[n] = p
    return paths, bad


def iterations(n_gpus, total=ITERATIONS):
    """Training iterations for n_gpus (IceCream: the effective batch grows with the GPUs)."""
    n = max(1, int(n_gpus))
    step = SAVE_EVERY if total >= 2 * SAVE_EVERY * n else 1000
    return max(1000, int(round(total / float(n) / step)) * step)


def write_train_config(work, raw_dir, train_names, angle_paths, n_gpus, total=ITERATIONS, d=DIR, hroot=None):
    """<work>/icecream/train_config.yaml (IceCream reads YAML; JSON is valid YAML). Returns its path."""
    cfg = {'data': {'save_dir': model_dir(work, d),
                    'tomo0': [half_paths(work, raw_dir, n, hroot)[0] for n in train_names],
                    'tomo1': [half_paths(work, raw_dir, n, hroot)[1] for n in train_names],
                    'angles': [angle_paths[n] for n in train_names]},
           'train_params': {'batch_size': BATCH, 'iterations': iterations(n_gpus, total),
                            'save_n_iterations': min(SAVE_EVERY, iterations(n_gpus, total))},
           }
    p = os.path.join(work, d, 'train_config.yaml')
    with open(p, 'w') as fh:
        json.dump(cfg, fh, indent=1)
    return p


def write_smooth_script(work, d=DIR):
    """<work>/icecream/predict_smooth.py (SMOOTH_SCRIPT). Returns its path."""
    p = os.path.join(work, d, SMOOTH_NAME)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w') as fh:
        fh.write(SMOOTH_SCRIPT)
    return p


def predict_command(work, raw_dir, names, angle_paths, gpu, out_dir, d=DIR, hroot=None, crop=None):
    """One icecream predict call for names on one GPU (it denoises them one after the other), through the
    smooth-window script (python of the icecream env: the runner activates it). crop: cube size (denoise.
    icecream_crop; None = CROP); cubes larger than IceCream's 72 go one at a time (--batch-size 1) to fit the GPU."""
    crop = int(crop or CROP)
    q = lambda s: "'%s'" % s.replace("'", "'\\''")
    # list options are given once per value (--tomo0 a --tomo0 b): IceCream's CLI refuses 'a b'
    ev = ' '.join('--tomo0 ' + q(half_paths(work, raw_dir, n, hroot)[0]) for n in names)
    od = ' '.join('--tomo1 ' + q(half_paths(work, raw_dir, n, hroot)[1]) for n in names)
    an = ' '.join('--angles ' + q(angle_paths[n]) for n in names)
    cr = ' --crop-size %d --batch-size 1' % crop if crop != 72 else ''
    return ('python %s predict --config %s --save-dir %s --save-dir-reconstructions %s --device %d%s %s %s %s' % (
        q(os.path.join(work, d, SMOOTH_NAME)), q(os.path.join(model_dir(work, d), 'config.json')), q(model_dir(work, d)),
        q(out_dir), int(gpu), cr,
        ev, od, an))


def cpu_threads(n_procs):
    """CPU threads for each of n_procs IceCream processes that run at the same time: the CPUs this process may use
    (Slurm's allocation on a node) shared out. PyTorch otherwise starts one thread per CPU of the node in EVERY
    process: with 4 processes 4x too many, and the CPU parts of predict (loading, rotation table, padding, putting
    the cubes together) then ran for hours at 5000% CPU each without getting anywhere (2026-12-31, 4 GPUs)."""
    try:
        n = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        n = os.cpu_count() or 1
    return max(1, n // max(1, int(n_procs)))


def thread_env(n_threads):
    """'export OMP_NUM_THREADS=N MKL_NUM_THREADS=N; ' for a subshell; '' when the user has set OMP_NUM_THREADS."""
    if not n_threads or 'OMP_NUM_THREADS' in os.environ:
        return ''
    return 'export OMP_NUM_THREADS=%d MKL_NUM_THREADS=%d; ' % (n_threads, n_threads)


def gpu_command(work, raw_dir, names, angle_paths, gpu, tmp, out, d=DIR, hroot=None, crop=None, group=None,
                threads=None):
    """The icecream predict calls for one GPU, one after the other, group tomograms each; after each call its
    tomograms are moved from tmp to out/<name>. A failed call does not stop the next ones; the exit code is the
    last non-zero one. In a subshell, for parallel_command; threads: CPU threads of its calls (cpu_threads)."""
    q = lambda s: "'%s'" % s.replace("'", "'\\''")
    group = max(1, int(group or GROUP))
    steps = []
    for i in range(0, len(names), group):
        part = names[i:i + group]
        mv = ' '.join('for f in %s*_icecream.mrc; do [ -e "$f" ] && mv -f "$f" %s; break; done;' % (
            q(os.path.join(tmp, n[:-4] if n.lower().endswith('.mrc') else n)), q(os.path.join(out, n))) for n in part)
        steps.append('{ %s || rc=$?; %s }' % (
            predict_command(work, raw_dir, part, angle_paths, gpu, tmp, d, hroot, crop), mv))
    return '( %src=0; %s; exit $rc )' % (thread_env(threads), '; '.join(steps))


def train_command(conf, gpus, log):
    """icecream train on all GPUs. With more than one GPU, NCCL may not copy directly between GPUs: on some nodes
    (seen on 2 x L40S) the first exchange then hangs for 10 min and training stops (SIGABRT). NCCL_P2P_DISABLE=1
    sends the exchange through CPU memory instead (the model is small: no real slowdown). Not set when the user
    has set NCCL_P2P_DISABLE already."""
    env = 'NCCL_P2P_DISABLE=1 ' if len(gpus) > 1 and 'NCCL_P2P_DISABLE' not in os.environ else ''
    return '%s%s train --config %s --device %s > %s 2>&1' % (env, EXE, shlex.quote(conf), ','.join(map(str, gpus)),
                                                              shlex.quote(log))


def _collect(tmp, names, out):
    """Move IceCream's <stem>_<stem>_icecream.mrc files from tmp to out/<name>. Returns the names done."""
    done = []
    os.makedirs(out, exist_ok=True)
    for n in names:
        stem = n[:-4] if n.lower().endswith('.mrc') else n
        hits = sorted(glob.glob(os.path.join(tmp, stem + '*_icecream.mrc')))
        if hits:
            os.replace(hits[0], os.path.join(out, n))
            done.append(n)
    return done


def run(p, runner, gpus, dname=DIR, hroot=None):
    """Train if needed (on all gpus), then denoise every tomogram not in the output folder yet (one process per
    GPU). Returns an exit code. dname: folder of the model and logs in the work folder; hroot: folder in the work
    folder with even/ and odd/ halves to use instead of Warp's (easiermode/chain.py: cryoCARE-denoised halves)."""
    work, raw_dir, d = p['work'], p['raw_dir'], p['denoise']
    gpus = [int(g) for g in (gpus or [0])]
    names, missing = tomograms(work, raw_dir, p['patterns'])
    names = [n for n in names if n not in missing]
    for n in missing:
        runner.say('icecream: %s has no odd/even half tomograms; skipped (recon.halfmaps: true, then step 8)' % n)
    angle_paths, bad = write_angles(work, raw_dir, names, dname)
    for n, why in bad:
        runner.say('icecream: %s skipped: no tilt angles (%s)' % (n, why))
    names = [n for n in names if n in angle_paths]
    if not names:
        runner.say('ERROR: icecream: no tomogram with odd/even halves and tilt angles')
        return 1
    state, trained_on = model_state(work, raw_dir, dname, hroot)
    idir = os.path.join(work, dname)
    tmp = os.path.join(idir, 'predict_tmp')
    if os.path.isdir(tmp):
        shutil.rmtree(tmp)
    chosen = d.get(TRAIN_KEY)
    if chosen:
        files, not_found = chosen_files(names, chosen)
        if not_found:
            runner.say('ERROR: denoise.%s names tilt series without a tomogram with odd/even halves: %s'
                       % (TRAIN_KEY, ', '.join(not_found)))
            return 1
        if state == 'ok' and sorted(files) != sorted(trained_on):
            state = 'other'
    need_train = state != 'ok'
    if need_train:
        train_names, note = train_set(names, read_pass_list(work), chosen)
        if chosen:
            note = 'chosen in denoise.%s' % TRAIN_KEY
    else:
        train_names, note = trained_on, ''
    if need_train and not d['overwrite'] and glob.glob(os.path.join(work, d['output'], '*.mrc')):
        base = d.get('asked_output') or d['output']
        new = next(n for n in [base] + ['%s_%d' % (base, k) for k in range(2, 1000)]
                   if not os.path.isdir(os.path.join(work, n)))
        runner.say('icecream: %s/ holds tomograms denoised with the earlier model; they stay, the new model writes '
                   'to %s/' % (d['output'], new))
        d['output'] = new
    out = os.path.join(work, d['output'])
    if need_train:
        total = int(d.get('icecream_iterations') or ITERATIONS)
        it = iterations(len(gpus), total)
        runner.say('icecream: model %s (%s); training on %d tilt series (%s): %s' % (
            model_dir(work, dname), {'missing': 'not there yet', 'stale': 'older than its tomograms',
                              'other': 'trained on other tilt series than denoise.%s' % TRAIN_KEY}[state],
            len(train_names), note, ', '.join(ts_name(n) for n in train_names)))
        runner.say('icecream: %d iterations on GPU %s (%d on one GPU / %d GPU(s)); checkpoints every %d in %s/model/'
                   % (it, ','.join(map(str, gpus)), total, len(gpus), SAVE_EVERY, model_dir(work, dname)))
        for old in (model_path(work, dname),):
            if os.path.isfile(old):
                os.remove(old)
        if os.path.isdir(model_dir(work, dname)) and os.listdir(model_dir(work, dname)):      # kept, renamed
            stamp = time.strftime('%Y%m%d_%H%M%S', time.localtime(os.path.getmtime(model_dir(work, dname))))
            os.rename(model_dir(work, dname), os.path.join(idir, 'model_%s' % stamp))
            runner.say('icecream: the earlier model is kept in %s/model_%s/' % (idir, stamp))
        conf = write_train_config(work, raw_dir, train_names, angle_paths, len(gpus), total, dname, hroot)
        lp = os.path.join(dname, 'train.log')
        code = runner.run(train_command(conf, gpus, lp))[0]
        if code or not os.path.isfile(os.path.join(model_dir(work, dname), 'config.json')) \
                or not glob.glob(os.path.join(model_dir(work, dname), 'model', '*.pt')):
            runner.say('ERROR: IceCream training failed (exit %d). Last lines of %s:' % (code, lp))
            for l in _tail(os.path.join(work, lp)):
                runner.say('    ' + l)
            return code or 1
        with open(model_path(work, dname), 'w') as fh:
            json.dump({'tomograms': train_names, 'iterations': it, 'gpus': gpus}, fh, indent=1)
        # icecream train also denoised the training tomograms (in model/), with IceCream's own window (mosaic):
        # they are not used; predict below denoises them again with the smooth window
    else:
        runner.say('icecream: using the trained model %s (trained on %d tilt series)' % (
            model_dir(work, dname), len(trained_on)))
    todo = [n for n in names if d['overwrite'] or not os.path.isfile(os.path.join(out, n))]
    if not todo:
        runner.say('icecream: all %d tomograms are in %s/' % (len(names), d['output']))
        return 0
    parts = split(todo, len(gpus))
    runner.say('icecream: denoising %d tomograms -> %s/ (%d process(es): %s; %d tomograms per IceCream call, '
               'each group written when it is done)' % (
        len(todo), d['output'], len(parts),
        ', '.join('GPU %d: %d' % (g, len(x)) for g, x in zip(gpus, parts)), GROUP))
    os.makedirs(tmp, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    write_smooth_script(work, dname)
    t0 = time.time() - 2
    threads = cpu_threads(len(parts))
    runner.say('icecream: %d CPU threads for each process' % threads if 'OMP_NUM_THREADS' not in os.environ
               else 'icecream: CPU threads as set in OMP_NUM_THREADS=%s' % os.environ['OMP_NUM_THREADS'])
    code = runner.run(parallel_command(
        [(gpu_command(work, raw_dir, x, angle_paths, g, tmp, out, dname, hroot, d.get('icecream_crop'),
                      threads=threads),
          os.path.join(dname, 'predict_gpu%d.log' % g))
         for g, x in zip(gpus, parts)]))[0]
    _collect(tmp, todo, out)                        # anything the shell did not move
    made = [n for n in todo if os.path.isfile(os.path.join(out, n)) and os.path.getmtime(os.path.join(out, n)) >= t0]
    if os.path.isdir(tmp):
        shutil.rmtree(tmp)
    if code or len(made) < len(todo):
        runner.say('ERROR: IceCream predict: exit %d, %d of %d tomograms written. Last lines of the logs:' % (
            code, len(made), len(todo)))
        for g in gpus[:len(parts)]:
            for l in _tail(os.path.join(work, dname, 'predict_gpu%d.log' % g), 10):
                runner.say('    [GPU %d] %s' % (g, l))
        return code or 1
    return 0
