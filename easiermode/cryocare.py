# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""denoise.method cryocare: cryoCARE (noise2noise) trained on THIS dataset, from Warp's odd/even half tomograms.

The other methods (iso, ddw, n2n) are easymode's pretrained networks. cryoCARE learns a new network for the
project first, then denoises with it:

  1. extract   cryoCARE_extract_train_data.py: sub-volumes from the half tomograms of up to TRAIN_MAX tilt series
               (spread over the list; from validation/pass_list.txt first, i.e. tilt series that passed every
               check of easiermode validate), into <work>/cryocare/train_data/
  2. train     cryoCARE_train.py: <work>/cryocare/model/cryocare.tar.gz (about 1 h on one GPU; once per project)
  3. predict   cryoCARE_predict.py: every tomogram that is not denoised yet -> <work>/denoised_cryocare/, one
               process per GPU, each on its share of the tomograms

The model is used again by later runs (new tilt series: predict only). It is trained again only when it is
missing, when a tomogram it was trained on was reconstructed again after the training, or when
denoise.cryocare_train (tilt series picked by hand, e.g. those with the structure you care about) changed.
Settings tested on thick brain lamellae (10 A tomograms): patch 72, 1200 sub-volumes per tomogram, 100 epochs x 200 steps,
U-Net depth 3, 16 first filters; predict in 4x8x8 tiles (a whole tomogram at once fails in cuDNN).
Runs in its own env (envs.cryocare in easiermode.yaml; default: the cryocare env next to the easymode env, as
scripts/install_tools.sh makes it).
"""

import glob
import json
import os
import shutil
import time

from .axis import pick_spread

DIR = 'cryocare'
TRAIN_MAX = 5
MODEL_NAME = 'cryocare'
EXTRACT = {'patch_shape': [72, 72, 72], 'num_slices': 1200, 'split': 0.9, 'tilt_axis': 'Y',
           'n_normalization_samples': 500}
TRAIN = {'epochs': 100, 'steps_per_epoch': 200, 'batch_size': 16, 'unet_kern_size': 3, 'unet_n_depth': 3,
         'unet_n_first': 16, 'learning_rate': 0.0004}
N_TILES = [4, 8, 8]
SCRIPTS = ('cryoCARE_extract_train_data.py', 'cryoCARE_train.py', 'cryoCARE_predict.py')


def find_env(cfg, resolve_env):
    """cryoCARE env: envs.cryocare if set, else <dir of the easymode env>/cryocare. Returns (path or None, asked)."""
    envs = cfg.get('envs') or {}
    asked = envs.get('cryocare')
    if not asked:
        em = resolve_env(envs.get('easymode'))
        asked = os.path.join(os.path.dirname(em.rstrip(os.sep)), 'cryocare') if em else None
    env = resolve_env(asked) if asked else None
    if env and not all(os.path.isfile(os.path.join(env, 'bin', s)) for s in SCRIPTS):
        env = None
    return env, asked


def halves(work, raw_dir, name):
    """(even, odd) half tomogram paths of the tomogram file <name>."""
    return (os.path.join(work, raw_dir, 'even', name), os.path.join(work, raw_dir, 'odd', name))


def tomograms(work, raw_dir, patterns):
    """Sorted file names of the tomograms matching patterns, and those of them without both half tomograms."""
    names = sorted(set(os.path.basename(f) for x in patterns for f in glob.glob(os.path.join(work, raw_dir, x))))
    missing = [n for n in names if not all(os.path.isfile(h) for h in halves(work, raw_dir, n))]
    return names, missing


def model_path(work):
    return os.path.join(work, DIR, 'model', MODEL_NAME + '.tar.gz')


def _info_path(work):
    return os.path.join(work, DIR, 'trained_on.json')


def model_state(work, raw_dir):
    """('missing' | 'stale' | 'ok', names it was trained on). stale: a training tomogram is newer than the model."""
    m = model_path(work)
    if not os.path.isfile(m):
        return 'missing', []
    try:
        with open(_info_path(work)) as fh:
            names = json.load(fh)['tomograms']
    except (OSError, ValueError, KeyError):
        return 'ok', []
    for n in names:
        for f in halves(work, raw_dir, n):
            if os.path.isfile(f) and os.path.getmtime(f) > os.path.getmtime(m):
                return 'stale', names
    return 'ok', names


def read_pass_list(work):
    """Tilt series names in <work>/validation/pass_list.txt, or None if there is no such file."""
    try:
        with open(os.path.join(work, 'validation', 'pass_list.txt')) as fh:
            return set(l.strip() for l in fh if l.strip())
    except OSError:
        return None


def _spread(names, n):
    return pick_spread(list(names), n) if len(names) > n else list(names)


def chosen_files(names, chosen):
    """denoise.cryocare_train (tilt series names) -> (tomogram file names, names given that have no tomogram
    with odd/even halves among names)."""
    by_ts = {n.rsplit('_', 1)[0]: n for n in names}
    return [by_ts[c] for c in chosen if c in by_ts], [c for c in chosen if c not in by_ts]


def train_set(names, passed=None, chosen=None):
    """Tomogram file names for training. chosen: tilt series picked by hand (denoise.cryocare_train), used as
    they are. Else up to TRAIN_MAX, spread over the list; passed: tilt series names that passed validation (None:
    no validation yet), taken first, the rest only fills up to TRAIN_MAX. Returns (names, note)."""
    names = sorted(names)
    if chosen:
        files, missing = chosen_files(names, chosen)
        return files, 'chosen in denoise.cryocare_train' + (
            '; NOT FOUND (no tomogram with odd/even halves): %s' % ', '.join(missing) if missing else '')
    want = min(TRAIN_MAX, len(names))
    if passed is None:
        return _spread(names, want), 'no validation/pass_list.txt: spread over all'
    good = [n for n in names if n.rsplit('_', 1)[0] in passed]
    pick = _spread(good, want)
    note = '%d of %d passed validation' % (len(good), len(names))
    if len(pick) < want:
        rest = [n for n in names if n not in good]
        fill = _spread(rest, want - len(pick))
        pick = sorted(pick + fill)
        note += '; %d more that did not pass, to have %d' % (len(fill), want)
    return pick, note


def write_configs(work, raw_dir, train_names, predict_names, gpu, out_dir):
    """Write the three cryoCARE json files into <work>/cryocare/. Returns their paths (extract, train, predict)."""
    d = os.path.join(work, DIR)
    os.makedirs(d, exist_ok=True)
    paths = {}

    def dump(key, obj):
        paths[key] = os.path.join(d, '%s_config.json' % key)
        with open(paths[key], 'w') as fh:
            json.dump(obj, fh, indent=1)

    ev = lambda names: [halves(work, raw_dir, n)[0] for n in names]
    od = lambda names: [halves(work, raw_dir, n)[1] for n in names]
    dump('extract', dict(EXTRACT, even=ev(train_names), odd=od(train_names), path=os.path.join(d, 'train_data')))
    dump('train', dict(TRAIN, train_data=os.path.join(d, 'train_data'), model_name=MODEL_NAME,
                       path=os.path.join(d, 'model'), gpu_id=int(gpu)))
    dump('predict', {'path': model_path(work), 'even': ev(predict_names), 'odd': od(predict_names),
                     'n_tiles': N_TILES, 'output': out_dir, 'overwrite': False, 'gpu_id': int(gpu)})
    return paths['extract'], paths['train'], paths['predict']


def _tail(path, n=30):
    try:
        with open(path, errors='replace') as fh:
            return fh.read()[-20000:].replace('\r', '\n').splitlines()[-n:]
    except OSError:
        return []


def parallel_command(cmds):
    """One shell command that starts every (command, log) at the same time and waits for all; its exit code is
    the last non-zero one. In braces, so the runner's 'activate env && cd work && ' prefix applies to all."""
    if len(cmds) == 1:
        return '%s > %s 2>&1' % cmds[0]
    parts = ['( %s > %s 2>&1 ) & p%d=$!' % (c, l, i) for i, (c, l) in enumerate(cmds)]
    waits = ' '.join('wait $p%d || rc=$?;' % i for i in range(len(cmds)))
    return '{ %s; rc=0; %s exit $rc; }' % ('; '.join(parts), waits)


