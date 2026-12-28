# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""denoise.method cryocare_icecream: cryoCARE first, then IceCream on the cryoCARE-denoised halves.

  1. cryoCARE  the project's cryoCARE model (<work>/cryocare/, trained here if missing, like denoise.method
               cryocare; denoise.cryocare_train picks its tilt series), and the cryoCARE-only tomograms
               -> <work>/denoised_cryocare/ (as denoise.method cryocare; to compare and to fall back on them;
               denoise.cryocare_full: false skips them).
  2. halves    cryoCARE denoises each half alone (even, then odd: cryoCARE_predict.py given the same half twice)
               -> <work>/cryocare_halves/even|odd/<tomogram file name>. Kept for later runs (2 x the size of the
               tomograms; delete the folder when the project is done). With denoise.destripe_first:
               cryocare_halves_destripe_first/ instead, made from the destriped halves.
  3. IceCream  trained on those halves (model in <work>/icecream_cc/; denoise.icecream_train and
               icecream_iterations as for icecream) and predicts every tomogram
               -> <work>/denoised_cryocare_icecream/

Tested on TS_6_ts_004 (thick brain lamella, 10 A, 2026-12-21): the cleanest, highest-contrast myelin of all the
methods tried, with the missing wedge filled; but it also removes the most real signal (even/odd residual test:
about 2/3 of the myelin signal, IceCream alone about 1/3, cryoCARE alone none). Good to see and to segment
myelin; measure on cryoCARE or IceCream alone.
Cost: cryoCARE training (about 1 h, once) + cryoCARE twice per tomogram (about 5 min) + IceCream training
(about 4.6 h for the default 20000 iterations on one GPU, once) + IceCream predict (144-voxel cubes, about 11-14
min per tomogram per GPU; denoise.icecream_iterations and icecream_crop as for icecream).
Needs both envs: envs.cryocare and envs.icecream.

denoise.method cryocare_iso: cryoCARE first (step 1 above: model and denoised_cryocare/, always written), then
easymode's pretrained iso (distilled from IsoNet2: fills the missing wedge) on those cryoCARE-denoised tomograms
-> <work>/denoised_cryocare_iso/. No halves and no second training: cost of cryoCARE (about 1 h training once +
about 2-3 min per tomogram) + iso (about 3 min per tomogram). Needs envs.cryocare and envs.easymode.
"""

import copy
import glob
import json
import os
import shutil

from . import cryocare, icecream

METHOD = 'cryocare_icecream'
ISO = 'cryocare_iso'                # cryoCARE, then easymode iso on denoised_cryocare/
MAKE_CC = (METHOD, ISO)             # methods that also write the cryoCARE-only tomograms (denoised_cryocare/)
DIR = 'icecream_cc'                  # the IceCream model trained on cryoCARE halves (not icecream/'s model)
HALVES = 'cryocare_halves'
HALVES_DIR = os.path.join(cryocare.DIR, 'halves_tmp')


def hroot(p):
    """Folder of the cryoCARE-denoised halves: cryocare_halves/, or cryocare_halves_destripe_first/ when the input was
    destriped first (denoise.destripe_first), so the two never mix."""
    return p['denoise'].get('halves_dir') or HALVES


def cc_output(p):
    """Folder of the cryoCARE-only tomograms: denoised_cryocare/ (denoised_cryocare_destripe_first/ when the input was
    destriped first)."""
    return 'denoised_cryocare' + p['denoise'].get('halves_dir', HALVES)[len(HALVES):]


def cc_folder(p):
    """The cryoCARE-only folder this run uses, chosen as for denoise.method cryocare: the newest of
    denoised_cryocare/, _2, _3 ... unless its files are older than the tomograms (then the next free name), so
    tomograms denoised before are found and used; cc_output(p) itself with denoise.overwrite."""
    base = cc_output(p)
    if p['denoise'].get('overwrite'):
        return base
    from .post import fresh_output
    return fresh_output(p['work'], base, p['raw_dir'], p['patterns'])


def cc_plan_folder(p, cc_state):
    """cc_folder(p), or the next free name when the cryoCARE model is trained again and that folder holds
    tomograms of the earlier model (cryocare.run keeps them and writes to a new folder)."""
    f = cc_folder(p)
    if cc_state != 'ok' and not p['denoise'].get('overwrite') and glob.glob(os.path.join(p['work'], f, '*.mrc')):
        base = cc_output(p)
        f = next(n for n in [base] + ['%s_%d' % (base, k) for k in range(2, 1000)]
                 if not os.path.isdir(os.path.join(p['work'], n)))
    return f


def _cc_settings(p):
    """Deep copy of p for cryocare.run: method cryocare into cc_folder(p) (a new folder if it trains again)."""
    pc = copy.deepcopy(p)
    pc['denoise'].update(output=cc_folder(p), asked_output=cc_output(p), method='cryocare')
    return pc


def half_out(work, name, root=HALVES):
    """(even, odd) cryoCARE-denoised halves of the tomogram file <name>."""
    return icecream.half_paths(work, None, name, root)


def halves_todo(work, raw_dir, names, root=HALVES):
    """Tomogram file names whose cryoCARE halves are missing or older than the cryoCARE model or Warp's halves."""
    model = cryocare.model_path(work)
    t_model = os.path.getmtime(model) if os.path.isfile(model) else None
    left = []
    for n in names:
        outs, ins = half_out(work, n, root), cryocare.halves(work, raw_dir, n)
        if not all(os.path.isfile(o) for o in outs):
            left.append(n)
            continue
        t = min(os.path.getmtime(o) for o in outs)
        if (t_model and t < t_model) or any(os.path.isfile(i) and os.path.getmtime(i) > t for i in ins):
            left.append(n)
    return left


