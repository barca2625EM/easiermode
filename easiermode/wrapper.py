# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode wrapper - patch easymode's warp_wrapper.py once so `easymode reconstruct` takes easiermode settings.

Decided 2026-12-04 (CLAUDE.md rule 4 exception): easiermode may edit easymode/core/warp_wrapper.py in the
personal and in the lab's shared env. The patch is generic: it does NOT contain any dataset values. The
patched lines read <work>/easiermode_easymode.json (written by `easiermode recon --engine easymode`) from the
folder easymode runs in. Without that file every patched line falls back to easymode's own value, so
easymode behaves exactly as before for anybody else.

What the patch adds (all lines marked EASIERMODE):
  create_settings (both)  + settings_extra     e.g. --bin 1 --gain_path <gain.mrc>
  fs_motion_and_ctf       c_range_max, + motion_extra   e.g. 3.7, --m_grid 1x1x20
  AreTomo3                -TiltCor, -AtBin, + aretomo_extra (-DarkTol 0.01), axis suffix (" -1" = fixed axis)
  ts_import_alignments    alignment_angpix     (pixel of the .st stacks, 1.85 with --bin 1)

Safeguards: dry-run unless --apply; timestamped backup next to the file before editing; only the lines
below change; __pycache__/warp_wrapper* removed; the file Python actually loads is checked; the diff is
printed and logged to ~/.easiermode/wrapper_patch.log; warning for shared envs; --restore puts the newest
backup back.
"""

import datetime
import difflib
import glob
import os
import shutil
import subprocess

from .common import Log
from .tools import find_warp_wrapper, resolve_env

MARK = '# >>> EASIERMODE'
JSON_NAME = 'easiermode_easymode.json'
LOG_PATH = os.path.expanduser('~/.easiermode/wrapper_patch.log')
BACKUP_TAG = '.easiermode_bak_'

HELPER = '''
# >>> EASIERMODE patch (added by easiermode `easiermode wrapper --apply`; undo with `easiermode wrapper --restore`).
# NOTICE: this file was MODIFIED by easiermode on {date}. Changed lines end with the EASIERMODE mark; the rest is
# easymode's original code (GPL-3.0-or-later, see easymode's LICENSE.txt); the changes are GPL-3.0-or-later too.
# Reads easiermode_easymode.json in the folder easymode runs in; without that file easymode runs unchanged.
def _vt(key, default=''):
    try:
        with open(os.path.join(os.getcwd(), 'easiermode_easymode.json')) as fh:
            return json.load(fh).get(key, default)
    except (OSError, ValueError):
        return default
# <<< EASIERMODE
'''

ANCHOR = 'import easymode.core.config as cfg\n'

# (old, new): each old text must occur exactly once in the original file (easymode 1.2.7).
EDITS = [
    ('--output warp_frameseries.settings --extension "*{extension}" --angpix {apix} --exposure {dose}\')',
     '--output warp_frameseries.settings --extension "*{extension}" --angpix {apix} --exposure {dose} '
     '{_vt("settings_extra")}\')  # EASIERMODE'),
    ('--angpix {apix} --exposure {dose} --tomo_dimensions {tomo_size[0]}x{tomo_size[1]}x{int(thickness // apix)}\')',
     '--angpix {apix} --exposure {dose} {_vt("settings_extra")} '
     '--tomo_dimensions {tomo_size[0]}x{tomo_size[1]}x{int(thickness // apix)}\')  # EASIERMODE'),
    ('--c_range_max {2 * apix}\')',
     '--c_range_max {_vt("c_range_max", 2 * apix)} {_vt("motion_extra")}\')  # EASIERMODE'),
    ('-CorrCTF 0 -TiltCor 1 -Cmd 1 -Serial 1 -VolZ 0 -AtBin 8 -AlignZ 0 -SplitSum 0 -OutImod 1 -Gpu {gpu}\'',
     '-CorrCTF 0 -TiltCor {_vt("tilt_cor", 1)} -Cmd 1 -Serial 1 -VolZ 0 -AtBin {_vt("aretomo_atbin", 8)} '
     '-AlignZ 0 -SplitSum 0 -OutImod 1 -Gpu {gpu} {_vt("aretomo_extra")}\'  # EASIERMODE'),
    ('cmd = f"{cmd} -TiltAxis {axis}"',
     'cmd = f"{cmd} -TiltAxis {axis}{_vt(\'tilt_axis_suffix\')}"  # EASIERMODE'),
    ('-AtBin 8 -AlignZ 0 -SplitSum 0 -OutImod 1 {tilt_axis_tag}\\033[0m\\n\')',
     '-AtBin {_vt("aretomo_atbin", 8)} -AlignZ 0 -SplitSum 0 -OutImod 1 {_vt("aretomo_extra")} '
     '{tilt_axis_tag}{_vt("tilt_axis_suffix")}\\033[0m\\n\')  # EASIERMODE'),
    ('--alignment_angpix {apix}")',
     '--alignment_angpix {_vt(\'alignment_angpix\', apix)}")  # EASIERMODE'),
]


def is_patched(text):
    # 'def _vt(' also catches a copy patched by an older version under another marker
    return MARK in text or 'def _vt(' in text


def patch_text(text, date=None):
    """Original warp_wrapper text -> patched text, with a dated notice that the file was modified (GPL-3.0
    section 5a). Raises ValueError if the file is not the expected version."""
    date = date or datetime.date.today().isoformat()
    if is_patched(text):
        raise ValueError('already patched')
    if text.count(ANCHOR) != 1:
        raise ValueError('import line not found once: %r' % ANCHOR.strip())
    for old, _ in EDITS:
        n = text.count(old)
        if n != 1:
            raise ValueError('expected text found %d times (easymode version changed?): %s' % (n, old[:70]))
    for old, new in EDITS:
        text = text.replace(old, new)
    return text.replace(ANCHOR, ANCHOR + HELPER.replace('{date}', date), 1)


def easymode_json(s):
    """Values the patched wrapper reads, from recon_settings() output."""
    gain = ''
    if s['gain']:
        gain = ' --gain_path %s' % s['gain'] + ''.join(' ' + f for f in s['gain_flags'])
    if s.get('defects'):
        gain += ' --defects_path %s' % s['defects']
    dev = (' --device_list %s' % ' '.join(str(g) for g in s['gpus'])) if s['gpus'] else ''
    return {
        'written_by': 'easiermode',
        'settings_extra': ('--bin %d%s' % (s['bin'], gain)).strip(),
        'c_range_max': round(float(s['ctf_res']) if s.get('ctf_res') not in (None, '') else 2 * s['proc_apix'], 4),
        'motion_extra': '--m_grid %s%s' % (s['m_grid'], dev),
        'tilt_cor': s['tilt_cor'],
        'aretomo_atbin': s['atbin'],
        'aretomo_extra': '-DarkTol 0.01',
        'tilt_axis_suffix': ' -1' if s.get('axis_mode', 'fixed') == 'fixed' else '',   # refine: no -1
        'alignment_angpix': s['proc_apix'],
    }


def _tool_env():
    """Environment for running a tool env's Python: no ~/.local packages, no PYTHONPATH (as easiermode runs it)."""
    env = dict(os.environ)
    env['PYTHONNOUSERSITE'] = '1'
    env.pop('PYTHONPATH', None)
    return env


