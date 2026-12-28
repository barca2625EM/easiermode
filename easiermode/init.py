# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode init - write the project config (easiermode.yaml) and check that the tools are present."""

import datetime
import os
import re

from . import config
from .common import Log, is_under
from .tools import check_tools


def _num(v):
    """3000.0 -> 3000, 2500.5 -> 2500.5 (as written in the config)."""
    v = float(v)
    return int(v) if v.is_integer() else v


GAIN_SLACK = datetime.timedelta(minutes=10)   # SerialEM saves the gain copy seconds before the first movie
_GAIN_NAME_TIME = re.compile(r'_([A-Z][a-z]{2})(\d{1,2})_(\d{1,2})\.(\d{2})\.(\d{2})(?:\.[A-Za-z0-9]+)?$')
_MDOC_TIME = re.compile(r'^\s*DateTime\s*=\s*(\d{1,2})-([A-Za-z]{3})-(\d{2,4})\s+(\d{1,2}):(\d{2}):(\d{2})')
_MONTHS = {m: i for i, m in enumerate(('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct',
                                       'nov', 'dec'), 1)}


def mdoc_axes(src, limit=5):
    """Tilt axis angles in the headers of up to `limit` tilt-series mdocs in src (top level, one listing)."""
    from .link import AXIS_RE, TS_MDOC_RE
    try:
        names = sorted(n for n in os.listdir(src) if TS_MDOC_RE.search(n))[:limit]
    except OSError:
        return []
    out = []
    for n in names:
        try:
            with open(os.path.join(src, n), errors='replace') as fh:
                for i, line in enumerate(fh):
                    m = AXIS_RE.search(line)
                    if m:
                        out.append(float(m.group(1)))
                        break
                    if i > 200:
                        break
        except OSError:
            continue
    return out


def axis_problem(axis, src):
    """An error text when the default tilt axis is used for mdocs from another microscope or camera, else None."""
    if axis is None or abs(float(axis) - config.DEFAULT_TILT_AXIS) > 0.01:
        return None                          # set on purpose (--tilt-axis or edited config)
    axes = mdoc_axes(src)
    odd = sorted({a for a in axes if abs(abs(a) - config.DEFAULT_MDOC_AXIS) > 3})
    if not odd:
        return None
    return ('the mdocs say tilt axis %s, but the default tilt axis (%s) is for the Krios + Gatan K3 easiermode was '
            'built on (its mdocs say %s). This data is from another microscope or camera: ask your facility for the '
            'tilt axis AreTomo should use and give it with --tilt-axis <degrees>.'
            % (', '.join('%g' % a for a in odd), config.DEFAULT_TILT_AXIS, config.DEFAULT_MDOC_AXIS))


def ts_start_times(src):
    """{tilt-series mdoc name: earliest DateTime in it} for the *_ts_NNN.mrc.mdoc files in src (one listing)."""
    from .link import TS_MDOC_RE
    out = {}
    try:
        names = sorted(n for n in os.listdir(src) if TS_MDOC_RE.search(n))
    except OSError:
        return out
    for n in names:
        times = []
        try:
            with open(os.path.join(src, n), errors='replace') as fh:
                for line in fh:
                    m = _MDOC_TIME.match(line)
                    if not m or m.group(2).lower() not in _MONTHS:
                        continue
                    d, mon, y, hh, mm, ss = m.groups()
                    y = int(y) + (2000 if len(y) == 2 else 0)
                    try:
                        times.append(datetime.datetime(y, _MONTHS[mon.lower()], int(d), int(hh), int(mm), int(ss)))
                    except ValueError:
                        pass
        except OSError:
            continue
        if times:
            out[n] = min(times)
    return out


def gain_time(path, near=None):
    """When a gain reference was first used: the date in its SerialEM name (e.g. ..._Oct16_11.04.53.dm4; the year
    is taken from `near`, the data collection), else the file modification time."""
    m = _GAIN_NAME_TIME.search(os.path.basename(path))
    if m and m.group(1).lower() in _MONTHS:
        year = (near or datetime.datetime.fromtimestamp(os.path.getmtime(path))).year
        mon, d, hh, mm, ss = _MONTHS[m.group(1).lower()], int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))
        try:
            t = datetime.datetime(year, mon, d, hh, mm, ss)
            if near is not None and t > near + datetime.timedelta(days=183):
                t = t.replace(year=year - 1)            # e.g. gain from December, data from January
            return t, 'name'
        except ValueError:
            pass
    return datetime.datetime.fromtimestamp(os.path.getmtime(path)), 'file time'


