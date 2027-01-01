# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode gui: a small window that writes the easiermode commands for you and shows the progress of a project.

Tabs, in order: Tools shows the tools in use and installs / connects them (easiermode/setup_gui.py; it also opens alone,
before anything is installed: scripts/setup_gui.sh). Project only builds the commands (to copy into a terminal).
Post runs easiermode post (denoise, segment) and destripe on a finished project: a dry-run first, then, after you
confirm, the same commands with --apply, as children of the window (closing it stops them; finished tomograms are
kept). At the bottom of each tab: its progress in percent (Tools: the install steps; Project: the project,
from `easiermode status`, which only reads folder listings and logs; Post: only the last post job, from
`easiermode status --post-job`, see postjob.py). A plain desktop window (Tkinter,
part of Python): on an HPC it opens in an interactive desktop session (e.g. Open OnDemand); no web server, no
tunnel. On a cluster, run the commands in a terminal of that interactive GPU session.
"""

import os
import re
import shlex
import subprocess
import sys
import threading

from . import config as cfgmod
from . import projects
from .setup_gui import failure_reason


def UTF8_ENV():
    """Environment for the easiermode processes the gui starts: they write UTF-8 (progress bars stay characters,
    not \\u2588 escapes, also where the locale is not UTF-8)."""
    return dict(os.environ, PYTHONIOENCODING='utf-8')

DENOISE = ('off', 'cryocare', 'icecream', 'cryocare_icecream', 'cryocare_iso', 'iso', 'ddw', 'n2n')
DENOISE_HELP = {'off': 'no denoising',
                'cryocare': 'trained on this dataset; removes only noise (best for measuring)',
                'icecream': 'trained here; also fills the missing wedge, smoother (good for segmenting myelin); slow',
                'cryocare_icecream': 'cryoCARE, then IceCream on its halves: cleanest myelin, removes the most signal; '
                                     'slowest; also writes denoised_cryocare/ to compare',
                'cryocare_iso': 'cryoCARE, then iso (pretrained) on its tomograms: fills the wedge, no second '
                                'training; also writes denoised_cryocare/',
                'iso': 'IsoNet2-like, pretrained; fills the missing wedge',
                'ddw': 'DeepDeWedge, pretrained',
                'n2n': 'noise2noise, pretrained (needs half maps)'}
DENOISE_ORDER = ('cryocare', 'icecream', 'cryocare_icecream', 'cryocare_iso', 'iso', 'ddw', 'n2n')
MAKE_CC = ('cryocare_icecream', 'cryocare_iso')     # they also write the cryoCARE-only tomograms (denoised_cryocare/)


def method_text(text):
    """'icecream, iso' / 'off' / '' -> ['icecream', 'iso'] (known methods, ticked order, no doubles)."""
    out = []
    for m in re.split(r'[\s,]+', str(text or '')):
        if m in DENOISE_ORDER and m not in out:
            out.append(m)
    return out


MISSALIGN = ('off', 'pretrained', 'train')
MISSALIGN_HELP = {'off': 'AreTomo3 alignment only (fastest)',
                  'pretrained': 'pretrained models: better alignment, about +4 min GPU per tilt series',
                  'train': 'trains its own models on this dataset: best for unusual samples, days of GPU '
                           '(n_iterations etc. in easiermode.yaml)'}
# easymode list (2026-12): the features easymode can segment
FEATURES = ('membrane', 'actin', 'microtubule', 'intermediate_filament', 'ribosome', 'mitochondrion',
            'mitochondrial_granule', 'atp_synthase', 'prohibitin', 'nucleus', 'nuclear_envelope', 'npc', 'chromatin',
            'cytoplasm', 'cytoplasmic_granule', 'lipid_droplet', 'ferritin', 'proteasome', 'tric', 'vault',
            'hfimpdh', 'mip', 'ice_particle', 'void')
DEFAULTS = {'src': '', 'work': '', 'apix': '0.925', 'dose': '', 'tilt_axis': str(cfgmod.DEFAULT_TILT_AXIS),
            'thickness': str(cfgmod.DEFAULT_THICKNESS), 'gain': '', 'keep': '', 'site': '',
            'missalignment': 'off', 'denoise': 'off', 'segment': False, 'features': 'membrane', 'tools_root': ''}
DEFAULTS.update({'adv:' + a[0]: a[1] for a in cfgmod.ADVANCED})   # the Advanced card (easiermode run --set)
DEFAULTS['adv_loaded'] = ''        # advanced keys the loaded project had set to a non-default value
DEFAULTS.update({'seg_input': 'raw', 'seg_input_loaded': ''})   # segment.input: raw or a denoise method
DEFAULTS.update({'ds_first': False, 'ds_first_loaded': False})  # denoise.destripe_first


def without_doubles(methods):
    """cryocare_icecream and cryocare_iso also make the cryoCARE-only tomograms (denoised_cryocare/): cryocare is
    then left out."""
    ms = list(methods)
    return [m for m in ms if m != 'cryocare'] if any(m in ms for m in MAKE_CC) else ms


def seg_choices(methods, have=()):
    """What "Segment on" offers: raw, the methods ticked under Denoise (cryocare_icecream and cryocare_iso also
    write denoised_cryocare/, so cryocare comes with them) and the methods whose tomograms are in the project
    already (have: denoised before, also when Denoise is not ticked now)."""
    out = ['raw'] + list(methods)
    first = [m for m in out if m in MAKE_CC]
    if first and 'cryocare' not in out:
        out.insert(out.index(first[0]) + 1, 'cryocare')
    return out + [m for m in have if m not in out]


_HERE = {}


def denoised_here(work, fresh=False):
    """{method: (folder, number of .mrc)} of the denoise methods whose tomograms are in the project already: the
    newest denoised_<method>/ (_2, _3 ...) as post and level use it. One listing of the work folder and one of each
    such folder; kept per work folder until fresh=True (when a list opens or a run is checked)."""
    work = str(work or '').strip()
    if not work or not os.path.isdir(work):
        return {}
    if fresh or work not in _HERE:
        from .post import FOLDER_SUFFIXES, existing_denoised, split_input
        try:
            names = set(os.listdir(work))
        except OSError:
            names = set()
        keys = set()
        for n in names:         # denoised_<method>[_destripe_first|_destriped][_2 ...]
            k = re.sub(r'_\d+$', '', n[len('denoised_'):]) if n.startswith('denoised_') else ''
            if k and split_input(k) and os.path.isdir(os.path.join(work, 'denoised_' + k)):
                keys.add(k)
        order = [m + x for m in DENOISE_ORDER for x in ('',) + tuple(reversed(FOLDER_SUFFIXES))]
        out = {}
        for m in [k for k in order if k in keys]:
            f = existing_denoised(work, m)
            try:
                n = len([x for x in os.listdir(os.path.join(work, f)) if x.endswith('.mrc')])
            except OSError:
                n = 0
            if n:
                out[m] = (f, n)
        _HERE[work] = out
    return _HERE[work]


def level_folder(choice, methods=()):
    """The output folder easiermode level uses for a "Level" choice (raw or a denoise method)."""
    m = (list(methods) or ['?'])[0] if choice == 'denoised' else choice
    return 'raw_leveled/' if choice in ('', 'raw') else 'denoised_%s_leveled/' % m


def seg_folder(choice, methods=()):
    """The output folder easiermode uses for a "Segment on" choice."""
    m = (list(methods) or ['?'])[0] if choice == 'denoised' else choice
    return 'segmented/' if choice in ('', 'raw') else 'segmented_%s/' % m
AUTO_REFRESH_S = 120          # progress at the bottom of the tabs: easiermode status at most every 2 min (it lists folders)
STEP_REFRESH_S = 30           # and when a run in this window starts a new step (at most this often)

# WarpTools / AreTomo3 progress counters ('30/5530, 03:35:41 remaining', '110/110, 3 failed, 00:00 remaining',
# '10/5530, previous metadata found for 0'), each ending in \r: shown as one line above the output box, not in it
COUNTER_RE = re.compile(r'^\s*(\d+)/(\d+)((?:,\s*(?:\d+ failed|[\d:]+ remaining|previous metadata found for \d+))*)\s*$')
REMAINING_RE = re.compile(r'(?:(\d+):)?(\d+):(\d+) remaining')
STEP_RE = re.compile(r'^(?:==+\s*)?(easiermode run: step|STEP) (\d+)/(\d+)\s+(.+?)(?:\s+\(\d\d:\d\d:\d\d\))?\s*$')
POST_RE = re.compile(r'^==== (validate|denoise|destripe|segment)\b:?\s*(.*?)\s*====\s*$')  # stages after the tomograms


def fmt_dur(s):
    """Seconds as '3 h 36 min', '12 min' or 'under 1 min'."""
    m = int(round(max(0, s) / 60.0))
    if m < 1:
        return 'under 1 min'
    return ('%d h %d min' % (m // 60, m % 60)) if m >= 60 else '%d min' % m


class RunClock:
    """Follows the output of a run and says, in one line, where it is and how long it takes: the step, items done,
    the step's total time (time so far + the tool's own 'remaining' estimate), when it ends, and the whole run so
    far. feed() returns True for a progress counter (keep it out of the output box)."""

    def __init__(self, now):
        self.start = now
        self.outer = self.inner = None          # (i, n, name): 'easiermode run: step i/n', recon 'STEP i/n'
        self.post = None                        # 'segment: membrane' etc.: a stage after the reconstruction
        self.step_start = now
        self.count = None                       # (done, total, failed, remaining s or None, when)

    def feed(self, line, now):
        m = STEP_RE.match(line.strip())
        if m:
            step = (int(m.group(2)), int(m.group(3)), m.group(4).strip())
            if m.group(1) == 'STEP':
                self.inner = step
            else:
                self.outer, self.inner = step, None
            self.post = None
            self.step_start, self.count = now, None
            return False
        m = POST_RE.match(line.strip())
        if m:
            what = re.sub(r'\s*\(.*$', '', m.group(2))      # without '(easymode env only, ...)'
            self.post = m.group(1) + (': ' + what if what else '')
            self.step_start, self.count = now, None
            return False
        m = COUNTER_RE.match(line)
        if not m:
            return False
        rest = m.group(3) or ''
        r = REMAINING_RE.search(rest)
        f = re.search(r'(\d+) failed', rest)
        left = (int(r.group(1) or 0) * 3600 + int(r.group(2)) * 60 + int(r.group(3))) if r else None
        self.count = (int(m.group(1)), int(m.group(2)), int(f.group(1)) if f else 0, left, now)
        return True

    def text(self, now):
        import time
        if not self.outer and not self.inner:
            return ''
        where = ' > '.join('%s %d/%d %s' % (k, s[0], s[1], s[2]) for k, s in (('run step', self.outer),
                                                                                 ('step', self.inner)) if s)
        if self.post:
            where = ' > '.join(x for x in ('run step %d/%d %s' % self.outer if self.outer else '', self.post) if x)
        parts = ['Now: %s.' % where]
        c = self.count
        if c:
            done, total, failed, left, when = c
            pc = 100.0 * done / total if total else 0
            parts.append('%d of %d done (%.0f %%)%s.' % (done, total, pc, ', %d failed' % failed if failed else ''))
            if left is not None and done < total:
                left = max(0, left - (now - when))
                parts.append('This step: about %s in total, %s left, done around %s.' % (
                    fmt_dur(now - self.step_start + left), fmt_dur(left),
                    time.strftime('%H:%M', time.localtime(now + left))))
        else:
            parts.append('This step: running for %s.' % fmt_dur(now - self.step_start))
        parts.append('Whole run so far: %s (started %s).' % (fmt_dur(now - self.start),
                                                            time.strftime('%H:%M', time.localtime(self.start))))
        return ' '.join(parts)

    def headline(self):
        """Short title of where the run is, e.g. 'Reconstruction step 1 of 8  ·  motion + CTF' ('' before a step)."""
        if self.post:
            return 'After the reconstruction  ·  %s' % self.post
        if self.inner:
            return 'Reconstruction step %d of %d  ·  %s' % self.inner
        if self.outer:
            return 'Step %d of %d  ·  %s' % self.outer
        return ''

    def finished(self, now, code):
        """The line after the run ended."""
        import time
        return 'Finished%s after %s (started %s, ended %s).' % (
            '' if code == 0 else ' with exit code %s' % code, fmt_dur(now - self.start),
            time.strftime('%H:%M', time.localtime(self.start)), time.strftime('%H:%M', time.localtime(now)))


def check(v):
    """Problems with the values (list of strings; empty = fine)."""
    bad = []
    for key, label in (('src', 'raw data folder'), ('work', 'working folder')):
        p = v[key].strip()
        if not p:
            bad.append('%s: empty' % label)
        elif not os.path.isabs(os.path.expanduser(p)):
            bad.append('%s: give the full path (starting with /)' % label)
    if v['src'].strip() and os.path.isabs(v['src'].strip()) and not os.path.isdir(v['src'].strip()):
        bad.append('raw data folder: %s does not exist (or is not reachable from here)' % v['src'].strip())
    for key, label, lo, hi, need in (('apix', 'pixel size', 0.1, 20, True), ('dose', 'dose per tilt', 0.1, 50, False),
                                     ('tilt_axis', 'tilt axis', -360, 360, False),
                                     ('thickness', 'thickness', 200, 20000, False)):
        s = v[key].strip()
        if not s:
            if need:
                bad.append('%s: empty' % label)
            continue
        try:
            x = float(s)
        except ValueError:
            bad.append('%s: %r is not a number' % (label, s))
            continue
        if not lo <= x <= hi:
            bad.append('%s: %s is outside %s-%s' % (label, s, lo, hi))
    for key, label in (('gain', 'gain reference'), ('keep', 'keep list'), ('tools_root', 'tools folder')):
        s = v[key].strip()
        if s and s != 'none' and not os.path.isabs(os.path.expanduser(s)):
            bad.append('%s: give the full path (or leave empty)' % label)
    for a in cfgmod.ADVANCED:
        why = cfgmod.advanced_value(a[0], v.get('adv:' + a[0], a[1]))[1]
        if why:
            bad.append('Advanced: ' + why)
    if v['segment'] and not re.sub(r'[\s,]', '', v['features']):
        bad.append('segmentation: name at least one feature (e.g. membrane)')
    si = v.get('seg_input') or 'raw'
    if v['segment'] and si not in ('raw', 'denoised') and si not in seg_choices(method_text(v['denoise'])):
        bad.append('segmentation: "Segment on %s": tick %s under Denoise (or segment the raw tomograms)' % (si, si))
    return bad


def commands(v):
    """{'run': dry-run command, 'run_apply': the same with --apply, 'post': ..., 'post_apply': ..., 'status': ...}"""
    q = shlex.quote
    work = v['work'].strip().rstrip('/') or '/'
    a = ['easiermode', 'run', '--src', q(v['src'].strip()), '--work', q(work), '--apix', v['apix'].strip()]
    if v['dose'].strip():
        a += ['--dose', v['dose'].strip()]
    if v['tilt_axis'].strip() and float(v['tilt_axis']) != cfgmod.DEFAULT_TILT_AXIS:
        a += ['--tilt-axis', v['tilt_axis'].strip()]
    if v['thickness'].strip():
        a += ['--thickness', v['thickness'].strip()]
    if v['gain'].strip():
        a += ['--gain', q(v['gain'].strip())]
    if v['keep'].strip():
        a += ['--keep', q(v['keep'].strip())]
    if v['site']:
        a += ['--site', v['site']]
    if v['tools_root'].strip():
        a += ['--tools-root', q(v['tools_root'].strip())]
    a += ['--missalignment', v['missalignment'], '--denoise', ','.join(method_text(v['denoise'])) or 'off']
    feats = ','.join(split_features(v['features']))
    a += ['--segment', feats if v['segment'] else 'off']
    si, was = v.get('seg_input') or 'raw', v.get('seg_input_loaded') or 'raw'
    if v['segment'] and (si != 'raw' or was != 'raw'):
        a += ['--set', q('segment.input=%s' % si)]
    if v.get('ds_first') or v.get('ds_first_loaded'):
        a += ['--set', 'denoise.destripe_first=%s' % ('true' if v.get('ds_first') else 'false')]
    loaded = set(filter(None, str(v.get('adv_loaded', '')).split(',')))
    for key, default, _, _, _ in cfgmod.ADVANCED:      # only what differs from the default (or was set before)
        val = str(v.get('adv:' + key, default)).strip()
        if val != default or key in loaded:
            a += ['--set', q('%s=%s' % (key, val))]
    run = ' '.join(a)
    conf = q(os.path.join(work, 'easiermode.yaml'))
    post = 'easiermode post --config %s' % conf
    if method_text(v['denoise']):
        post += ' --method %s' % ','.join(method_text(v['denoise']))
    return {'run': run, 'run_apply': run + ' --apply', 'post': post, 'post_apply': post + ' --apply',
            'status': 'easiermode status --config %s' % conf}


def from_config(path):
    """Form values from an existing easiermode.yaml (missing values keep the defaults)."""
    import yaml
    with open(path) as fh:
        c = yaml.safe_load(fh) or {}
    v = dict(DEFAULTS)
    pr, ac = c.get('project') or {}, c.get('acquisition') or {}
    d, s = c.get('denoise') or {}, c.get('segment') or {}
    # A project made on another computer (e.g. Linux paths, opened on a Mac through /Volumes/<share>): the folder
    # that holds this easiermode.yaml is the working folder; the raw data folder is looked for on the mounted shares.
    work = str(pr.get('work') or '')
    v['work'] = work if work and os.path.isdir(work) else os.path.dirname(os.path.abspath(path))
    v['src'] = projects.here(str(pr.get('src') or ''))
    for key, val in (('apix', ac.get('apix')), ('dose', ac.get('dose_per_tilt')), ('tilt_axis', ac.get('tilt_axis')),
                     ('thickness', ac.get('thickness'))):
        if val not in (None, ''):
            v[key] = str(val)
    v['gain'] = str(ac.get('gain_ref') or '')
    v['keep'] = str((c.get('link') or {}).get('keep_list') or '')
    v['site'] = str(c.get('site') or '') if c.get('site') in cfgmod.SITE_NAMES else ''
    ma = (c.get('missalignment') or {}).get('mode')
    v['missalignment'] = ma if ma in MISSALIGN else 'off'
    ms = d.get('method')
    ms = method_text(','.join(map(str, ms)) if isinstance(ms, (list, tuple)) else ms) if d.get('enabled') else []
    v['denoise'] = ','.join(ms) or 'off'
    v['segment'] = bool(s.get('enabled'))
    feats = s.get('features') or ['membrane']
    v['features'] = ','.join(map(str, feats)) if isinstance(feats, (list, tuple)) else str(feats)
    v['seg_input'] = v['seg_input_loaded'] = str(s.get('input') or 'raw').strip().lower()
    v['ds_first'] = v['ds_first_loaded'] = str(d.get('destripe_first')).strip().lower() in ('true', 'yes', 'on', '1')
    loaded = []
    for key, default, _, _, _ in cfgmod.ADVANCED:
        sec, k = key.split('.', 1)
        if k not in (c.get(sec) or {}):
            continue
        val = (c.get(sec) or {})[k]
        if val is None:
            t = ''
        elif isinstance(val, bool):
            t = 'true' if val else 'false'
        elif isinstance(val, (list, tuple)):
            t = ','.join(map(str, val))
        else:
            t = str(val)
            try:
                t = t if t.lower() == 'auto' or 'x' in t else ('%g' % float(t))
            except ValueError:
                pass
        v['adv:' + key] = t
        if t != default:
            loaded.append(key)
    v['adv_loaded'] = ','.join(loaded)
    return v


POST_DEFAULTS = {'p_denoise_on': True, 'p_method': 'cryocare', 'p_segment': False, 'p_features': 'membrane',
                 'p_seg_input': 'denoised', 'p_which': 'all', 'p_best': '5', 'p_ts': '', 'p_destripe': False,
                 'p_level': False, 'p_level_on': 'raw', 'p_level_both': False, 'p_destripe_first': False,
                 'p_ic_iter': '', 'p_ic_crop': ''}
METHODS = DENOISE[1:]
TS_RE = re.compile(r'^[A-Za-z0-9_.*?\[\]-]+$')


def split_features(text):
    """'membrane, ribosome actin' -> ['membrane', 'ribosome', 'actin'] (no repeats, order kept)."""
    out = []
    for f in re.split(r'[\s,]+', text or ''):
        if f and f not in out:
            out.append(f)
    return out


def post_check(work, p):
    """Problems with the Post tab values (list of strings)."""
    bad = []
    if not work.strip() or not os.path.isabs(os.path.expanduser(work.strip())):
        bad.append('working folder: give the full path')
    elif not os.path.isfile(os.path.join(work.strip(), 'easiermode.yaml')):
        bad.append('working folder: no easiermode.yaml there (make the project first: Project tab)')
    if not p['p_denoise_on'] and not p['p_segment'] and not p['p_destripe'] and not p.get('p_level'):
        bad.append('nothing to do: tick Denoise, Segment, Destripe or Level')
    if (p['p_denoise_on'] or p['p_destripe']) and not method_text(p['p_method']):
        bad.append('denoise: tick at least one method')
    it = str(p.get('p_ic_iter') or '').strip()
    if it and not (it.isdigit() and 1000 <= int(it) <= 500000):
        bad.append('IceCream training: give 1000-500000 iterations (or leave empty: easiermode.yaml, else 20000)')
    if str(p.get('p_ic_crop') or '').strip() not in ('', '72', '96', '144'):
        bad.append('IceCream predict cube: 72, 96 or 144 (or empty)')
    if p.get('p_destripe_first') and not p['p_denoise_on']:
        bad.append('"Destripe first" works with "Denoise now": tick it too, or untick "Destripe first"')
    if p['p_segment'] and not split_features(p['p_features']):
        bad.append('segmentation: tick at least one feature')
    si = p.get('p_seg_input') or 'denoised'
    have = list(denoised_here(work, fresh=True)) if (p['p_segment'] or p.get('p_level')) else []
    if p['p_segment'] and si not in ('raw', 'denoised') and si not in seg_choices(method_text(p['p_method']), have):
        bad.append('segmentation: "Segment on %s": there are no %s tomograms in the project yet; tick %s under '
                   'Denoise (or segment the raw tomograms)' % (si, si, si))
    lo = p.get('p_level_on') or 'raw'
    if p.get('p_level') and lo != 'raw' and lo not in seg_choices(method_text(p['p_method']), have):
        bad.append('level: "Level the tomograms of %s": there are no %s tomograms in the project yet; tick %s under '
                   'Denoise (or level the raw tomograms)' % (lo, lo, lo))
    bad += ['segmentation: %r is not an easymode feature name' % f for f in split_features(p['p_features'])
            if not re.match(r'^[a-z0-9_]+$', f)]
    if p['p_which'] == 'best':
        try:
            if int(p['p_best']) < 1:
                raise ValueError
        except ValueError:
            bad.append('best N: give a whole number of 1 or more')
    if p['p_which'] == 'list':
        names = p['p_ts'].split()
        if not names:
            bad.append('tilt series: name at least one (e.g. TS_14_ts_001 "TS_11_*")')
        bad += ['tilt series: %r is not a tilt-series name' % n for n in names if not TS_RE.match(n)]
    return bad


def post_commands(work, p):
    """[post command] (+ [destripe command]) for the Post tab, each without --apply."""
    q = shlex.quote
    conf = q(os.path.join(work.strip().rstrip('/'), 'easiermode.yaml'))
    ms = method_text(p['p_method']) or ['cryocare']
    a = ['easiermode', 'post', '--config', conf, '--method', ','.join(ms)]
    a += ['--denoise'] if p['p_denoise_on'] else ['--no-denoise']
    if p['p_denoise_on']:
        a += ['--destripe-first'] if p.get('p_destripe_first') else ['--no-destripe-first']
        if 'icecream' in ' '.join(ms):
            for key, flag in (('p_ic_iter', '--icecream-iterations'), ('p_ic_crop', '--icecream-crop')):
                if str(p.get(key) or '').strip():
                    a += [flag, str(p[key]).strip()]
    if p['p_segment']:
        a += ['--segment', '--features', ','.join(split_features(p['p_features'])), '--segment-input',
              p['p_seg_input']]
    else:
        a += ['--no-segment']
    if p['p_which'] == 'best':
        a += ['--best', str(int(p['p_best']))]
    elif p['p_which'] == 'list':
        a += ['--ts'] + [q(n) for n in p['p_ts'].split()]
    out = [' '.join(a)] if p['p_denoise_on'] or p['p_segment'] else []    # destripe alone: no post run
    if p['p_destripe']:
        out += ['easiermode destripe --config %s --method %s' % (conf, m) for m in ms]
    if p.get('p_level'):                                                    # last: it may level what was denoised
        b = ['easiermode', 'level', '--config', conf, '--input', p.get('p_level_on') or 'raw']
        b += ['--both'] if p.get('p_level_both') else []
        b += ['--ts'] + [q(n) for n in p['p_ts'].split()] if p['p_which'] == 'list' else []
        out.append(' '.join(b))
    return out


def segment_features(work):
    """segment.features of the project's easiermode.yaml ('' if not readable)."""
    try:
        return from_config(os.path.join(work, 'easiermode.yaml'))['features']
    except Exception:
        return ''


