# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Optional stages after reconstruction: validate, easymode denoise, easymode segment.

Switched on/off in easiermode.yaml (denoise.enabled, segment.enabled) or on the command line
(easiermode recon --denoise/--no-denoise, --segment/--no-segment). `easiermode recon --apply` runs them
right after a successful reconstruction; `easiermode post` runs them alone on existing tomograms.

  validate   light: reads Warp XML/log files, writes <work>/validation/ (always after recon)
  denoise    GPU: easymode denoise --method n2n|ddw|iso -> <work>/denoised_<method>/, or cryocare / icecream: a
             network trained on this dataset first (easiermode/cryocare.py, icecream.py, own envs), or
             cryocare_icecream: IceCream on cryoCARE-denoised halves (easiermode/chain.py)
             cryocare_iso: easymode iso on the cryoCARE-denoised tomograms (easiermode/chain.py)
             -> <work>/denoised_<method>/
             Several methods (denoise.method: [icecream, cryocare_icecream] or --method icecream,iso): run one
             after the other, each into its own denoised_<method>/; segment (input: denoised) uses the first.
             denoise.destripe_first: the bands are removed from the tomograms and their halves first
             (easiermode/destripe.py run_first -> recon_destripe_first/), and the output is
             denoised_<method>_destripe_first/.
  segment    GPU: easymode segment <features> on the raw tomograms (segment.input: raw) -> <work>/segmented/, or on
             the tomograms of one denoise method (segment.input: cryocare, ...; denoised = the first method)
             -> <work>/segmented_<method>/, so segmentations of different inputs do not overwrite each other