def _pick_gain(hits, src):
    """Several gain references: the one in use when the tilt series were collected = the latest gain from before
    (or up to GAIN_SLACK after) the start of each tilt series. Returns (path, note, warnings)."""
    names = ', '.join(os.path.basename(h) for h in hits)
    ts = ts_start_times(src)
    if not ts:
        oldest = min(hits, key=lambda h: gain_time(h)[0])
        return oldest, '; the oldest of %d: %s' % (len(hits), names), [
            '%d gain references found and no collection dates in the mdocs: took the OLDEST (%s). Another '
            'user may have written a newer one into this folder. Check it, or give --gain <file>.'
            % (len(hits), os.path.basename(oldest))]
    start = min(ts.values())
    gt = {h: gain_time(h, near=start) for h in hits}
    per_ts = {}
    for n, t in ts.items():
        before = [h for h in hits if gt[h][0] <= t + GAIN_SLACK]
        per_ts[n] = max(before, key=lambda h: gt[h][0]) if before else None
    used = sorted({g for g in per_ts.values() if g}, key=lambda h: gt[h][0])
    when = lambda h: '%s (%s)' % (gt[h][0].strftime('%Y-%m-%d %H:%M'), gt[h][1])
    if not used:                                   # every gain is newer than the data
        oldest = min(hits, key=lambda h: gt[h][0])
        return oldest, '; the oldest of %d: %s' % (len(hits), names), [
            'all %d gain references are newer than the data (collection started %s): took the oldest (%s, %s). '
            'Check it, or give --gain <file>.' % (len(hits), start.strftime('%Y-%m-%d %H:%M'),
                                                  os.path.basename(oldest), when(oldest))]
    count = {g: sum(1 for v in per_ts.values() if v == g) for g in used}
    best = max(used, key=lambda g: count[g])
    note = ('; %d found (%s); this one was in use when the data was collected (gain from %s, collection started %s)'
            % (len(hits), names, when(best), start.strftime('%Y-%m-%d %H:%M')))
    warns = ['%d gain references found; chose %s by date (in use since %s, before the collection started %s). '
             'The others: %s. Not right? Give --gain <file>.'
             % (len(hits), os.path.basename(best), when(best), start.strftime('%Y-%m-%d %H:%M'),
                ', '.join('%s (%s)' % (os.path.basename(h), when(h)) for h in hits if h != best))]
    if len(used) > 1:
        warns.append('the gain changed DURING this dataset: %s. One project uses one gain: split it into two '
                     'projects (new working folders) with --keep <list of tilt series> and --gain <file>.'
                     % '; '.join('%d tilt series after %s' % (count[g], os.path.basename(g)) for g in used))
    return best, note, warns


def find_gain(src):
    """Look for the gain reference (Gatan *Ref*.dm4, *.gain, *gain*.mrc) in src and its parent folder (one
    listing each, no recursive scan). Several: the one in use when the data was collected (see _pick_gain).
    Returns (path or None, note for the log, list of warnings)."""
    from .gain import find_reference
    for d in (src, os.path.dirname(src.rstrip(os.sep))):
        hits = [h for h in find_reference(d) if os.path.isfile(h)]
        if len(hits) == 1:
            return hits[0], ' (found automatically in %s; give --gain <file> or --gain none to change)' % d, []
        if hits:
            g, note, warns = _pick_gain(hits, src)
            return g, ' (found automatically in %s%s)' % (d, note), warns
    return None, ' (none found in %s or its parent folder; give --gain <file> if the movies need one)' % src, []