def dry_run_ok(text):
    """True when an easiermode dry-run ended well (its last RESULT line says dry-run, no ERROR line)."""
    res = [l for l in text.splitlines() if l.startswith('RESULT:')]
    return bool(res) and 'dry-run' in res[-1] and not any(l.startswith('ERROR') for l in text.splitlines())


def cost_lines(text):
    """The lines of a dry-run that say what the run costs (shown before --apply)."""
    return [l.strip() for l in text.splitlines() if 'cost:' in l or l.strip().startswith('[denoise') or
            l.strip().startswith('[segment')]


STUCK = 'maybe stuck'      # in a running stage's detail: no log written for a long time (postjob.STALL_S)
STAGE_RE = re.compile(r'^ {4}(\S.*?) {2,}(done|partial|not started|not run|unknown|skipped|running|failed|stopped)\b\s*(.*)$')


def parse_status(text):
    """Stages from `easiermode status` output: [(stage, state, detail, percent or None)]."""
    rows, inside = [], False
    for line in text.splitlines():
        if line.startswith('Stages'):
            inside = True
            continue
        if inside:
            if not line.strip():
                break
            m = STAGE_RE.match(line)
            if m:
                pct = re.findall(r'\(\s*(\d+)%\)', m.group(3))
                pc = int(pct[0]) if pct else (100 if m.group(2) == 'done' else 0 if m.group(2) in ('not started', 'not run')
                                              else None)
                rows.append((m.group(1).strip(), m.group(2), m.group(3).strip(), pc))
    return rows


