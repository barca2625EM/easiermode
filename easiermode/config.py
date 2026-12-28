# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Project config (easiermode.yaml): site defaults, template, loading and basic checks."""

import os
import shutil

import yaml

from . import __version__

CONFIG_NAME = 'easiermode.yaml'
# Default tilt axis: AreTomo-tested value for the Krios + K3 this was developed on (the mdoc may differ).
# Check it for your microscope and give easiermode init --tilt-axis if it differs.
DEFAULT_TILT_AXIS = -84.2
# The mdoc header (SerialEM 'Tilt axis angle') of that Krios + K3 says 84.3. If a project's mdocs say something
# else, it is another microscope or camera: easiermode init then asks for --tilt-axis instead of using the default.
DEFAULT_MDOC_AXIS = 84.3
# Default tomogram thickness in A (300 nm); easiermode init --thickness.
DEFAULT_THICKNESS = 3000
# Pretrained MissAlignment models live in the repo (models/missalignment, used as MISS_ALIGNMENT_CACHE_DIR).
REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_MA_MODELS = os.path.join(REPO_DIR, 'models', 'missalignment')

# MissAlignment (alignment refinement after AreTomo3):
#   off        - skip it (default)
#   pretrained - run the easymode pretrained models with `miss-alignment infer` (no training)
#   train      - train own models on this dataset with `miss-alignment train` (days of GPU time)
MA_MODES = ('off', 'pretrained', 'train')
DEFAULT_MA_MODE = 'off'