def predict_config(work, raw_dir, names, half, gpu, out_dir):
    """cryoCARE predict config that denoises one half (0 even, 1 odd) alone: the same file as even and odd."""
    files = [cryocare.halves(work, raw_dir, n)[half] for n in names]
    p = os.path.join(work, cryocare.DIR, 'predict_%s_config.json' % ('even', 'odd')[half])
    with open(p, 'w') as fh:
        json.dump({'path': cryocare.model_path(work), 'even': files, 'odd': files, 'n_tiles': cryocare.N_TILES,
                   'output': out_dir, 'overwrite': False, 'gpu_id': int(gpu)}, fh, indent=1)
    return p


def make_halves(work, raw_dir, names, runner, gpu, root=HALVES):
    """cryoCARE-denoise each half of names alone into <work>/<root>/ (cryocare_halves/). Returns an exit code."""
    tmp = os.path.join(work, HALVES_DIR)
    for half, sub in ((0, 'even'), (1, 'odd')):
        if os.path.isdir(tmp):
            shutil.rmtree(tmp)          # cryoCARE refuses an output folder that exists
        conf = predict_config(work, raw_dir, names, half, gpu, tmp)
        lp = os.path.join(cryocare.DIR, 'predict_%s.log' % sub)
        runner.say('cryocare_icecream: cryoCARE on the %s halves of %d tomograms -> %s/%s/' % (
            sub, len(names), root, sub))
        code = runner.run('%s --conf %s > %s 2>&1' % (cryocare.SCRIPTS[2], conf, lp))[0]
        made = sorted(glob.glob(os.path.join(tmp, '*.mrc')))
        out = os.path.join(work, root, sub)
        os.makedirs(out, exist_ok=True)
        for f in made:
            os.replace(f, os.path.join(out, os.path.basename(f)))
        if os.path.isdir(tmp):
            shutil.rmtree(tmp)
        if code or len(made) < len(names):
            runner.say('ERROR: cryoCARE on the %s halves: exit %d, %d of %d written. Last lines of %s:' % (
                sub, code, len(made), len(names), lp))
            for l in cryocare._tail(os.path.join(work, lp)):
                runner.say('    ' + l)
            return code or 1
    return 0