def _keep_written_gain(old, new):
    """acquisition.gain is written later by easiermode gain. Running init again (or easiermode run again) must
    keep it while the gain reference stays the same, else motion correction runs without the gain."""
    if old is None:
        return new
    val = lambda t, k: (re.search(r'^  %s:\s*(\S+)' % k, t, re.M) or [None, None])[1]
    g = re.search(r'^  gain:\s*(\S+).*$', old, re.M)
    if not g or g.group(1) in ('null', '~', "''", '""') or val(old, 'gain_ref') != val(new, 'gain_ref'):
        return new
    return re.sub(r'^  gain:.*$', lambda m: g.group(0), new, count=1, flags=re.M)


# init options -> the config lines they set. On a re-run, a line whose option is not given keeps its old value.
_OPTION_LINES = {
    ('', 'site'): 'site', ('project', 'name'): 'name', ('project', 'raw_root'): 'raw_root',
    ('acquisition', 'apix'): 'apix', ('acquisition', 'dose_per_tilt'): 'dose',
    ('acquisition', 'tilt_axis'): 'tilt_axis', ('acquisition', 'thickness'): 'thickness',
    ('acquisition', 'gain_ref'): 'gain', ('acquisition', 'gain'): 'gain',
    ('link', 'keep_list'): 'keep',
    ('denoise', 'enabled'): 'denoise', ('denoise', 'method'): 'denoise', ('denoise', 'output'): 'denoise_out',
    ('segment', 'enabled'): 'segment', ('segment', 'features'): 'segment', ('segment', 'output'): 'segment_out',
    ('missalignment', 'mode'): 'missalignment', ('acquisition', 'defects'): 'defects',
}
# always written fresh: the version, the folders of this run, and the tools from the user settings (easiermode setup)
_ALWAYS_NEW = {('', 'easiermode_version'), ('project', 'src'), ('project', 'work'), ('missalignment', 'model_cache')}
_ALWAYS_NEW_SECTIONS = {'envs'}


def _config_lines(text):
    """{(section, key): line} for the 'key: value' lines of a config text ('' = top level)."""
    out, section = {}, ''
    for line in text.split('\n'):
        top = re.match(r'^([A-Za-z_]\w*):\s*(.*)$', line)
        sub = re.match(r'^  ([A-Za-z_]\w*):', line)
        if top:
            value = top.group(2).split('#')[0].strip()
            if value:
                out[('', top.group(1))] = line
                section = ''
            else:
                section = top.group(1)
        elif sub and section:
            out[(section, sub.group(1))] = line
    return out


def set_lines(text, values):
    """Put values {(section, key): yaml value text} into the config text, keeping each line's comment."""
    out, section = [], ''
    for line in text.split('\n'):
        top = re.match(r'^([A-Za-z_]\w*):\s*(.*)$', line)
        sub = re.match(r'^(  ([A-Za-z_]\w*):\s*)([^#]*?)(\s*#.*)?$', line)
        if top:
            section = '' if top.group(2).split('#')[0].strip() else top.group(1)
        elif sub and section and (section, sub.group(2)) in values:
            v = values[(section, sub.group(2))]
            head = '  %s: %s' % (sub.group(2), v)
            line = head + (' ' * max(1, len(line) - len(sub.group(4).strip()) - len(head)) + sub.group(4).strip()
                           if sub.group(4) else '')
        out.append(line)
    return '\n'.join(out)


def _keep_old_values(old, new, given, forced=()):
    """Running init again must not undo what the user set before. Every config line whose init option is not
    given now keeps its old value, and so does every line no option sets (edits by hand, e.g. segment.input,
    slurm.partition, compute.gpus). Returns (text, [keys kept with a value other than the new default])."""
    if old is None:
        return new, []
    old_lines = _config_lines(old)
    out, kept, section = [], [], ''
    for line in new.split('\n'):
        top = re.match(r'^([A-Za-z_]\w*):\s*(.*)$', line)
        sub = re.match(r'^  ([A-Za-z_]\w*):', line)
        key = None
        if top:
            if top.group(2).split('#')[0].strip():
                key, section = ('', top.group(1)), ''
            else:
                section = top.group(1)
        elif sub and section:
            key = (section, sub.group(1))
        if key and key in old_lines and key not in _ALWAYS_NEW and key[0] not in _ALWAYS_NEW_SECTIONS \
                and key not in forced:
            opt = _OPTION_LINES.get(key)
            if opt is None or opt not in given:
                if old_lines[key].split('#')[0].strip() != line.split('#')[0].strip():
                    kept.append('.'.join(k for k in key if k))
                line = old_lines[key]
        out.append(line)
    return '\n'.join(out), kept