easymode skips tomograms that already have an output file (unless overwrite: true), so a stopped
run can simply be started again. Both run in the easymode env only: the warp env must not be on
PATH (its CUDA/TensorFlow libraries break easymode's TensorFlow).
"""

import datetime
import glob
import os
import shlex
import time

from . import chain, cryocare, icecream
from .common import Log
from .tools import list_gpus, resolve_env

DENOISE_METHODS = ('n2n', 'ddw', 'iso', 'cryocare', 'icecream', 'cryocare_icecream', 'cryocare_iso')
# methods that train a network on this dataset first (module per method, same functions)
TRAINED = {'cryocare': cryocare, 'icecream': icecream}
TRAINED_LABEL = {'cryocare': 'cryoCARE', 'icecream': 'IceCream'}
TRAIN_TIME = {'cryocare': 'about 1 h, once per project',
              'icecream': 'about 4.6 h on 1 GPU, about half on 2; once per project'}
SEGMENT_INPUTS = ('raw', 'denoised') + DENOISE_METHODS
# denoised_<method><suffix>/ folders that can be segmented or leveled too: destriped before denoising, after, or both
FOLDER_SUFFIXES = ('_destripe_first_destriped', '_destripe_first', '_destriped')


def split_input(name):
    """'cryocare_destripe_first' -> ('cryocare', '_destripe_first'); 'iso' -> ('iso', ''); None if name is not a
    denoise method, with or without one of FOLDER_SUFFIXES."""
    name = str(name or '').strip().lower()
    for m in sorted(DENOISE_METHODS, key=len, reverse=True):
        if name == m:
            return m, ''
        if name.startswith(m) and name[len(m):] in FOLDER_SUFFIXES:
            return m, name[len(m):]
    return None
DENOISE_DEFAULTS = {'enabled': False, 'method': 'iso', 'output': None, 'overwrite': False, 'tta': 4,
                    'cryocare_train': None, 'icecream_train': None, 'icecream_iterations': None, 'icecream_crop': None,
                    'destripe': False, 'destripe_first': False, 'cryocare_full': True}
SEGMENT_DEFAULTS = {'enabled': False, 'features': ['membrane'], 'input': 'raw', 'output': 'segmented',
                    'tta': 2, 'overwrite': False}


class PostError(ValueError):
    pass


def method_list(value):
    """Denoise methods from a config value or --method: 'iso', 'icecream,iso', ['icecream', 'iso'] -> a list in
    that order (no doubles). Unknown names raise PostError."""
    if isinstance(value, (list, tuple)):
        items = [str(x) for x in value]
    else:
        items = str(value if value is not None else '').replace(',', ' ').split()
    out = []
    for x in items:
        x = x.strip().lower()
        if not x:
            continue
        if x not in DENOISE_METHODS:
            raise PostError('denoise.method %r is not known; use one or more of: %s' % (x, ', '.join(DENOISE_METHODS)))
        if x not in out:
            out.append(x)
    if not out:
        raise PostError('denoise.method is empty; use one or more of: %s' % ', '.join(DENOISE_METHODS))
    return out


def _stale(work, out, raw_dir, patterns):
    """True if some file in <out> is older than the tomogram it was made from (the tomograms were remade since)."""
    for pat in patterns:
        for f in glob.glob(os.path.join(work, out, pat)):
            src = os.path.join(work, raw_dir, os.path.basename(f))
            if os.path.isfile(src) and os.path.getmtime(src) > os.path.getmtime(f):
                return True
    return False


def fresh_output(work, out, raw_dir, patterns):
    """Output folder for denoising without overwriting: <out>, or <out>_2, <out>_3, ... The last existing one of
    these is used again (a stopped run resumes there), unless its files are older than the tomograms, i.e. the
    tomograms were reconstructed again (e.g. after MissAlignment): then the next free name, so the earlier
    results stay for comparison."""
    base = str(out).rstrip(os.sep)
    names = [base] + ['%s_%d' % (base, k) for k in range(2, 1000)]
    last = None
    for n in names:
        if not os.path.isdir(os.path.join(work, n)):
            break
        last = n
    if last is None:
        return base
    if _stale(work, last, raw_dir, patterns):
        return names[names.index(last) + 1]
    return last


def _bool(v, name):
    if isinstance(v, bool):
        return v
    if v is None:
        return False
    s = str(v).strip().lower()
    if s in ('true', 'yes', 'on', '1'):
        return True
    if s in ('false', 'no', 'off', '0'):
        return False
    raise PostError('%s must be true or false, not %r' % (name, v))


def post_settings(cfg, denoise=None, segment=None, method=None, ts=None):
    """Merged settings for the post stages. denoise/segment: True/False from the command line, None = config.
    method: denoise method from the command line (output then denoised_<method>/). ts: only these tilt series
    (a name such as TS_14_ts_001 or a list of names; shell-style wildcards allowed)."""
    d = dict(DENOISE_DEFAULTS)
    d.update(cfg.get('denoise') or {})
    g = dict(SEGMENT_DEFAULTS)
    g.update(cfg.get('segment') or {})
    d['enabled'] = _bool(d['enabled'], 'denoise.enabled') if denoise is None else bool(denoise)
    g['enabled'] = _bool(g['enabled'], 'segment.enabled') if segment is None else bool(segment)
    if method:
        d['method'], d['output'] = method, None
    d['methods'] = method_list(d['method'])
    d['method'] = d['methods'][0]               # one method per run of the stages; plan() makes one per method
    if len(d['methods']) > 1:
        d['output'] = None                      # several methods: each into its own denoised_<method>/
    d['destripe_first'] = _bool(d['destripe_first'], 'denoise.destripe_first')
    d['output'] = str(d['output'] or 'denoised_%s' % d['method']).rstrip(os.sep)
    d['halves_dir'] = chain.HALVES
    if d['destripe_first']:                     # own names: never mixed with results made without it
        from .destripe import FIRST_SUFFIX
        if not d['output'].endswith(FIRST_SUFFIX):
            d['output'] += FIRST_SUFFIX
        d['halves_dir'] += FIRST_SUFFIX
    d['overwrite'] = _bool(d['overwrite'], 'denoise.overwrite')
    d['destripe'] = _bool(d['destripe'], 'denoise.destripe')
    d['cryocare_full'] = _bool(d['cryocare_full'], 'denoise.cryocare_full')
    for key in ('cryocare_train', 'icecream_train'):
        ct = d[key]
        if isinstance(ct, str):
            ct = [] if ct.strip().lower() in ('', 'auto', 'none', 'null') else ct.replace(',', ' ').split()
        d[key] = [str(x).strip() for x in (ct or []) if str(x).strip()] or None
    if d['icecream_iterations'] not in (None, ''):
        d['icecream_iterations'] = int(d['icecream_iterations'])
        if not 1000 <= d['icecream_iterations'] <= 500000:
            raise PostError('denoise.icecream_iterations is %s; use 1000-500000 (default 20000)'
                            % d['icecream_iterations'])
    if d.get('icecream_crop') not in (None, ''):
        d['icecream_crop'] = int(d['icecream_crop'])
        if d['icecream_crop'] not in (72, 96, 144):
            raise PostError('denoise.icecream_crop is %s; use 72, 96 or 144 (default 144)' % d['icecream_crop'])
    else:
        d['icecream_crop'] = None
    d['tta'] = int(d['tta'])
    if not 1 <= d['tta'] <= 16:
        raise PostError('denoise.tta is %s; use 1-16' % d['tta'])
    feats = g['features']
    if isinstance(feats, str):
        feats = feats.replace(',', ' ').split()
    g['features'] = [str(f).strip() for f in (feats or []) if str(f).strip()]
    if g['enabled'] and not g['features']:
        raise PostError('segment.enabled is true but segment.features is empty (e.g. [membrane, ribosome])')
    g['input'] = str(g['input']).strip().lower()
    if g['input'] not in SEGMENT_INPUTS and not split_input(g['input']):
        raise PostError('segment.input is %r; use raw, denoised (the first denoise method) or a denoise method: %s '
                        '(or one with %s, for its denoised_<method>... folder)'
                        % (g['input'], ', '.join(DENOISE_METHODS), ' / '.join(FOLDER_SUFFIXES)))
    # the denoise method whose tomograms are segmented (None = the raw tomograms)
    g['source'] = None if g['input'] == 'raw' else d['methods'][0] if g['input'] == 'denoised' else g['input']
    if g['source'] and str(g['output']).rstrip(os.sep) == SEGMENT_DEFAULTS['output']:
        g['output'] = '%s_%s' % (SEGMENT_DEFAULTS['output'], g['source'])     # segmented_<method>/
    g['overwrite'] = _bool(g['overwrite'], 'segment.overwrite')
    g['tta'] = int(g['tta'])
    work = cfg['project']['work']
    apix = float((cfg.get('recon') or {}).get('tomo_apix', 10.0))
    if isinstance(ts, str):
        ts = [ts]
    raw_dir = os.path.join('warp_tiltseries', 'reconstruction')
    skipped = []
    if not ts:          # tilt series marked "exclude" in the Tomograms tab (tomogram_choice.txt) are skipped
        from . import tomoview
        skipped = tomoview.excluded(work)
        if skipped:
            ts = [n for n, _ in tomoview.tomograms(work, raw_dir) if n not in skipped] or ['(none kept)']
    patterns = ['%s_%.2fApx.mrc' % (x, apix) for x in (ts or ['*'])]
    gpus = (cfg.get('compute') or {}).get('gpus')
    d['asked_output'] = d['output']
    if not d['overwrite']:
        d['output'] = fresh_output(work, d['output'], raw_dir, patterns)
    return {'work': work, 'denoise': d, 'segment': g, 'patterns': patterns, 'gpus': gpus,
            'raw_dir': raw_dir, 'skipped': skipped}


def _gpu_arg(gpus):
    return ','.join(str(int(x)) for x in gpus)


def denoise_command(p, gpus, pattern=None):
    d = p['denoise']
    cmd = 'easymode denoise --data %s --output %s --method %s --tta %d --gpu %s' % (
        shlex.quote(os.path.join(p['raw_dir'], pattern or p['patterns'][0])), shlex.quote(d['output']), d['method'], d['tta'],
        _gpu_arg(gpus))
    return cmd + (' --overwrite' if d['overwrite'] else '')


def existing_denoised(work, method):
    """The newest denoised_<method>/ folder (denoised_<method>_2, _3 ... when the tomograms were remade)."""
    base = 'denoised_%s' % method
    last = base
    for k in range(2, 1000):
        if not os.path.isdir(os.path.join(work, '%s_%d' % (base, k))):
            break
        last = '%s_%d' % (base, k)
    return last


def segment_input_dir(p):
    src = p['segment'].get('source')
    if not src:
        return p['raw_dir']
    if p.get('seg_from') and p['seg_from']['method'] == src:
        return p['seg_from']['output']
    if p['denoise']['enabled'] and p['denoise']['method'] == src:
        return p['denoise']['output']
    return existing_denoised(p['work'], _with_first(p, src))


def _with_first(p, method):
    """method, or method + '_destripe_first' when denoise.destripe_first is on (its denoised_ folder). A name that
    already names a folder variant (cryocare_destripe_first, iso_destriped) is kept."""
    if p['denoise'].get('destripe_first') and method in DENOISE_METHODS:
        from .destripe import FIRST_SUFFIX
        return method + FIRST_SUFFIX
    return method


def d_first(p):
    return bool(p['denoise'].get('destripe_first'))


def segment_command(p, gpus, pattern=None):
    g = p['segment']
    cmd = 'easymode segment %s --data %s --output %s --tta %d --gpu %s' % (
        ' '.join(shlex.quote(f) for f in g['features']),
        shlex.quote(os.path.join(segment_input_dir(p), pattern or p['patterns'][0])), shlex.quote(g['output']), g['tta'],
        _gpu_arg(gpus))
    return cmd + (' --overwrite' if g['overwrite'] else '')


def _count(work, sub, patterns):
    if isinstance(patterns, str):
        patterns = [patterns]
    return len(set(f for x in patterns for f in glob.glob(os.path.join(work, sub, x))))


def clean_env(drop_dirs):
    """os.environ copy with PATH / LD_LIBRARY_PATH entries inside drop_dirs removed (keeps warp off PATH)."""
    env = dict(os.environ)
    drops = [os.path.realpath(x).rstrip(os.sep) + os.sep for x in drop_dirs if x]
    for key in ('PATH', 'LD_LIBRARY_PATH'):
        if key in env:
            keep = [x for x in env[key].split(os.pathsep)
                    if x and not any((os.path.realpath(x).rstrip(os.sep) + os.sep).startswith(d) for d in drops)]
            env[key] = os.pathsep.join(keep)
    return env


def plan(cfg, log, denoise=None, segment=None, after_recon=False, gpu_check=True, method=None, ts=None):
    """Print what the post stages will do. Returns (settings, problems, warnings). Several denoise methods: one
    plan per method, run one after the other (settings['multi'] lists them; the first validates, the last
    segments, on the output of the method segment.input names, or the raw tomograms)."""
    try:
        p = post_settings(cfg, denoise, segment, method, ts)
    except (PostError, ValueError) as e:
        return None, [str(e)], []
    methods = p['denoise']['methods']
    seg_src = p['segment'].get('source')
    if not p['denoise']['enabled'] or len(methods) == 1:
        return _plan_one(cfg, log, denoise, segment, after_recon, gpu_check, methods[0], ts)
    import copy
    log('Denoise with %d methods, one after the other (each into its own folder): %s' % (
        len(methods), ', '.join(methods)))
    parts, problems, warnings, seen = [], [], [], set()
    for i, m in enumerate(methods):
        c = copy.deepcopy(cfg)
        c.setdefault('denoise', {})
        c['denoise'] = dict(c['denoise'] or {}, method=m, output=None)
        c['segment'] = dict(c.get('segment') or {}, input=seg_src or 'raw')   # 'denoised' = the run's first method
        last = i == len(methods) - 1
        if i:
            log('')
            log('  -- then method %d of %d: %s --' % (i + 1, len(methods), m))
        q, pr, wa = _plan_one(c, log, denoise, segment if last else False, after_recon, gpu_check, m, ts,
                              first=i == 0, seg_from=next((q['denoise'] for q in parts
                                                           if q['denoise']['method'] == seg_src), None) if last else None,
                              seg_line=last, made=methods)
        for x in pr:                            # the same problem for every method (no GPU ...): said once
            if x not in seen:
                seen.add(x)
                problems.append('%s: %s' % (m, x))
        for x in wa:
            if x not in seen:
                seen.add(x)
                warnings.append('%s: %s' % (m, x))
        if q is None:
            return None, problems, warnings
        parts.append(q)
    p = dict(parts[0])
    p['multi'] = parts
    return p, problems, warnings


def _plan_one(cfg, log, denoise=None, segment=None, after_recon=False, gpu_check=True, method=None, ts=None,
              first=True, seg_from=None, seg_line=True, made=None):
    """plan() for one denoise method. first: also validate; seg_from: the denoise settings whose output the
    segment step uses (several methods: the first one's)."""
    problems, warnings = [], []
    try:
        p = post_settings(cfg, denoise, segment, method, ts)
    except (PostError, ValueError) as e:
        return None, [str(e)], []
    p['first'] = first
    p['seg_from'] = seg_from
    work = p['work']
    gpu_lines = list_gpus() or []
    p['gpu_list'] = p['gpus'] if p['gpus'] else list(range(len(gpu_lines)))
    envs = cfg.get('envs') or {}
    p['em_env'] = resolve_env(envs.get('easymode'))
    p['warp_env'] = resolve_env(envs.get('warp'))
    need_gpu = p['denoise']['enabled'] or p['segment']['enabled']
    tm = TRAINED.get(p['denoise']['method']) if p['denoise']['enabled'] else None
    is_cc = tm is not None
    is_chain = p['denoise']['enabled'] and p['denoise']['method'] == chain.METHOD
    is_ciso = p['denoise']['enabled'] and p['denoise']['method'] == chain.ISO
    lab = TRAINED_LABEL.get(p['denoise']['method'], '')
    need_em = (p['denoise']['enabled'] and not is_cc and not is_chain) or p['segment']['enabled']
    if need_em and not p['em_env']:
        problems.append('easymode env not found: %s' % envs.get('easymode'))
    if is_cc:
        p['cc_env'], asked = tm.find_env(cfg, resolve_env)
        m = p['denoise']['method']
        if not p['cc_env']:
            problems.append('%s env not found (%s): install it with scripts/install_%s.sh, or set envs.%s in '
                            'easiermode.yaml' % (lab, asked, m, m))
    if is_chain:
        p['cc_env'], asked_cc = cryocare.find_env(cfg, resolve_env)
        p['ic_env'], asked_ic = icecream.find_env(cfg, resolve_env)
        for env, asked, m in ((p['cc_env'], asked_cc, 'cryocare'), (p['ic_env'], asked_ic, 'icecream')):
            if not env:
                problems.append('%s env not found (%s): cryocare_icecream needs it; install it with '
                                'scripts/install_%s.sh, or set envs.%s in easiermode.yaml' % (m, asked, m, m))
    if is_ciso:
        p['cc_env'], asked = cryocare.find_env(cfg, resolve_env)
        if not p['cc_env']:
            problems.append('cryocare env not found (%s): cryocare_iso needs it; install it with '
                            'scripts/install_cryocare.sh, or set envs.cryocare in easiermode.yaml' % asked)
    if need_gpu and not p['gpu_list'] and gpu_check:
        problems.append('no GPU found (nvidia-smi -L)')
    n_raw = _count(work, p['raw_dir'], p['patterns'])
    if not after_recon and need_gpu and n_raw == 0:
        problems.append('no tomograms %s in %s' % (' '.join(p['patterns']), os.path.join(work, p['raw_dir'])))
    if not after_recon and need_gpu and len(p['patterns']) > 1:
        miss = [x for x in p['patterns'] if not _count(work, p['raw_dir'], x)]
        if miss:
            problems.append('no tomogram for: %s' % ', '.join(miss))
    g = p['segment']
    made_now = set(made or p['denoise']['methods']) if p['denoise']['enabled'] else set()
    if (chain.METHOD in made_now and p['denoise'].get('cryocare_full', True)) or chain.ISO in made_now:
        made_now.add('cryocare')                # cryocare_icecream and cryocare_iso also write denoised_cryocare/
    seg_dir = existing_denoised(work, _with_first(p, g['source'])) if g['source'] else None
    sm = split_input(g['source']) if g['source'] else None
    made = bool(sm) and sm[0] in made_now and sm[1] in ('', '_destripe_first' if d_first(p) else '')
    if g['enabled'] and g['source'] and not made and _count(work, seg_dir, p['patterns']) == 0:
        problems.append('segment on %s: %s/ has no tomograms and this run does not denoise with %s; tick %s under '
                        'denoise, or segment the raw tomograms' % (g['source'], seg_dir, g['source'], g['source']))
    gpus = p['gpu_list'] or [0]
    if first:
        log('After reconstruction (optional stages, switch in easiermode.yaml or with --denoise/--segment):')
        log('    [validate  RUN ] easiermode validate --apply   (light; writes %s/validation/)' % work)
    d = p['denoise']
    if d['enabled'] and d['destripe_first'] and first:
        from .destripe import FIRST_DIR
        log('    [destripe  RUN ] before denoising: the tomograms and their even/odd halves %s/ -> %s/ (CPU, a few s '
            'each; float32: up to 2x the size of the tomograms; %s/ is not changed)' % (p['raw_dir'], FIRST_DIR,
                                                                                     p['raw_dir']))
    if p.get('skipped') and first:
        log('    (skipped: %d tilt series marked "exclude" in %s: %s)' % (
            len(p['skipped']), os.path.join(work, 'tomogram_choice.txt'),
            ', '.join(p['skipped'][:6]) + (' ...' if len(p['skipped']) > 6 else '')))
    if is_cc:
        m = d['method']
        names, missing = tm.tomograms(work, p['raw_dir'], p['patterns'])
        if not after_recon and names and len(missing) == len(names):
            problems.append(m + ' needs the odd/even half tomograms (warp_tiltseries/reconstruction/even, odd) '
                            'and there are none: set recon.halfmaps: true and run step 8 again')
        elif missing:
            warnings.append('%d tomograms have no odd/even halves and are not denoised by %s: %s'
                            % (len(missing), m, ', '.join(missing[:5]) + (' ...' if len(missing) > 5 else '')))
        state, trained_on = tm.model_state(work, p['raw_dir'])
        ok = [n for n in names if n not in missing]
        chosen = d[m + '_train']
        if chosen:
            files, not_found = tm.chosen_files(ok, chosen)
            if not_found and not after_recon:
                problems.append('denoise.' + m + '_train names tilt series without a tomogram with odd/even halves '
                                '(check the names; they look like TS_6_ts_004): %s' % ', '.join(not_found))
            if state == 'ok' and sorted(files) != sorted(trained_on):
                state = 'other'
        if state == 'ok':
            log('    [denoise   RUN ] %s with the model trained before (%s, on %d tilt series)'
                % (lab, tm.model_path(work), len(trained_on)))
        else:
            tn, note = tm.train_set(ok, tm.read_pass_list(work), chosen) if ok else ([], '')
            note = note.replace('denoise.cryocare_train', 'denoise.%s_train' % m)
            log('    [denoise   RUN ] %s: train a model on %s (%s)' % (lab,
                '%d tilt series (%s; validate runs first and may change this): %s' % (
                    len(tn), note, ', '.join(n.rsplit('_', 1)[0] for n in tn)) if tn
                else 'the tomograms that recon makes', {'stale': 'the old model is older than its tomograms',
                                                         'other': 'denoise.%s_train changed' % m}.get(
                    state, TRAIN_TIME[m] if m != 'icecream' else icecream.train_time(
                        len(gpus), d['icecream_iterations'] or icecream.ITERATIONS))))
        log('                     then denoise -> %s/, %s%s; files in %s/%s/' % (
            d['output'], 'existing files overwritten' if d['overwrite'] else 'existing files kept',
            '; predict cube %d (denoise.icecream_crop%s)' % (
                d.get('icecream_crop') or icecream.CROP, '' if d.get('icecream_crop') else ': default')
            if 'icecream' in m else '', work, tm.DIR))
        n_done = _count(work, d['output'], p['patterns'])
        if n_done and not d['overwrite']:
            warnings.append('%d tomograms already in %s/ are kept and not redone' % (n_done, d['output']))
    elif is_ciso:
        lines, probs = chain.iso_plan(p, gpus, denoise_command)
        for l in lines:
            log(l)
        if not after_recon:
            problems += probs
        n_done = _count(work, d['output'], p['patterns'])
        if n_done and not d['overwrite']:
            warnings.append('%d tomograms already in %s/ are kept and not redone' % (n_done, d['output']))
    elif is_chain:
        lines, probs = chain.plan(p, gpus)
        for l in lines:
            log(l)
        if not after_recon:
            problems += probs
        n_done = _count(work, d['output'], p['patterns'])
        if n_done and not d['overwrite']:
            warnings.append('%d tomograms already in %s/ are kept and not redone' % (n_done, d['output']))
    elif d['enabled']:
        from .destripe import FIRST_DIR
        for x in p['patterns']:
            log('    [denoise   RUN ] %s' % denoise_command(dict(p, raw_dir=FIRST_DIR) if d['destripe_first'] else p,
                                                           gpus, x))
        log('                     method %s, output %s/, %s' % (
            d['method'], d['output'], 'existing files overwritten' if d['overwrite'] else 'existing files kept'))
        if d['output'] != d['asked_output']:
            log('                     (the earlier denoised results in %s/... were made from older tomograms; '
                'they stay, the new ones go to %s/)' % (d['asked_output'], d['output']))
        n_done = _count(work, d['output'], p['patterns'])
        if n_done and not d['overwrite']:
            warnings.append('%d tomograms already in %s/ are kept and not redone; if the reconstruction changed, '
                            'set denoise.overwrite: true or rename that folder' % (n_done, d['output']))
        if d['destripe']:
            log('    [destripe  RUN ] easiermode destripe: %s/ -> %s_destriped/ (CPU, about 1 min per tomogram; '
                'removes horizontal bands, see easiermode destripe --help)' % (d['output'], d['output']))
    else:
        log('    [denoise   skip] (denoise.enabled: false)')
    if g['enabled']:
        for x in p['patterns']:
            log('    [segment   RUN ] %s' % segment_command(p, gpus, x))
        log('                     features %s on the %s tomograms, output %s/' % (
            ', '.join(g['features']), 'raw' if not g['source'] else '%s-denoised' % g['source'], g['output']))
    elif seg_line:
        log('    [segment   skip] (segment.enabled: false)')
    if need_gpu:
        if is_chain:
            log('    cost: GPU %s; cryoCARE about 1 h training (if needed, on GPU %s) + about 5 min per tomogram per GPU (both halves) + about 2-3 min per tomogram per GPU (cryoCARE alone, %s/; denoise.cryocare_full); '
                '%s; segment about 1-3 min per tomogram per feature (%d tomograms now)' % (gpus, gpus[0], chain.cc_output(p), icecream.cost(len(gpus), p['denoise'].get('icecream_iterations')), n_raw))
        elif is_ciso:
            log('    cost: GPU %s; cryoCARE about 1 h training (if needed, on GPU %s) + about 2-3 min per tomogram per GPU, then '
                'iso about 3 min per tomogram; segment about 1-3 min per tomogram per feature (%d tomograms now)'
                % (gpus, gpus[0], n_raw))
        elif is_cc and p['denoise']['method'] == 'icecream':
            log('    cost: GPU %s; %s; segment about 1-3 min per tomogram per feature (%d tomograms now)'
                % (gpus, icecream.cost(len(gpus), p['denoise'].get('icecream_iterations')), n_raw))
        elif is_cc:
            log('    cost: GPU %s; cryoCARE about 1 h training (if needed, on GPU %s) + about 2-3 min per tomogram per GPU; '
                'segment about 1-3 min per tomogram per feature (%d tomograms now)' % (gpus, gpus[0], n_raw))
        elif d['enabled']:
            log('    cost: GPU %s; about 3 min per tomogram for denoise (tta 4) and about 1-3 min per tomogram per '
                'feature for segment (%d tomograms now)' % (gpus, n_raw))
        else:
            log('    cost: GPU %s; segment about 1-3 min per tomogram per feature (%d tomograms now)' % (gpus, n_raw))
    return p, problems, warnings


def run_stages(cfg, p, log_path):
    """Run validate, denoise, segment in that order (after plan() found no problems). Returns exit code.
    Several denoise methods (p['multi']): one after the other; a method that fails does not stop the next ones
    (the segment step is left out when the method it uses failed); Ctrl+C stops all."""
    if not p.get('multi'):
        return _run_one(cfg, p, log_path)
    parts = p['multi']
    names = [q['denoise']['method'] for q in parts]
    failed = []
    for i, q in enumerate(parts):
        _say_file(log_path, '\n==== denoise method %d of %d: %s (then: %s) ====' % (
            i + 1, len(parts), names[i], ', '.join(names[i + 1:]) or 'nothing'))
        src = q['segment'].get('source')
        if i == len(parts) - 1 and q['segment']['enabled'] and src in failed:
            q['segment'] = dict(q['segment'], enabled=False)
            _say_file(log_path, 'segment left out: %s, whose output it uses, failed' % src)
        rc = _run_one(cfg, q, log_path)
        if rc == 130:
            _say_file(log_path, 'STOPPED: methods not run: %s' % (', '.join(names[i + 1:]) or 'none'))
            return 130
        if rc:
            failed.append(names[i])
    _say_file(log_path, '\ndenoise methods: %s' % ', '.join('%s %s' % (n, 'FAILED' if n in failed else 'done')
                                                             for n in names))
    return 1 if failed else 0


def _say_file(log_path, text):
    print(text, flush=True)
    with open(log_path, 'a', encoding='utf-8', errors='replace') as fh:
        fh.write(text + '\n')


def _run_one(cfg, p, log_path):
    from .recon import Runner, conda_sh_for
    from .validate import run_validate
    work = p['work']
    if p.get('first', True):
        with open(log_path, 'a', encoding='utf-8', errors='replace') as fh:
            fh.write('\n==== easiermode post: validate ====\n')
        print('')
        print('==== validate ====')
        rc_val = run_validate(cfg, apply=True, show=10)
        if rc_val not in (0, None):
            print('WARNING: validate ended with code %s (the tomograms are not affected; continuing)' % rc_val)
    dp = p      # what the denoiser reads: Warp's tomograms, or the destriped copies (denoise.destripe_first)
    if not (p['denoise']['enabled'] or p['segment']['enabled']):
        return 0
    tm = TRAINED.get(p['denoise']['method']) if p['denoise']['enabled'] else None
    is_cc = tm is not None
    is_chain = p['denoise']['enabled'] and p['denoise']['method'] == chain.METHOD
    is_ciso = p['denoise']['enabled'] and p['denoise']['method'] == chain.ISO
    first_env = p['cc_env'] if (is_cc or is_chain) else p['em_env']
    conda_sh = conda_sh_for(first_env)
    if not conda_sh:
        print('ERROR: conda.sh not found for env %s' % first_env)
        return 1
    runner = Runner(work, log_path, [p['em_env'] or first_env], conda_sh)
    runner.env = clean_env([p['warp_env']])
    gpus = p['gpu_list']
    rc = 0
    try:
        if p['denoise']['enabled'] and p['denoise']['destripe_first']:
            from .destripe import FIRST_DIR, run_first
            runner.say('')
            runner.say('==== destripe: before denoising, %s/ (and even/odd) -> %s/ (CPU) ====' % (p['raw_dir'],
                                                                                              FIRST_DIR))
            if run_first(work, p['raw_dir'], p['patterns'], runner.say):
                runner.say('ERROR: destripe before denoising did not finish; denoise is not started.')
                return 1
            dp = dict(p, raw_dir=FIRST_DIR)
        if is_cc:
            runner.say('')
            m = p['denoise']['method']
            runner.say('==== denoise: %s (%s env only, warp env removed from PATH) ====' % (TRAINED_LABEL[m], m))
            d = p['denoise']
            if not d['overwrite']:
                d['output'] = fresh_output(work, d['asked_output'], p['raw_dir'], p['patterns'])
            cc = Runner(work, log_path, [p['cc_env']], conda_sh)
            cc.env = runner.env
            try:
                code = tm.run(dp, cc, gpus or [0])
            finally:
                cc.close()
            n = _count(work, d['output'], p['patterns'])
            runner.say('denoised tomograms in %s/: %d' % (d['output'], n))
            if code or n == 0:
                runner.say('ERROR: denoise failed (exit %d); segment is not started.' % code)
                return 1
        elif is_ciso:
            runner.say('')
            runner.say('==== denoise: cryoCARE, then iso on the cryoCARE tomograms (their own envs, warp env removed '
                       'from PATH) ====')
            d = p['denoise']
            if not d['overwrite']:
                d['output'] = fresh_output(work, d['asked_output'], p['raw_dir'], p['patterns'])
            cc = Runner(work, log_path, [p['cc_env']], conda_sh)
            cc.env = runner.env
            try:
                code = chain.iso_run(dp, cc, runner, gpus or [0], denoise_command)
            finally:
                cc.close()
            n = _count(work, d['output'], p['patterns'])
            runner.say('denoised tomograms in %s/: %d' % (d['output'], n))
            if code or n == 0:
                runner.say('ERROR: denoise failed (exit %d); segment is not started.' % code)
                return 1
        elif is_chain:
            runner.say('')
            runner.say('==== denoise: cryoCARE, then IceCream on the cryoCARE halves (their own envs, warp env removed '
                       'from PATH) ====')
            d = p['denoise']
            if not d['overwrite']:
                d['output'] = fresh_output(work, d['asked_output'], p['raw_dir'], p['patterns'])
            cc = Runner(work, log_path, [p['cc_env']], conda_sh)
            ic = Runner(work, log_path, [p['ic_env']], conda_sh)
            cc.env = ic.env = runner.env
            try:
                code = chain.run(dp, cc, ic, gpus or [0])
            finally:
                cc.close()
                ic.close()
            n = _count(work, d['output'], p['patterns'])
            runner.say('denoised tomograms in %s/: %d' % (d['output'], n))
            if code or n == 0:
                runner.say('ERROR: denoise failed (exit %d); segment is not started.' % code)
                return 1
        elif p['denoise']['enabled']:
            runner.say('')
            runner.say('==== denoise (easymode env only, warp env removed from PATH) ====')
            d = p['denoise']
            if not d['overwrite']:      # choose again now: the reconstruction just before may have remade tomograms
                out = fresh_output(work, d['asked_output'], p['raw_dir'], p['patterns'])
                if out != d['output']:
                    runner.say('output folder: %s/ (the tomograms were remade after the plan; %s/ holds older results)'
                               % (out, d['output']))
                    d['output'] = out
            code = 0
            for x in p['patterns']:
                code = code or runner.run(denoise_command(dp, gpus, x))[0]
            n = _count(work, p['denoise']['output'], p['patterns'])
            runner.say('denoised tomograms in %s/: %d' % (p['denoise']['output'], n))
            if code or n == 0:
                runner.say('ERROR: denoise failed (exit %d); segment is not started.' % code)
                return 1
        if p['denoise']['enabled'] and p['denoise']['destripe']:
            from .destripe import run_folder
            d = p['denoise']
            runner.say('')
            runner.say('==== destripe: %s/ -> %s_destriped/ (CPU) ====' % (d['output'], d['output']))
            if run_folder(work, d['output'], d['output'] + '_destriped', p['patterns'], runner.say):
                runner.say('WARNING: destripe did not finish for every tomogram (the denoised ones are not affected)')
        if p['segment']['enabled']:
            runner.say('')
            runner.say('==== segment: %s ====' % ', '.join(p['segment']['features']))
            code = 0
            for x in p['patterns']:
                code = code or runner.run(segment_command(p, gpus, x))[0]
            n = len(glob.glob(os.path.join(work, p['segment']['output'], '*.mrc')))
            runner.say('files in %s/: %d' % (p['segment']['output'], n))
            if code or n == 0:
                runner.say('ERROR: segment failed (exit %d).' % code)
                rc = 1
    except KeyboardInterrupt:
        runner.say('STOPPED (Stop button, Ctrl+C or scancel). Run easiermode post --apply to continue; finished files are kept.')
        rc = 130
    finally:
        runner.close()
    return rc


def run_post(cfg, apply=False, denoise=None, segment=None, method=None, ts=None):
    """easiermode post: validate + denoise + segment on tomograms that already exist."""
    log = Log()
    work = cfg['project']['work']
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    log_path = os.path.join(work, 'easiermode_post_%s.log' % stamp)
    log.header('post', 'APPLY' if apply else 'DRY-RUN', config=cfg.get('_path', '?'), work=work,
               log=log_path if apply else '(dry-run: no log file)')
    log('')
    p, problems, warnings = plan(cfg, log, denoise, segment, method=method, ts=ts)
    log('')
    for w in warnings:
        log('WARNING: %s' % w)
    for x in problems:
        log('ERROR: %s' % x)
    if problems:
        log('RESULT: problems found. Nothing was run.')
        return 1
    if not apply:
        log('RESULT: dry-run. Nothing was run. Now you can run the same command with --apply to start.')
        return 0
    log.append_to(log_path)
    t0 = time.time()
    from . import progress
    progress.catch_sigterm()
    from . import postjob
    aw = os.path.abspath(os.path.expanduser(work))
    step = postjob.begin(aw, 'post', {'denoise': dict(cfg.get('denoise') or {}), 'segment': dict(cfg.get('segment') or {}),
                                      'args': {'denoise': denoise, 'segment': segment, 'method': method, 'ts': ts}})
    try:
        rc = progress.phase(aw, 'post', lambda: run_stages(cfg, p, log_path))
    except KeyboardInterrupt:
        rc = 130
    postjob.end(aw, step, rc)
    if rc == 0 and denoise is None and segment is None and method is None and not ts:
        progress.write_snapshot(os.path.abspath(os.path.expanduser(work)), cfg, groups=('post',))   # config values only
    msg = 'easiermode post finished with code %d after %.1f h. Log: %s' % (rc, (time.time() - t0) / 3600, log_path)
    print(msg)
    with open(log_path, 'a', encoding='utf-8', errors='replace') as fh:
        fh.write(msg + '\n')
    return rc