TEMPLATE = """\
# easiermode project config. Written by easiermode {version} on {date}.
# Edit the values marked CHECK before running anything heavy.
easiermode_version: {version}
site: {site}                  # workstation | hpc

project:
  name: {name}
  src: {src}                  # raw dataset folder of this project (read only, never modified)
  work: {work}                # working folder (links, clean mdocs, all outputs)
  raw_root: {raw_root}        # links must point inside this folder (= src unless init --raw-root)

acquisition:
  apix: {apix}                 # CHECK: A/px of the frames (Krios K3 super-res calibrated 0.925); easiermode init --apix
  counting_apix: 1.85         # counting-mode pixel, used only for the dose estimate
  dose_per_tilt: {dose}         # CHECK: e/A^2 per TILT (easymode --dose is per tilt); easiermode init --dose; easiermode link prints an estimate
  tilt_axis: {tilt_axis}             # default -84.2 (Krios K3, AreTomo-tested); other microscope: easiermode init --tilt-axis
  thickness: {thickness}             # tomogram thickness in A (default 3000 = 300 nm); easiermode init --thickness
  frames_per_tilt: null       # information only (from the mdocs); motion always uses m_grid 1x1x20
  gain_ref: {gain_ref}              # gain reference as given (dm4/mrc/tif); easiermode init --gain; easiermode gain converts it
  gain: null                  # gain/gain.mrc written by easiermode gain (raw-count movies), else null
  defects: auto               # hot/dead camera pixels: auto = found when recon step 1 starts (gain/defects.mrc) | a file | none

link:
  keep_list: {keep}             # optional list or star file; only tilt series named in it are linked
  skip_incomplete: false      # true = leave out tilt series with missing frames instead of refusing
  min_tilts: 10               # tilt series with fewer tilts (aborted acquisitions) are left out; 0 = keep all

recon:                        # easiermode recon (WarpTools + AreTomo3)
  bin: 1                      # WarpTools --bin: processing pixel = apix x 2^bin (1: 0.925 -> 1.85 A)
  tomo_apix: 10.0             # tomogram pixel size in A
  tilt_cor: 1                 # AreTomo -TiltCor: 1 lamella / pretilted, 0 flat holey carbon
  aretomo_atbin: 4            # AreTomo -AtBin relative to the stack pixel (4 x 1.85 = 7.4 A)
  halfmaps: true              # odd/even half maps (needed for denoising)
  fix_axis180: true           # after AreTomo3: rotate TS whose axis is tilt_axis+180 back (easiermode axis)
  aretomo_axis: fixed         # AreTomo3 tilt axis: fixed (tested) | refine (around tilt_axis) | search (full range)
  m_grid: 1x1x20              # WarpTools motion model: patches X x Y x time points (1x1 = the whole frame)
  c_grid: 2x2x1               # WarpTools CTF model of the frames: patches X x Y x 1
  defocus_min: null           # CTF search from (um); null = the WarpTools default (0.5)
  defocus_max: 8              # CTF search up to (um)
  ctf_res: null               # frames CTF fitted up to this resolution (A); null = 2 x the processing pixel
  min_intensity: 0.3          # ts_import: tilts darker than this fraction of the brightest are left out
  pretilt: 0                  # lamella pretilt (deg): 0 = none; auto = the first tilt's angle (PACEtomo starts at
                              #   the pretilt); or a number, e.g. -15. The tilt angles are shifted by -pretilt
                              #   before AreTomo3, so the lamella lies flat in the tomogram

denoise:                      # after recon (also: easiermode post); GPU, about 3 min per tomogram with tta 4
  enabled: {dn_on}              # true = easiermode recon --apply also denoises; easiermode init --denoise
  method: {dn_method}                 # iso (IsoNet2, fills the missing wedge) | ddw (DeepDeWedge) | n2n (needs halfmaps) | cryocare (trained here, needs halfmaps) | icecream (trained here, fills the wedge, slow) | cryocare_icecream (IceCream on cryoCARE halves) | cryocare_iso (iso on the cryoCARE tomograms); several: [icecream, cryocare_icecream] run one after the other
  output: {dn_out}                # null = denoised_<method>/ in the work folder (default); easiermode init --denoise-out
  overwrite: false            # false = tomograms already denoised are kept (resume after a stop)
  tta: 4                      # test-time augmentation 1-16 (easymode default 1; 4 = smoother, about 3x the time)
  cryocare_train: null        # cryocare only: tilt series to train on, ONE line, e.g. [TS_6_ts_004, TS_6_ts_008] (those with
                              #   the structure you care about); null = up to 5 from validation/pass_list.txt
  icecream_train: null        # icecream only: the same, for IceCream
  destripe: false             # true = after denoising also write <output>_destriped/ without horizontal bands
                              #   (slow brightness changes along Y seen on some lamellae; CPU; easiermode destripe)
  destripe_first: false       # true = remove the bands from the tomograms AND their even/odd halves BEFORE denoising
                              #   (-> recon_destripe_first/); the output is then denoised_<method>_destripe_first/,
                              #   apart from the other results (CPU, a few s per file; the models are kept)
  icecream_iterations: null   # icecream, cryocare_icecream: training iterations on ONE GPU (null = 20000, about 4.6 h);
                              #   divided by the number of GPUs (IceCream's multi-GPU training). 5000-20000 looked alike
                              #   on a brain lamella (2026-12-28); 50000 = about 11.5 h; a model already trained is kept
  icecream_crop: null         # icecream, cryocare_icecream: cube size of the prediction (null = 144: no patch pattern);
                              #   72 = IceCream's own, about 3x faster, leaves a faint 36-voxel patch pattern
  cryocare_full: true         # cryocare_icecream only: also write the cryoCARE-only tomograms to denoised_cryocare/
                              #   (to compare, and to use them if IceCream on top is not better; about 2-3 min each)

segment:                      # after denoise; GPU, about 1-3 min per tomogram per feature
  enabled: {sg_on}              # true = easiermode recon --apply also segments; easiermode init --segment
  features: [{sg_features}]        # any of: easymode list (e.g. membrane, ribosome, microtubule, mitochondrion, actin)
  input: raw                  # raw (not denoised) | a denoise method (e.g. cryocare_icecream) | denoised (the first)
  output: {sg_out}           # segmented = <work>/segmented/ for raw, segmented_<method>/ for a method (default)
  tta: 2                      # test-time augmentation 1-16 (higher = slower, smoother)
  overwrite: false

compute:
  gpus: null                  # null = all GPUs shown by nvidia-smi -L; or a list such as [0, 1]

slurm:                        # easiermode sbatch recon|post: writes a job script (HPC); you submit it with sbatch
  cpus: 16
  mem: 128G
  time_recon: "12:00:00"      # typical cluster limit 24 h per job; e.g. 37 tilt series: about 2.5 h (+ about 2 h MissAlignment pretrained) on 1 GPU
  time_post: "04:00:00"
  gres: null                  # CHECK on HPC: e.g. "gpu:2" if GPU GRES works there (sinfo shows GRES null)
  constraint: null            # only if your cluster defines a GPU node feature (else Slurm refuses it)
  partition: null             # null = the one easiermode setup remembered (run inside a GPU session); or a name
  exclusive: true             # whole node per job (all its GPUs, nobody else on it); false = share the node

envs:                         # conda env name or absolute env path; aretomo3 = executable
  easymode: {easymode}
  warp: {warp}
  missalignment: {missalignment}
  aretomo3: {aretomo3}

missalignment:
  mode: "{ma_mode}"   # off (skip, default) | pretrained (easymode models, no training) | train (own models, days of GPU)
  model_cache: {ma_models}    # used when mode = pretrained (MISS_ALIGNMENT_CACHE_DIR)
  n_iterations: 8             # used when mode = train (1-8; pretrained always uses 8)
  max_epochs_per_iteration: 30  # train only; lower only for a quick plumbing test
  steps_per_epoch: 1000         # train only
  prepare_stacks_apix: 10.0   # pixel of the stacks MissAlignment works on (not the tomogram pixel)

validation:
  max_ctf_res: 10.0           # A, tilt-series level
  max_axis_spread: 2.0        # degrees
  min_hand_corr: 0.1
  min_used_tilts: 31          # flag TS with fewer tilts left after ts_import (dark tilts removed)
"""


