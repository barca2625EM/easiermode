# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode link - build a clean easymode working folder from Krios raw data.

Driven by easiermode.yaml.

What it does
  1. Scans project.src ONCE (no repeated recursive scans).
  2. Keeps only real tilt-series mdocs: name ends with _ts_<digits>.mrc.mdoc
     (drops view / unsorted / tgt / *.mdoc~ and anything else).
  3. Parses each mdoc: tilts, SubFramePath, frames per tilt, dose, pixel size, mdoc tilt axis.
  4. Plans:  <work>/raw_frames/<movie>       -> symlink straight to the raw movie
             <work>/mdoc_clean/<TS>.mrc.mdoc -> copy with SubFramePath reduced to the basename
                                               and CR (Windows line ends) removed
  5. Dry-run by default: prints the plan and the numbers. Nothing is written.
     With --apply: creates the folders, links and clean mdocs, plus a CSV report and a log.

Safety
  - Never deletes or overwrites anything. An existing link that points elsewhere, or an existing
    clean mdoc with different content, is reported as a conflict and the run stops.
  - Refuses a work folder inside the raw-data root, and refuses link targets outside it.
  - --apply is refused while any tilt series has missing or ambiguous frames
    (set link.skip_incomplete: true, or --skip-incomplete, to leave those tilt series out).
  - Tilt series with fewer than link.min_tilts tilts (default 10; aborted acquisitions) are left out
    with a WARNING: AreTomo3 cannot align them and recon would stop at step 4. A clean mdoc of such a tilt series
    left from an earlier link (made before this rule) is not a conflict: --apply moves it to mdoc_clean_left_out/
    (and its tomostar to tomostar_left_out/), so recon does not process it. Nothing is deleted.