PRETTY = {'link (raw_frames + mdoc_clean)': 'Link raw data', '1 motion + CTF (frame series)': 'Motion + CTF',
          '2 ts_import (tomostar)': 'Tilt-series import', '3 ts_stack (.st)': 'Tilt stacks',
          '4 AreTomo3 alignment (.aln)': 'AreTomo3 alignment', '5 alignments imported': 'Import alignments',
          '8 reconstruction': 'Reconstruction (tomograms)'}


def pretty_stage(stage):
    """A stage name of `easiermode status` in plain words for the progress card."""
    if stage in PRETTY:
        return PRETTY[stage]
    for k, v in (('denoise (', 'Denoise ('), ('segment (', 'Segmentation ('), ('denoise -> ', 'Denoised -> '),
                 ('segment -> ', 'Segmented -> ')):
        if stage.startswith(k):
            return v + stage[len(k):]
    return {'denoise': 'Denoise', 'segment': 'Segmentation'}.get(stage, stage)


def overall(rows):
    """Overall percent over the stages that are not skipped (None if nothing to count)."""
    use = [r[3] for r in rows if r[1] != 'skipped' and r[3] is not None]
    if not use:
        return None
    o = int(sum(use) / float(len(use)))            # down: 100 only when everything is
    return o if all(x >= 100 for x in use) or o < 100 else 99


def output_rows(work, skip=()):
    """Other denoised_*/ and segmented*/ folders (status lists only the ones the project's settings write;
    their names are in skip): one row per folder, files there against the number of tomograms."""
    rec = os.path.join(work, 'warp_tiltseries', 'reconstruction')
    try:
        n = len([f for f in os.listdir(rec) if f.endswith('.mrc')])
        names = sorted(os.listdir(work))
    except OSError:
        return []
    rows = []
    for d in names:
        if (not (d.startswith('denoised') or d.startswith('segmented')) or d in skip
                or not os.path.isdir(os.path.join(work, d))):
            continue
        k = len([f for f in os.listdir(os.path.join(work, d)) if f.endswith('.mrc')])
        label = ('denoise -> %s/' if d.startswith('denoised') else 'segment -> %s/') % d
        if d.startswith('segmented'):       # one file per tomogram per feature
            rows.append((label, 'files', '%d .mrc files (%d tomograms)' % (k, n), None))
            continue
        pc = int(100 * k / n) if n else None
        rows.append((label, 'done' if n and k >= n else 'partial' if k else 'not started',
                     'tomograms %d/%d' % (k, n), pc))
    return rows


def continue_state(work):
    """Can `easiermode resume` continue the last run of this project? (True, why) when it stopped part-way (Stop,
    a closed window, a killed job) in the reconstruction or in the denoise/segment stage of the same run;
    (False, a note or '') otherwise. Reads only the progress journal and easiermode.yaml."""
    import socket
    from . import progress
    from .recon import _pid_alive, read_lock
    work = (work or '').strip()
    conf = os.path.join(work, 'easiermode.yaml')
    if not work or not os.path.isfile(conf):
        return False, ''
    entries = progress.read(work)
    if not entries:
        return False, ''
    lock = read_lock(work)
    if lock and (lock[1] != socket.gethostname() or _pid_alive(lock[0])):
        return False, 'a run of this project is going on (computer %s, started %s)' % (lock[1], lock[2])
    _, last, open_phase, _ = progress.state(entries)
    if open_phase is None and not (last and last[0] == 'STOP'):
        return False, ''                                    # finished, failed, or never stopped
    try:
        cfg = cfgmod.load(conf)
    except Exception:
        return False, ''
    p = progress.plan(cfg, entries)
    if p['action'] in ('recon', 'axis+recon'):
        return True, p['reason']
    if p['action'] == 'post':
        inside, post_in_run = False, False                  # was the stopped post part of a whole run?
        for _, ev, name, _ in entries:
            if name == 'recon':
                inside = ev == 'START'
            elif name == 'post' and ev == 'START':
                post_in_run = inside
        if post_in_run:
            return True, p['reason']
        return False, ('denoise / segment stopped part-way: press Run in the Post tab again (finished tomograms '
                       'are kept)')
    return False, ''