SITE_NAMES = ('workstation', 'hpc')


def detect_site():
    """A cluster node / submit host has Slurm, a workstation does not (used as the easiermode setup default)."""
    return 'hpc' if shutil.which('sbatch') or os.environ.get('SLURM_JOB_ID') else 'workstation'


def _yaml_value(v):
    return 'null' if v is None else str(v)


def render_template(name, src, work, raw_root, site, envs, ma_models=DEFAULT_MA_MODELS, date='',
                    ma_mode=DEFAULT_MA_MODE,
                    apix=None, dose=None, gain_ref=None, tilt_axis=DEFAULT_TILT_AXIS, keep=None, thickness=DEFAULT_THICKNESS,
                    denoise=None, segment=None, denoise_out=None, segment_out=None):
    """denoise: None/'off' or a method (iso, ddw, n2n, cryocare); segment: None or a list of easymode features.
    denoise_out / segment_out: None = default folders in the work folder, else an absolute path."""
    dn_on = bool(denoise) and denoise != 'off'
    return TEMPLATE.format(version=__version__, date=date, site=site, name=name, src=src, work=work,
                           apix=_yaml_value(apix), dose=_yaml_value(dose), gain_ref=_yaml_value(gain_ref),
                           tilt_axis=_yaml_value(tilt_axis), keep=_yaml_value(keep),
                           thickness=_yaml_value(thickness),
                           dn_on='true' if dn_on else 'false',
                           dn_method=('[%s]' % denoise.replace(',', ', ') if ',' in denoise else denoise) if dn_on
                           else 'iso',
                           sg_on='true' if segment else 'false', sg_features=', '.join(segment or ['membrane']),
                           dn_out=_yaml_value(denoise_out), sg_out=segment_out or 'segmented',
                           raw_root=raw_root, easymode=envs['easymode'], warp=envs['warp'],
                           missalignment=envs['missalignment'], aretomo3=envs['aretomo3'],
                           ma_models=ma_models, ma_mode=ma_mode)


class ConfigError(Exception):
    pass