def _loaded_file(env_dir):
    """Path of warp_wrapper.py that the env's Python really imports (without running easymode)."""
    py = os.path.join(env_dir, 'bin', 'python')
    code = ('import importlib.util as u; s = u.find_spec("easymode.core.warp_wrapper"); print(s.origin)')
    try:
        out = subprocess.run([py, '-c', code], capture_output=True, text=True, timeout=120, env=_tool_env())
        return os.path.realpath(out.stdout.strip()) if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _compiles(env_dir, path):
    py = os.path.join(env_dir, 'bin', 'python')
    out = subprocess.run([py, '-c', 'import ast,sys; ast.parse(open(sys.argv[1]).read())', path],
                         capture_output=True, text=True, timeout=120, env=_tool_env())
    return out.returncode == 0, out.stderr.strip()


def _clear_cache(path):
    removed = []
    for p in glob.glob(os.path.join(os.path.dirname(path), '__pycache__', 'warp_wrapper*')):
        os.remove(p)
        removed.append(p)
    return removed


def _is_shared(path):
    """Shared = other people may use this file: outside the home folder AND (not owned by this user, or
    writable by group/others). A tool install you made yourself in a project folder counts as yours."""
    real = os.path.realpath(path)
    if real.startswith(os.path.realpath(os.path.expanduser('~')) + os.sep):
        return False
    st = os.stat(real)
    return st.st_uid != os.getuid() or bool(st.st_mode & 0o022)