def run_status(work, timeout=300, post_job=False):
    """Text of `easiermode status --config <work>/easiermode.yaml` (same Python, no shell); post_job: only the
    stages of the last post job (--post-job)."""
    conf = os.path.join(work, 'easiermode.yaml')
    if not os.path.isfile(conf):
        return 'No easiermode.yaml in %s yet: run the commands of the Project tab first.' % work
    try:
        out = subprocess.run([sys.executable, '-m', 'easiermode.cli', 'status', '--config', conf]
                             + (['--post-job'] if post_job else []),
                             capture_output=True, text=True, timeout=timeout, encoding='utf-8', errors='replace',
                             env=UTF8_ENV())
        return out.stdout + out.stderr
    except subprocess.TimeoutExpired:
        return 'easiermode status took longer than %d s (slow file system?); try again later.' % timeout


def main(work=None):
    """Open the window (needs a display: a desktop session or an interactive desktop on the HPC). work: a
    working folder to open (its easiermode.yaml fills the form)."""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError as e:
        print('ERROR: Tkinter is missing in this Python (%s). Install it into the easiermode env: '
              'conda install -n easiermode tk' % e)
        return 1
    if not os.environ.get('DISPLAY') and sys.platform.startswith('linux'):
        print('ERROR: no display. Start easiermode gui in a desktop session (on the HPC: an Open OnDemand '
              'interactive desktop), not in a plain ssh login.')
        return 1
    try:
        root = tk.Tk()
    except tk.TclError as e:
        print('ERROR: cannot open a window (%s). Use a desktop session.' % e)
        return 1
    root.title('easiermode')
    import tkinter.font as tkfont
    from . import theme
    FAM = theme.apply(root, tk, ttk)              # soft palette, larger fonts (easiermode/theme.py)
    MONO = tkfont.nametofont('TkFixedFont').actual('family')
    root.geometry('1150x1000')
    PAGE, CARD, GRAY, HEAD = theme.PAGE, theme.CARD, theme.SUB, theme.TEXT
    nb = ttk.Notebook(root)
    nb.pack(fill='both', expand=True, padx=10, pady=(4, 10))
    theme.tab_bar(root, nb, tk, FAM)              # the name + rounded tab buttons instead of ttk tabs
    var = {k: (tk.BooleanVar(value=val) if isinstance(val, bool) else tk.StringVar(value=val))
           for k, val in list(DEFAULTS.items()) + list(POST_DEFAULTS.items())}

    def values():
        return {k: x.get() for k, x in var.items()}

    def feature_picker(parent, text_var):
        """Check boxes for easymode's features (several at once) + an entry for others; kept in text_var as
        'a,b,c' both ways (loading a config sets the boxes)."""
        box = ttk.Frame(parent)
        on = {f: tk.BooleanVar(value=False) for f in FEATURES}
        other = tk.StringVar(value='')
        busy = [False]

        def to_text(*a):
            if busy[0]:
                return
            busy[0] = True
            text_var.set(','.join([f for f in FEATURES if on[f].get()] +
                                  [f for f in split_features(other.get()) if f not in FEATURES]))
            busy[0] = False

        def from_text(*a):
            if busy[0]:
                return
            busy[0] = True
            got = split_features(text_var.get())
            for f in FEATURES:
                on[f].set(f in got)
            other.set(','.join(f for f in got if f not in FEATURES))
            busy[0] = False
        for i, f in enumerate(FEATURES):
            ttk.Checkbutton(box, text=f, variable=on[f], command=to_text).grid(row=i // 6, column=i % 6, sticky='w',
                                                                               padx=(0, 8))
        r = (len(FEATURES) + 5) // 6
        ttk.Label(box, text='other:').grid(row=r, column=0, sticky='e')
        ttk.Entry(box, textvariable=other, width=40).grid(row=r, column=1, columnspan=3, sticky='w')
        other.trace_add('write', to_text)
        text_var.trace_add('write', from_text)
        from_text()
        return box

    def seg_on_row(parent, choice_var, get_methods, text='Segment on the tomograms of', folder=seg_folder,
                   get_work=None):
        """'Segment on the tomograms of: [raw | a denoise method]  -> segmented_<method>/' (or another text and
        output folder, e.g. for Level). get_work: the project folder, whose tomograms denoised before are offered
        too (also when no method is ticked now)."""
        row = ttk.Frame(parent)
        ttk.Label(row, text=text).pack(side='left')
        cb = ttk.Combobox(row, textvariable=choice_var, state='readonly', width=20)
        hint = ttk.Label(row, text='', style='Hint.TLabel')

        def refresh(*a, fresh=False):
            ms = get_methods()
            here = denoised_here(get_work(), fresh) if get_work else {}
            if choice_var.get() not in seg_choices(ms, here):    # 'denoised' (= the first method) or a method unticked
                choice_var.set(ms[0] if ms and choice_var.get() == 'denoised' else 'raw')
                return                                      # the trace calls refresh again
            cb.config(values=seg_choices(ms, here))
            c = choice_var.get()
            made = (' (made before: %s/, %d tomogram%s)' % (here[c][0], here[c][1], '' if here[c][1] == 1 else 's')
                    if c in here and c not in ms else '')
            hint.config(text='-> %s%s  (raw = not denoised; each choice has its own folder)'
                        % (folder(c, ms), made))
        cb.config(postcommand=lambda: refresh(fresh=True))
        cb.pack(side='left', padx=6)
        hint.pack(side='left')
        choice_var.trace_add('write', refresh)
        busy = [False]

        def later(*a):                  # the ticked methods changed: after the picker has updated its text
            if not busy[0]:
                busy[0] = True
                row.after_idle(lambda: (busy.__setitem__(0, False), refresh()))
        return row, later

    def method_picker(parent, text_var, allow_off=True):
        """Check boxes for the denoise methods (several at once), kept in text_var as 'a,b' in the order they were
        ticked ('off' when none and allow_off); several run one after the other, in that order."""
        box = ttk.Frame(parent)
        on = {m: tk.BooleanVar(value=False) for m in DENOISE_ORDER}
        num = {m: ttk.Label(box, text='', width=3, style='Hint.TLabel') for m in DENOISE_ORDER}
        order_lab = ttk.Label(box, text='', style='Hint.TLabel')
        busy = [False]

        def show(ms):
            dup = [m for m in ms if m in MAKE_CC]       # they make denoised_cryocare/ too: cryocare is greyed out
            cbw['cryocare'].state(['disabled'] if dup else ['!disabled'])
            helpw['cryocare'].config(text='made by %s too (denoised_cryocare/)' % ' and '.join(dup) if dup
                                     else DENOISE_HELP['cryocare'])
            for m in DENOISE_ORDER:
                num[m].config(text='%d.' % (ms.index(m) + 1) if m in ms and len(ms) > 1 else '')
            order_lab.config(text='no denoising' if not ms else 'output: denoised_%s/' % ms[0] if len(ms) == 1 else
                             'runs one after the other, in this order: %s (each into its own denoised_<method>/; '
                             'one GPU job at a time)' % ' -> '.join(ms))

        def ticked(m):
            if busy[0]:
                return
            ms = [x for x in method_text(text_var.get()) if on[x].get()]
            if on[m].get() and m not in ms:
                ms.append(m)
            ms = without_doubles(ms)
            on['cryocare'].set('cryocare' in ms)
            busy[0] = True
            text_var.set(','.join(ms) or ('off' if allow_off else ''))
            busy[0] = False
            show(ms)

        def from_text(*a):
            if busy[0]:
                return
            ms = method_text(text_var.get())
            if without_doubles(ms) != ms:               # e.g. a project that had both: keep cryocare_icecream
                ms = without_doubles(ms)
                busy[0] = True
                text_var.set(','.join(ms))
                busy[0] = False
            for m in DENOISE_ORDER:
                on[m].set(m in ms)
            show(ms)
        cbw, helpw = {}, {}
        for i, m in enumerate(DENOISE_ORDER):
            cbw[m] = ttk.Checkbutton(box, text=m, variable=on[m], command=lambda m=m: ticked(m))
            cbw[m].grid(row=i, column=0, sticky='w')
            num[m].grid(row=i, column=1, sticky='w')
            helpw[m] = ttk.Label(box, text=DENOISE_HELP[m], style='Hint.TLabel')
            helpw[m].grid(row=i, column=2, sticky='w', padx=(4, 0))
        order_lab.grid(row=len(DENOISE_ORDER), column=0, columnspan=3, sticky='w', pady=(2, 0))
        text_var.trace_add('write', from_text)
        from_text()
        return box

    def page(title):
        """A tab: grey page, its content column; scrolls (bar on the right) when the window is too small."""
        from .setup_gui import scroll_page
        return scroll_page(root, nb, tk, ttk, title, PAGE, 24, 6)

    def card(body, title, expand=False, right=None, folded=False):
        """A white card with a title that folds it (click); returns (header frame, content frame)."""
        c = tk.Frame(body, bg=CARD, highlightthickness=1, highlightbackground=theme.LINE)
        c.pack(fill='both' if expand else 'x', expand=expand, pady=6)
        top = tk.Frame(c, bg=CARD)
        top.pack(fill='x', padx=20, pady=(12, 4))
        inner = tk.Frame(c, bg=CARD)
        how = dict(fill='both', expand=expand, padx=20, pady=(0, 14))
        inner.pack(**how)
        toggle = theme.fold(tk, c, top, inner, how, expand, FAM, title, HEAD, CARD)   # click the title: fold / unfold
        if folded:
            toggle()
        return top, inner

    def dark_text(parent, height):
        """The dark output box, with its own scroll bar."""
        from .setup_gui import text_box
        return text_box(tk, ttk, parent, height, (MONO, 10))

    def progress_panel(body, post_job=False):
        """The progress card: a ring with the whole run's percent, a headline (the current stage; while a run goes
        on in this window also its time estimate from RunClock) and the stages of `easiermode status` as a list.
        post_job (Post tab): only the stages of the last post job (`easiermode status --post-job`), not the
        whole project.
        Returns (refresh, follow, clock_start, clock_feed, clock_stop): follow(True) refreshes every
        AUTO_REFRESH_S while a run goes on; clock_feed(line) is True for a progress counter, which then stays
        out of the output box."""
        import time
        head, inner = card(body, 'Progress of the post job' if post_job else 'Progress')
        note = tk.StringVar(value='')
        auto = tk.BooleanVar(value=False)
        ttk.Button(head, text='Refresh', command=lambda: refresh()).pack(side='right')
        ttk.Checkbutton(head, text='every %d min' % (AUTO_REFRESH_S // 60), variable=auto,
                        command=lambda: follow(auto.get())).pack(side='right', padx=10)
        tk.Label(head, textvariable=note, font=(FAM, 10), fg=GRAY, bg=CARD).pack(side='right', padx=8)
        cv = tk.Canvas(inner, bg=CARD, highlightthickness=0, height=150)
        cv._wheel_scrolls_page = True        # a drawing that does not scroll: the wheel scrolls the page
        cv.pack(fill='x')
        st = {'busy': False, 'follow': False, 'rows': None, 'clock': None, 'tick': None, 'clock_text': '',
              'msg': 'Give the working folder, then press Refresh.'}

        def draw(e=None):
            cv.delete('all')
            w = max(cv.winfo_width(), 600)
            rows = st['rows'] or []
            use = [r for r in rows if r[1] != 'skipped' and ' -> ' not in r[0]]   # not: other output folders
            o = overall(use) if use else None
            cur = next((i for i, r in enumerate(use) if r[1] != 'done'), None)
            running = st['clock'] is not None
            if not rows:
                tag, title = 'PROGRESS', st['msg']
            elif cur is None:
                tag, title = 'PROGRESS', 'All steps done'
            else:
                tag = ('RUNNING IN THIS WINDOW' if running else
                       ('POST JOB MAYBE STUCK' if any(r[1] == 'running' and STUCK in r[2] for r in rows) else
                        'POST JOB RUNNING' if any(r[1] == 'running' for r in rows) else 'LAST POST JOB') if post_job
                       else 'PROGRESS OF THE WORKING FOLDER')
                title = 'Step %d of %d  ·  %s' % (cur + 1, len(use), pretty_stage(use[cur][0]))
            if running and st['clock'].headline():
                tag, title = 'RUNNING IN THIS WINDOW', st['clock'].headline()
            sub = st['clock_text'] or (use[cur][2] if rows and cur is not None else '')
            cv.create_text(0, 14, text=tag, font=(FAM, 10, 'bold'), fill=theme.BAD if 'STUCK' in tag else theme.ACC,
                           anchor='w')
            cv.create_text(0, 46, text=title, font=(FAM, 18, 'bold'), fill=HEAD, anchor='w', width=w - 170)
            cv.create_text(0, 74, text=sub, font=(FAM, 12), fill=GRAY, anchor='nw', width=w - 170)
            r, cx, cy = 48, w - 70, 66
            cv.create_oval(cx - r, cy - r, cx + r, cy + r, outline=theme.ACC2, width=12)
            if o:
                cv.create_arc(cx - r, cy - r, cx + r, cy + r, start=90, extent=-3.6 * min(o, 99.9), style='arc',
                              outline=theme.ACC, width=12)
            cv.create_text(cx, cy - 6, text='%s%%' % o if o is not None else '--', font=(FAM, 18, 'bold'), fill=HEAD)
            cv.create_text(cx, cy + 18, text='this job' if post_job else 'whole run', font=(FAM, 9), fill=GRAY)
            y = 112
            import tkinter.font as tkfont
            fb = tkfont.Font(cv, family=FAM, size=12, weight='bold')
            bx = max([300] + [40 + fb.measure(pretty_stage(r[0])) + 24 for r in rows])   # long folder names: no overlap
            for i, (stage, state, detail, pc) in enumerate(rows):
                y += 38
                ix = 14
                if i < len(rows) - 1:
                    cv.create_line(ix, y + 12, ix, y + 26, fill=theme.LINE, width=2)
                run_row = state in ('partial', 'running') or (use and cur is not None and stage == use[cur][0] and running)
                if state == 'done':
                    cv.create_oval(ix - 11, y - 11, ix + 11, y + 11, fill=theme.OK, outline='')
                    cv.create_line(ix - 5, y, ix - 1, y + 4, ix + 6, y - 4, fill='white', width=2.5, capstyle='round')
                elif run_row:
                    cv.create_oval(ix - 11, y - 11, ix + 11, y + 11, fill=theme.ACC2, outline=theme.ACC, width=2.5)
                    cv.create_oval(ix - 4, y - 4, ix + 4, y + 4, fill=theme.ACC, outline='')
                elif state in ('failed', 'stopped'):
                    cv.create_oval(ix - 11, y - 11, ix + 11, y + 11, outline=theme.BAD, width=2.5)
                    cv.create_line(ix - 4, y - 4, ix + 4, y + 4, fill=theme.BAD, width=2.5)
                    cv.create_line(ix - 4, y + 4, ix + 4, y - 4, fill=theme.BAD, width=2.5)
                elif state in ('skipped', 'not run'):
                    cv.create_oval(ix - 11, y - 11, ix + 11, y + 11, outline=theme.WAIT, width=2, dash=(3, 3))
                else:
                    cv.create_oval(ix - 11, y - 11, ix + 11, y + 11, outline=theme.WAIT, width=2)
                dark = state == 'done' or run_row
                cv.create_text(40, y, text=pretty_stage(stage), font=(FAM, 12, 'bold' if run_row else 'normal'),
                               fill=HEAD if dark else GRAY, anchor='w')
                if run_row and pc is not None:
                    cv.create_rectangle(bx, y - 5, bx + 220, y + 5, fill=theme.ACC2, outline='')
                    cv.create_rectangle(bx, y - 5, bx + 220 * min(pc, 100) / 100.0, y + 5, fill=theme.ACC, outline='')
                    cv.create_text(bx + 232, y, text='%d %%' % pc, font=(FAM, 12, 'bold'), fill=theme.ACC, anchor='w')
                else:
                    cv.create_text(bx, y, text={'done': 'done', 'not started': 'waiting', 'skipped': 'skipped'}.get(
                        state, state), font=(FAM, 11), anchor='w',
                        fill=theme.OK if state == 'done' else theme.BAD if state in ('failed', 'stopped') else GRAY)
                cv.create_text(w - 4, y, text=detail, font=(FAM, 10), fill=theme.BAD if STUCK in detail else GRAY,
                               anchor='e', width=max(120, w - bx - 300))
            if int(cv.cget('height')) != y + 30:
                cv.configure(height=y + 30)
                from .setup_gui import refit
                refit(cv)                                   # the page scrolls further when the list grows
        cv.bind('<Configure>', draw)

        def refresh():
            work = var['work'].get().strip()
            if st['busy']:                             # one reading at a time; the list stays as it is
                return
            if not work or not os.path.isfile(os.path.join(work, 'easiermode.yaml')):
                st['rows'] = None
                st['msg'] = 'No project in the working folder yet' if work else 'Give the working folder'
                draw()
                return
            st['busy'] = True
            note.set('reading ...')

            def job():
                if post_job:
                    rows = parse_status(run_status(work, post_job=True))
                else:
                    rows = parse_status(run_status(work))
                    rows += output_rows(work, set(re.findall(r'-> (\S+?)/', ' '.join(r[2] for r in rows))))
                root.after(0, show, rows)
            threading.Thread(target=job, daemon=True).start()

        def show(rows):
            st['busy'] = False
            st['rows'] = rows
            st['msg'] = ('No post job in this folder yet: Run (above) starts one' if post_job
                         else 'No stages found (see easiermode status)')
            note.set('updated %s' % time.strftime('%H:%M'))
            draw()

        def clock_show():
            c = st['clock']
            if c:
                st['clock_text'] = c.text(time.time())
                draw()

        def clock_tick():
            clock_show()
            st['tick'] = root.after(20000, clock_tick) if st['clock'] else None

        def clock_start():
            st['clock'] = RunClock(time.time())
            st['clock_text'] = ''
            if st['tick'] is None:
                st['tick'] = root.after(20000, clock_tick)
            draw()

        def clock_feed(line):
            c = st['clock']
            if c is None:
                return False
            hide = c.feed(line, time.time())
            new_step = STEP_RE.match(line.strip()) or POST_RE.match(line.strip())
            if hide or new_step:
                root.after(0, clock_show)
            if new_step:                               # a new step: the list of stages again (the project and
                root.after(0, step_refresh)            # its settings may exist only now, e.g. after init / link)
            return hide

        def step_refresh():
            now = time.time()
            if not st['rows'] or now - st.get('step_refreshed', 0) >= STEP_REFRESH_S:   # none yet: at once
                st['step_refreshed'] = now
                refresh()

        def clock_stop(code):
            c = st['clock']
            if c:
                st['clock_text'] = c.finished(time.time(), code)
            st['clock'] = None
            draw()
            root.after(500, refresh)                   # the stages as the run left them

        def tick():
            if st['follow']:
                refresh()
                root.after(AUTO_REFRESH_S * 1000, tick)

        def follow(on):
            on = on or auto.get()
            was, st['follow'] = st['follow'], on
            if on and not was:
                root.after(AUTO_REFRESH_S * 1000, tick)
            refresh()
        return refresh, follow, clock_start, clock_feed, clock_stop

    # ---------------- Tools tab (first) ----------------
    from . import setup_gui
    setup_stop, setup_busy = setup_gui.build(root, nb, tk, ttk, messagebox, filedialog)

    # ---------------- Project tab ----------------
    pbody = page('Project: make and run')

    def line(parent, r, label, widget, hint='', browse=None):
        ttk.Label(parent, text=label).grid(row=r, column=0, sticky='w', pady=2, padx=(0, 10))
        widget.grid(row=r, column=1, sticky='we', pady=2)
        if browse:
            ttk.Button(parent, text='Browse...', command=browse).grid(row=r, column=2, padx=(6, 0))
        if hint:
            ttk.Label(parent, text=hint, style='Hint.TLabel').grid(row=r, column=3, sticky='w', padx=(10, 0))

    def pick_dir(key):
        def f():
            p = filedialog.askdirectory(initialdir=var[key].get() or os.path.expanduser('~'))
            if p:
                var[key].set(p)
                if key == 'work':
                    load_existing(quiet=True)
        return f

    def pick_file(key):
        def f():
            p = filedialog.askopenfilename(initialdir=os.path.dirname(var[key].get()) or var['src'].get() or '~')
            if p:
                var[key].set(p)
        return f

    _, cd = card(pbody, 'Data (full paths)')
    cd.columnconfigure(1, weight=1)
    line(cd, 0, 'Raw data folder', ttk.Entry(cd, textvariable=var['src']), 'movies + .mdoc (read only)',
         pick_dir('src'))
    line(cd, 1, 'Working folder', ttk.Entry(cd, textvariable=var['work']), 'all results go here', pick_dir('work'))
    line(cd, 2, 'Gain reference', ttk.Entry(cd, textvariable=var['gain']), 'empty = found automatically',
         pick_file('gain'))
    line(cd, 3, 'Keep list (optional)', ttk.Entry(cd, textvariable=var['keep']), 'only these tilt series',
         pick_file('keep'))
    _, co = card(pbody, 'Acquisition')
    for i, (label, key, hint) in enumerate((
            ('Pixel size (A/px)', 'apix', 'movie frames; Krios K3 super-res 0.925'),
            ('Dose per tilt (e/A^2)', 'dose', 'per TILT; empty = estimated'),
            ('Thickness (A)', 'thickness', '3000 = 300 nm; 4000 thick lamella'))):
        r, c0 = i // 2, (i % 2) * 3
        ttk.Label(co, text=label).grid(row=r, column=c0, sticky='w', pady=2, padx=(0 if c0 == 0 else 24, 10))
        ttk.Entry(co, textvariable=var[key], width=10).grid(row=r, column=c0 + 1, sticky='w', pady=2)
        ttk.Label(co, text=hint, style='Hint.TLabel').grid(row=r, column=c0 + 2, sticky='w', padx=(8, 0))
    _, cp = card(pbody, 'Processing')
    cp.columnconfigure(3, weight=1)
    ttk.Label(cp, text='Computer').grid(row=0, column=0, sticky='w', pady=2, padx=(0, 10))
    ttk.Combobox(cp, textvariable=var['site'], values=('', 'workstation', 'hpc'), width=16,
                 state='readonly').grid(row=0, column=1, sticky='w')
    ttk.Label(cp, text='empty = the one easiermode setup remembered', style='Hint.TLabel').grid(
        row=0, column=2, columnspan=2, sticky='w', padx=(10, 0))
    ttk.Label(cp, text='MissAlignment').grid(row=1, column=0, sticky='w', pady=2)
    ttk.Combobox(cp, textvariable=var['missalignment'], values=MISSALIGN, width=16, state='readonly').grid(
        row=1, column=1, sticky='w')
    ma_hint = ttk.Label(cp, text=MISSALIGN_HELP.get(var['missalignment'].get(), ''), style='Hint.TLabel')
    ma_hint.grid(row=1, column=2, columnspan=2, sticky='w', padx=(10, 0))
    var['missalignment'].trace_add('write', lambda *a: ma_hint.config(
        text=MISSALIGN_HELP.get(var['missalignment'].get(), '')))
    ttk.Label(cp, text='Denoise').grid(row=2, column=0, sticky='nw', pady=2)
    method_picker(cp, var['denoise']).grid(row=2, column=1, columnspan=3, sticky='w', pady=2)
    ttk.Checkbutton(cp, text='Destripe first: remove horizontal bands (e.g. FIB curtains) from the tomograms and '
                             'their halves before denoising (-> denoised_<method>_destripe_first/)',
                    variable=var['ds_first']).grid(row=3, column=1, columnspan=3, sticky='w')
    ttk.Label(cp, text='Segmentation').grid(row=4, column=0, sticky='nw', pady=(6, 2))
    ttk.Checkbutton(cp, text='Segment these features (as many as you like):', variable=var['segment']).grid(
        row=4, column=1, columnspan=3, sticky='w', pady=(6, 2))
    feature_picker(cp, var['features']).grid(row=5, column=1, columnspan=3, sticky='w')
    seg_row, seg_later = seg_on_row(cp, var['seg_input'], lambda: method_text(var['denoise'].get()))
    seg_row.grid(row=6, column=1, columnspan=3, sticky='w', pady=(4, 0))
    var['denoise'].trace_add('write', seg_later)
    _, cv = card(pbody, 'Advanced', folded=True)
    ttk.Label(cv, text='Change only if you know why; the defaults are the tested ones. Saved in the project\'s '
                       'easiermode.yaml (easiermode run --set); a change redoes the steps it needs.',
              style='Hint.TLabel', wraplength=900).grid(row=0, column=0, columnspan=6, sticky='w', pady=(0, 6))
    adv = [('Tilt axis (deg)', 'tilt_axis', '%s = Krios K3' % cfgmod.DEFAULT_TILT_AXIS, 'num')] + \
        [(lab, 'adv:' + key, hint, kind) for key, _, lab, hint, kind in cfgmod.ADVANCED]
    for i, (label, key, hint, kind) in enumerate(adv):
        r, c0 = 1 + i // 2, (i % 2) * 3
        ttk.Label(cv, text=label).grid(row=r, column=c0, sticky='w', pady=2, padx=(0 if c0 == 0 else 24, 10))
        if kind.startswith('choice') or kind == 'bool':
            opts = kind.split(':')[1:] if kind.startswith('choice') else ['true', 'false']
            w = ttk.Combobox(cv, textvariable=var[key], values=opts, width=8, state='readonly')
        else:
            w = ttk.Entry(cv, textvariable=var[key], width=10)
        w.grid(row=r, column=c0 + 1, sticky='w', pady=2)
        ttk.Label(cv, text=hint, style='Hint.TLabel').grid(row=r, column=c0 + 2, sticky='w', padx=(8, 0))
    bh, cc = card(pbody, 'Commands', expand=True)
    (proj_refresh, proj_follow, pclock_start, pclock_feed,
     pclock_stop) = progress_panel(pbody)                       # ring + stages, below the commands
    btn = ttk.Frame(bh)
    btn.pack(side='right')
    rrow = ttk.Frame(cc)
    rrow.pack(fill='x', pady=(0, 4))
    ttk.Label(rrow, text='Run it here:', style='Bold.TLabel').pack(side='left')
    rb = ttk.Frame(rrow)
    rb.pack(side='left', padx=8)
    ttk.Label(rrow, text='Dry-run = the plan, changes nothing. Run asks first. On an HPC login node it writes the '
                         'Slurm job for the reconstruction.', style='Hint.TLabel', wraplength=520).pack(side='right')
    cont_line = ttk.Label(cc, text='', style='Hint.TLabel', wraplength=1100, justify='left')
    out = dark_text(cc, 18)                   # tall enough to read a run's last lines without scrolling

    def show_commands():
        v = values()
        out.delete('1.0', 'end')
        bad = check(v)
        if bad:
            out.insert('end', 'Please fix:\n' + '\n'.join('  - ' + b for b in bad) + '\n')
            return
        c = commands(v)
        env = os.environ.get('CONDA_PREFIX') or sys.prefix
        text = ('# In a terminal (on the HPC: in the interactive GPU desktop), first:\n'
                'conda activate %s\n\n'
                '# 1. Check: shows the plan, changes nothing\n%s\n\n'
                '# 2. Run everything (link, motion/CTF, alignment, tomograms%s%s)\n%s\n\n'
                '# Later, to (re)do only denoising / segmentation on the finished tomograms:\n%s\n%s\n\n'
                '# Progress in a terminal (also at the bottom of this tab):\n%s\n') % (
            env, c['run'], ', denoise' if method_text(v['denoise']) else '',
            ', segment' if v['segment'] else '', c['run_apply'], c['post'], c['post_apply'], c['status'])
        out.insert('end', text)

    def copy_all():
        root.clipboard_clear()
        root.clipboard_append(out.get('1.0', 'end').strip())

    def load_existing(quiet=False):
        p = os.path.join(var['work'].get().strip(), 'easiermode.yaml')
        if not os.path.isfile(p):
            if not quiet:
                out.delete('1.0', 'end')
                out.insert('end', 'No easiermode.yaml in the working folder yet (a new project).\n')
            return
        try:
            for k, val in from_config(p).items():
                var[k].set(val)
        except Exception as e:          # a broken file: say so, keep the form
            out.delete('1.0', 'end')
            out.insert('end', 'Could not read %s: %s\n' % (p, e))
            return
        out.delete('1.0', 'end')
        out.insert('end', 'Loaded the settings of %s\n' % p)
        projects.add(var['work'].get().strip())

    ttk.Button(btn, text='Make the commands', command=show_commands).pack(side='left')
    ttk.Button(btn, text='Copy', command=copy_all).pack(side='left', padx=6)
    ttk.Button(btn, text='Load the settings of the working folder', command=load_existing).pack(side='left')

    # run easiermode run from the Project tab (as the Post tab does for post)
    prun = {'proc': None, 'dry': None}       # dry: (command, text) of the last dry-run that ended well

    def psay(text):
        out.insert('end', text)
        out.see('end')

    def run_cmd():
        v = values()
        bad = check(v)
        if bad:
            out.delete('1.0', 'end')
            psay('Please fix:\n' + '\n'.join('  - ' + b for b in bad) + '\n')
            return None
        return commands(v)['run']

    def pstart(cmd, apply):
        out.delete('1.0', 'end')
        prun['work'] = var['work'].get().strip()
        argv = [sys.executable, '-m', 'easiermode.cli'] + shlex.split(cmd)[1:] + (['--apply'] if apply else [])

        def job():
            psay_ = lambda t: root.after(0, psay, t)
            psay_('$ %s%s\n' % (cmd, ' --apply' if apply else ''))
            text, code = '', 1
            try:            # --work is absolute; start in the home folder (the working folder may not exist yet)
                pr = subprocess.Popen(argv, cwd=os.path.expanduser('~'), stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                                      encoding='utf-8', errors='replace', env=UTF8_ENV())
            except OSError as e:
                psay_('ERROR: %s\n' % e)
            else:
                prun['proc'] = pr
                for line in pr.stdout:
                    text += line
                    if not pclock_feed(line):        # progress counters go to the blue line, not the box
                        psay_(line)
                code = pr.wait()
                prun['proc'] = None
            root.after(0, pdone, cmd, apply, text, code)
        pbusy(True)
        pclock_start()
        if apply:
            proj_follow(True)
            listed(var['work'].get().strip(), 0)
        threading.Thread(target=job, daemon=True).start()

    def listed(work, n):
        """Put the project in the Projects list as soon as init has written its easiermode.yaml (a run may take
        days; the list should not wait for its end). Looks every 2 s for up to 10 min."""
        if projects.add(work):
            return
        if n < 300 and (n < 5 or prun['proc'] is not None):      # still running (or not started yet)
            root.after(2000, listed, work, n + 1)

    def pdone(cmd, apply, text, code):
        pbusy(False)
        pclock_stop(code)
        proj_follow(False)
        if apply:
            tomo_show.refresh()                 # new tomograms into the Tomograms tab (a few stat calls)
        why = failure_reason(text) if code else ''
        if apply:
            psay('\n== finished with exit code %d ==\n' % code)
            projects.add(prun.get('work') or var['work'].get().strip())    # a project now (Projects tab)
            if why:
                psay('== most likely cause: %s\n== Fix it and press Run again: finished steps are not redone. '
                     '"Copy" copies this box for whoever helps. ==\n' % why)
            prun['dry'] = None
        elif code == 0 and dry_run_ok(text):
            prun['dry'] = (cmd, text)
            psay('\n== dry-run done: the plan is above. "Run" starts it. ==\n')
        else:
            prun['dry'] = None
            psay('\n== the dry-run found a problem (see above); fix it before running ==\n')
            if why:
                psay('== most likely cause: %s ==\n' % why)
        prun_btn.config(state='normal' if prun['dry'] else 'disabled')
        pcont_check()

    def pdry():
        c = run_cmd()
        if c:
            pstart(c, False)

    def pgo():
        c = run_cmd()
        if not c or not prun['dry'] or prun['dry'][0] != c:
            psay('\nThe settings changed since the last dry-run: press "Dry-run" first.\n')
            prun_btn.config(state='disabled')
            return
        plan = [l.strip() for l in prun['dry'][1].splitlines() if l.startswith(('Plan with', 'Reconstruction this'))]
        v = values()
        from . import estimate
        from .tools import list_gpus
        cost = '\n'.join(estimate.text(
            estimate.count_tilt_series(v['src'].strip(), v['keep'].strip()), len(list_gpus() or []),
            v['missalignment'], method_text(v['denoise']),
            len(split_features(v['features'])) if v['segment'] else 0, estimate.where(),
            str(v.get('adv:denoise.icecream_iterations') or '').strip() or None,
            str(v.get('adv:denoise.icecream_crop') or '').strip() or None))
        if not messagebox.askokcancel('Start?', 'This starts:\n\n%s --apply\n\n%s\n\n%s\n\nIt runs while this window '
                                      'is open; closing the window stops it (finished steps are kept; "Continue" '
                                      'goes on later).' % (c, '\n'.join(plan), cost)):
            return
        pstart(c, True)

    def pstop():
        pr = prun['proc']
        if pr and pr.poll() is None and messagebox.askokcancel('Stop?', 'Stop the run? Finished steps are kept; '
                                                               'the same Run continues later.'):
            pr.terminate()          # SIGTERM: easiermode stops its child programs and marks the run STOP

    def pbusy(b):
        prun['busy'] = b
        if b:
            pcont_btn.config(state='disabled')
        pdry_btn.config(state='disabled' if b else 'normal')
        prun_btn.config(state='disabled')
        pstop_btn.config(state='normal' if b else 'disabled')

    pdry_btn = ttk.Button(rb, text='Dry-run', command=pdry)
    pdry_btn.pack(side='left')
    prun_btn = ttk.Button(rb, text='Run', command=pgo, state='disabled', style='Accent.TButton')
    prun_btn.pack(side='left', padx=6)
    pstop_btn = ttk.Button(rb, text='Stop', command=pstop, state='disabled')
    pstop_btn.pack(side='left')

    def pcont_check():
        """Is there a stopped run to continue? Read in the background (a journal and a yaml); shown on the
        Continue button and the line above the output box."""
        if prun.get('busy'):
            return
        w = var['work'].get().strip()

        def job():
            try:
                ok, why = continue_state(w)
            except Exception as e:      # never break the tab for this
                ok, why = False, 'could not read the progress journal: %s' % e
            root.after(0, pcont_show, w, ok, why)
        threading.Thread(target=job, daemon=True).start()

    def pcont_show(w, ok, why):
        if w != var['work'].get().strip() or prun.get('busy'):
            return
        prun['cont'] = (w, why) if ok else None
        pcont_btn.config(state='normal' if ok else 'disabled')
        text = ('The last run stopped part-way (%s). "Continue" goes on from there.' % why) if ok else why
        cont_line.config(text=text)
        if text:
            cont_line.pack(anchor='w', pady=(0, 4), before=out.master)   # out sits in its own frame
        else:
            cont_line.pack_forget()

    def pcontinue():
        c = prun.get('cont')
        if not c or prun.get('busy'):
            return
        w, why = c
        if not messagebox.askokcancel('Continue?', 'This continues the stopped run of\n%s\n\n%s\n\nIt uses the '
                                      'GPU(s) like Run and redoes only what is not finished. It runs while this '
                                      'window is open.' % (w, why)):
            return
        pstart('easiermode resume --config %s' % shlex.quote(os.path.join(w, 'easiermode.yaml')), True)

    pcont_btn = ttk.Button(rb, text='Continue', command=pcontinue, state='disabled')
    pcont_btn.pack(side='left', padx=(6, 0))

    # ---------------- Post tab ----------------
    qbody = page('Post: denoise / segment')
    _, cw = card(qbody, 'Finished project')
    cw.columnconfigure(1, weight=1)
    ttk.Label(cw, text='Working folder').grid(row=0, column=0, sticky='w', padx=(0, 10))
    ttk.Entry(cw, textvariable=var['work']).grid(row=0, column=1, sticky='we')
    ttk.Button(cw, text='Browse...', command=pick_dir('work')).grid(row=0, column=2, padx=(6, 0))
    ttk.Label(cw, text='Works on its finished tomograms. "Dry-run" shows the plan and changes nothing; "Run" '
                       'starts it here after a dry-run of the same settings.', style='Hint.TLabel').grid(
        row=1, column=1, columnspan=2, sticky='w')
    _, cn = card(qbody, 'Denoise')
    ttk.Label(cn, text='Method (tick one or more; several run one after the other)').pack(anchor='w')
    method_picker(cn, var['p_method'], allow_off=False).pack(anchor='w', pady=(2, 0))
    ttk.Checkbutton(cn, text='Denoise now (output denoised_<method>/; tomograms already there are kept)',
                    variable=var['p_denoise_on']).pack(anchor='w', pady=(4, 0))
    ttk.Checkbutton(cn, text='Destripe first: remove horizontal bands from the tomograms and their halves, then '
                             'denoise those (CPU, a few s per file; -> denoised_<method>_destripe_first/)',
                    variable=var['p_destripe_first']).pack(anchor='w')
    ttk.Checkbutton(cn, text='Destripe the denoised tomograms (horizontal bands; CPU, about 1 min per tomogram; '
                             '-> denoised_<method>_destriped/)', variable=var['p_destripe']).pack(anchor='w')
    icr = ttk.Frame(cn)
    icr.pack(anchor='w', pady=(6, 0))
    ttk.Label(icr, text='IceCream: training iterations').pack(side='left')
    ttk.Combobox(icr, textvariable=var['p_ic_iter'], values=('', '10000', '20000', '50000'), width=8).pack(
        side='left', padx=(6, 12))
    ttk.Label(icr, text='predict cube').pack(side='left')
    ttk.Combobox(icr, textvariable=var['p_ic_crop'], values=('', '72', '144'), width=5, state='readonly').pack(
        side='left', padx=(6, 12))
    ttk.Label(cn, text='IceCream and cryocare_icecream. Empty = as in easiermode.yaml (else 20000 iterations, about '
                       '4.6 h on 1 GPU, and cube 144). 10000 = about 2.3 h, 50000 = about 11.5 h; cube 72 is faster '
                       'but leaves a faint patch pattern. A model already trained is used as it is.',
              style='Hint.TLabel').pack(anchor='w')
    _, cs = card(qbody, 'Segment')
    srow = ttk.Frame(cs)
    srow.pack(fill='x')
    ttk.Checkbutton(srow, text='Segment', variable=var['p_segment']).pack(side='left', padx=(0, 12))
    pseg_row, pseg_later = seg_on_row(srow, var['p_seg_input'], lambda: method_text(var['p_method'].get()),
                                      get_work=lambda: var['work'].get())
    pseg_row.pack(side='left')
    var['p_method'].trace_add('write', pseg_later)
    feature_picker(cs, var['p_features']).pack(anchor='w', pady=(4, 0))
    _, cl = card(qbody, 'Level (tilted lamella)')
    lrow = ttk.Frame(cl)
    lrow.pack(fill='x')
    ttk.Checkbutton(lrow, text='Level', variable=var['p_level']).pack(side='left', padx=(0, 12))
    plev_row, plev_later = seg_on_row(lrow, var['p_level_on'], lambda: method_text(var['p_method'].get()),
                                      text='the tomograms of', folder=level_folder,
                                      get_work=lambda: var['work'].get())
    plev_row.pack(side='left')
    var['p_method'].trace_add('write', plev_later)
    ttk.Checkbutton(cl, text='also about X (default: only about the tilt axis, where FIB lamellae are tilted)',
                    variable=var['p_level_both']).pack(anchor='w', pady=(4, 0))
    ttk.Label(cl, text='Turns each tomogram by the lamella angle WarpTools measured (CTF plane), so the lamella '
                       'lies flat. CPU, about 1 min per tomogram; the tomograms are not changed. The corners get no '
                       'data and voxels are interpolated once: setting the pretilt before reconstruction (Run tab, '
                       'Advanced) is better when you can.', style='Hint.TLabel', wraplength=1100,
              justify='left').pack(anchor='w', pady=(2, 0))
    qh, cr = card(qbody, 'Run', expand=True)
    (post_refresh, post_follow, qclock_start, qclock_feed,
     qclock_stop) = progress_panel(qbody, post_job=True)        # ring + the post job's stages, below the run card
    which = ttk.Frame(cr)
    which.pack(fill='x', pady=(0, 4))
    ttk.Label(which, text='Tilt series:  ').pack(side='left')
    ttk.Radiobutton(which, text='all', value='all', variable=var['p_which']).pack(side='left')
    ttk.Radiobutton(which, text='best', value='best', variable=var['p_which']).pack(side='left', padx=(12, 0))
    ttk.Entry(which, textvariable=var['p_best'], width=4).pack(side='left')
    ttk.Label(which, text=' (validation report)', style='Hint.TLabel').pack(side='left')
    ttk.Radiobutton(which, text='only:', value='list', variable=var['p_which']).pack(side='left', padx=(12, 0))
    ttk.Entry(which, textvariable=var['p_ts'], width=40).pack(side='left')
    qb = ttk.Frame(qh)
    qb.pack(side='right')
    pout = dark_text(cr, 10)
    run = {'proc': None, 'dry': None}         # dry: (commands, work) of the last dry-run that ended well

    def pvals():
        return {k: var[k].get() for k in POST_DEFAULTS}

    def say(text):
        pout.insert('end', text)
        pout.see('end')

    def post_cmds():
        w, pv = var['work'].get().strip(), pvals()
        bad = post_check(w, pv)
        if bad:
            pout.delete('1.0', 'end')
            say('Please fix:\n' + '\n'.join('  - ' + b for b in bad) + '\n')
            return None
        return post_commands(w, pv)

    def show_post_commands():
        c = post_cmds()
        if not c:
            return
        pout.delete('1.0', 'end')
        say('# Dry-run (plan only):\n%s\n\n# Run:\n%s\n' % ('\n'.join(c), '\n'.join(x + ' --apply' for x in c)))

    def start(cmds, apply):
        """Run cmds one after the other (same Python; no shell); output into the box."""
        w = var['work'].get().strip()
        pout.delete('1.0', 'end')
        env = UTF8_ENV()
        if apply:                               # the progress card follows these commands as one post job
            from . import postjob
            env[postjob.ENV] = postjob.plan(w, cmds)

        def job():
            text, code = '', 0
            for c in cmds:
                argv = [sys.executable, '-m', 'easiermode.cli'] + shlex.split(c)[1:] + (['--apply'] if apply else [])
                root.after(0, say, '$ %s%s\n' % (c, ' --apply' if apply else ''))
                try:
                    pr = subprocess.Popen(argv, cwd=w, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                          bufsize=1, encoding='utf-8', errors='replace', env=env)
                except OSError as e:
                    root.after(0, say, 'ERROR: %s\n' % e)
                    code = 1
                    break
                run['proc'] = pr
                for line in pr.stdout:
                    text += line
                    if not qclock_feed(line):
                        root.after(0, say, line)
                code = pr.wait()
                run['proc'] = None
                root.after(0, say, '\n')
                if code:
                    break
            root.after(0, done, cmds, w, apply, text, code)
        set_busy(True)
        qclock_start()
        if apply:
            post_follow(True)
        threading.Thread(target=job, daemon=True).start()

    def done(cmds, w, apply, text, code):
        set_busy(False)
        qclock_stop(code)
        post_follow(False)
        if apply:
            tomo_show.refresh()                 # new tomograms into the Tomograms tab (a few stat calls)
        why = failure_reason(text) if code else ''
        if apply:
            say('== finished with exit code %d ==\n' % code)
            if why:
                say('== most likely cause: %s\n== Fix it and press Run again: finished tomograms are kept. '
                    '"Copy log" copies this box for whoever helps. ==\n' % why)
            run['dry'] = None
        elif code == 0 and dry_run_ok(text):
            run['dry'] = (cmds, w, text)
            say('== dry-run done: the plan is above. "Run" starts it. ==\n')
        else:
            run['dry'] = None
            say('== the dry-run found a problem (see above); fix it before running ==\n')
            if why:
                say('== most likely cause: %s ==\n' % why)
        run_btn.config(state='normal' if run['dry'] else 'disabled')

    def dry():
        c = post_cmds()
        if c:
            start(c, False)

    def go():
        c = post_cmds()
        if not c or not run['dry'] or run['dry'][:2] != (c, var['work'].get().strip()):
            pout.delete('1.0', 'end')
            say('The settings changed since the last dry-run: press "Dry-run" first.\n')
            run_btn.config(state='disabled')
            return
        cost = cost_lines(run['dry'][2])
        if not messagebox.askokcancel('Start?', 'This starts:\n\n%s\n\n%s\n\nIt runs while this window is open; '
                                      'closing the window stops it (finished tomograms are kept).' % (
                                          '\n'.join(x + ' --apply' for x in c), '\n'.join(cost[:6]))):
            return
        start(c, True)

    def stop():
        pr = run['proc']
        if pr and pr.poll() is None and messagebox.askokcancel('Stop?', 'Stop the running command? Finished '
                                                               'tomograms are kept; the same Run continues later.'):
            pr.terminate()          # SIGTERM: easiermode stops its child programs and marks the run STOP

    def set_busy(b):
        run['busy'], run['work'] = b, var['work'].get().strip() if b else None
        for x in (dry_btn, mk_btn):
            x.config(state='disabled' if b else 'normal')
        run_btn.config(state='disabled')
        stop_btn.config(state='normal' if b else 'disabled')

    mk_btn = ttk.Button(qb, text='Show the commands', command=show_post_commands)
    mk_btn.pack(side='left')
    dry_btn = ttk.Button(qb, text='Dry-run', command=dry)
    dry_btn.pack(side='left', padx=6)
    run_btn = ttk.Button(qb, text='Run', command=go, state='disabled', style='Accent.TButton')
    run_btn.pack(side='left')
    stop_btn = ttk.Button(qb, text='Stop', command=stop, state='disabled')
    stop_btn.pack(side='left', padx=6)

    def copy_post_log():
        root.clipboard_clear()
        root.clipboard_append(pout.get('1.0', 'end').strip())
    ttk.Button(qb, text='Copy log', command=copy_post_log).pack(side='left')

    seen = {'work': None}

    def on_post_tab():
        """Opening the tab for a project: start from its easiermode.yaml (method, features)."""
        w = var['work'].get().strip()
        if w == seen['work']:
            return
        seen['work'] = w
        try:
            c = from_config(os.path.join(w, 'easiermode.yaml'))
        except Exception:
            return
        if c['features']:
            var['p_features'].set(c['features'])
        if method_text(c['denoise']):
            var['p_method'].set(','.join(method_text(c['denoise'])))

    def on_close():
        prs = [x for x in (run['proc'], prun['proc']) if x and x.poll() is None]
        if prs or setup_busy() or running_work():         # running_work: also between two commands of a run
            if not messagebox.askokcancel('Quit?', 'A command is still running. Quit and stop it?'):
                return
            if not messagebox.askokcancel('Really stop it?', 'Closing the window stops the run NOW.\n\nFinished '
                                          'steps are kept: open the project again and press "Continue" (Project '
                                          'tab) to go on from where it stopped.\n\nStop it and close?',
                                          icon='warning', default='cancel'):
                return
            for x in prs:
                x.terminate()
            setup_stop()
        root.destroy()
    root.protocol('WM_DELETE_WINDOW', on_close)

    if work:
        var['work'].set(os.path.abspath(os.path.expanduser(work)))
        load_existing()

    # ---------------- Tomograms tab ----------------
    # ---------------- Maps tab (before Tomograms: a map leads to its tomograms) ----------------
    from . import map_gui, projects_gui, tomo_gui
    maps_show = map_gui.build_tab(root, nb, tk, ttk, filedialog, messagebox, FAM,
                                  src=lambda: map_gui.project_src(var['work'].get().strip()),
                                  on_ts=lambda ts: tomo_show.open_ts(ts, show_tab=False),
                                  have=lambda: tomo_show.names())
    tomo_show = tomo_gui.build(root, nb, tk, ttk, messagebox, filedialog, page, card, FAM, var['work'])

    def goto_maps(path):
        for t in nb.tabs():
            if nb.tab(t, 'text') == 'Maps':
                nb.select(t)
        maps_show(path)
    tomo_show.goto_maps = goto_maps
    from . import export_gui
    export_show = export_gui.build(root, nb, tk, ttk, filedialog, messagebox, page, card, FAM,
                                   lambda: tomo_show.work() or var['work'].get())
    from . import video_gui
    video_show = video_gui.build(root, nb, tk, ttk, filedialog, messagebox, page, card, FAM,
                                 lambda: tomo_show.work() or var['work'].get())

    # ---------------- Projects tab (second, after Tools: where you start) ----------------
    def tab_named(name):
        """The tab whose title is name, or starts with 'name:' ('Project' -> 'Project: make and run')."""
        for t in nb.tabs():
            if nb.tab(t, 'text').split(':')[0] == name:
                return t

    def running_work():
        """The working folder of a run going on in this window (Project or Post tab), or None."""
        if prun.get('busy'):
            return prun.get('work') or '?'
        if run.get('busy'):
            return run.get('work') or '?'
        return None

    def busy_say(what):
        busy = running_work()
        if busy:
            messagebox.showinfo('A run is going on', 'A run of\n%s\nis going on in this window; its log and '
                                'progress belong to that project, so %s here now.\n\nWait until it ends, or start '
                                'a second easiermode window for the other project.' % (busy, what))
        return busy

    def open_project(w):
        busy = running_work()
        if busy and os.path.abspath(w) != os.path.abspath(busy):
            busy_say('another project cannot be opened')
            return
        var['work'].set(w)
        load_existing()
        pcont_check()
        from .copyview import copy_of
        if copy_of(w):                          # a copy for viewing: look at it; commands run on the original
            out.insert('end', 'This is a copy for viewing of %s: Run and Post work on the original only.\n'
                       % copy_of(w))
            nb.select(tab_named('Tomograms'))
        else:
            nb.select(tab_named('Project'))

    def new_project():
        if busy_say('a new project cannot be started'):
            return
        for k, val in DEFAULTS.items():
            var[k].set(val)
        out.delete('1.0', 'end')
        out.insert('end', 'A new project: give the raw data folder and a NEW working folder, then the optics.\n')
        nb.select(tab_named('Project'))
    projects_show = projects_gui.build(root, nb, tk, ttk, filedialog, messagebox, page, card, open_project,
                                       new_project)
    nb.insert(1, nb.tabs()[-1])                 # the tab goes second, right after Tools

    def tab_changed(e):
        name = nb.tab(nb.select(), 'text').split(':')[0]          # 'Project: make and run' -> 'Project'
        if name == 'Projects':
            projects_show()
        elif name == 'Project':
            proj_refresh()
            pcont_check()
        elif name == 'Post':
            on_post_tab()
            post_refresh()
        elif name == 'Maps':
            maps_show()
        elif name == 'Tomograms':
            tomo_show()
        elif name == 'Export':
            export_show()
        elif name == 'Video':
            video_show()
    nb.bind('<<NotebookTabChanged>>', tab_changed, add='+')
    if work or os.path.isfile(os.path.expanduser('~/.easiermode/settings.yaml')):
        nb.select(tab_named('Project') if work else tab_named('Projects'))    # set up already (Tools stays first)
    root.mainloop()
    return 0