def plan(p, gpus):
    """(lines for the post plan, problems). Uses the same model checks as cryocare and icecream."""
    work, raw_dir, d = p['work'], p['raw_dir'], p['denoise']
    names, missing = cryocare.tomograms(work, raw_dir, p['patterns'])
    ok = [n for n in names if n not in missing]
    problems = []
    if names and not ok:
        problems.append('cryocare_icecream needs the odd/even half tomograms (recon.halfmaps: true, then step 8)')
    cc_state, cc_on = cryocare.model_state(work, raw_dir)
    ic_state, ic_on = icecream.model_state(work, raw_dir, DIR, hroot(p))
    total = d.get('icecream_iterations') or icecream.ITERATIONS
    out = os.path.join(work, d['output'])
    todo = [n for n in ok if d['overwrite'] or not os.path.isfile(os.path.join(out, n))]
    need = list(todo)
    if ic_state != 'ok':                # IceCream training needs the halves of its tilt series too (as run())
        need += [n for n in icecream.train_set(ok, cryocare.read_pass_list(work), d.get(icecream.TRAIN_KEY))[0]
                 if n not in need]
    cc_dir = cc_plan_folder(p, cc_state)
    cc_todo = [n for n in ok if d['overwrite'] or not os.path.isfile(os.path.join(work, cc_dir, n))]
    lines = ['    [denoise   RUN ] cryoCARE, then IceCream on the cryoCARE-denoised halves:',
             '                     1. cryoCARE model: %s' % (
                 'trained before (%s, on %d tilt series)' % (cryocare.model_path(work), len(cc_on))
                 if cc_state == 'ok' else 'train it (about 1 h, once per project)'),
             '                        cryoCARE-only tomograms -> %s/: %s' % (cc_dir,
                 '%d to do (about 2-3 min each; to compare)' % len(cc_todo) if d.get('cryocare_full', True)
                 else 'skipped (denoise.cryocare_full: false)'),
             '                     2. cryoCARE on each half alone: %d tomograms -> %s/even|odd/ (about 5 min each%s)'
             % (len(halves_todo(work, raw_dir, need, hroot(p))), hroot(p),
                '; includes the IceCream training set' if len(need) > len(todo) else ''),
             '                     3. IceCream model in %s/%s/: %s' % (
                 work, DIR, 'trained before (on %d tilt series)' % len(ic_on) if ic_state == 'ok' else
                 'train it on the cryoCARE halves (%s)' % icecream.train_time(len(gpus), total)),
             '                     then IceCream -> %s/: %d tomograms (about 4 min each per GPU)' % (
                 d['output'], len(todo))]
    return lines, problems


def run(p, cc_runner, ic_runner, gpus):
    """The three steps (see the module text). cc_runner activates the cryoCARE env, ic_runner the IceCream env."""
    work, raw_dir, d = p['work'], p['raw_dir'], p['denoise']
    gpus = [int(g) for g in (gpus or [0])]
    names, missing = cryocare.tomograms(work, raw_dir, p['patterns'])
    names = [n for n in names if n not in missing]
    if not names:
        cc_runner.say('ERROR: cryocare_icecream: no tomogram with odd/even halves')
        return 1
    pc = _cc_settings(p)                # cryoCARE: its own model and output, as denoise.method cryocare
    code = cryocare.run(pc, cc_runner, gpus[0], predict=d.get('cryocare_full', True))
    if code:
        return code
    out = os.path.join(work, d['output'])
    need = [n for n in names if d['overwrite'] or not os.path.isfile(os.path.join(out, n))]
    if icecream.model_state(work, raw_dir, DIR, hroot(p))[0] != 'ok':      # training needs its tilt series too
        chosen = d.get(icecream.TRAIN_KEY)
        need += [n for n in icecream.train_set(names, cryocare.read_pass_list(work), chosen)[0] if n not in need]
    todo = halves_todo(work, raw_dir, need, hroot(p))
    if todo:
        code = make_halves(work, raw_dir, todo, cc_runner, gpus[0], hroot(p))
        if code:
            return code
    elif need:
        cc_runner.say('cryocare_icecream: the cryoCARE halves of %d tomograms are up to date in %s/' % (
            len(need), hroot(p)))
    return icecream.run(p, ic_runner, gpus, dname=DIR, hroot=hroot(p))


