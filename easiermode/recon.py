# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode recon - run the easymode reconstruction steps with WarpTools + AreTomo3, driven by easiermode.yaml.

easiermode runs the same WarpTools/AreTomo3 commands as easymode's warp_wrapper.reconstruct(), with the
settings easymode cannot set (gain, pre-binning, m_grid, fixed tilt axis, -DarkTol, GPU list), so no
warp_wrapper edit is needed. Steps (same order as easymode --steps, plus 2 settings files first):

  1 fs_motion_and_ctf     motion correction + CTF of every movie        (GPU, longest step)
  2 ts_import             mdoc + frame series -> tomostar
  3 ts_stack              tilt stacks (.st) for AreTomo3
  4 AreTomo3              alignment, one process per GPU                (GPU)
  5 ts_import_alignments  copy *_Imod -> alignments/, import into Warp
  6 ts_ctf                tilt-series CTF                               (GPU)
  7 ts_defocus_hand       handedness check (flip if correlation < 0)
  8 ts_reconstruct        tomograms at recon.tomo_apix                  (GPU)

Dry-run (default) prints the checks and every command. --apply runs them in the work folder, prints
the tool output live and writes it to <work>/easiermode_recon_<time>.log (easiermode status reads it).
Heavy work: on the workstation it runs directly; on the cluster it must go through Slurm (later version).
"""

import datetime
import glob
import os
import re
import shlex
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time

from .common import Log
from .link import FRAMES_DIR, MDOC_DIR, read_report
from .tools import list_gpus, resolve_env

STEP_NAMES = ['motion + CTF (fs_motion_and_ctf)', 'ts_import', 'ts_stack', 'AreTomo3 alignment',
              'import alignments', 'ts_ctf', 'handedness check', 'ts_reconstruct']
LOCK_NAME = '.easiermode_recon.lock'

RECON_DEFAULTS = {
    'bin': 1,               # WarpTools --bin: processing pixel = apix * 2**bin (1 -> 0.925 x 2 = 1.85 A)
    'tomo_apix': 10.0,      # tomogram pixel size (A)
    'tilt_cor': 1,          # AreTomo -TiltCor: 1 lamella / pretilted, 0 flat holey carbon
    'aretomo_atbin': 4,     # AreTomo -AtBin, relative to the stack pixel (4 x 1.85 = 7.4 A)
    'min_intensity': 0.3,   # ts_import --min_intensity (drop dark tilts)
    'halfmaps': True,       # odd/even half maps (needed for denoising)
    'c_grid': '2x2x1',
    'defocus_max': 8,
    'fix_axis180': True,    # rotate TS whose AreTomo axis is tilt_axis+180 back, between step 4 and 5 (easiermode axis)
    'aretomo_axis': 'fixed',  # AreTomo3 tilt axis: fixed (-TiltAxis <axis> -1), refine (-TiltAxis <axis>), search (none)
    'm_grid': '1x1x20',     # motion model: patches X x Y x time points (see MOTION_TIME_POINTS)
    'defocus_min': None,    # CTF search from (um); None = WarpTools default
    'ctf_res': None,        # frames CTF fitted up to (A); None = 2 x processing pixel
    'pretilt': 0,           # lamella pretilt: 0, 'auto' (first tilt's angle) or degrees (see pretilt_offset)
}
AXIS_MODES = ('fixed', 'refine', 'search')


# ---------------------------------------------------------------------------------------------------
# settings and commands (pure functions, tested without running anything)
# ---------------------------------------------------------------------------------------------------

# Motion model: 20 time points per movie, whatever the number of frames (20, 51, ...). At a few e/A^2 per tilt
# a finer time model cannot be fitted (too little signal per frame), and one value works for datasets that mix
# frame counts. acquisition.frames_per_tilt in the config is only information.
MOTION_TIME_POINTS = 20


def defects_value(v):
    """acquisition.defects -> path of the defect map, or None (null, none, off, auto before it ran)."""
    if v is None or str(v).strip().lower() in ('', 'none', 'null', 'off', 'false', 'auto'):
        return None
    return os.path.expanduser(str(v))


def recon_settings(cfg):
    """All values the commands need, from the config. Raises ValueError with a plain message."""
    acq = cfg.get('acquisition') or {}
    rec = dict(RECON_DEFAULTS)
    rec.update({k: v for k, v in (cfg.get('recon') or {}).items() if v is not None})
    missing = [k for k in ('apix', 'dose_per_tilt', 'tilt_axis', 'thickness') if acq.get(k) is None]
    if missing:
        raise ValueError('acquisition values not set in the config: %s' % ', '.join(missing))
    s = {
        'work': os.path.abspath(os.path.expanduser(cfg['project']['work'])),
        'apix': float(acq['apix']),
        'dose': float(acq['dose_per_tilt']),
        'axis': float(acq['tilt_axis']),
        'm_grid': _grid(rec['m_grid'], 'recon.m_grid'),     # 1x1x20 by default (see MOTION_TIME_POINTS)
        'defocus_min': rec.get('defocus_min'),
        'ctf_res': rec.get('ctf_res'),
        'pretilt': _pretilt(rec.get('pretilt')),
        'thickness': float(acq['thickness']),
        'gain': os.path.expanduser(acq['gain']) if acq.get('gain') else None,
        'gain_flags': list(acq.get('gain_flags') or []),
        'defects': defects_value(acq.get('defects')),
        'defects_auto': str(acq.get('defects')).strip().lower() == 'auto',
        'bin': int(rec['bin']),
        'tomo_apix': float(rec['tomo_apix']),
        'tilt_cor': int(rec['tilt_cor']),
        'atbin': int(rec['aretomo_atbin']),
        'min_intensity': float(rec['min_intensity']),
        'halfmaps': bool(rec['halfmaps']),
        'c_grid': _grid(rec['c_grid'], 'recon.c_grid'),
        'defocus_max': rec['defocus_max'],
        'gpus': (cfg.get('compute') or {}).get('gpus'),
        'aretomo': os.path.expanduser(str((cfg.get('envs') or {}).get('aretomo3') or '')),
        'image_size': rec.get('image_size'),
        'fix_axis180': str(rec['fix_axis180']).strip().lower() in ('true', 'yes', 'on', '1'),   # "XxY" in unbinned pixels; None = read from a movie
    }
    s['axis_mode'] = str(rec['aretomo_axis']).strip().lower()
    if s['axis_mode'] not in AXIS_MODES:
        raise ValueError('recon.aretomo_axis must be fixed, refine or search (not %s)' % rec['aretomo_axis'])
    s['proc_apix'] = round(s['apix'] * 2 ** s['bin'], 4)
    return s


def _grid(v, name):
    """'3x3x20' (also 3X3x20) -> '3x3x20'; raises ValueError otherwise."""
    t = str(v).strip().lower()
    if not re.match(r'^[1-9]\d*x[1-9]\d*x[1-9]\d*$', t):
        raise ValueError('%s must be X x Y x Z, e.g. 1x1x20 (not %s)' % (name, v))
    return t


def _pretilt(v):
    """recon.pretilt -> 'auto' or degrees (float; 0 = none). Raises ValueError."""
    if v is None or str(v).strip().lower() in ('', 'none', 'off', 'null'):
        return 0.0
    if str(v).strip().lower() == 'auto':
        return 'auto'
    try:
        x = float(v)
    except ValueError:
        raise ValueError('recon.pretilt must be 0, auto or degrees, e.g. -15 (not %s)' % v)
    if not -45 <= x <= 45:
        raise ValueError('recon.pretilt %s is outside -45..45 degrees' % v)
    return x


def first_tilt_angle(mdoc):
    """The angle of the first tilt taken (PACEtomo starts at the pretilt): the section whose frame file has the
    lowest tilt number (..._tilt_001_angle_...), else the earliest DateTime, else the first section. None if the
    mdoc cannot be read."""
    secs, cur = [], None
    try:
        with open(mdoc, errors='replace') as fh:
            for line in fh:
                line = line.strip()
                if line.startswith('[ZValue'):
                    cur = {}
                    secs.append(cur)
                elif cur is not None and '=' in line:
                    k, v = (x.strip() for x in line.split('=', 1))
                    cur[k] = v
    except OSError:
        return None
    secs = [x for x in secs if 'TiltAngle' in x]
    if not secs:
        return None

    def tilt_no(x):
        m = re.search(r'_tilt_(\d+)_angle_', x.get('SubFramePath', ''))
        return int(m.group(1)) if m else None
    if all(tilt_no(x) is not None for x in secs):
        first = min(secs, key=tilt_no)
    else:
        def when(x):
            try:
                return datetime.datetime.strptime(x.get('DateTime', ''), '%d-%b-%y  %H:%M:%S')
            except ValueError:
                return None
        first = min(secs, key=when) if all(when(x) for x in secs) else secs[0]
    try:
        return float(first['TiltAngle'].split()[0])
    except ValueError:
        return None


def pretilt_offset(s, ts):
    """Degrees added to every tilt angle of ts before AreTomo3 (= -pretilt), so the lamella lies flat: a lamella
    milled for a pretilt of -15 is flat at stage -15, i.e. its own angle is stage + 15. (offset, text)."""
    p = s.get('pretilt') or 0.0
    if p == 'auto':
        a = first_tilt_angle(os.path.join(s['work'], MDOC_DIR, ts + '.mrc.mdoc'))
        if a is None:
            return 0.0, 'pretilt auto: first tilt angle not found in the mdoc -> 0'
        a = round(a, 1)
        return (0.0 if abs(a) < 0.5 else -a), 'pretilt auto: first tilt at %s deg' % _num(a)
    return -float(p), 'pretilt %s deg' % _num(p)


def apply_pretilt(stack_dir, ts, offset):
    """Write <ts>.rawtlt = the stage angles (from ts_stack) + offset, before AreTomo3 reads it. The stage angles
    are kept in <ts>.pretilt.json, so running it again (another offset) starts from them, and a new ts_stack
    (fresh stage angles) is noticed. Returns the new angles."""
    import json
    raw = os.path.join(stack_dir, ts + '.rawtlt')
    side = os.path.join(stack_dir, ts + '.pretilt.json')
    with open(raw) as fh:
        now = [float(x.split()[0]) for x in fh if x.strip()]
    stage = now
    try:
        with open(side) as fh:
            j = json.load(fh)
        if len(j['stage']) == len(now) and all(abs(a + j['offset'] - b) < 0.006 for a, b in zip(j['stage'], now)):
            stage = j['stage']                     # this file was written here before: start from the stage angles
    except (OSError, ValueError, KeyError, TypeError):
        pass
    new = [a + offset for a in stage]
    tmp = raw + '.part'
    with open(tmp, 'w') as fh:
        fh.write(''.join('%.2f\n' % a for a in new))
    os.replace(tmp, raw)
    with open(side, 'w') as fh:
        json.dump({'stage': stage, 'offset': offset}, fh)
    return new


def _num(x):
    """3.7 -> '3.7', 8.0 -> '8', 1.8500000001 -> '1.85'."""
    return ('%.4f' % float(x)).rstrip('0').rstrip('.')


def warp_commands(s, ext='.tif'):
    """Dict of WarpTools command lines (run in the work folder)."""
    gain = ''
    if s['gain']:
        gain = ' --gain_path %s' % shlex.quote(s['gain']) + ''.join(' ' + f for f in s['gain_flags'])
    if s.get('defects'):
        gain += ' --defects_path %s' % shlex.quote(s['defects'])
    common = '--angpix %s --bin %d --exposure %s%s' % (_num(s['apix']), s['bin'], _num(s['dose']), gain)
    # WarpTools tomogram X x Y is the movie's height x width (as easymode passes it: rows x cols). With width x height
    # the K3 tomograms were cropped by ~30% along the tilt axis and had empty bands at both sides (seen 2026-12-15).
    y, x = s['image_size']
    z = int(s['thickness'] // s['apix'])
    dev = ''
    if s['gpus']:
        dev = ' --device_list %s' % ' '.join(str(g) for g in s['gpus'])
    half = ' --out_average_halves' if s['halfmaps'] else ''
    c = {}
    c['settings_fs'] = ('WarpTools create_settings --folder_data %s --folder_processing warp_frameseries '
                        '--output warp_frameseries.settings --extension "*%s" %s'
                        % (FRAMES_DIR, ext, common))
    c['settings_ts'] = ('WarpTools create_settings --folder_data tomostar --folder_processing warp_tiltseries '
                        '--output warp_tiltseries.settings --extension "*.tomostar" %s --tomo_dimensions %dx%dx%d'
                        % (common, x, y, z))
    dmin = ' --c_defocus_min %s' % _num(s['defocus_min']) if s.get('defocus_min') not in (None, '') else ''
    res = s['ctf_res'] if s.get('ctf_res') not in (None, '') else 2 * s['proc_apix']
    c[1] = ('WarpTools fs_motion_and_ctf --settings warp_frameseries.settings --m_grid %s --c_grid %s%s '
            '--c_defocus_max %s --c_use_sum --out_averages%s --perdevice 1 --c_range_max %s%s'
            % (s['m_grid'], s['c_grid'], dmin, _num(s['defocus_max']), half, _num(res), dev))
    c[2] = ('WarpTools ts_import --mdocs %s --frameseries warp_frameseries --tilt_exposure %s --min_intensity %s '
            '--dont_invert --output tomostar --override_axis %s'
            % (MDOC_DIR, _num(s['dose']), _num(s['min_intensity']), _num(s['axis'])))
    c[3] = 'WarpTools ts_stack --settings warp_tiltseries.settings --perdevice 1%s' % dev
    c[5] = ('WarpTools ts_import_alignments --settings warp_tiltseries.settings --alignments warp_tiltseries/alignments '
            '--alignment_angpix {stack_apix}')
    c[6] = ('WarpTools ts_ctf --settings warp_tiltseries.settings --range_high %s --defocus_max %s --perdevice 1%s'
            % (_num(max(5.0, 2.1 * s['proc_apix'])), _num(s['defocus_max']), dev))
    c['hand_check'] = 'WarpTools ts_defocus_hand --settings warp_tiltseries.settings --check'
    c['hand_flip'] = 'WarpTools ts_defocus_hand --settings warp_tiltseries.settings --set_flip'
    c[8] = ('WarpTools ts_reconstruct --settings warp_tiltseries.settings --angpix %s --dont_invert%s --perdevice 1%s'
            % (_num(s['tomo_apix']), ' --halfmap_frames' if s['halfmaps'] else '', dev))
    return c


def tilt_axis_flag(s, mode=None):
    """AreTomo3 -TiltAxis for recon.aretomo_axis: fixed '-TiltAxis <axis> -1' (not refined), refine
    '-TiltAxis <axis>' (refined in a small range), search '' (AreTomo3 searches the full range)."""
    mode = mode or s.get('axis_mode', 'fixed')
    if mode == 'search':
        return ''
    return ' -TiltAxis %s%s' % (_num(s['axis']), ' -1' if mode == 'fixed' else '')


def describe_axis(s):
    return {'fixed': 'fixed, AreTomo%s' % tilt_axis_flag(s),
            'refine': 'refined by AreTomo3 around it,%s' % tilt_axis_flag(s),
            'search': 'searched by AreTomo3 in the full range, no -TiltAxis'}[s.get('axis_mode', 'fixed')]


def aretomo_command(s, ts_dir, gpu, mode=None):
    """AreTomo3 for one tilt-series folder (relative to the work folder), as easymode, plus the tilt axis
    (recon.aretomo_axis, see tilt_axis_flag) and -DarkTol 0.01 (keep dark tilts)."""
    return ('%s -InPrefix %s/ -InSuffix .st -OutDir %s/ -CorrCTF 0 -TiltCor %d -Cmd 1 -Serial 1 -VolZ 0 '
            '-AtBin %d -AlignZ 0 -SplitSum 0 -OutImod 1 -Gpu %s%s -DarkTol 0.01'
            % (shlex.quote(s['aretomo']), shlex.quote(ts_dir), shlex.quote(ts_dir), s['tilt_cor'], s['atbin'], gpu,
               tilt_axis_flag(s, mode)))


def parse_steps(text):
    text = (text or '').strip()
    if len(text) != 8 or set(text) - {'0', '1'}:
        raise ValueError('--steps must be 8 characters of 0/1, e.g. 11111111 (all) or 00011111 (from AreTomo3)')
    return [i + 1 for i, ch in enumerate(text) if ch == '1']


def parse_hand(output):
    """'Average correlation: 0.123' in ts_defocus_hand --check output -> float, or None."""
    m = re.findall(r'Average correlation:\s*(-?[0-9.eE+-]+)', output or '')
    try:
        return float(m[-1]) if m else None
    except ValueError:
        return None


def read_aln_rot(path):
    """Median ROT (tilt-axis angle) from an AreTomo .aln file, or None. Data lines: SEC ROT GMAG TX TY ..."""
    rots = []
    try:
        with open(path) as fh:
            for line in fh:
                if line.startswith('#'):
                    if 'Local Alignment' in line:
                        break
                    continue
                parts = line.split()
                if len(parts) >= 10:
                    try:
                        rots.append(float(parts[1]))
                    except ValueError:
                        pass
    except OSError:
        return None
    return statistics.median(rots) if rots else None


def axis_groups(rots, axis):
    """Split TS by whether their AreTomo axis is near `axis` or near axis+180 (the 180-degree split)."""
    near, flipped = [], []
    for ts, r in rots.items():
        d = (r - axis + 180.0) % 360.0 - 180.0
        (near if abs(d) <= 90 else flipped).append(ts)
    return sorted(near), sorted(flipped)


# ---------------------------------------------------------------------------------------------------
# running
# ---------------------------------------------------------------------------------------------------

def conda_sh_for(env_dir):
    """conda.sh to activate an env: <base>/etc/profile.d/conda.sh for an env at <base>/envs/<name> (or the base env
    itself); else the conda that runs easiermode (envs made with `conda create -p`, e.g. by install_tools.sh, have
    no base of their own; any conda can activate an env by its path)."""
    import sys
    own = [os.path.dirname(os.path.dirname(sys.prefix)), sys.prefix]
    if os.environ.get('CONDA_EXE'):
        own.append(os.path.dirname(os.path.dirname(os.environ['CONDA_EXE'])))
    for base in [os.path.dirname(os.path.dirname(env_dir)), env_dir] + own:
        p = os.path.join(base, 'etc', 'profile.d', 'conda.sh')
        if os.path.isfile(p):
            return p
    return None


_LIVE = set()                     # running child processes (each in its own process group)
_LIVE_LOCK = threading.Lock()
_STOPPING = threading.Event()     # set when easiermode is being stopped: no new commands start


def kill_children(wait=20):
    """Stop every running child command (WarpTools, AreTomo3, easymode, ...) and its subprocesses: SIGTERM,
    then SIGKILL after `wait` s. Called when easiermode itself is stopped (Ctrl+C, scancel, time limit), so no
    tool keeps a GPU busy after easiermode is gone."""
    import signal
    _STOPPING.set()
    with _LIVE_LOCK:
        procs = list(_LIVE)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for p in procs:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, sig)
                except OSError:
                    pass
        t_end = time.time() + wait
        while sig == signal.SIGTERM and time.time() < t_end and any(p.poll() is None for p in procs):
            time.sleep(0.5)


class Runner:
    """Runs shell commands in the work folder, shows their output live and copies it to the log file."""

    def __init__(self, work, log_path, envs, conda_sh):
        self.work = work
        self.log_path = log_path
        # first env activated, the others stacked on top (easymode needs WarpTools from the warp env)
        self.prefix = 'source %s && conda activate %s && ' % (shlex.quote(conda_sh), shlex.quote(envs[0]))
        for e in envs[1:]:
            self.prefix += 'conda activate --stack %s && ' % shlex.quote(e)
        self.lock = threading.Lock()
        self.env = None                 # optional environment for the shell (e.g. warp removed from PATH)
        self.fh = open(log_path, 'a', buffering=1, encoding='utf-8', errors='replace')

    def say(self, msg=''):
        with self.lock:
            print(msg, flush=True)
            self.fh.write(msg + '\n')

    def run(self, cmd, warp=True, capture=False, tag=''):
        """Run one command. Returns (exit code, captured text if capture)."""
        if _STOPPING.is_set():
            return 130, ''
        full = (self.prefix if warp else '') + 'cd %s && %s' % (shlex.quote(self.work), cmd)
        self.say('%s$ %s' % (tag, cmd))
        t0 = time.time()
        env = dict(self.env if self.env is not None else os.environ)
        env['PYTHONNOUSERSITE'] = '1'        # tools never pick up packages from ~/.local (pip install --user)
        env['PYTHONIOENCODING'] = 'utf-8'    # progress bars (tqdm's blocks) stay characters, not \u2588 escapes,
                                              # also where the locale is not UTF-8
        env.pop('PYTHONPATH', None)
        p = subprocess.Popen(['bash', '-c', full], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                             start_new_session=True)     # own process group: stopped as a whole by kill_children
        with _LIVE_LOCK:
            _LIVE.add(p)
        chunks = []
        try:
            while True:
                data = p.stdout.read1(65536) if hasattr(p.stdout, 'read1') else p.stdout.read(4096)
                if not data:
                    break
                text = data.decode('utf-8', errors='replace')
                if capture:
                    chunks.append(text)
                with self.lock:
                    if not tag:            # parallel AreTomo processes: log only, keeps the terminal readable
                        sys.stdout.write(text)
                        sys.stdout.flush()
                    self.fh.write(text)
            code = p.wait()
        except BaseException:
            kill_children()
            raise
        finally:
            with _LIVE_LOCK:
                _LIVE.discard(p)
        self.say('%s(exit %d after %.1f min)' % (tag, code, (time.time() - t0) / 60))
        return code, ''.join(chunks)

    def close(self):
        self.fh.close()


def _image_size(work, ext):
    """(X, Y) of the first movie, from its header (tifffile / mrcfile, header only)."""
    files = sorted(glob.glob(os.path.join(work, FRAMES_DIR, '*' + ext)))
    if not files:
        return None
    try:
        if ext in ('.tif', '.tiff'):
            import tifffile
            with tifffile.TiffFile(files[0]) as t:
                y, x = t.pages[0].shape[:2]
        else:
            import mrcfile
            with mrcfile.open(files[0], header_only=True, permissive=True) as m:
                x, y = int(m.header.nx), int(m.header.ny)
    except Exception:
        return None
    return int(x), int(y)


VOLUME_RE = re.compile(r'VolumeDimensionsAngstrom="\s*([-0-9.eE+]+)\s*,\s*([-0-9.eE+]+)')


def _volume_swapped(work, image_size, apix):
    """True if a tilt-series XML holds the volume X x Y as movie width x height (the old, cropped size)."""
    w, h = image_size or (0, 0)
    if not w or not h or w == h:
        return False
    for xml in sorted(glob.glob(os.path.join(work, 'warp_tiltseries', '*.xml')))[:1]:
        try:
            with open(xml, 'r', errors='replace') as fh:
                m = VOLUME_RE.search(fh.read(20000))
        except OSError:
            return False
        if m:
            x, y = float(m.group(1)), float(m.group(2))
            return abs(x - w * apix) < 0.01 * w * apix and abs(y - h * apix) < 0.01 * h * apix
    return False


def _frame_ext(work):
    names = os.listdir(os.path.join(work, FRAMES_DIR))
    for ext in ('.tif', '.tiff', '.eer', '.mrc'):
        if any(n.endswith(ext) for n in names):
            return ext
    return None


def _stack_dirs(work):
    """Tilt-stack folders of the tilt series in mdoc_clean/. A folder whose mdoc is gone (link set it aside, e.g. a
    series with too few tilts that an older link still took) is left over from an earlier run: not counted."""
    root = os.path.join(work, 'warp_tiltseries', 'tiltstack')
    try:
        dirs = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
    except OSError:
        return []
    linked = set(ts_names(work))
    return [d for d in dirs if d in linked] if linked else dirs


def _has(path_dir, suffix):
    try:
        return any(n.endswith(suffix) for n in os.listdir(path_dir))
    except OSError:
        return False


def _stack_apix(work, ts):
    import mrcfile
    st = os.path.join(work, 'warp_tiltseries', 'tiltstack', ts, ts + '.st')
    try:
        with mrcfile.open(st, header_only=True, permissive=True) as m:
            return round(float(m.voxel_size.x), 4)
    except Exception:
        return None


def ts_names(work):
    """Tilt-series names from mdoc_clean/ (TS_1.mrc.mdoc -> TS_1)."""
    out = []
    for n in sorted(os.listdir(os.path.join(work, MDOC_DIR))) if os.path.isdir(os.path.join(work, MDOC_DIR)) else []:
        if n.endswith('.mdoc'):
            base = n[:-5]
            for e in ('.mrc', '.st', '.tif', '.tiff', '.eer'):
                if base.endswith(e):
                    base = base[:-len(e)]
            out.append(base)
    return out


FINISHED_RE = re.compile(r'Finished: (\d+) processed, (\d+) failed')
PROGRESS_FAILED_RE = re.compile(r'(\d+)/(\d+), (\d+) failed')


def few_failed(out, limit=0.1):
    """WarpTools exits with 1 when any item failed, even 2 of 3977 movies ('Finished: 3975 processed, 2 failed').
    Returns (processed, failed) when some, but at most `limit` of all items failed; else None."""
    m = FINISHED_RE.findall(out or '')
    if m:
        ok, bad = int(m[-1][0]), int(m[-1][1])
    else:  # ts_import_alignments etc. print only the progress counter: '110/110, 3 failed, 00:00 remaining'
        m = PROGRESS_FAILED_RE.findall(out or '')
        if not m or m[-1][0] != m[-1][1]:
            return None
        bad = int(m[-1][2])
        ok = int(m[-1][1]) - bad
    if ok > 0 and 0 < bad <= limit * (ok + bad):
        return ok, bad
    return None


def no_aln(work):
    """Tilt series without an AreTomo3 .aln (AreTomo3 failed or skipped them)."""
    return [t for t in ts_names(work)
            if not os.path.isfile(os.path.join(work, 'warp_tiltseries', 'tiltstack', t, t + '.aln'))]


LEFT_OUT_DIR = 'tomostar_left_out'
AUTO_FAILED_MAX = 0.1   # easiermode run: leave out at most this share of failed tilt series by itself


def leave_out_unaligned(work, say):
    """--allow-failed: move tomostar/<ts>.tomostar of TS without an AreTomo3 .aln to tomostar_left_out/, so the
    WarpTools steps after the import no longer see them. 'Unselected' is not enough: ts_defocus_hand still reads
    them and crashes on their NaN defocus. Move the files back to tomostar/ to use those TS again."""
    moved = []
    for t in no_aln(work):
        src = os.path.join(work, 'tomostar', t + '.tomostar')
        if os.path.isfile(src):
            os.makedirs(os.path.join(work, LEFT_OUT_DIR), exist_ok=True)
            shutil.move(src, os.path.join(work, LEFT_OUT_DIR, t + '.tomostar'))
            moved.append(t)
    if moved:
        say('--allow-failed: moved %d .tomostar without an AreTomo3 alignment to %s/ (WarpTools no longer sees '
            'them; move them back to tomostar/ to use them again): %s' % (len(moved), LEFT_OUT_DIR, ', '.join(moved)))
    return moved


def check_outputs(work, steps, ext, skip_ts=()):
    """Files each requested step must leave behind. Returns a list of problems (empty: all there).
    easymode and WarpTools can end with exit code 0 and no error message without having done anything (a wrong
    path, a crash before the first item), so the files are the proof."""
    on = lambda i: len(steps) >= i and steps[i - 1] == '1'
    left = set(n[:-9] for n in os.listdir(os.path.join(work, LEFT_OUT_DIR))) \
        if os.path.isdir(os.path.join(work, LEFT_OUT_DIR)) else set()
    ts = [t for t in ts_names(work) if t not in skip_ts and t not in left]
    probs = []
    if not ts:
        return ['no tilt series (*.mdoc) in %s' % os.path.join(work, MDOC_DIR)]

    def need(step, what, paths):
        miss = [p for p in paths if not glob.glob(os.path.join(work, p))]
        if miss:
            probs.append('step %d (%s): %d of %d %s missing, e.g. %s'
                         % (step, STEP_NAMES[step - 1], len(miss), len(paths), what, miss[0]))
    if on(1):
        frames = os.path.join(work, FRAMES_DIR)
        movies = sorted(n[:-len(ext)] for n in os.listdir(frames) if n.endswith(ext)) if os.path.isdir(frames) else []
        miss = [m for m in movies if not os.path.isfile(os.path.join(work, 'warp_frameseries', m + '.xml'))]
        if not movies:
            probs.append('step 1: no %s movies in %s' % (ext, frames))
        elif len(miss) > 0.1 * len(movies):     # a few bad tilts are harmless ('Failed to process')
            probs.append('step 1 (%s): %d of %d movies were not motion-corrected (no warp_frameseries/<movie>.xml), '
                         'e.g. %s' % (STEP_NAMES[0], len(miss), len(movies), miss[0]))
    if on(2):
        # ts_import writes only tomostar/<ts>.tomostar; warp_tiltseries/<ts>.xml appears with ts_stack (step 3)
        need(2, 'imported tilt series', ['tomostar/%s.tomostar' % t for t in ts])
    if on(3):
        need(3, 'tilt-series XMLs', ['warp_tiltseries/%s.xml' % t for t in ts])
        need(3, 'tilt stacks', ['warp_tiltseries/tiltstack/%s/%s.st' % (t, t) for t in ts])
    if on(4):
        need(4, 'AreTomo3 alignments', ['warp_tiltseries/tiltstack/%s/%s.aln' % (t, t) for t in ts])
        probs += [p for t in ts for p in check_aln(work, t)]
    if on(5):
        probs += [p for t in ts for p in check_import(work, t)]
    if on(8):
        need(8, 'tomograms', ['warp_tiltseries/reconstruction/%s_*Apx.mrc' % t for t in ts])
    return probs


def read_aln(path):
    """AreTomo .aln -> list of (rot, tx, ty, tilt) for the global alignment rows."""
    rows = []
    with open(path) as fh:
        for line in fh:
            if line.startswith('#'):
                if rows and 'Local Alignment' in line:
                    break
                continue
            v = line.split()
            if len(v) >= 10:
                rows.append((float(v[1]), float(v[3]), float(v[4]), float(v[9])))
    return rows


def check_aln(work, ts):
    """Did AreTomo3 really align this tilt series (now, not in an earlier run)?"""
    d = os.path.join(work, 'warp_tiltseries', 'tiltstack', ts)
    aln, st = os.path.join(d, ts + '.aln'), os.path.join(d, ts + '.st')
    if not os.path.isfile(aln):
        return []                               # reported as missing already
    out = []
    if os.path.isfile(st) and os.path.getmtime(aln) < os.path.getmtime(st):
        out.append('step 4: %s.aln is older than its tilt stack %s.st: an alignment from an earlier run, '
                   'not of this stack' % (ts, ts))
    try:
        rows = read_aln(aln)
    except (OSError, ValueError, IndexError):
        rows = []
    if len(rows) < 5:
        out.append('step 4: %s.aln has %d tilt rows (unreadable or almost empty)' % (ts, len(rows)))
    elif max(max(abs(r[1]), abs(r[2])) for r in rows) < 0.01:
        out.append('step 4: %s.aln has zero shifts for every tilt: AreTomo3 did not align it' % ts)
    return out


def _xml_values(text, tag):
    m = re.search(r'<%s>(.*?)</%s>' % (tag, tag), text, re.S)
    return [float(x) for x in m.group(1).split()] if m else []


def check_import(work, ts):
    """Did step 5 really put the AreTomo3 alignment into warp_tiltseries/<ts>.xml? Per tilt, the XML axis
    angle must equal the .aln rotation and the XML offsets must equal the .aln shifts x stack pixel size."""
    xml = os.path.join(work, 'warp_tiltseries', ts + '.xml')
    aln = os.path.join(work, 'warp_tiltseries', 'tiltstack', ts, ts + '.aln')
    if not (os.path.isfile(xml) and os.path.isfile(aln)):
        return ['step 5: %s: %s missing' % (ts, 'tilt-series XML' if not os.path.isfile(xml) else '.aln')]
    try:
        text = open(xml).read()
        rows = read_aln(aln)
    except (OSError, ValueError, IndexError) as e:
        return ['step 5: %s: cannot read the XML or .aln (%s)' % (ts, e)]
    ang, rot = _xml_values(text, 'Angles'), _xml_values(text, 'AxisAngle')
    ox, oy = _xml_values(text, 'AxisOffsetX'), _xml_values(text, 'AxisOffsetY')
    apix = _stack_apix(work, ts)
    if not rows or not ang or len({len(ang), len(rot), len(ox), len(oy)}) != 1 or not apix:
        return ['step 5: %s: the XML has no per-tilt alignment values (Angles/AxisAngle/AxisOffsetX/Y)' % ts]
    bad = 0
    for r_rot, tx, ty, tilt in rows:
        i = min(range(len(ang)), key=lambda k: abs(ang[k] - tilt))
        if abs(ang[i] - tilt) > 0.5:
            continue                            # tilt not in the XML (excluded)
        if (abs(rot[i] - r_rot) > 0.1 or abs(ox[i] - tx * apix) > max(2.0, apix)
                or abs(oy[i] - ty * apix) > max(2.0, apix)):
            bad += 1
    if bad:
        return ['step 5: %s: %d of %d tilts in the XML do not hold the AreTomo3 alignment (axis angle / shifts '
                'differ from the .aln): the import did not happen' % (ts, bad, len(rows))]
    return []


def say_outputs(say, probs):
    if not probs:
        say('output check: every requested step left its files')
        return 0
    say('ERROR: output check failed - a step ended without its result (the tool may have printed no error):')
    for p in probs:
        say('    ' + p)
    say('    Read the log around that step. Typical causes: a wrong path, a tool that could not start, no GPU.')
    return 1


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def read_lock(work):
    """(pid, host, start time, log) of a running recon, or None."""
    try:
        with open(os.path.join(work, LOCK_NAME)) as fh:
            parts = fh.read().split('\n')
        return int(parts[0]), parts[1], parts[2], parts[3]
    except (OSError, ValueError, IndexError):
        return None


def run_aretomo(s, runner, gpus, force=False):
    """Step 4. One worker thread per GPU takes the next unaligned TS. Returns (n_ok, failed list)."""
    todo = [ts for ts in _stack_dirs(s['work'])
            if force or not _has(os.path.join(s['work'], 'warp_tiltseries', 'tiltstack', ts), '.aln')]
    n_total = len(todo)
    runner.say('AreTomo3: %d tilt series to align on GPU(s) %s (already aligned TS are skipped; '
               'per-TS output goes to the log file only)' % (n_total, ', '.join(str(g) for g in gpus)))
    queue = list(todo)
    failed, done = [], []
    qlock = threading.Lock()
    t0 = time.time()

    def worker(gpu):
        while True:
            with qlock:
                if not queue:
                    return
                ts = queue.pop(0)
            d = os.path.join('warp_tiltseries', 'tiltstack', ts)
            if s.get('pretilt'):
                try:
                    off, why = pretilt_offset(s, ts)
                    apply_pretilt(os.path.join(s['work'], d), ts, off)
                    runner.say('[%s] %s -> tilt angles %+.1f deg before AreTomo3' % (ts, why, off))
                except (OSError, ValueError) as e:
                    runner.say('[%s] pretilt not applied: %s' % (ts, e))
            code, _ = runner.run(aretomo_command(s, d, gpu), warp=False, tag='[GPU %s %s] ' % (gpu, ts))
            ok = code == 0 and _has(os.path.join(s['work'], d), '.aln')
            with qlock:
                (done if ok else failed).append(ts)
                n = len(done) + len(failed)
                left = (time.time() - t0) / n * (n_total - n)
            if ok:
                runner.say('AreTomo3 done for %s (%d/%d, about %.0f min left)' % (ts, n, n_total, left / 60))
            else:
                runner.say('AreTomo failed for %s (exit %d) - see the log above this line' % (ts, code))

    threads = [threading.Thread(target=worker, args=(g,)) for g in gpus]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return len(done), failed


def report_axes(s, runner):
    rots = {}
    for ts in _stack_dirs(s['work']):
        d = os.path.join(s['work'], 'warp_tiltseries', 'tiltstack', ts)
        r = read_aln_rot(os.path.join(d, ts + '.aln'))
        if r is not None:
            rots[ts] = r
    if not rots:
        return
    near, flipped = axis_groups(rots, s['axis'])
    runner.say('AreTomo3 tilt axis (median ROT per TS): %s' % ', '.join('%s %.1f' % kv for kv in sorted(rots.items())))
    runner.say('    near %s: %d TS;  near %s+180: %d TS' % (_num(s['axis']), len(near), _num(s['axis']), len(flipped)))
    if flipped:
        runner.say('    WARNING: 180-degree axis split: %s. These tomograms will be mirrored; '
                   'check with axis_check / fix_axis180 before trusting the handedness.' % ', '.join(flipped))


def easymode_command(s, ext, steps, force_align=False):
    """`easymode reconstruct` with the values from the config. No --shape (decided 2026-12-04): easymode reads
    the movie shape itself (rows x columns), as in the runs on the cluster nodes."""
    cmd = ('easymode reconstruct --frames %s --mdocs %s --apix %s --axis %s --dose %s --extension %s '
           '--tomo_apix %s --thickness %s --steps %s'
           % (FRAMES_DIR, MDOC_DIR, _num(s['apix']), _num(s['axis']), _num(s['dose']), ext,
              _num(s['tomo_apix']), _num(s['thickness']), steps))
    if not s['halfmaps']:
        cmd += ' --no_halfmaps'
    if force_align:
        cmd += ' --force_align'
    return cmd


def run_recon(cfg, apply=False, steps='11111111', force_align=False, allow_failed=False, engine='easiermode',
              denoise=None, segment=None, gpu_check=True):
    """denoise/segment: True/False from the command line, None = use the config (see post.py).
    gpu_check=False: checking a run that will happen in a batch job (no GPU on this machine is fine)."""
    from . import missalign, post, progress
    log = Log()
    if apply and str((cfg.get('acquisition') or {}).get('defects')).strip().lower() == 'auto':
        try:
            first_step = 1 in parse_steps(steps)
        except ValueError:
            first_step = False
        if first_step:
            from .defects import auto_defects
            auto_defects(cfg)          # writes the map (or 'none') into the config and into cfg
    try:
        s = recon_settings(cfg)
    except ValueError as e:
        log('ERROR: %s' % e)
        return 2
    work = s['work']
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    log_path = os.path.join(work, 'easiermode_recon_%s.log' % stamp)
    log.header('recon', 'APPLY' if apply else 'DRY-RUN', config=cfg.get('_path', '?'), work=work, steps=steps,
               engine=engine,
               log=log_path if apply else '(dry-run: no log file)')
    try:
        todo = parse_steps(steps)
        m = missalign.ma_settings(cfg)
    except ValueError as e:
        log('ERROR: %s' % e)
        return 2
    ma_on = missalign.active(m, todo)

    def say(msg=''):
        print(msg, flush=True)
        with open(log_path, 'a', encoding='utf-8', errors='replace') as fh:
            fh.write(msg + '\n')

    def ma_runner(env):
        r = Runner(work, log_path, [env], conda_sh_for(env))
        r.env = post.clean_env([resolve_env((cfg.get('envs') or {}).get(k)) for k in ('warp', 'easymode')])
        return r

    # ---- checks -------------------------------------------------------------------------------
    problems, warnings = [], []
    rows = read_report(work)
    if rows is None:
        problems.append('no easiermode_link_report.csv in the work folder: run easiermode link --apply first')
        n_ts = 0
    else:
        n_ts = sum(1 for r in rows if r['status'] != 'SKIPPED')
    ext = _frame_ext(work) if os.path.isdir(os.path.join(work, FRAMES_DIR)) else None
    if not ext:
        problems.append('no movies found in %s' % os.path.join(work, FRAMES_DIR))
        ext = '.tif'
    if s['image_size']:
        s['image_size'] = tuple(int(v) for v in str(s['image_size']).lower().split('x'))
    else:
        s['image_size'] = _image_size(work, ext)
        if not s['image_size']:
            problems.append('could not read the movie size; set recon.image_size: "XxY" in the config')
            s['image_size'] = (0, 0)
    if _volume_swapped(work, s['image_size'], s['apix']) and 2 not in todo and any(i >= 5 for i in todo):
        problems.append('the tilt series were imported with the tomogram X and Y swapped (easiermode engine before '
                        '2026-12-15): their tomograms are cropped by ~30%%. Import again from step 2 (motion correction '
                        'is kept): easiermode recon --config %s --engine easiermode --steps 01111111 --force-align '
                        '--apply' % cfg.get('_path', '<easiermode.yaml>'))
    if s['gain'] and not os.path.isfile(s['gain']):
        problems.append('acquisition.gain file not found: %s' % s['gain'])
    if not s['gain'] and (cfg.get('acquisition') or {}).get('gain_ref'):
        problems.append('acquisition.gain_ref is set (%s) but acquisition.gain is null: motion correction would run '
                        'WITHOUT the gain. Run: easiermode gain --config %s --apply'
                        % (cfg['acquisition']['gain_ref'], cfg.get('_path', '<easiermode.yaml>')))
    elif not s['gain']:
        warnings.append('no gain reference (acquisition.gain: null). Fine for gain-corrected movies only.')
    if s.get('defects') and not os.path.isfile(s['defects']):
        problems.append('acquisition.defects file not found: %s' % s['defects'])
    envs = cfg.get('envs') or {}
    warp_env = resolve_env(envs.get('warp'))
    conda_sh = conda_sh_for(warp_env) if warp_env else None
    if not warp_env:
        problems.append('warp env not found: %s' % envs.get('warp'))
    elif not os.path.isfile(os.path.join(warp_env, 'bin', 'WarpTools')):
        problems.append('WarpTools not found in %s/bin' % warp_env)
    if warp_env and not conda_sh:
        problems.append('conda.sh not found for env %s' % warp_env)
    if 4 in todo and not (os.path.isfile(s['aretomo']) and os.access(s['aretomo'], os.X_OK)):
        problems.append('AreTomo3 not found or not executable: %s' % s['aretomo'])
    gpu_lines = list_gpus() or []
    gpus = s['gpus'] if s['gpus'] else list(range(len(gpu_lines)))
    if not gpus and gpu_check:
        problems.append('no GPU found (nvidia-smi -L)')
    lock = read_lock(work)
    if lock and _pid_alive(lock[0]) and lock[1] == socket.gethostname():
        problems.append('another easiermode recon is running in this folder (pid %d, started %s, log %s)'
                        % (lock[0], lock[2], lock[3]))
    stale = [d for d in _stack_dirs(work) if os.path.exists(os.path.join(work, 'warp_tiltseries', 'tiltstack', d, '.lock'))]
    if stale:
        warnings.append('%d easymode .lock files in tiltstack/ (ignored by easiermode; harmless)' % len(stale))
    free_tb = shutil.disk_usage(work).free / 1e12 if os.path.isdir(work) else 0
    em_env = None
    if engine == 'easymode':
        from .wrapper import wrapper_state
        em_env, wpath, patched = wrapper_state(cfg)
        if not em_env:
            problems.append('easymode env not found: %s' % envs.get('easymode'))
        elif not patched:
            problems.append('warp_wrapper.py is not patched (%s); run: easiermode wrapper --config %s --apply'
                            % (wpath, cfg.get('_path', '<easiermode.yaml>')))
        try:
            from .tools import read_easymode_settings
            em_set = read_easymode_settings() or {}
            if os.path.realpath(os.path.expanduser(str(em_set.get('ARETOMO3_PATH', '')))) != os.path.realpath(s['aretomo']):
                warnings.append('easymode uses AreTomo3 %s (from ~/easymode/settings.txt), not envs.aretomo3 %s'
                                % (em_set.get('ARETOMO3_PATH'), s['aretomo']))
        except Exception:
            pass

    c = warp_commands(s, ext)
    log('')
    log('Settings')
    log('    movies        : %s/*%s, %s x %s px, %d tilt series; motion model %s, CTF model %s' % (
        FRAMES_DIR, ext, s['image_size'][0], s['image_size'][1], n_ts, s['m_grid'], s['c_grid']))
    if s.get('pretilt'):
        log('    pretilt       : %s (tilt angles shifted by -pretilt before AreTomo3: the lamella lies flat)'
            % ('auto, the first tilt angle of each tilt series (PACEtomo)' if s['pretilt'] == 'auto'
               else '%s deg' % _num(s['pretilt'])))
    log('    pixel         : %s A raw -> %s A processing (--bin %d) -> tomograms %s A' % (
        _num(s['apix']), _num(s['proc_apix']), s['bin'], _num(s['tomo_apix'])))
    log('    dose per tilt : %s e/A^2     tilt axis: %s (%s; recon.aretomo_axis)' % (
        _num(s['dose']), _num(s['axis']), describe_axis(s)))
    log('    gain          : %s %s' % (s['gain'], ' '.join(s['gain_flags']) or '(no flip/transpose)'))
    log('    defects       : %s' % (s.get('defects') or ('auto: hot/dead camera pixels are found from the movies when '
                                                         'step 1 starts' if s['defects_auto'] and 1 in todo else
                                                         'none (hot camera pixels are not removed)')))
    log('    GPUs          : %s     free disk in work folder: %.1f TB' % (gpus, free_tb))
    log('    envs          : WarpTools from %s; AreTomo3 %s' % (warp_env, s['aretomo']))

    log('')
    if engine == 'easymode':
        import json
        from .wrapper import JSON_NAME, easymode_json
        ej = easymode_json(s)
        if s['axis_mode'] == 'search':
            problems.append('recon.aretomo_axis: search works only with the easiermode engine (easymode always '
                            'gives AreTomo3 a tilt axis); use refine, or the default engine')
        if s.get('pretilt') or s.get('defocus_min') not in (None, '') or s['c_grid'] != '2x2x1':
            problems.append('recon.pretilt, recon.defocus_min and recon.c_grid work only with the easiermode engine '
                            '(easymode runs those steps its own way); use the default engine')
        log('Command (run in %s, envs %s + %s):' % (work, envs.get('easymode'), envs.get('warp')))
        log('    ' + easymode_command(s, ext, steps, force_align))
        if s['fix_axis180'] and 4 in todo and any(i > 4 for i in todo):
            log('    run in parts: up to step 4, then the tilt-axis check (TS at tilt_axis+180 are rotated back, '
                'originals backed up; recon.fix_axis180), then the remaining steps')
        log('')
        log('Values for the patched warp_wrapper (%s, written to the work folder with --apply):' % JSON_NAME)
        for k, v in ej.items():
            log('    %-17s %s' % (k, v))
        log('')
        log('MissAlignment (missalignment.mode in easiermode.yaml):')
        problems += missalign.describe(m, todo, log, gpus)
        log('')
        pp, pprob, pwarn = post.plan(cfg, log, denoise, segment, after_recon=True, gpu_check=gpu_check)
        problems += pprob
        warnings += pwarn
        log('')
        for w in warnings:
            log('WARNING: %s' % w)
        for p in problems:
            log('ERROR: %s' % p)
        if problems:
            log('RESULT: problems found. Nothing was run.')
            return 1
        if not apply:
            log('RESULT: dry-run. Nothing was run. Now you can run the same command with --apply to start.')
            return 0
        with open(os.path.join(work, JSON_NAME), 'w') as fh:
            json.dump(ej, fh, indent=2)
        if 1 in todo:
            set_aside_averages(work, s.get('defects'), stamp, log)
        em_envs = [em_env, warp_env]
        first = [log]
        progress.catch_sigterm()
        progress.record(work, 'START', 'recon', 'steps=%s engine=easymode %s log=%s'
                        % (steps, progress.where(), os.path.basename(log_path)))

        def em(st, fa):
            lg = first.pop() if first else Log()
            return progress.phase(work, 'steps', lambda: _run_easymode(s, cfg, ext, st, fa, lg, log_path, stamp,
                                                                       em_envs, conda_sh), st)

        rc = 0
        rest = steps
        if s['fix_axis180'] and 4 in todo and any(i > 4 for i in todo):
            # stop after AreTomo3, fix the 180-degree flips, then import
            rc = em(steps[:4] + '0000', force_align)
            if rc == 0:
                from .axis import auto_fix
                rc = progress.phase(work, 'axis', lambda: auto_fix(
                    work, s['axis'], 2.0, datetime.datetime.now().strftime('%Y%m%d_%H%M%S'), say) or 0)
            rest = '0000' + steps[4:]
            force_align = False
        if rc == 0 and not ma_on:
            rc = em(rest, force_align)
        elif rc == 0:
            s_a, s_b = missalign.split_steps(rest)
            rc = em(s_a, force_align) if '1' in s_a else 0
            if rc == 0:
                rc = progress.phase(work, 'ma', lambda: missalign.run(cfg, m, todo, ma_runner, say, gpus, stamp),
                                    m['mode'])
            if rc == 0 and '1' in s_b:
                rc = em(s_b, False)
                if rc == 0:
                    rc = missalign.report(m, say)
        if rc == 0:
            rc = progress.phase(work, 'post', lambda: post.run_stages(cfg, pp, log_path))
        _record_end(work, rc)
        return rc

    log('Commands (run in %s):' % work)
    log('    [settings] %s' % c['settings_fs'])
    log('    [settings] %s' % c['settings_ts'])
    for i in range(1, 9):
        mark = 'RUN ' if i in todo else 'skip'
        if i == 4:
            cmd = aretomo_command(s, 'warp_tiltseries/tiltstack/<TS>', gpus[0] if gpus else 0) + \
                '   (per TS, one process per GPU%s)' % ('; all TS again' if force_align else '; TS with .aln skipped')
            if s['fix_axis180']:
                cmd += '\n             then tilt-axis check: TS at tilt_axis+180 rotated back (recon.fix_axis180)'
        elif i == 5:
            cmd = ('copy warp_tiltseries/tiltstack/<TS>/<TS>_Imod -> warp_tiltseries/alignments/<TS>; then '
                   + c[5].format(stack_apix='<pixel size of the .st files>'))
        elif i == 7:
            cmd = c['hand_check'] + '   (then --set_flip if the correlation is < 0)'
        else:
            cmd = c[i]
        log('    [%d %s] %s' % (i, mark, cmd))

    log('')
    log('MissAlignment (missalignment.mode in easiermode.yaml):')
    problems += missalign.describe(m, todo, log, gpus)
    log('')
    pp, pprob, pwarn = post.plan(cfg, log, denoise, segment, after_recon=True, gpu_check=gpu_check)
    problems += pprob
    warnings += pwarn
    log('')
    for w in warnings:
        log('WARNING: %s' % w)
    for p in problems:
        log('ERROR: %s' % p)
    if problems:
        log('RESULT: problems found. Nothing was run.')
        return 1
    if not apply:
        log('RESULT: dry-run. Nothing was run. Now you can run the same command with --apply to start.')
        return 0

    # ---- run ----------------------------------------------------------------------------------
    with open(os.path.join(work, LOCK_NAME), 'w') as fh:
        fh.write('%d\n%s\n%s\n%s\n' % (os.getpid(), socket.gethostname(), stamp, log_path))
    if 1 in todo:
        set_aside_averages(work, s.get('defects'), stamp, log)
    runner = Runner(work, log_path, [warp_env], conda_sh)
    runner.fh.write('\n'.join(log.lines) + '\n')
    t_start = time.time()
    rc = 0
    progress.catch_sigterm()
    progress.record(work, 'START', 'recon', 'steps=%s engine=easiermode %s log=%s'
                    % (steps, progress.where(), os.path.basename(log_path)))
    try:
        if not ma_on:
            rc = _run_steps(s, c, todo, runner, gpus, force_align, allow_failed)
        else:
            rc = _run_steps(s, c, [i for i in todo if i <= 5], runner, gpus, force_align, allow_failed)
            if rc == 0:
                rc = progress.phase(work, 'ma', lambda: missalign.run(cfg, m, todo, ma_runner, runner.say, gpus,
                                                                     stamp), m['mode'])
            if rc == 0 and any(i > 5 for i in todo):
                rc = _run_steps(s, c, [i for i in todo if i > 5], runner, gpus, False, allow_failed)
                if rc == 0:
                    rc = missalign.report(m, runner.say)
    except KeyboardInterrupt:
        kill_children()
        runner.say('STOPPED (Ctrl+C, scancel or the Slurm time limit). Continue with: easiermode resume --config '
                   '%s --apply' % cfg.get('_path', '<easiermode.yaml>'))
        rc = 130
    finally:
        runner.say('')
        runner.say('easiermode recon finished with code %d after %.1f h. Log: %s' % (rc, (time.time() - t_start) / 3600,
                                                                                  log_path))
        runner.close()
        try:
            os.remove(os.path.join(work, LOCK_NAME))
        except OSError:
            pass
    if rc == 0:
        rc = progress.phase(work, 'post', lambda: post.run_stages(cfg, pp, log_path))
    if rc == 0:
        progress.write_snapshot(work, cfg, ('full', 'ma', 'tomo') if (denoise, segment) != (None, None)
                                else ('full', 'ma', 'tomo', 'post'))
    _record_end(work, rc)
    return rc


def _record_end(work, rc):
    from . import progress
    if rc == 0:
        progress.record(work, 'DONE', 'recon', 'code=0')
    elif rc in progress.INTERRUPT_CODES:
        progress.record(work, 'STOP', 'recon', 'code=%d (interrupted; continue with easiermode resume)' % rc)
    else:
        progress.record(work, 'FAIL', 'recon', 'code=%s' % rc)


def _step(runner, i):
    runner.say('')
    runner.say('=' * 78)
    runner.say('STEP %d/8  %s   (%s)' % (i, STEP_NAMES[i - 1], datetime.datetime.now().strftime('%H:%M:%S')))
    runner.say('=' * 78)


def frameseries_defects(work):
    """DefectsPath the existing motion correction used (from one warp_frameseries XML): '' = none, None = no
    motion correction yet."""
    d = os.path.join(work, 'warp_frameseries')
    try:
        xmls = sorted(f for f in os.listdir(d) if f.endswith('.xml'))
    except OSError:
        return None
    for name in xmls[:1]:
        try:
            with open(os.path.join(d, name)) as fh:
                m = re.search(r'<Param Name="DefectsPath" Value="([^"]*)"', fh.read())
        except OSError:
            return None
        return m.group(1) if m else ''
    return None


def set_aside_averages(work, defects, stamp, say):
    """Before step 1 with another defect map than the existing motion correction: move warp_frameseries/average
    to average_before_<stamp>. Tested 2026-12-16 (WarpTools 2): with the old averages there, fs_motion_and_ctf
    fails on every movie ('Image dimensions don't match those of the defect map'); with them moved away it
    redoes the movies with the map. Nothing is deleted. Returns the new folder or None."""
    old = frameseries_defects(work)
    avg = os.path.join(work, 'warp_frameseries', 'average')
    if old is None or not os.path.isdir(avg):
        return None
    norm = lambda p: os.path.abspath(os.path.expanduser(p)) if p else ''
    if norm(old) == norm(defects):
        return None
    dest = os.path.join(work, 'warp_frameseries', 'average_before_%s' % stamp)
    os.rename(avg, dest)
    say('Defect map changed since the motion correction (%s -> %s): moved warp_frameseries/average to %s so that '
        'WarpTools redoes the movies with the map. Delete that folder after you checked the new tomograms (it is '
        'as large as the motion-corrected movies).' % (old or 'none', defects or 'none', dest))
    return dest


def _run_steps(s, c, todo, runner, gpus, force_align, allow_failed):
    from . import progress
    work = s['work']
    for i in todo:
        bits = ''.join('1' if j == i else '0' for j in range(1, 9))

        def body(i=i):
            return _one_step(s, c, i, runner, gpus, force_align, allow_failed)
        rc = progress.phase(work, 'steps', body, bits)
        if rc:
            return rc
        if i == 4 and s['fix_axis180']:
            from .axis import auto_fix
            rc = progress.phase(work, 'axis', lambda: auto_fix(
                work, s['axis'], 2.0, datetime.datetime.now().strftime('%Y%m%d_%H%M%S'), runner.say) or 0)
            if rc:
                return rc
    return 0


def _settings_once(s, c, runner):
    if s.get('_settings_done'):
        return 0
    for key in ('settings_fs', 'settings_ts'):
        code, _ = runner.run(c[key])
        if code:
            runner.say('ERROR: create_settings failed; stopping.')
            return 1
    s['_settings_done'] = True
    return 0


def _few_failed_ok(runner, i, code, out):
    """WarpTools exits with 1 when a few items failed (for example the TS that AreTomo3 could not align, at step
    5 with --allow-failed). Those are marked as unselected and left out; returns 0 then, else the code."""
    if code and few_failed(out):
        n_ok, n_bad = few_failed(out)
        runner.say('WARNING: step %d (%s): %d of %d items failed and were marked as unselected (WarpTools '
                   'then exits with 1). That few is harmless; they are left out and the run goes on.'
                   % (i, STEP_NAMES[i - 1], n_bad, n_ok + n_bad))
        return 0
    return code


def _one_step(s, c, i, runner, gpus, force_align, allow_failed):
    """One WarpTools/AreTomo3 step. Returns an exit code."""
    work = s['work']
    if _settings_once(s, c, runner):
        return 1
    todo = [i]
    for i in todo:
        _step(runner, i)
        if allow_failed and i >= 5:
            leave_out_unaligned(work, runner.say)
        if i == 4:
            n_ok, failed = run_aretomo(s, runner, gpus, force=force_align)
            report_axes(s, runner)
            if failed:
                runner.say('ERROR: AreTomo failed for %d TS: %s' % (len(failed), ', '.join(failed)))
                n_all = max(len(_stack_dirs(work)), n_ok + len(failed))   # n_ok counts only TS aligned now
                if allow_failed == 'auto':
                    if len(failed) <= AUTO_FAILED_MAX * n_all:
                        runner.say('WARNING: %d of %d tilt series could not be aligned and are LEFT OUT (at most '
                                   '%d%% is left out by itself); the run goes on with the others.'
                                   % (len(failed), n_all, AUTO_FAILED_MAX * 100))
                    else:
                        runner.say('Stopping: %d of %d tilt series failed, more than %d%%; that is a setup problem '
                                   '(tilt axis, pixel size, gain?), not a few bad tilt series.'
                                   % (len(failed), n_all, AUTO_FAILED_MAX * 100))
                        return 1
                elif not allow_failed:
                    runner.say('Stopping before import (failed TS could import OLD alignments). '
                               'Fix them, or re-run with --allow-failed to continue without them.')
                    return 1
            return say_outputs(runner.say, check_outputs(work, '00010000', '.tif', skip_ts=set(failed or ())))
        if i == 5:
            al_root = os.path.join(work, 'warp_tiltseries', 'alignments')
            os.makedirs(al_root, exist_ok=True)
            n = 0
            apix_seen = set()
            for ts in _stack_dirs(work):
                src = os.path.join(work, 'warp_tiltseries', 'tiltstack', ts, ts + '_Imod')
                if os.path.isdir(src) and _has(os.path.join(work, 'warp_tiltseries', 'tiltstack', ts), '.aln'):
                    shutil.copytree(src, os.path.join(al_root, ts), dirs_exist_ok=True)
                    n += 1
                    apix_seen.add(_stack_apix(work, ts))
            apix_seen.discard(None)
            runner.say('copied %d *_Imod folders to %s' % (n, al_root))
            if len(apix_seen) != 1:
                runner.say('ERROR: could not read one pixel size from the .st files (found %s); stopping.' % apix_seen)
                return 1
            stack_apix = apix_seen.pop()
            if abs(stack_apix - s['proc_apix']) > 0.01:
                runner.say('WARNING: .st pixel %s A differs from the expected processing pixel %s A; '
                           'using the .st value' % (stack_apix, s['proc_apix']))
            code, out = runner.run(c[5].format(stack_apix=_num(stack_apix)), capture=True)
            code = _few_failed_ok(runner, i, code, out)
        elif i == 7:
            code, out = runner.run(c['hand_check'], capture=True)
            corr = parse_hand(out)
            runner.say('handedness: average correlation = %s' % corr)
            if corr is None:
                runner.say('ERROR: no "Average correlation" in the ts_defocus_hand output; stopping.')
                return 1
            if abs(corr) < 0.1:
                runner.say('WARNING: |correlation| < 0.1: handedness is unclear (180-degree axis split? thin '
                           'sample?). Check the tomograms before using them.')
            if corr < 0:
                runner.say('correlation < 0: flipping the handedness (as easymode does)')
                code, _ = runner.run(c['hand_flip'])
        else:
            code, out = runner.run(c[i], capture=True)
            code = _few_failed_ok(runner, i, code, out)
        if code:
            runner.say('ERROR: step %d (%s) failed with exit %d; stopping. Read the lines above.'
                       % (i, STEP_NAMES[i - 1], code))
            return 1
        bits = ''.join('1' if k == i else '0' for k in range(1, 9))
        # --allow-failed: TS that AreTomo3 could not align (no .aln) are unselected in Warp and left out after step 4
        skip = set(no_aln(work)) if allow_failed and i >= 5 else set()
        if skip and i == 5:
            runner.say('--allow-failed: %d TS without an AreTomo3 alignment are left out: %s'
                       % (len(skip), ', '.join(sorted(skip))))
        if say_outputs(runner.say, check_outputs(work, bits, _frame_ext(work) or '.tif', skip_ts=skip)):
            return 1
    return 0


def _run_easymode(s, cfg, ext, steps, force_align, log, log_path, stamp, envs, conda_sh):
    """Run `easymode reconstruct` once, logging everything. easymode exits with 0 even after a failed
    command, so success is judged from the log: no 'error running', no 'AreTomo failed'."""
    from .status import count_patterns
    work = s['work']
    with open(os.path.join(work, LOCK_NAME), 'w') as fh:
        fh.write('%d\n%s\n%s\n%s\n' % (os.getpid(), socket.gethostname(), stamp, log_path))
    runner = Runner(work, log_path, envs, conda_sh)
    runner.fh.write('\n'.join(log.lines) + '\n')
    t_start = time.time()
    rc = 0
    try:
        code, _ = runner.run(easymode_command(s, ext, steps, force_align))
        runner.fh.flush()
        counts = count_patterns(log_path)
        report_axes(s, runner)
        n_rec = len(glob.glob(os.path.join(work, 'warp_tiltseries', 'reconstruction', '*Apx.mrc')))
        runner.say('tomograms in warp_tiltseries/reconstruction: %d' % n_rec)
        runner.say('failure messages in the log: ' + ', '.join(
            '%s=%d' % (k.lower().replace(' ', '_'), v) for k, v in counts.items()))
        if code or counts['error running'] or counts['AreTomo failed']:
            runner.say('ERROR: easymode reported failures (see counts above); check the log before using the output.')
            rc = 1
        if say_outputs(runner.say, check_outputs(work, steps, ext)):
            rc = 1
    except KeyboardInterrupt:
        kill_children()
        runner.say('STOPPED (Ctrl+C, scancel or the Slurm time limit). Continue with: easiermode resume --apply')
        rc = 130
    finally:
        runner.say('')
        runner.say('easiermode recon (easymode) finished with code %d after %.1f h. Log: %s'
                   % (rc, (time.time() - t_start) / 3600, log_path))
        runner.close()
        try:
            os.remove(os.path.join(work, LOCK_NAME))
        except OSError:
            pass
    return rc