`check_link()` validates an existing working folder (used by `easiermode link --check`).
"""

import csv
import os
import re
import statistics

from .common import Log, fmt, is_under, median_or_none, pass_fail, to_float

FRAMES_DIR = 'raw_frames'
MDOC_DIR = 'mdoc_clean'
REPORT_CSV = 'easiermode_link_report.csv'
LOG_FILE = 'easiermode_link.log'

TS_MDOC_RE = re.compile(r'_ts_\d+\.mrc\.mdoc$')
TILT_MOVIE_RE = re.compile(r'_tilt_.*_angle_.*\.tiff?$', re.IGNORECASE)
JUNK_WORDS = ('view', 'unsorted', 'tgt')
AXIS_RE = re.compile(r'Tilt\s*axis\s*angle\s*=\s*([-+]?\d*\.?\d+)', re.IGNORECASE)
ZVALUE_RE = re.compile(r'^\s*\[\s*ZValue\s*=\s*(\d+)\s*\]')
MIN_TILTS = 10   # fewer tilts: an aborted acquisition; AreTomo3 skips it ("Too few tilt images")
KEYVAL_RE = re.compile(r'^\s*([A-Za-z][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$')


# --------------------------------------------------------------------------------------------
# parsing helpers
# --------------------------------------------------------------------------------------------

def scan_source(src):
    """One walk over src. Returns mdoc paths and a basename -> [paths] index of all other files."""
    mdocs = []
    files = {}
    n_files = 0
    for dirpath, dirnames, filenames in os.walk(src, followlinks=False):
        dirnames.sort()
        for name in sorted(filenames):
            n_files += 1
            full = os.path.join(dirpath, name)
            if name.endswith('.mdoc') or name.endswith('.mdoc~'):
                mdocs.append(full)
            else:
                files.setdefault(name, []).append(full)
    return mdocs, files, n_files


def classify_mdoc(name):
    """Return (keep, reason)."""
    low = name.lower()
    if name.endswith('~'):
        return False, 'backup (~)'
    for w in JUNK_WORDS:
        if w in low:
            return False, w
    if not TS_MDOC_RE.search(name):
        return False, 'not *_ts_NNN.mrc.mdoc'
    return True, ''


def parse_mdoc(path):
    """Parse a SerialEM mdoc. Returns dict with header info and a list of tilt sections."""
    with open(path, 'rb') as fh:
        raw = fh.read()
    text = raw.decode('latin-1')
    had_cr = '\r' in text
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')

    header = {}
    axis = None
    sections = []
    cur = None
    for line in lines:
        m = AXIS_RE.search(line)
        if m and axis is None:
            axis = float(m.group(1))
        mz = ZVALUE_RE.match(line)
        if mz:
            cur = {'ZValue': int(mz.group(1))}
            sections.append(cur)
            continue
        mk = KEYVAL_RE.match(line)
        if mk:
            key, val = mk.group(1), mk.group(2)
            if cur is None:
                header[key] = val
            else:
                cur[key] = val
    return {'lines': lines, 'had_cr': had_cr, 'header': header, 'axis': axis, 'sections': sections}


def frame_basename(subframepath):
    """Windows (X:\\a\\b\\file.tif) or POSIX path -> file.tif"""
    return re.split(r'[\\/]', subframepath.strip())[-1]


TS_NUM_RE = re.compile(r'(?<![A-Za-z0-9])TS_(\d+)_')


def ts_pad_width(names):
    """Digit width to pad TS numbers to, or None when every name already uses one width.
    TS_1 and TS_10 in one dataset can be confused by tools that match names by prefix, so all
    names get the same width (TS_1_ts_001 -> TS_01_ts_001)."""
    widths = {len(m.group(1)) for m in (TS_NUM_RE.match(n) for n in names) if m}
    return max(widths) if len(widths) > 1 else None


def renamer(width):
    """Function that pads every TS_<n>_ in a name to width digits (identity for width None)."""
    if not width:
        return lambda s: s
    return lambda s: TS_NUM_RE.sub(lambda m: 'TS_%0*d_' % (width, int(m.group(1))), s)


def clean_mdoc_text(lines, rename=None):
    rename = rename or (lambda s: s)
    out = []
    for line in lines:
        mk = KEYVAL_RE.match(line)
        if mk and mk.group(1) == 'SubFramePath':
            out.append('SubFramePath = ' + rename(frame_basename(mk.group(2))))
        else:
            out.append(line.rstrip('\r'))
    while out and out[-1] == '':
        out.pop()
    return '\n'.join(out) + '\n'


def read_keep_list(path, ts_names):
    """Keep a tilt series if its name appears in the file as a whole token.
    Works for a plain list (one name per line) and for star files (e.g. rlnTomoName
    TS_03_ts_003 or TS_03_ts_003_10.00Apx or TS_03_ts_003.tomostar)."""
    with open(path, 'r', errors='replace') as fh:
        text = fh.read()
    keep = set()
    for name in ts_names:
        if re.search(r'(?<![A-Za-z0-9])' + re.escape(name) + r'(?![0-9])', text):
            keep.add(name)
    return keep


# --------------------------------------------------------------------------------------------
# easiermode link
# --------------------------------------------------------------------------------------------

SET_ASIDE_DIR = 'mdoc_clean_left_out'


def _set_aside_short(work, mdoc_dir, names):
    """Move the clean mdoc (and tomostar/<ts>.tomostar) of each tilt series in names out of the way. Both are
    files easiermode wrote; an existing file at the destination is never overwritten."""
    moved = []
    for ts in names:
        for src, dest_dir in ((os.path.join(mdoc_dir, ts + '.mrc.mdoc'), os.path.join(work, SET_ASIDE_DIR)),
                              (os.path.join(work, 'tomostar', ts + '.tomostar'), os.path.join(work, 'tomostar_left_out'))):
            if not os.path.isfile(src):
                continue
            os.makedirs(dest_dir, exist_ok=True)
            dest = os.path.join(dest_dir, os.path.basename(src))
            if os.path.lexists(dest):
                dest += '.again'
            if not os.path.lexists(dest):
                os.rename(src, dest)
                moved.append(os.path.relpath(dest, work))
    return moved


def run_link(cfg, apply=False, skip_incomplete=None, keep=None, show=10):
    """Plan (and with apply=True, create) raw_frames/ and mdoc_clean/. Returns an exit code."""
    proj = cfg['project']
    acq = cfg.get('acquisition') or {}
    lcfg = cfg.get('link') or {}
    src = os.path.abspath(os.path.expanduser(proj['src']))
    work = os.path.abspath(os.path.expanduser(proj['work']))
    if not proj.get('raw_root'):
        print('ERROR: project.raw_root is missing in %s (the raw-data folder the links must point into)'
              % cfg.get('_path', 'easiermode.yaml'))
        return 1
    raw_root = os.path.abspath(os.path.expanduser(proj['raw_root']))
    keep = keep if keep is not None else lcfg.get('keep_list')
    if skip_incomplete is None:
        skip_incomplete = bool(lcfg.get('skip_incomplete', False))
    counting_apix = float(acq.get('counting_apix') or 1.85)
    min_tilts = lcfg.get('min_tilts', MIN_TILTS)
    min_tilts = MIN_TILTS if min_tilts is None else int(min_tilts)

    log = Log()
    fields = {'config': cfg.get('_path', '?'), 'src': src, 'work': work, 'raw-root': raw_root}
    if keep:
        fields['keep'] = os.path.abspath(keep)
    log.header('link', 'APPLY' if apply else 'DRY-RUN', **fields)

    # ---- safety checks on paths -------------------------------------------------------------
    if not os.path.isdir(src):
        log('ERROR: project.src is not a folder: %s' % src)
        return 2
    if not is_under(src, raw_root):
        log('ERROR: project.src is not inside project.raw_root. Refusing (links must point straight at raw data).')
        return 2
    if is_under(work, raw_root):
        log('ERROR: project.work is inside the raw-data root. Refusing to write there.')
        return 2

    # ---- 1. scan ----------------------------------------------------------------------------
    log('')
    log('[1] Scanning src once ...')
    mdoc_paths, file_index, n_files = scan_source(src)
    n_tilt_movies = sum(1 for n in file_index if TILT_MOVIE_RE.search(n))
    log('    files seen: %d   mdocs: %d   tilt movies (*_tilt_*_angle_*.tif): %d'
        % (n_files, len(mdoc_paths), n_tilt_movies))

    # ---- 2. classify mdocs ------------------------------------------------------------------
    kept, dropped = [], []
    for p in mdoc_paths:
        ok, why = classify_mdoc(os.path.basename(p))
        (kept if ok else dropped).append((p, why))
    log('')
    log('[2] mdoc selection: kept %d, dropped %d' % (len(kept), len(dropped)))
    reasons = {}
    for _, why in dropped:
        reasons[why] = reasons.get(why, 0) + 1
    for why, n in sorted(reasons.items()):
        log('    dropped (%s): %d' % (why, n))

    ts = {}
    dup_names = []
    for p, _ in kept:
        name = os.path.basename(p)[:-len('.mrc.mdoc')]
        if name in ts:
            dup_names.append(name)
        ts.setdefault(name, []).append(p)
    if dup_names:
        log('ERROR: the same tilt-series name occurs in more than one folder:')
        for n in sorted(set(dup_names)):
            for p in ts[n]:
                log('    %s' % p)
        log('Point project.src at a narrower folder. Nothing was written.')
        return 2

    names = sorted(ts)
    width = ts_pad_width(names)            # from ALL tilt series, so a test subset gets the same names
    rename = renamer(width)
    if keep:
        keep_set = read_keep_list(keep, names) | {n for n in names if read_keep_list(keep, [rename(n)])}
        log('    keep list: %d of %d tilt series named in %s' % (len(keep_set), len(names), os.path.basename(keep)))
        names = [n for n in names if n in keep_set]

    if not names:
        log('ERROR: no tilt-series mdocs left. Check project.src (and link.keep_list).')
        return 2

    # ---- name checks ------------------------------------------------------------------------
    warnings = []
    no_prefix = [n for n in names if not n.startswith('TS_')]
    if no_prefix:
        warnings.append('%d tilt series without the TS_ prefix (e.g. %s)' % (len(no_prefix), no_prefix[0]))
    renamed = [n for n in names if rename(n) != n]
    if renamed:
        log('    names: TS numbers have different digit widths -> padded to %d digits in the working folder '
            '(e.g. %s -> %s); %d tilt series renamed, raw files keep their names'
            % (width, renamed[0], rename(renamed[0]), len(renamed)))
    clash = {}
    for n in names:
        clash.setdefault(rename(n), []).append(n)
    clash = {k: v for k, v in clash.items() if len(v) > 1}
    if clash:
        k = sorted(clash)[0]
        log('ERROR: after padding the TS numbers, different tilt series get the same name (e.g. %s <- %s).'
            % (k, ', '.join(clash[k])))
        log('Point project.src at a narrower folder, or use link.keep_list. Nothing was written.')
        return 2

    # ---- 3. parse mdocs and plan ------------------------------------------------------------
    log('')
    log('[3] Parsing %d mdocs and matching frames ...' % len(names))
    frames_dir = os.path.join(work, FRAMES_DIR)
    mdoc_dir = os.path.join(work, MDOC_DIR)
    raw_root_real = os.path.realpath(raw_root)

    rows = []
    link_plan = {}     # link path -> target
    mdoc_plan = {}     # clean mdoc path -> text
    errors = []
    referenced = set()
    skipped_ts = []
    few_ts, few_names = [], set()

    for name in names:
        path = ts[name][0]
        md = parse_mdoc(path)
        secs = md['sections']
        tilts = [to_float(s.get('TiltAngle')) for s in secs]
        tilts = [t for t in tilts if t is not None]
        nsub = sorted({int(to_float(s['NumSubFrames'])) for s in secs
                       if 'NumSubFrames' in s and to_float(s['NumSubFrames']) is not None})
        exp_t = [to_float(s.get('ExposureTime')) for s in secs]
        drate = [to_float(s.get('DoseRate')) for s in secs]
        edose = [to_float(s.get('ExposureDose')) for s in secs]
        dpt = [r * t / counting_apix ** 2 for r, t in zip(drate, exp_t) if r is not None and t is not None]
        pix = to_float(md['header'].get('PixelSpacing'))

        missing, ambiguous, odd_name, ts_links = [], [], [], {}
        n_refs = 0
        for s in secs:
            sfp = s.get('SubFramePath')
            if not sfp:
                continue
            n_refs += 1
            base = frame_basename(sfp)
            hits = file_index.get(base, [])
            if not hits:
                missing.append(base)
                continue
            if len(hits) > 1:
                ambiguous.append(base)
                continue
            source = hits[0]
            target = os.path.realpath(source) if os.path.islink(source) else source
            if not is_under(target, raw_root_real) and not is_under(target, raw_root):
                errors.append('%s: frame %s resolves outside raw-root (%s)' % (name, base, target))
                continue
            if not TILT_MOVIE_RE.search(base):
                odd_name.append(base)
            ts_links[os.path.join(frames_dir, rename(base))] = (target, base)

        n_no_ref = len(secs) - n_refs
        incomplete = bool(missing or ambiguous or n_no_ref)
        status = 'OK'
        if len(secs) < min_tilts:
            status = 'SKIPPED'
            few_ts.append('%s (%d)' % (rename(name), len(secs)))
            few_names.add(rename(name))
        elif incomplete:
            status = 'INCOMPLETE'
            if skip_incomplete:
                status = 'SKIPPED'
                skipped_ts.append(rename(name))
        if odd_name:
            warnings.append('%s: %d referenced frames do not match *_tilt_*_angle_*.tif (e.g. %s)'
                            % (name, len(odd_name), odd_name[0]))

        if status != 'SKIPPED':
            for lp, (tg, base) in ts_links.items():
                if lp in link_plan and link_plan[lp] != tg:
                    errors.append('%s: two different sources for %s' % (name, os.path.basename(lp)))
                link_plan[lp] = tg
                referenced.add(base)
            mdoc_plan[os.path.join(mdoc_dir, rename(name) + '.mrc.mdoc')] = clean_mdoc_text(md['lines'], rename)
            if incomplete:
                if missing:
                    errors.append('%s: %d frames missing (e.g. %s)' % (name, len(missing), missing[0]))
                if ambiguous:
                    errors.append('%s: %d frames found in more than one folder (e.g. %s)'
                                  % (name, len(ambiguous), ambiguous[0]))
                if n_no_ref:
                    errors.append('%s: %d tilt sections without SubFramePath' % (name, n_no_ref))

        rows.append({
            'ts': rename(name),
            'raw_name': name,
            'status': status,
            'n_tilts': len(secs),
            'tilt_min': fmt(min(tilts), 1) if tilts else '',
            'tilt_max': fmt(max(tilts), 1) if tilts else '',
            'frames_referenced': n_refs,
            'frames_missing': len(missing),
            'frames_ambiguous': len(ambiguous),
            'frames_per_tilt': ';'.join(str(x) for x in nsub),
            'mdoc_pixel_A': fmt(pix, 4) if pix is not None else '',
            'mdoc_tilt_axis': fmt(md['axis'], 2) if md['axis'] is not None else '',
            'exposure_time_s': fmt(median_or_none(exp_t), 3),
            'dose_rate_e_per_px_s': fmt(median_or_none(drate), 3),
            'mdoc_exposure_dose': fmt(median_or_none(edose), 3),
            'dose_per_tilt_est': fmt(median_or_none(dpt), 3),
            'had_crlf': 'yes' if md['had_cr'] else 'no',
            'mdoc_source': path,
        })

    if not mdoc_plan:
        log('ERROR: every tilt series was left out (fewer than %d tilts, or incomplete). Nothing was written.'
            % min_tilts)
        return 2

    # ---- 4. compare plan with what already exists -------------------------------------------
    to_link, link_ok, conflicts, set_aside = [], 0, [], []
    for lp in sorted(link_plan):
        tg = link_plan[lp]
        if os.path.islink(lp):
            if os.readlink(lp) == tg:
                link_ok += 1
            else:
                conflicts.append('link exists but points elsewhere: %s -> %s' % (lp, os.readlink(lp)))
        elif os.path.lexists(lp):
            conflicts.append('a regular file/folder already exists: %s' % lp)
        else:
            to_link.append(lp)

    if os.path.isdir(mdoc_dir):
        for n in sorted(os.listdir(mdoc_dir)):
            if os.path.join(mdoc_dir, n) not in mdoc_plan and n.endswith('.mdoc'):
                if n.endswith('.mrc.mdoc') and n[:-len('.mrc.mdoc')] in few_names:
                    set_aside.append(n[:-len('.mrc.mdoc')])     # too few tilts now: moved aside, not a conflict
                    continue
                conflicts.append('%s is in %s but not in this plan (left from an earlier link with other names or '
                                 'another keep list); recon would process it too. Start in a new work folder.'
                                 % (n, mdoc_dir))
    to_write, mdoc_ok = [], 0
    for mp in sorted(mdoc_plan):
        if os.path.lexists(mp):
            with open(mp, 'r', encoding='latin-1', newline='') as fh:
                if fh.read() == mdoc_plan[mp]:
                    mdoc_ok += 1
                else:
                    conflicts.append('clean mdoc exists with different content: %s' % mp)
        else:
            to_write.append(mp)

    # ---- 5. summary for the scientist -------------------------------------------------------
    used = [r for r in rows if r['status'] != 'SKIPPED']
    log('')
    log('[4] Tilt-series summary (used: %d, skipped: %d)' % (len(used), len(skipped_ts) + len(few_ts)))
    ntilt = [r['n_tilts'] for r in used]
    if ntilt:
        counts = {}
        for n in ntilt:
            counts[n] = counts.get(n, 0) + 1
        log('    tilts per series: ' + ', '.join('%d tilts x %d' % (k, v) for k, v in sorted(counts.items())))
    fpt = sorted({r['frames_per_tilt'] for r in used})
    fcount = {}
    for r in used:
        fcount[r['frames_per_tilt'] or 'n/a'] = fcount.get(r['frames_per_tilt'] or 'n/a', 0) + 1
    log('    frames per tilt (mdoc NumSubFrames): %s   (motion uses 20 time points for every movie)'
        % ', '.join('%s x %d' % (k, v) for k, v in sorted(fcount.items())))
    pixs = sorted({r['mdoc_pixel_A'] for r in used})
    log('    mdoc PixelSpacing: %s   (Krios K3 super-res calibrated value is 0.925)' % ', '.join(x or 'n/a' for x in pixs))
    axes = sorted({r['mdoc_tilt_axis'] for r in used})
    log('    mdoc tilt axis: %s   (pass the AreTomo-tested axis to --axis, not this value)'
        % ', '.join(x or 'n/a' for x in axes))
    dvals = [to_float(r['dose_per_tilt_est']) for r in used if to_float(r['dose_per_tilt_est']) is not None]
    if dvals:
        d_med = statistics.median(dvals)
        log('    dose per tilt (DoseRate x ExposureTime / %.3f^2): median %.3f, range %.3f - %.3f e/A^2'
            % (counting_apix, d_med, min(dvals), max(dvals)))
        try:
            nf = int(fpt[0]) if len(fpt) == 1 and fpt[0] else None
        except ValueError:
            nf = None
        if nf:
            log('    dose per frame (per tilt / %d frames): %.4f e/A^2' % (nf, d_med / nf))
    else:
        log('    dose per tilt: could not be estimated (no DoseRate/ExposureTime in mdocs)')
    ed = [to_float(r['mdoc_exposure_dose']) for r in used if to_float(r['mdoc_exposure_dose']) is not None]
    if ed and statistics.median(ed) == 0:
        log('    note: mdoc ExposureDose is 0 (expected on Krios); use the estimate above')
    crlf = sum(1 for r in used if r['had_crlf'] == 'yes')
    log('    mdocs with Windows line ends (CRLF), cleaned: %d' % crlf)

    # values in the config that disagree with the data
    cfg_fpt = acq.get('frames_per_tilt')
    if cfg_fpt and len(fpt) == 1 and fpt[0] and str(cfg_fpt) != fpt[0]:
        warnings.append('acquisition.frames_per_tilt in the config (%s) differs from the mdocs (%s)' % (cfg_fpt, fpt[0]))

    # easiermode is tested only with SerialEM + PACEtomo, TIFF movies from a Gatan K3 (super-resolution)
    other = sorted({os.path.splitext(n)[1].lower() or '(none)' for n in referenced} - {'.tif', '.tiff'})
    if other:
        warnings.insert(0, 'movies in %s format: easiermode is built and tested ONLY for TIFF movies from a Gatan K3 '
                           '(super-resolution, SerialEM + PACEtomo). Other cameras and formats (Falcon MRC/EER, '
                           'Tomo5/EPU) are '
                           'NOT tested: the gain, pixel binning, EER frame grouping and tilt axis may be wrong. '
                           'Check the results carefully.' % ', '.join(other))

    unref = sorted(n for n in file_index if TILT_MOVIE_RE.search(n) and n not in referenced)
    log('')
    log('[5] Frames')
    log('    links planned: %d   (new: %d, already correct: %d)' % (len(link_plan), len(to_link), link_ok))
    log('    tilt movies in src not used by any kept mdoc: %d' % len(unref))
    for n in unref[:show]:
        log('      %s' % n)
    if len(unref) > show:
        log('      ... (%d more)' % (len(unref) - show))
    if to_link:
        log('    example links:')
        for lp in to_link[:3]:
            log('      %s -> %s' % (lp, link_plan[lp]))
    log('    clean mdocs planned: %d   (new: %d, already identical: %d)' % (len(mdoc_plan), len(to_write), mdoc_ok))

    log('')
    log('[6] Checks')
    n_missing = sum(r['frames_missing'] for r in used)
    log('    n clean mdocs == n tilt series used : %s (%d == %d)'
        % (pass_fail(len(mdoc_plan) == len(used)), len(mdoc_plan), len(used)))
    log('    missing frames                       : %s (%d)' % (pass_fail(n_missing == 0), n_missing))
    log('    conflicts with existing files        : %s (%d)' % (pass_fail(not conflicts), len(conflicts)))
    if skipped_ts:
        log('    skipped (incomplete) tilt series     : %d -> %s' % (len(skipped_ts), ', '.join(skipped_ts[:show])))
    if few_ts:
        warnings.insert(0, '%d tilt series left out: fewer than %d tilts (link.min_tilts; aborted acquisitions, '
                           'AreTomo3 cannot align them): %s' % (len(few_ts), min_tilts, ', '.join(few_ts[:show])))

    for w in warnings[:show * 2]:
        log('    WARNING: %s' % w)
    for e in errors[:show * 2]:
        log('    ERROR: %s' % e)
    if len(errors) > show * 2:
        log('    ... (%d more errors, see the report CSV)' % (len(errors) - show * 2))
    if set_aside:
        log('    NOTE: clean mdocs of %d tilt series with too few tilts are left from an earlier link: %s. --apply '
            'moves them to %s (and their tomostar files to tomostar_left_out/), so recon does not process them.'
            % (len(set_aside), ', '.join(set_aside[:show]), SET_ASIDE_DIR))
    for c in conflicts[:show]:
        log('    CONFLICT: %s' % c)
    if len(conflicts) > show:
        log('    ... (%d more conflicts)' % (len(conflicts) - show))

    blocked = bool(errors or conflicts)

    # ---- 6. dry-run ends here ---------------------------------------------------------------
    if not apply:
        log('')
        if blocked:
            log('RESULT: problems found (see ERROR / CONFLICT above). --apply would be refused.')
        else:
            log('RESULT: plan is clean. Nothing was written (dry-run).')
            log('To create %d links and %d clean mdocs, re-run the same command with --apply.'
                % (len(to_link), len(to_write)))
        return 1 if blocked else 0

    if blocked:
        log('')
        log('RESULT: --apply refused because of the problems above. Nothing was written.')
        return 1

    # ---- 7. apply ---------------------------------------------------------------------------
    log('')
    log('[7] Applying ...')
    os.makedirs(frames_dir, exist_ok=True)
    os.makedirs(mdoc_dir, exist_ok=True)
    made = 0
    for lp in to_link:
        os.symlink(link_plan[lp], lp)
        made += 1
    written = 0
    for mp in to_write:
        with open(mp, 'w', encoding='latin-1', newline='') as fh:
            fh.write(mdoc_plan[mp])
        written += 1

    moved = _set_aside_short(work, mdoc_dir, set_aside)
    if moved:
        log('    moved aside (too few tilts): %s' % ', '.join(moved))
    broken = [lp for lp in link_plan if not os.path.exists(lp)]
    log('    links created: %d   clean mdocs written: %d   broken links after apply: %d'
        % (made, written, len(broken)))

    report = os.path.join(work, REPORT_CSV)
    with open(report, 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow(r)
    log('    report: %s' % report)
    if len(fpt) == 1 and fpt[0] and cfg.get('_path'):
        from .config import set_if_null
        log('    ' + set_if_null(cfg['_path'], 'frames_per_tilt', fpt[0], 'from the mdocs (easiermode link)'))
    log('RESULT: %s' % ('done' if not broken else 'done, but some links are broken - check the log'))

    logpath = os.path.join(work, LOG_FILE)
    log.append_to(logpath)
    print('    log appended: %s' % logpath)
    return 0 if not broken else 1


# --------------------------------------------------------------------------------------------
# easiermode link --check
# --------------------------------------------------------------------------------------------

def read_report(work):
    """Rows of easiermode_link_report.csv, or None if it does not exist."""
    path = os.path.join(work, REPORT_CSV)
    if not os.path.isfile(path):
        return None
    with open(path, newline='') as fh:
        return list(csv.DictReader(fh))


def check_link(cfg, show=10):
    """Validate an existing working folder without rescanning the raw data. Returns an exit code.

    Checks: report present; n clean mdocs == n tilt series used; no junk mdocs in mdoc_clean/;
    every SubFramePath of every clean mdoc has a link in raw_frames/; every link is a symlink with
    an absolute target inside raw_root that exists (one stat per link); no extra files.
    """
    proj = cfg['project']
    work = os.path.abspath(os.path.expanduser(proj['work']))
    if not proj.get('raw_root'):
        print('ERROR: project.raw_root is missing in %s (the raw-data folder the links must point into)'
              % cfg.get('_path', 'easiermode.yaml'))
        return 1
    raw_root = os.path.abspath(os.path.expanduser(proj['raw_root']))
    frames_dir = os.path.join(work, FRAMES_DIR)
    mdoc_dir = os.path.join(work, MDOC_DIR)

    log = Log()
    log.header('link --check', None, config=cfg.get('_path', '?'), work=work, **{'raw-root': raw_root})

    rows = read_report(work)
    if rows is None:
        log('ERROR: %s not found. Run easiermode link --apply first.' % os.path.join(work, REPORT_CSV))
        return 2
    used = [r['ts'] for r in rows if r['status'] != 'SKIPPED']
    if not os.path.isdir(mdoc_dir) or not os.path.isdir(frames_dir):
        log('ERROR: %s or %s is missing.' % (mdoc_dir, frames_dir))
        return 2

    mdoc_names = sorted(os.listdir(mdoc_dir))
    frame_names = set(os.listdir(frames_dir))
    junk = [n for n in mdoc_names if not classify_mdoc(n)[0]]
    ts_in_folder = sorted(n[:-len('.mrc.mdoc')] for n in mdoc_names if classify_mdoc(n)[0])

    needed = set()
    for n in ts_in_folder:
        md = parse_mdoc(os.path.join(mdoc_dir, n + '.mrc.mdoc'))
        for s in md['sections']:
            if s.get('SubFramePath'):
                needed.add(frame_basename(s['SubFramePath']))
    missing = sorted(needed - frame_names)
    extra = sorted(frame_names - needed)

    not_link, relative, outside, broken = [], [], [], []
    for n in sorted(frame_names):
        p = os.path.join(frames_dir, n)
        if not os.path.islink(p):
            not_link.append(n)
            continue
        tg = os.readlink(p)
        if not os.path.isabs(tg):
            relative.append(n)
        if not is_under(tg, raw_root):
            outside.append(n)
        if not os.path.exists(p):
            broken.append(n)

    log('')
    log('tilt series in report (used): %d   clean mdocs: %d   links: %d   frames needed by mdocs: %d'
        % (len(used), len(ts_in_folder), len(frame_names), len(needed)))
    checks = [
        ('n clean mdocs == n tilt series used', set(ts_in_folder) == set(used), '%d vs %d' % (len(ts_in_folder), len(used))),
        ('no junk mdocs (view/unsorted/tgt/~)', not junk, len(junk)),
        ('frames needed but not linked', not missing, len(missing)),
        ('entries in raw_frames that are not symlinks', not not_link, len(not_link)),
        ('links with a relative target', not relative, len(relative)),
        ('links pointing outside raw_root', not outside, len(outside)),
        ('broken links (target missing)', not broken, len(broken)),
    ]
    for label, ok, val in checks:
        log('    %-45s: %s (%s)' % (label, pass_fail(ok), val))
    if extra:
        log('    note: %d links not referenced by any clean mdoc (e.g. %s)' % (len(extra), extra[0]))
    for label, lst in (('junk mdoc', junk), ('not linked', missing), ('not a symlink', not_link),
                       ('relative', relative), ('outside raw_root', outside), ('broken', broken)):
        for n in lst[:show]:
            log('      %s: %s' % (label, n))
    ok = all(c[1] for c in checks)
    log('')
    log('RESULT: %s' % ('link folder is valid' if ok else 'problems found (see FAIL above)'))
    return 0 if ok else 1