def wrapper_state(cfg):
    """(env_dir, wrapper path, patched?) for the config's easymode env; path None if not found."""
    env_dir = resolve_env((cfg.get('envs') or {}).get('easymode'))
    path = find_warp_wrapper(env_dir) if env_dir else None
    if not path:
        return env_dir, None, False
    with open(path) as fh:
        return env_dir, path, is_patched(fh.read())


def run_wrapper(cfg, apply=False, restore=False):
    log = Log()
    env_dir, path, patched = wrapper_state(cfg)
    log.header('wrapper', ('RESTORE' if restore else 'PATCH') + (' APPLY' if apply else ' DRY-RUN'),
               easymode_env=env_dir, warp_wrapper=path)
    if not path:
        log('ERROR: easymode env or warp_wrapper.py not found (envs.easymode in the config)')
        return 1
    loaded = _loaded_file(env_dir)
    log('file Python loads: %s %s' % (loaded, '(same file)' if loaded == path else '(DIFFERENT - check!)'))
    if loaded != path:
        log('ERROR: the loaded warp_wrapper is not the file found; nothing changed')
        return 1
    shared = _is_shared(path)
    if shared:
        log('WARNING: this is a SHARED env outside your home folder; other lab members use this file. '
            'The patch changes nothing for them unless easiermode_easymode.json is in their folder.')
    with open(path) as fh:
        text = fh.read()

    if restore:
        backups = sorted(glob.glob(path + BACKUP_TAG + '*'))
        if not backups:
            log('ERROR: no backup found (%s%s*)' % (path, BACKUP_TAG))
            return 1
        with open(backups[-1]) as fh:
            new = fh.read()
        action = 'restore from %s' % backups[-1]
    else:
        if patched:
            log('RESULT: already patched (%s found). Nothing to do.' % MARK)
            return 0
        try:
            new = patch_text(text)
        except ValueError as e:
            log('ERROR: %s. Nothing changed.' % e)
            return 1
        action = 'patch'

    diff = list(difflib.unified_diff(text.splitlines(), new.splitlines(), 'warp_wrapper.py (now)',
                                     'warp_wrapper.py (after %s)' % action, lineterm='', n=0))
    log('')
    log('Changes (%s):' % action)
    for l in diff:
        log('    ' + l)
    if not diff:
        log('    (none)')
    log('')
    if not apply:
        log('RESULT: dry-run. Nothing changed. Now you can run the same command with --apply to %s.' % action)
        return 0

    if not restore:
        stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        backup = path + BACKUP_TAG + stamp
        shutil.copy2(path, backup)
        log('backup: %s' % backup)
    tmp = path + '.easiermode_tmp'
    with open(tmp, 'w') as fh:
        fh.write(new)
    ok, err = _compiles(env_dir, tmp)
    if not ok:
        os.remove(tmp)
        log('ERROR: the new file does not parse; nothing changed. %s' % err)
        return 1
    shutil.copymode(path, tmp)
    os.replace(tmp, path)
    for p in _clear_cache(path):
        log('removed cache: %s' % p)
    loaded = _loaded_file(env_dir)
    with open(loaded) as fh:
        now_patched = is_patched(fh.read())
    log('check: loaded file %s is %s' % (loaded, 'PATCHED' if now_patched else 'ORIGINAL'))
    if not restore:
        log('undo: easiermode wrapper --config %s --restore --apply' % cfg.get('_path', '<easiermode.yaml>'))
    log('RESULT: done (%s)' % action)
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    log.append_to(LOG_PATH)
    return 0 if now_patched != restore else 1