def iso_input(p, cc_dir):
    """p for the iso step of cryocare_iso: easymode denoise --method iso reads the cryoCARE-denoised tomograms in
    cc_dir."""
    return dict(p, raw_dir=cc_dir, denoise=dict(p['denoise'], method='iso'))


def iso_plan(p, gpus, command):
    """(lines for the post plan, problems) of cryocare_iso. command: post.denoise_command."""
    work, raw_dir, d = p['work'], p['raw_dir'], p['denoise']
    names, missing = cryocare.tomograms(work, raw_dir, p['patterns'])
    ok = [n for n in names if n not in missing]
    problems = []
    if names and not ok:
        problems.append('cryocare_iso needs the odd/even half tomograms (recon.halfmaps: true, then step 8)')
    cc_state, cc_on = cryocare.model_state(work, raw_dir)
    cc_dir = cc_plan_folder(p, cc_state)
    cc_todo = [n for n in ok if d['overwrite'] or not os.path.isfile(os.path.join(work, cc_dir, n))]
    out = os.path.join(work, d['output'])
    todo = [n for n in ok if d['overwrite'] or not os.path.isfile(os.path.join(out, n))]
    lines = ['    [denoise   RUN ] cryoCARE, then iso (IsoNet2-like, pretrained) on the cryoCARE-denoised tomograms:',
             '                     1. cryoCARE model: %s' % (
                 'trained before (%s, on %d tilt series)' % (cryocare.model_path(work), len(cc_on))
                 if cc_state == 'ok' else 'train it (about 1 h, once per project)'),
             '                        cryoCARE tomograms -> %s/: %d to do (about 2-3 min each)%s' % (
                 cc_dir, len(cc_todo), '; %d there already, used as they are' % (len(ok) - len(cc_todo))
                 if len(cc_todo) < len(ok) else ''),
             '                     2. %s' % command(iso_input(p, cc_dir), gpus, p['patterns'][0]),
             '                        iso -> %s/: %d tomograms (about 3 min each), %s' % (
                 d['output'], len(todo), 'existing files overwritten' if d['overwrite'] else 'existing files kept')]
    return lines, problems


def iso_run(p, cc_runner, em_runner, gpus, command):
    """cryoCARE (its model and denoised_cryocare/, as denoise.method cryocare), then easymode iso on those."""
    gpus = [int(g) for g in (gpus or [0])]
    names, missing = cryocare.tomograms(p['work'], p['raw_dir'], p['patterns'])
    if not [n for n in names if n not in missing]:
        cc_runner.say('ERROR: cryocare_iso: no tomogram with odd/even halves')
        return 1
    pc = _cc_settings(p)
    code = cryocare.run(pc, cc_runner, gpus[0], predict=True)
    if code:
        return code
    cc_dir, d = pc['denoise']['output'], p['denoise']      # the folder cryoCARE really wrote (new if it trained again)
    if not d['overwrite']:      # iso results older than these cryoCARE tomograms stay; the new ones go to a new folder
        from .post import fresh_output
        d['output'] = fresh_output(p['work'], d.get('asked_output') or d['output'], cc_dir, p['patterns'])
    em_runner.say('cryocare_iso: iso on the cryoCARE-denoised tomograms in %s/ -> %s/' % (cc_dir, d['output']))
    pi = iso_input(p, cc_dir)
    for x in p['patterns']:
        code = code or em_runner.run(command(pi, gpus, x))[0]
    return code