def _changed_lines(old, new):
    """Pairs (old line, new line) that differ, ignoring the creation date and values filled in by later steps."""
    def norm(t):
        out = []
        for l in t.rstrip('\n').split('\n'):
            k = l.split('#')[0].strip()
            if k.startswith('frames_per_tilt:') or 'Written by easiermode' in l:
                continue
            out.append(l.rstrip())
        return out
    import difflib
    a, b = norm(old), norm(new)
    pairs = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
        if tag == 'equal':
            continue
        olds, news = a[i1:i2], b[j1:j2]
        for k in range(max(len(olds), len(news))):
            pairs.append((olds[k] if k < len(olds) else '(none)', news[k] if k < len(news) else '(none)'))
    return pairs


def run_init(src, work, name=None, raw_root=None, site=None, apply=False, missalignment=None,
             apix=None, dose=None, gain=None, keep=None, denoise=None, segment=None,
             denoise_out=None, segment_out=None, tilt_axis=None, thickness=None, defects=None, sets=None):
    site_given, name_given, raw_root_given, gain_given = site, name, raw_root, gain
    segment_given = segment
    from .settings import load_settings, SettingsError
    try:
        user = load_settings()
    except SettingsError as e:
        print('ERROR: %s' % e)
        print('RESULT: no user settings. Nothing was written.')
        return 1
    src = os.path.abspath(os.path.expanduser(src))
    work = os.path.abspath(os.path.expanduser(work))
    raw_root = os.path.abspath(os.path.expanduser(raw_root)) if raw_root else src   # per project
    site = site or user['site']
    name = name or os.path.basename(work.rstrip(os.sep))
    target = os.path.join(work, config.CONFIG_NAME)

    log = Log()
    log.header('init', 'APPLY' if apply else 'DRY-RUN', src=src, work=work, **{'raw-root': raw_root},
               site=site, config=target, settings=user['_path'])

    problems = []
    if not os.path.isdir(src):
        problems.append('src is not a folder: %s' % src)
    if not is_under(src, raw_root):
        problems.append('src is not inside --raw-root (leave --raw-root out to use src itself)')
    if is_under(work, raw_root) or is_under(work, src):
        problems.append('work is inside the raw-data root; choose a folder outside it')
    old_text = None
    if os.path.isfile(target):
        with open(target) as fh:
            old_text = fh.read()
    elif os.path.lexists(target):
        problems.append('%s exists but is not a file' % target)
    if apix is not None and not 0.2 <= apix <= 10:
        problems.append('--apix %s is not a plausible frame pixel size (0.2-10 A)' % apix)
    if dose is not None and not 0.05 <= dose <= 20:
        problems.append('--dose %s is not a plausible dose per TILT (0.05-20 e/A^2)' % dose)
    if keep is not None:
        keep = os.path.abspath(os.path.expanduser(keep))
        if not os.path.isfile(keep):
            problems.append('--keep file not found: %s' % keep)
    if denoise is not None and str(denoise).strip().lower() not in ('off', ''):
        from .post import PostError, method_list
        try:
            denoise = ','.join(method_list(denoise))         # one method, or several (run one after the other)
        except PostError:
            problems.append('--denoise must be off or one or more (with commas) of iso, ddw, n2n, cryocare, icecream, '
                            'cryocare_icecream, cryocare_iso (not %s)' % denoise)
        if ',' in denoise and denoise_out:
            problems.append('--denoise-out is for one method; with several each goes to its own denoised_<method>/')
    if segment is not None:
        segment = [f.strip() for f in str(segment).split(',') if f.strip()]
        segment = None if segment in ([], ['off']) else segment
    outs = {}
    for opt, val in (('--denoise-out', denoise_out), ('--segment-out', segment_out)):
        if val is None or not str(val).strip():
            outs[opt] = None                 # default folder inside the work folder
            continue
        val = os.path.expanduser(str(val).strip())
        val = os.path.abspath(val if os.path.isabs(val) else os.path.join(work, val))   # a bare name: in the work folder
        outs[opt] = val
        parent = os.path.dirname(val.rstrip(os.sep))
        if parent == work.rstrip(os.sep):
            pass                             # the work folder: made by init
        elif not os.path.isdir(parent):
            problems.append('%s: parent folder does not exist: %s' % (opt, parent))
        elif not os.access(parent, os.W_OK):
            problems.append('%s: no write permission in %s' % (opt, parent))
        if is_under(val, raw_root) or is_under(val, src):
            problems.append('%s is inside the raw data; choose a folder outside it' % opt)
    denoise_out, segment_out = outs['--denoise-out'], outs['--segment-out']
    if denoise_out and segment_out and denoise_out == segment_out:
        problems.append('--denoise-out and --segment-out must be different folders')
    if tilt_axis is not None and not -180 <= tilt_axis <= 180:
        problems.append('--tilt-axis %s is outside -180..180 degrees' % tilt_axis)
    if defects is not None:
        if str(defects).strip().lower() in ('auto', 'none'):
            defects = str(defects).strip().lower()
        else:
            defects = os.path.abspath(os.path.expanduser(str(defects)))
            if not os.path.isfile(defects):
                problems.append('--defects file not found: %s (give auto, none or a defect map file)' % defects)
    if thickness is not None and not 200 <= thickness <= 20000:
        problems.append('--thickness %s is not a plausible tomogram thickness in A (200-20000 A = 20-2000 nm)'
                        % thickness)
    set_values = {}
    for item in sets or []:                   # --set SECTION.KEY=VALUE (the GUI's Advanced card)
        k, eq, val = str(item).partition('=')
        if not eq:
            problems.append('--set %s: give SECTION.KEY=VALUE, e.g. recon.pretilt=auto' % item)
            continue
        y, why = config.advanced_value(k.strip(), val)
        if why:
            problems.append('--set ' + why)
        else:
            set_values[tuple(k.strip().split('.', 1))] = y
    gain_note, gain_warns = '', []
    if gain is not None and str(gain).strip().lower() == 'none':
        gain, gain_note = None, ' (--gain none)'
    elif gain is not None:
        gain = os.path.abspath(os.path.expanduser(gain))
        if not os.path.isfile(gain):
            problems.append('--gain file not found: %s' % gain)
    elif os.path.isdir(src):
        gain, gain_note, gain_warns = find_gain(src)

    ma_mode = config.normalize_ma_mode(missalignment) if missalignment else config.DEFAULT_MA_MODE
    text = config.render_template(name=name, src=src, work=work, raw_root=raw_root, site=site,
                                  envs=user['envs'], ma_models=user['missalignment_models'],
                                  tilt_axis=config.DEFAULT_TILT_AXIS if tilt_axis is None else tilt_axis,
                                  thickness=_num(config.DEFAULT_THICKNESS if thickness is None else thickness),
                                  date=datetime.date.today().isoformat(), ma_mode=ma_mode,
                                  apix=apix, dose=dose, gain_ref=gain, keep=keep, denoise=denoise,
                                  segment=segment, denoise_out=denoise_out, segment_out=segment_out)
    given = {k for k, v in (('site', site_given), ('name', name_given), ('raw_root', raw_root_given),
                            ('apix', apix), ('dose', dose), ('tilt_axis', tilt_axis), ('thickness', thickness),
                            ('gain', gain_given), ('keep', keep), ('denoise', denoise), ('segment', segment_given),
                            ('denoise_out', denoise_out), ('segment_out', segment_out),
                            ('missalignment', missalignment), ('defects', defects)) if v is not None}
    if defects is not None:
        text = re.sub(r'^  defects:.*$', lambda m: '  defects: %s   # given with --defects' % defects, text,
                      count=1, flags=re.M)
    text = set_lines(text, set_values)
    text, kept = _keep_old_values(old_text, text, given, forced=set(set_values))
    text = _keep_written_gain(old_text, text)

    log('')
    log('[1] Config that will be written:')
    log('')
    for l in text.rstrip('\n').split('\n'):
        log('    ' + l)

    log('')
    log('[2] Tools for site "%s" (from the config above):' % site)
    import yaml
    cfg = yaml.safe_load(text)
    cfg['missalignment']['mode'] = config.normalize_ma_mode(cfg['missalignment'].get('mode'))
    ax_problem = axis_problem((cfg.get('acquisition') or {}).get('tilt_axis'), src)
    if ax_problem:
        problems.append(ax_problem)
    n_fail, n_warn = check_tools(cfg, log)
    log('    tools: %d FAIL, %d WARN' % (n_fail, n_warn))

    log('')
    log('[3] Acquisition values:')
    log('    apix (frames)  : %s' % (apix if apix is not None else 'NOT SET (give --apix)'))
    log('    dose per tilt  : %s e/A^2' % (dose if dose is not None else 'NOT SET (give --dose)'))
    log('    gain reference : %s%s' % (gain or 'none (only fine if the movies are already gain-corrected)', gain_note))
    for w in gain_warns:
        log('    WARN: gain: %s' % w)
    log('    tilt axis      : %s' % ('%s (default)' % config.DEFAULT_TILT_AXIS if tilt_axis is None
                                    else '%s (given with --tilt-axis)' % tilt_axis))
    log('    thickness      : %s' % ('%s A (default, 300 nm)' % config.DEFAULT_THICKNESS if thickness is None
                                    else '%s A (given with --thickness)' % _num(thickness)))
    log('    frames per tilt: filled in by easiermode link --apply from the mdocs')
    log('    tilt series    : %s' % ('only those listed in %s (test run)' % keep if keep else 'all'))
    log('    MissAlignment  : %s' % ma_mode)
    log('    denoise        : %s' % (denoise.replace(',', ', then ') + (' (one after the other)' if ',' in denoise
                                                                        else '') if denoise and denoise != 'off'
                                    else 'off'))
    log('    segment        : %s' % (', '.join(segment) if segment else 'off'))
    dn_name = ('/, denoised_'.join(denoise.split(',')) if denoise and denoise != 'off' else 'iso')
    dn_name = 'denoised_%s' % dn_name
    log('    denoise output : %s' % (denoise_out or '%s/%s/ (default)' % (work, dn_name)))
    log('    segment output : %s' % (segment_out or '%s/segmented/ (default)' % work))

    changed = []
    if old_text is not None:
        changed = _changed_lines(old_text, text)
        log('')
        if kept:
            log('[4] kept from the existing config (option not given now): %s' % ', '.join(kept))
        if not changed:
            log('[4] %s already exists with the same values: nothing to change.' % target)
        else:
            log('[4] %s already exists. These lines change (old -> new); the old file is kept as a backup:'
                % target)
            for o, n in changed:
                log('    - %s' % o)
                log('    + %s' % n)
            log('    (values filled in later, like frames_per_tilt, are filled in again by easiermode link --apply)')

    log('')
    for w in gain_warns:
        log('WARN: gain: %s' % w)
    for p in problems:
        log('ERROR: %s' % p)
    if problems:
        log('RESULT: problems found. Nothing was written.')
        return 1
    if not apply:
        log('RESULT: dry-run. Nothing was written. Now you can run the same command with --apply to create %s' % target)
        return 0

    if old_text is not None and not changed:
        log('RESULT: config unchanged (already identical): %s' % target)
        return 0
    os.makedirs(work, exist_ok=True)
    if old_text is not None:
        backup = '%s.bak_%s' % (target, datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
        os.rename(target, backup)
        log('backup of the old config: %s' % backup)
    with open(target, 'x') as fh:          # 'x' = fail if the file appeared in the meantime
        fh.write(text)
    log('RESULT: wrote %s' % target)
    if apix is None or dose is None:
        log('Next: set the missing acquisition values in the config, then run: easiermode link --config %s' % target)
    else:
        log('Next: easiermode link --config %s   (dry-run first, then --apply)' % target)
    log.append_to(os.path.join(work, 'easiermode_init.log'))
    return 0