def split(names, n):
    """names dealt over n lists (round robin)."""
    n = max(1, n)
    return [names[i::n] for i in range(n) if names[i::n]]


def predict_split(work, pairs, gpus, runner, key, out):
    """cryoCARE_predict.py on pairs [(name, even file, odd file)], one process per GPU, each on its share (round
    robin), each with its own config, log and temporary output folder (cryoCARE refuses one that exists). One GPU:
    <work>/cryocare/<key>_config.json and <key>.log; more: <key>_gpu<N>_config.json and <key>_gpu<N>.log. The
    tomograms are moved to out/<name>. Returns (exit code, names written, logs relative to work)."""
    gpus = sorted(set(int(g) for g in gpus), key=[int(g) for g in gpus].index) or [0]     # each GPU once
    cdir = os.path.join(work, DIR)
    os.makedirs(cdir, exist_ok=True)
    parts = split(pairs, len(gpus))
    jobs = []
    for g, part in zip(gpus, parts):
        sfx = '' if len(parts) == 1 else '_gpu%d' % g
        tmp = os.path.join(cdir, '%s_tmp%s' % (key, sfx))
        if os.path.isdir(tmp):
            shutil.rmtree(tmp)
        conf = os.path.join(cdir, '%s%s_config.json' % (key, sfx))
        with open(conf, 'w') as fh:
            json.dump({'path': model_path(work), 'even': [e for _, e, _ in part], 'odd': [o for _, _, o in part],
                       'n_tiles': N_TILES, 'output': tmp, 'overwrite': False, 'gpu_id': g}, fh, indent=1)
        jobs.append(('%s --conf %s' % (SCRIPTS[2], conf), os.path.join(DIR, '%s%s.log' % (key, sfx)), tmp, part))
    if len(jobs) > 1:
        runner.say('    %d processes: %s' % (len(jobs), ', '.join(
            'GPU %d: %d' % (g, len(part)) for g, part in zip(gpus, parts))))
    code = runner.run(parallel_command([(c, l) for c, l, _, _ in jobs]))[0]
    made = []
    os.makedirs(out, exist_ok=True)
    for _, _, tmp, part in jobs:
        for name, even, _ in part:
            f = os.path.join(tmp, os.path.basename(even))
            if os.path.isfile(f):
                os.replace(f, os.path.join(out, name))
                made.append(name)
        if os.path.isdir(tmp):
            shutil.rmtree(tmp)
    return code, made, [l for _, l, _, _ in jobs]