def load(path):
    """Load easiermode.yaml and return a dict. Raises ConfigError with a plain message."""
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise ConfigError('config file not found: %s (create one with: easiermode init ...)' % path)
    with open(path) as fh:
        try:
            cfg = yaml.safe_load(fh)
        except yaml.YAMLError as e:
            raise ConfigError('config file is not valid YAML: %s\n%s' % (path, e))
    if not isinstance(cfg, dict):
        raise ConfigError('config file is empty or malformed: %s' % path)
    proj = cfg.get('project') or {}
    for key in ('src', 'work'):
        if not proj.get(key):
            raise ConfigError('project.%s is missing in %s' % (key, path))
    if cfg.get('viewer_copy'):
        raise ConfigError('%s is a copy for viewing (easiermode copy-view) of %s: run easiermode commands on the '
                          'original working folder' % (path, (cfg['viewer_copy'] or {}).get('from_work', '?')))
    cfg['project'] = proj
    cfg.setdefault('acquisition', {})
    cfg.setdefault('link', {})
    cfg.setdefault('envs', {})
    ma = cfg.get('missalignment') or {}
    if 'mode' not in ma and 'models' in ma:
        raise ConfigError("missalignment.models is replaced by missalignment.mode (off | pretrained | train) "
                          "in %s; please rename it" % path)
    ma['mode'] = normalize_ma_mode(ma.get('mode'), path)
    cfg['missalignment'] = ma
    cfg['_path'] = path
    return cfg


# Settings of the GUI's Advanced card (easiermode run/init --set SECTION.KEY=VALUE). key: (default as text, label,
# hint, kind). Empty text = null in the config.
ADVANCED = [
    ('recon.m_grid', '1x1x20', 'Motion patches', 'X x Y x time points; 1x1 = whole frame (e.g. 3x3x20)', 'grid'),
    ('recon.c_grid', '2x2x1', 'CTF patches', 'X x Y x 1, CTF of the frames', 'grid'),
    ('recon.defocus_min', '', 'Defocus min (um)', 'empty = WarpTools default (0.5)', 'num:0:20'),
    ('recon.defocus_max', '8', 'Defocus max (um)', 'CTF search up to', 'num:0.5:30'),
    ('recon.ctf_res', '', 'CTF fit to (A)', 'empty = 2 x processing pixel', 'num:1:30'),
    ('recon.min_intensity', '0.3', 'Drop dark tilts below', 'fraction of the brightest tilt; 0 = keep all', 'num:0:1'),
    ('recon.pretilt', '0', 'Lamella pretilt (deg)', '0 = none; auto = first tilt angle (PACEtomo); or e.g. -15',
     'pretilt'),
    ('recon.aretomo_axis', 'fixed', 'Tilt axis in AreTomo3', 'fixed | refine | search', 'choice:fixed:refine:search'),
    ('recon.fix_axis180', 'true', 'Fix 180-degree axis flips', 'true | false', 'bool'),
    ('recon.tilt_cor', '1', 'AreTomo3 TiltCor', '1 = lamella, 0 = flat holey carbon', 'choice:1:0:-1'),
    ('recon.aretomo_atbin', '4', 'AreTomo3 bin', 'x stack pixel (4 x 1.85 = 7.4 A)', 'int:1:16'),
    ('recon.bin', '1', 'Frame binning (2^n)', '1: 0.925 -> 1.85 A processing pixel', 'int:0:3'),
    ('recon.tomo_apix', '10', 'Tomogram pixel (A)', 'only the last step again when changed', 'num:2:50'),
    ('recon.halfmaps', 'true', 'Half maps', 'needed by cryocare, n2n, cryocare_icecream, cryocare_iso', 'bool'),
    ('compute.gpus', '', 'GPUs', 'empty = all; e.g. 0,1', 'gpus'),
    ('denoise.icecream_iterations', '', 'IceCream training',
     'iterations; empty = 20000 (about 4.6 h on 1 GPU); 50000 = about 11.5 h', 'int:1000:500000'),
    ('denoise.icecream_crop', '', 'IceCream predict cube', 'empty = 144 (no patch pattern); 72 = faster',
     'choice:72:96:144'),
]
ADVANCED_KEYS = [a[0] for a in ADVANCED]
# also settable with --set, but shown elsewhere in the GUI (not in the Advanced card)
SET_ONLY = [('segment.input', 'raw', 'Segment on', 'raw or a denoise method',
             'choice:raw:denoised:n2n:ddw:iso:cryocare:icecream:cryocare_icecream:cryocare_iso'),
            ('denoise.destripe_first', 'false', 'Destripe before denoising', 'true | false', 'bool')]


def advanced_value(key, text):
    """(YAML value text, '' ) for --set KEY=TEXT, or (None, problem). Empty text -> 'null'."""
    spec = dict((a[0], a) for a in ADVANCED + SET_ONLY).get(key)
    if spec is None:
        return None, 'unknown setting %s (known: %s)' % (key, ', '.join(ADVANCED_KEYS + [a[0] for a in SET_ONLY]))
    kind = spec[4].split(':')
    t = str(text).strip()
    if t == '' or t.lower() == 'null':
        return 'null', ''
    if kind[0] == 'grid':
        import re
        m = re.match(r'^(\d+)x(\d+)x(\d+)$', t.lower())
        if not m or min(int(g) for g in m.groups()) < 1:
            return None, '%s: %r is not X x Y x Z (e.g. 1x1x20)' % (key, t)
        return t.lower(), ''
    if kind[0] in ('num', 'int'):
        try:
            x = float(t) if kind[0] == 'num' else int(t)
        except ValueError:
            return None, '%s: %r is not %s' % (key, t, 'a number' if kind[0] == 'num' else 'a whole number')
        if not float(kind[1]) <= x <= float(kind[2]):
            return None, '%s: %s is outside %s-%s' % (key, t, kind[1], kind[2])
        return t, ''
    if kind[0] == 'pretilt':
        if t.lower() == 'auto':
            return 'auto', ''
        try:
            x = float(t)
        except ValueError:
            return None, '%s: %r is not auto or a number of degrees' % (key, t)
        if not -45 <= x <= 45:
            return None, '%s: %s is outside -45..45 degrees' % (key, t)
        return t, ''
    if kind[0] == 'choice':
        if t.lower() not in kind[1:]:
            return None, '%s: %r is not one of %s' % (key, t, ', '.join(kind[1:]))
        return t.lower(), ''
    if kind[0] == 'bool':
        if t.lower() in ('true', 'yes', 'on', '1'):
            return 'true', ''
        if t.lower() in ('false', 'no', 'off', '0'):
            return 'false', ''
        return None, '%s: %r is not true or false' % (key, t)
    if kind[0] == 'gpus':
        try:
            g = [int(x) for x in t.replace('[', '').replace(']', '').replace(',', ' ').split()]
        except ValueError:
            return None, '%s: %r is not a list of GPU numbers (e.g. 0,1)' % (key, t)
        return '[%s]' % ', '.join(str(x) for x in g), ''
    return None, '%s: unknown kind' % key


def normalize_ma_mode(value, path='easiermode.yaml'):
    """missalignment.mode -> 'off' | 'pretrained' | 'train'. Missing = off.
    YAML reads a bare `off` as False, so False is accepted as 'off'."""
    if value is None or value is False:
        return 'off'
    v = str(value).strip().lower()
    if v not in MA_MODES:
        raise ConfigError('missalignment.mode is %r in %s; use one of: %s' % (value, path, ', '.join(MA_MODES)))
    return v


def find_config(arg, work=None):
    """Config path from --config, else <work>/easiermode.yaml, else ./easiermode.yaml."""
    if arg:
        return os.path.abspath(arg)
    if work:
        return os.path.join(os.path.abspath(work), CONFIG_NAME)
    return os.path.abspath(CONFIG_NAME)


def set_if_null(cfg_path, key, value, note):
    """Set a 2-space-indented `key:` line of easiermode.yaml to value if it is null. Returns a message."""
    import re
    with open(cfg_path) as fh:
        text = fh.read()
    m = re.search(r'^(  %s:\s*)(\S+)(.*)$' % re.escape(key), text, re.M)
    if not m:
        return '%s line not found in %s; set it by hand' % (key, cfg_path)
    if m.group(2) not in ('null', '~', "''", '""'):
        if m.group(2) == str(value):
            return '%s already %s' % (key, value)
        return '%s is %s in the config, the data say %s: NOT changed (check it)' % (key, m.group(2), value)
    text = text[:m.start()] + '%s%s     # %s' % (m.group(1), value, note) + text[m.end():]
    with open(cfg_path, 'w') as fh:
        fh.write(text)
    return 'set %s = %s in %s' % (key, value, cfg_path)