def say_tails(runner, work, logs, n=30):
    """The last lines of each log (relative to work) through runner.say."""
    for lp in logs:
        if len(logs) > 1:
            runner.say('  %s:' % lp)
        for l in _tail(os.path.join(work, lp), n if len(logs) == 1 else 10):
            runner.say('    ' + l)


def run(p, runner, gpu, predict=True):
    """Train if needed (on the first GPU), then denoise every tomogram not in the output folder yet, one process
    per GPU (gpu: a number or a list; predict=False: train only, for easiermode/chain.py). Returns an exit code."""
    gpus = [int(g) for g in gpu] if isinstance(gpu, (list, tuple)) else [int(gpu)]
    gpus = gpus or [0]
    gpu = gpus[0]
    work, raw_dir, d = p['work'], p['raw_dir'], p['denoise']
    names, missing = tomograms(work, raw_dir, p['patterns'])
    names = [n for n in names if n not in missing]
    for n in missing:
        runner.say('cryocare: %s has no odd/even half tomograms; skipped (recon.halfmaps: true, then step 8)' % n)
    state, trained_on = model_state(work, raw_dir)
    cdir = os.path.join(work, DIR)
    tmp = os.path.join(cdir, 'predict_tmp')       # the folders predict() writes into; left over after a stop
    for t in [tmp] + glob.glob(tmp + '_gpu*'):
        if os.path.isdir(t):
            shutil.rmtree(t)
    chosen = d.get('cryocare_train')
    if chosen:
        files, not_found = chosen_files(names, chosen)
        if not_found:
            runner.say('ERROR: denoise.cryocare_train names tilt series without a tomogram with odd/even halves: %s'
                       % ', '.join(not_found))
            return 1
        if state == 'ok' and sorted(files) != sorted(trained_on):
            state = 'other'
    need_train = state != 'ok'
    train_names, note = train_set(names, read_pass_list(work), chosen) if need_train else (trained_on, '')
    if need_train and predict and not d['overwrite'] and glob.glob(os.path.join(work, d['output'], '*.mrc')):
        # tomograms denoised with an earlier model stay where they are; the new model's go to a new folder
        base = d.get('asked_output') or d['output']
        new = next(n for n in [base] + ['%s_%d' % (base, k) for k in range(2, 1000)]
                   if not os.path.isdir(os.path.join(work, n)))
        runner.say('cryocare: %s/ holds tomograms denoised with the earlier model; they stay, the new model writes '
                   'to %s/' % (d['output'], new))
        d['output'] = new
    out = os.path.join(work, d['output'])
    todo = [n for n in names if d['overwrite'] or not os.path.isfile(os.path.join(out, n))]
    cx, ct, cp = write_configs(work, raw_dir, train_names, todo, gpu, tmp)
    if need_train:
        runner.say('cryocare: model %s (%s); training on %d tilt series (%s): %s' % (
            model_path(work), {'missing': 'not there yet', 'stale': 'older than its tomograms',
                              'other': 'trained on other tilt series than denoise.cryocare_train'}[state],
            len(train_names), note, ', '.join(n.rsplit('_', 1)[0] for n in train_names)))
        if os.path.isdir(os.path.join(cdir, 'train_data')):
            shutil.rmtree(os.path.join(cdir, 'train_data'))      # made from the tomograms again, small
        if os.path.isdir(os.path.join(cdir, 'model')) and os.listdir(os.path.join(cdir, 'model')):   # kept, renamed
            stamp = time.strftime('%Y%m%d_%H%M%S', time.localtime(os.path.getmtime(os.path.join(cdir, 'model'))))
            os.rename(os.path.join(cdir, 'model'), os.path.join(cdir, 'model_%s' % stamp))
            runner.say('cryocare: the earlier model is kept in %s/model_%s/' % (cdir, stamp))
        for key, conf, log in (('extract', cx, 'extract.log'), ('train', ct, 'train.log')):
            exe = SCRIPTS[0 if key == 'extract' else 1]      # on PATH: the runner activates the cryocare env
            lp = os.path.join(DIR, log)
            code = runner.run('%s --conf %s > %s 2>&1' % (exe, conf, lp))[0]
            if code:
                runner.say('ERROR: cryoCARE %s failed (exit %d). Last lines of %s:' % (key, code, lp))
                for l in _tail(os.path.join(work, lp)):
                    runner.say('    ' + l)
                return code or 1
        if not os.path.isfile(model_path(work)):
            runner.say('ERROR: cryoCARE training finished but %s is missing' % model_path(work))
            return 1
        with open(_info_path(work), 'w') as fh:
            json.dump({'tomograms': train_names}, fh, indent=1)
    else:
        runner.say('cryocare: using the trained model %s (trained on %d tilt series)' % (
            model_path(work), len(trained_on)))
    if not predict:
        return 0
    if not todo:
        runner.say('cryocare: all %d tomograms are already in %s/' % (len(names), d['output']))
        return 0
    runner.say('cryocare: denoising %d tomograms -> %s/ (GPU %s)' % (
        len(todo), d['output'], ','.join(map(str, gpus[:len(todo)]))))
    code, made, logs = predict_split(work, [(n,) + halves(work, raw_dir, n) for n in todo], gpus, runner, 'predict', out)
    if code or len(made) < len(todo):
        runner.say('ERROR: cryoCARE predict: exit %d, %d of %d tomograms written. Last lines of %s:' % (
            code, len(made), len(todo), ', '.join(logs)))
        say_tails(runner, work, logs)
        return code or 1
    return 0
