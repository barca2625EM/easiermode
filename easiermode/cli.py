# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
# easiermode command line.
#
# init/link/gain/status are light work (config, symlinks, small text files, folder listings) and may run
# on a submit node or the workstation. recon is heavy GPU work: it runs directly only on a workstation;
# on the cluster it must be submitted through Slurm: easiermode sbatch writes the job script.
# axis is light (small text files).
# destripe and level read and write every tomogram (CPU): on the cluster only inside a job / interactive session.
# post (denoise/segment) is GPU work too: same rule as recon.

import argparse
import os
import sys

from . import __version__
from . import config as cfgmod


def _load(args):
    path = cfgmod.find_config(args.config)
    try:
        return cfgmod.load(path)
    except cfgmod.ConfigError as e:
        print('ERROR: %s' % e)
        sys.exit(2)


def cmd_setup(args):
    from .settings import run_setup
    envs = {'easymode': args.easymode, 'warp': args.warp, 'missalignment': args.missalignment_env,
            'aretomo3': args.aretomo3}
    return run_setup(site=args.site, tools_root=args.tools_root, envs=envs,
                     models=args.models, apply=args.apply, replace=args.replace, partition=args.partition)


def _methods_arg(text):
    """--method: one denoise method or several with commas (icecream,cryocare_icecream): run one after the other."""
    from .post import PostError, method_list
    try:
        return ','.join(method_list(text))
    except PostError as e:
        raise argparse.ArgumentTypeError(str(e))


def _denoise_arg(text):
    """init --denoise: off, or one or more methods with commas."""
    return 'off' if str(text).strip().lower() in ('off', '') else _methods_arg(text)


def _axis_arg(text):
    if str(text).strip().lower() == 'measure':
        return 'measure'
    try:
        return float(text)
    except ValueError:
        raise argparse.ArgumentTypeError('give the tilt axis in degrees, or measure')


def _init_kwargs(args):
    return dict(src=args.src, work=args.work, name=args.name, raw_root=args.raw_root,
                site=args.site, missalignment=args.missalignment,
                apix=args.apix, dose=args.dose, gain=args.gain, keep=args.keep, denoise=args.denoise,
                segment=args.segment, denoise_out=args.denoise_out, segment_out=args.segment_out,
                tilt_axis=args.tilt_axis, thickness=args.thickness,
                defects=getattr(args, 'defects', None), sets=getattr(args, 'set', None))


def cmd_init(args):
    from .init import run_init
    return run_init(apply=args.apply, **_init_kwargs(args))


def cmd_run(args):
    from .run import run_all
    return run_all(_init_kwargs(args), apply=args.apply, chain=args.chain, tools_root=args.tools_root)


def cmd_link(args):
    from .link import check_link, run_link
    cfg = _load(args)
    if args.check:
        return check_link(cfg, show=args.show)
    return run_link(cfg, apply=args.apply, skip_incomplete=True if args.skip_incomplete else None,
                    keep=args.keep, show=args.show)


def cmd_gain(args):
    from .gain import run_gain
    orientation = None if args.orientation == 'test' else args.orientation
    return run_gain(_load(args), ref=args.ref, n_movies=args.n_movies, apply=args.apply,
                    orientation=orientation)


def cmd_defects(args):
    from .defects import run_defects
    cfg = _load(args)
    if str(cfg.get('site', '')).strip() == 'hpc' and not os.environ.get('SLURM_JOB_ID'):
        print('ERROR: easiermode defects reads many movies: not on an HPC submit node. Run it in an interactive '
              'session (srun), or leave acquisition.defects: auto and the reconstruction job does it.')
        return 1
    return run_defects(cfg, n_movies=args.n_movies, apply=args.apply)


def _guard(args, what):
    from .slurm import hpc_guard
    cfg = _load(args)
    msg = hpc_guard(cfg, what) if args.apply else None
    if msg:
        print('ERROR: ' + msg)
        sys.exit(1)
    return cfg


def cmd_recon(args):
    from .recon import run_recon
    return run_recon(_guard(args, 'recon'), apply=args.apply, steps=args.steps, force_align=args.force_align,
                     allow_failed=args.allow_failed, engine=args.engine, denoise=args.denoise,
                     segment=args.segment)


def cmd_resume(args):
    from .progress import run_resume
    return run_resume(_guard(args, 'recon'), apply=args.apply, force=args.force)


def cmd_post(args):
    from .post import run_post
    cfg = _guard(args, 'post')
    if args.features or args.segment_input:     # for this run only; easiermode.yaml is not changed
        cfg['segment'] = dict(cfg.get('segment') or {})
        if args.features:
            cfg['segment']['features'] = [f for f in args.features.replace(',', ' ').split() if f]
        if args.segment_input:
            cfg['segment']['input'] = args.segment_input
    if args.destripe_first is not None:         # for this run only
        cfg['denoise'] = dict(cfg.get('denoise') or {}, destripe_first=args.destripe_first)
    for key in ('icecream_iterations', 'icecream_crop'):     # for this run only
        if getattr(args, key, None):
            cfg['denoise'] = dict(cfg.get('denoise') or {}, **{key: getattr(args, key)})
    ts = args.ts
    if args.best:
        from .status import best_tomograms
        work = os.path.abspath(os.path.expanduser(cfg['project']['work']))
        best, _ = best_tomograms(work, n=args.best)
        if not best:
            print('ERROR: --best needs the validation report %s (run easiermode validate --apply first)'
                  % os.path.join(work, 'validation', 'validation.csv'))
            return 2
        ts = (ts or []) + [r['tilt_series'] for r in best]
        print('--best %d: %s' % (args.best, ' '.join(r['tilt_series'] for r in best)))
    return run_post(cfg, apply=args.apply, denoise=args.denoise, segment=args.segment, method=args.method, ts=ts)


def _add_post_switches(s):
    s.add_argument('--denoise', dest='denoise', action='store_true', default=None,
                   help='run easymode denoise after reconstruction (overrides denoise.enabled)')
    s.add_argument('--no-denoise', dest='denoise', action='store_false', help='skip denoise')
    s.add_argument('--segment', dest='segment', action='store_true', default=None,
                   help='run easymode segment (segment.features) after denoise (overrides segment.enabled)')
    s.add_argument('--no-segment', dest='segment', action='store_false', help='skip segment')


def cmd_destripe(args):
    from .destripe import run_destripe
    return run_destripe(_load(args), inp=args.input, apply=args.apply, method=args.method)


def cmd_level(args):
    from .level import run_level
    return run_level(_load(args), inp=args.input, apply=args.apply, method=args.method, both=args.both, ts=args.ts)


def cmd_axis(args):
    from .axis import measure_axis, run_axis
    cfg = _load(args)
    if args.measure:
        from .common import Log
        log = Log()
        log.header('axis --measure', 'APPLY' if args.apply else 'DRY-RUN', config=cfg.get('_path', '?'))
        rc, res = measure_axis(cfg, apply=args.apply, n=args.n, say=log)
        if res:
            log('RESULT: measured tilt axis %.1f. To use it: easiermode init ... --tilt-axis %.1f --apply (or the '
                'same easiermode run command with --tilt-axis %.1f)' % (res['value'], res['value'], res['value']))
        return rc
    return run_axis(cfg, apply=args.apply, tol=args.tol, show=args.show)


def cmd_sbatch(args):
    from .slurm import run_sbatch
    return run_sbatch(_load(args), job=args.job, apply=args.apply, steps=args.steps, chain=args.chain,
                      denoise=args.denoise,
                      segment=args.segment, method=args.method)


def cmd_wrapper(args):
    from .wrapper import run_wrapper
    return run_wrapper(_load(args), apply=args.apply, restore=args.restore)


def cmd_validate(args):
    from .validate import run_validate
    return run_validate(_load(args), apply=args.apply, show=args.show)


def cmd_status(args):
    if args.post_job:
        from .status import run_post_job
        return run_post_job(_load(args))
    from .status import run_status
    return run_status(_load(args), tools=args.tools)


def cmd_gui(args):
    from .gui import main as gui_main
    return gui_main(args.work)


def cmd_view(args):
    from .viewer import main as view_main
    return view_main(args.folder)


def cmd_copy_view(args):
    from .copyview import run_copy_view
    what = [w.strip() for w in args.what.split(',') if w.strip()] if args.what else None
    return run_copy_view(args.work, args.to, what=what, apply=args.apply)


def cmd_export(args):
    from .export import run_export
    opts = {k: v for k, v in (('step', args.every), ('size', args.height), ('ms', args.ms),
                              ('quality', args.quality)) if v}
    if args.slices is not None:
        opts['half'] = args.slices // 2                    # 0: all slices
    return run_export(args.work, fmt=args.format, version=args.version, compare=args.compare, to=args.to,
                      all_ts=args.all, redo=args.redo, apply=args.apply, opts=opts)


def cmd_video(args):
    from .video import run_video
    return run_video(args.work, ts_list=args.ts, like_ts=args.like, version=args.version, to=args.to,
                     apply=args.apply)


def cmd_maps(args):
    from .viewer import maps_main
    return maps_main(args.folder)


def version_text():
    """easiermode --version: the version, then where this easiermode and its tools are (so nobody has to know the
    paths: run it and paste the output)."""
    from .settings import settings_path
    lines = ['easiermode %s' % __version__, '  easiermode folder : %s' % cfgmod.REPO_DIR]
    path = settings_path()
    try:
        import yaml
        with open(path) as fh:
            envs = (yaml.safe_load(fh) or {}).get('envs') or {}
    except FileNotFoundError:
        lines.append('  settings          : none yet (%s; written by easiermode setup)' % path)
        return '\n'.join(lines)
    except Exception as e:                       # unreadable settings must not break --version
        lines.append('  settings          : %s cannot be read (%s)' % (path, e))
        return '\n'.join(lines)
    lines.append('  settings          : %s' % path)
    em = str(envs.get('easymode') or '')
    if em.rstrip(os.sep).endswith(os.path.join('envs', 'easymode')):
        lines.append('  tools folder      : %s' % os.path.dirname(os.path.dirname(em.rstrip(os.sep))))
    else:
        for k in ('easymode', 'warp', 'missalignment', 'aretomo3'):
            lines.append('  %-17s : %s' % (k, envs.get(k) or 'not set'))
    return '\n'.join(lines)


class _Version(argparse.Action):
    def __init__(self, option_strings, dest=argparse.SUPPRESS, default=argparse.SUPPRESS, help=None):
        super().__init__(option_strings=option_strings, dest=dest, default=default, nargs=0, help=help)

    def __call__(self, parser, namespace, values, option_string=None):
        print(version_text())
        parser.exit()


def build_parser():
    p = argparse.ArgumentParser(
        prog='easiermode',
        description='easiermode %s - cryo-ET raw data -> clean working folder -> easymode reconstruction. '
                    'Commands that create files are dry-run unless --apply is given.' % __version__)
    p.add_argument('--version', action=_Version, help='show the version, the easiermode folder and the tools folder')
    sub = p.add_subparsers(dest='command', metavar='command')
    sub.required = True

    s = sub.add_parser('setup', help='once per user: write ~/.easiermode/settings.yaml (where your tools are); '
                                     'easiermode init needs it (dry-run unless --apply)')
    s.add_argument('--site', choices=list(cfgmod.SITE_NAMES), default=None,
                   help='workstation or hpc (default: hpc if Slurm is found here, else workstation)')
    s.add_argument('--tools-root', default=None,
                   help='folder of a tool install made by scripts/install_tools.sh (shared or your own); '
                        '(USER_GUIDE.md 3c; default: <repo>/tools if installed there); required unless all four tools are given one by one')
    s.add_argument('--easymode', default=None, help='easymode env (name or path), overrides --tools-root')
    s.add_argument('--warp', default=None, help='WarpTools env (name or path)')
    s.add_argument('--missalignment-env', dest='missalignment_env', default=None,
                   help='miss-alignment env (name or path)')
    s.add_argument('--aretomo3', default=None, help='AreTomo3 executable')
    s.add_argument('--models', default=None, help='MissAlignment pretrained models (default: <repo>/models/missalignment)')
    s.add_argument('--partition', default=None,
                   help='Slurm partition of your GPU nodes, for sbatch jobs (default: the partition of the Slurm job '
                        'setup runs in, e.g. an interactive GPU session; else the one already set)')
    s.add_argument('--replace', action='store_true', help='(no longer needed: --apply replaces changed settings and keeps the old file as .bak)')
    s.add_argument('--apply', action='store_true', help='actually write the settings file')
    s.set_defaults(func=cmd_setup)

    s = sub.add_parser('init', help='write <work>/easiermode.yaml and check tools (dry-run unless --apply)')
    s.add_argument('--src', required=True, help='raw dataset folder of THIS project (read only; links point into it)')
    s.add_argument('--work', required=True, help='project working folder')
    s.add_argument('--raw-root', default=None,
                   help='optional: a folder above --src that links may point into (default: --src itself)')
    s.add_argument('--name', default=None, help='project name (default: name of the work folder)')
    s.add_argument('--apix', type=float, default=None, help='pixel size of the movie frames in A (Krios K3 super-res: 0.925)')
    s.add_argument('--dose', type=float, default=None, help='exposure per TILT in e/A^2 (not per frame, not total)')
    s.add_argument('--gain', default=None, help='gain reference file (.dm4/.mrc/.tif); default: found automatically in the raw '
                        'folder or its parent (several: the one in use when the data was collected, by date); none = no gain')
    s.add_argument('--keep', default=None, help='text file with tilt-series names: link only these (e.g. a 2-TS test)')
    s.add_argument('--denoise', default=None, type=_denoise_arg, metavar='off|METHOD[,METHOD...]',
                   help='denoise after recon: iso (IsoNet2-like, fills missing wedge), ddw, n2n, cryocare (trained on this dataset), icecream (trained here, also fills the wedge; slow), cryocare_icecream (IceCream on cryoCARE-denoised halves), cryocare_iso (iso on the cryoCARE tomograms); '
                        'several with commas run one after the other (e.g. icecream,cryocare_icecream); or off (default)')
    s.add_argument('--segment', default=None,
                   help='easymode features to segment after recon, comma separated (e.g. membrane,ribosome), or off')
    s.add_argument('--denoise-out', default=None,
                   help='optional: folder for denoised tomograms (default: <work>/denoised_<method>/; a bare name is put in <work>)')
    s.add_argument('--segment-out', default=None,
                   help='optional: folder for segmentations (default: <work>/segmented/; a bare name is put in <work>)')
    s.add_argument('--site', choices=list(cfgmod.SITE_NAMES), default=None,
                   help='workstation or hpc (default: site of easiermode setup)')
    s.add_argument('--tilt-axis', type=float, default=None,
                   help='tilt axis in degrees (default %s, Krios K3); only for data from another microscope'
                        % cfgmod.DEFAULT_TILT_AXIS)
    s.add_argument('--thickness', type=float, default=None,
                   help='tomogram thickness in A (default %s = 300 nm); e.g. 2000 for a thin lamella, '
                        '5000 for a thick sample' % cfgmod.DEFAULT_THICKNESS)
    s.add_argument('--missalignment', choices=list(cfgmod.MA_MODES), default=None,
                   help='MissAlignment after AreTomo3: off (default, skip), pretrained (easymode models, '
                        'no training) or train (own models, days of GPU time)')
    s.add_argument('--apply', action='store_true', help='actually write the config')
    s.add_argument('--set', action='append', default=None, metavar='SECTION.KEY=VALUE',
                   help='an advanced setting into easiermode.yaml (repeat for several), e.g. recon.pretilt=auto, '
                        'recon.m_grid=3x3x20, compute.gpus=0,1; empty VALUE = null. Known: %s'
                        % ', '.join(cfgmod.ADVANCED_KEYS))
    s.set_defaults(func=cmd_init)

    s = sub.add_parser('run', help='everything in one command: init, link, link check, gain, wrapper, recon '
                                   '(stops at the first real problem; dry-run unless --apply)')
    s.add_argument('--src', required=True, help='raw dataset folder of THIS project (read only; links point into it)')
    s.add_argument('--work', required=True, help='project working folder')
    s.add_argument('--raw-root', default=None,
                   help='optional: a folder above --src that links may point into (default: --src itself)')
    s.add_argument('--name', default=None, help='project name (default: name of the work folder)')
    s.add_argument('--apix', type=float, default=None, help='pixel size of the movie frames in A (Krios K3 super-res: 0.925)')
    s.add_argument('--dose', type=float, default=None, help='exposure per TILT in e/A^2 (not per frame, not total)')
    s.add_argument('--gain', default=None, help='gain reference file (.dm4/.mrc/.tif); default: found automatically in the raw '
                        'folder or its parent (several: the one in use when the data was collected, by date); none = no gain')
    s.add_argument('--keep', default=None, help='text file with tilt-series names: link only these (e.g. a 2-TS test)')
    s.add_argument('--denoise', default=None, type=_denoise_arg, metavar='off|METHOD[,METHOD...]',
                   help='denoise after recon: iso (IsoNet2-like, fills missing wedge), ddw, n2n, cryocare (trained on this dataset), icecream (trained here, also fills the wedge; slow), cryocare_icecream (IceCream on cryoCARE-denoised halves), cryocare_iso (iso on the cryoCARE tomograms); '
                        'several with commas run one after the other (e.g. icecream,cryocare_icecream); or off (default)')
    s.add_argument('--segment', default=None,
                   help='easymode features to segment after recon, comma separated (e.g. membrane,ribosome), or off')
    s.add_argument('--denoise-out', default=None,
                   help='optional: folder for denoised tomograms (default: <work>/denoised_<method>/; a bare name is put in <work>)')
    s.add_argument('--segment-out', default=None,
                   help='optional: folder for segmentations (default: <work>/segmented/; a bare name is put in <work>)')
    s.add_argument('--site', choices=list(cfgmod.SITE_NAMES), default=None,
                   help='workstation or hpc (default: site of easiermode setup)')
    s.add_argument('--tilt-axis', type=_axis_arg, default=None,
                   help='tilt axis in degrees (default %s, Krios K3); needed for data from another microscope. '
                        '"measure": do motion/CTF and the tilt stacks, let AreTomo3 measure the axis on a few tilt '
                        'series, print it and stop' % cfgmod.DEFAULT_TILT_AXIS)
    s.add_argument('--thickness', type=float, default=None,
                   help='tomogram thickness in A (default %s = 300 nm); e.g. 2000 for a thin lamella, '
                        '5000 for a thick sample' % cfgmod.DEFAULT_THICKNESS)
    s.add_argument('--missalignment', choices=list(cfgmod.MA_MODES), default=None,
                   help='MissAlignment after AreTomo3: off (default, skip), pretrained (easymode models, '
                        'no training) or train (own models, days of GPU time)')
    s.add_argument('--defects', default=None,
                   help='hot/dead camera pixels: auto (default for new projects: found from the movies), none, or '
                        'a defect map file. On a project that ran without a map, --defects auto finds them now and, '
                        'if there are any, redoes everything from motion correction')
    s.add_argument('--tools-root', default=None,
                   help='the tools folder (with VERSIONS.txt), e.g. your lab\'s install: runs easiermode setup with it '
                        'first (needed once per person; later runs remember it)')
    s.add_argument('--chain', type=int, default=3,
                   help='HPC submit node only: number of batch jobs in the chain (default %(default)s)')
    s.add_argument('--apply', action='store_true',
                   help='run every step (on an HPC submit node: up to writing the batch job chain)')
    s.add_argument('--set', action='append', default=None, metavar='SECTION.KEY=VALUE',
                   help='an advanced setting into easiermode.yaml (repeat for several), e.g. recon.pretilt=auto, '
                        'recon.m_grid=3x3x20, compute.gpus=0,1; empty VALUE = null. Known: %s'
                        % ', '.join(cfgmod.ADVANCED_KEYS))
    s.set_defaults(func=cmd_run)

    s = sub.add_parser('link', help='symlink raw movies into raw_frames/ and write clean mdocs (dry-run unless --apply)')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--apply', action='store_true', help='actually create folders, links and files')
    s.add_argument('--check', action='store_true', help='validate an existing link folder (no changes)')
    s.add_argument('--skip-incomplete', action='store_true',
                   help='leave out tilt series with missing/ambiguous frames instead of refusing --apply')
    s.add_argument('--keep', default=None, help='list or star file; overrides link.keep_list')
    s.add_argument('--show', type=int, default=10, help='how many example lines to print per section')
    s.set_defaults(func=cmd_link)

    s = sub.add_parser('gain', help='gain reference -> gain.mrc (orientation none = as stored, the default; '
                                    '--orientation test runs a CPU test; dry-run unless --apply)')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--ref', default=None, help='gain reference (.dm4/.mrc/.tif); default: the *Ref*.dm4 in project.src')
    s.add_argument('--n-movies', type=int, default=20, help='movies summed for the test (default: %(default)s)')
    s.add_argument('--orientation', choices=['none', 'flipx', 'flipy', 'rot180', 'test'], default='none',
                   help='orientation of the written gain: none = as stored (default, right for Krios K3 data so '
                        'far); test = sum some movies and pick the orientation that fits them')
    s.add_argument('--apply', action='store_true', help='write gain/gain.mrc and set acquisition.gain')
    s.set_defaults(func=cmd_gain)

    s = sub.add_parser('defects', help='find hot/dead camera pixels in the movies -> gain/defects.mrc for WarpTools '
                                       '(CPU, a few minutes; dry-run unless --apply)')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--n-movies', type=int, default=40, help='movies read, spread over the dataset (default: %(default)s)')
    s.add_argument('--apply', action='store_true', help='write gain/defects.mrc and set acquisition.defects')
    s.set_defaults(func=cmd_defects)

    s = sub.add_parser('recon', help='reconstruction: WarpTools + AreTomo3 steps 1-8 (GPU, hours; dry-run unless --apply)')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--steps', default='11111111',
                   help='8 characters of 0/1 for steps 1-8 (motion+CTF, ts_import, ts_stack, AreTomo3, '
                        'import alignments, ts_ctf, handedness, reconstruct); default: %(default)s')
    s.add_argument('--force-align', action='store_true', help='step 4: re-align TS that already have an .aln')
    s.add_argument('--allow-failed', action='store_true',
                   help='continue after step 4 even if AreTomo3 failed for some TS (they are left out)')
    s.add_argument('--engine', choices=['easymode', 'easiermode'], default='easymode',
                   help='easymode (default): run `easymode reconstruct` with the patched warp_wrapper; '
                        'easiermode: run the same WarpTools/AreTomo3 commands directly')
    _add_post_switches(s)
    s.add_argument('--apply', action='store_true',
                   help='actually run the steps, then validate, denoise and segment if switched on')
    s.set_defaults(func=cmd_recon)

    s = sub.add_parser('post', help='validate + denoise + segment on existing tomograms '
                                    '(GPU; dry-run unless --apply)')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    _add_post_switches(s)
    s.add_argument('--method', type=_methods_arg, default=None, metavar='METHOD[,METHOD...]',
                   help='denoise method(s) for this run: n2n, ddw, iso, cryocare, icecream, cryocare_icecream, cryocare_iso; '
                        'several with commas run one after the other (default: denoise.method in the config); '
                        'output goes to <work>/denoised_<method>/')
    s.add_argument('--ts', nargs='+', default=None,
                   help='only these tilt series, e.g. TS_14_ts_001 TS_11_ts_001 (wildcards allowed: "TS_14_*"; '
                        'default: all)')
    s.add_argument('--best', type=int, default=None, metavar='N',
                   help='only the N best tilt series of the validation report (the list easiermode status shows)')
    s.add_argument('--features', default=None,
                   help='easymode features to segment in this run, comma separated (e.g. membrane,ribosome,actin); '
                        'default: segment.features of easiermode.yaml (not changed)')
    s.add_argument('--segment-input', dest='segment_input', default=None, metavar='raw|denoised|METHOD',
                   help='segment in this run the raw tomograms, or those of one denoise method (n2n, ddw, iso, cryocare, '
                        'icecream, cryocare_icecream, cryocare_iso; denoised = the first method), also as it was '
                        'destriped: METHOD_destripe_first, METHOD_destriped (its denoised_METHOD..._/ folder); output '
                        'segmented/ for raw, segmented_<that name>/ otherwise (default: segment.input)')
    s.add_argument('--destripe-first', dest='destripe_first', action='store_true', default=None,
                   help='remove horizontal bands from the tomograms and their even/odd halves BEFORE denoising '
                        '(-> recon_destripe_first/); output then denoised_<method>_destripe_first/ (default: '
                        'denoise.destripe_first)')
    s.add_argument('--no-destripe-first', dest='destripe_first', action='store_false',
                   help='denoise Warp\'s tomograms as they are, for this run')
    s.add_argument('--icecream-iterations', dest='icecream_iterations', type=int, default=None,
                   help='icecream: training iterations on one GPU for this run (default: denoise.icecream_iterations, '
                        'else 20000, about 4.6 h; 10000 is about 2.3 h); a model already trained is used as it is')
    s.add_argument('--icecream-crop', dest='icecream_crop', type=int, choices=[72, 96, 144], default=None,
                   help='icecream: cube size of the prediction for this run (default: denoise.icecream_crop, else 144); '
                        '72 is IceCream\'s own: faster, but leaves a faint patch pattern')
    s.add_argument('--apply', action='store_true', help='actually run the switched-on stages')
    s.set_defaults(func=cmd_post)

    s = sub.add_parser('resume', help='continue a stopped recon/post where it stopped (reads '
                                      '<work>/easiermode_progress.log; dry-run unless --apply)')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--force', action='store_true',
                   help='continue even though the last run FAILED (only after you fixed the cause)')
    s.add_argument('--apply', action='store_true', help='actually continue')
    s.set_defaults(func=cmd_resume)

    s = sub.add_parser('axis', help='tilt-axis check after AreTomo3; fixes the 180-degree split '
                                    '(light; dry-run unless --apply)')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--tol', type=float, default=2.0, help='degrees from tilt_axis (or +180) still counted as '
                                                         'that group (default: %(default)s)')
    s.add_argument('--show', type=int, default=40, help='rows printed')
    s.add_argument('--measure', action='store_true',
                   help='measure an unknown tilt axis: AreTomo3 searches it in the full range on a few tilt series '
                        '(GPU, about 1 min each; needs the tilt stacks, recon steps 1-3), in <work>/axis_measure/')
    s.add_argument('--n', type=int, default=5, help='with --measure: number of tilt series (default %(default)s)')
    s.add_argument('--apply', action='store_true',
                   help='rotate the flipped TS back (backup first) and write validation/axis_check.csv; '
                        'with --measure: run the measurement')
    s.set_defaults(func=cmd_axis)

    s = sub.add_parser('sbatch', help='write a Slurm job script for recon or post (HPC; never submits; '
                                      'dry-run unless --apply)')
    s.add_argument('job', choices=['recon', 'post', 'resume'], help='which command the job runs')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--steps', default='11111111', help='recon steps for the job (default: %(default)s)')
    s.add_argument('--chain', type=int, default=1,
                   help='number of jobs in a row (default %(default)s). With N > 1, jobs 2..N run '
                        '`easiermode resume` and start only if the job before did not finish (time limit, node '
                        'failure); one command submits them all')
    _add_post_switches(s)
    s.add_argument('--method', type=_methods_arg, default=None, metavar='METHOD[,METHOD...]',
                   help='post only: denoise method(s) for the job, several with commas run one after the other '
                        '(default: denoise.method in the config)')
    s.add_argument('--apply', action='store_true', help='write <work>/slurm/easiermode_<job>_<time>.sbatch')
    s.set_defaults(func=cmd_sbatch)

    s = sub.add_parser('wrapper', help="patch easymode's warp_wrapper.py so easymode reads easiermode settings "
                                       '(backup first; dry-run unless --apply)')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--restore', action='store_true', help='put the newest backup back instead of patching')
    s.add_argument('--apply', action='store_true', help='actually change the file')
    s.set_defaults(func=cmd_wrapper)

    s = sub.add_parser('validate', help='quality table per tilt series after recon (light work; files written '
                                        'only with --apply)')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--show', type=int, default=40, help='rows printed (worst first)')
    s.add_argument('--apply', action='store_true',
                   help='write <work>/validation/validation.csv, pass_list.txt and report.html')
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser('destripe', help='remove horizontal bands (slow brightness changes along Y, the same in every '
                                        'Z slice) from tomograms; writes <folder>_destriped/ (CPU; dry-run unless --apply)')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--input', default='denoised',
                   help='denoised (default: the newest denoised_<method>/), raw (the reconstructions; output '
                        'raw_destriped/) or a folder name in the work folder')
    s.add_argument('--method', choices=['n2n', 'ddw', 'iso', 'cryocare', 'icecream', 'cryocare_icecream', 'cryocare_iso'], default=None,
                   help='with --input denoised: which denoised_<method>/ (default: denoise.method)')
    s.add_argument('--apply', action='store_true', help='actually write the files')
    s.set_defaults(func=cmd_destripe)

    s = sub.add_parser('level', help='turn tomograms so that a tilted lamella lies flat (by the plane WarpTools '
                                     'measured); writes <folder>_leveled/ (CPU; dry-run unless --apply)')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--input', default='raw',
                   help='raw (default: the reconstructions; output raw_leveled/), a denoise method (n2n, ddw, iso, '
                        'cryocare, icecream, cryocare_icecream, cryocare_iso: the newest denoised_<method>/), denoised (that of '
                        'denoise.method) or a folder name in the work folder; output <folder>_leveled/')
    s.add_argument('--method', choices=['n2n', 'ddw', 'iso', 'cryocare', 'icecream', 'cryocare_icecream', 'cryocare_iso'], default=None,
                   help='with --input denoised: which denoised_<method>/ (default: denoise.method)')
    s.add_argument('--both', action='store_true',
                   help='also turn about X (default: only about the tilt axis, where FIB lamellae are tilted)')
    s.add_argument('--ts', nargs='+', default=None, help='only these tilt series (wildcards allowed; default: all)')
    s.add_argument('--apply', action='store_true', help='actually write the files')
    s.set_defaults(func=cmd_level)

    s = sub.add_parser('status', help='show which stages are done / partial / not started')
    s.add_argument('--config', default=None, help='path to easiermode.yaml (default: ./easiermode.yaml)')
    s.add_argument('--tools', action='store_true', help='also check envs, AreTomo3, easymode settings and GPUs')
    s.add_argument('--post-job', dest='post_job', action='store_true',
                   help='only the stages of the last post job (easiermode post / destripe / level; the Post tab)')
    s.set_defaults(func=cmd_status)

    s = sub.add_parser('gui', help='a window that writes the commands for a new project, runs denoise/segment on a finished one '
                                   '(after a dry-run and your OK) and shows progress; needs a desktop session, e.g. an Open OnDemand desktop')
    s.add_argument('--work', default=None, help='optional: open this working folder (its easiermode.yaml fills the form)')
    s.set_defaults(func=cmd_gui)

    s = sub.add_parser('view', help='only the viewers (no tools needed): the Maps tab (SerialEM maps with the tilt '
                                    'series on them) and the Tomograms tab (versions, segmentation on top, keep/exclude, '
                                    'GIFs); needs a desktop')
    s.add_argument('folder', nargs='?', default=None,
                   help='a working folder (opens Tomograms), or a raw folder with SerialEM maps or one .mrc (opens Maps)')
    s.set_defaults(func=cmd_view)

    s = sub.add_parser('copy-view', help='copy what the viewer needs of a project (tomograms, denoised, segmentation, '
                       'report; no movies, frames, stacks or maps) to another place, e.g. a laptop, for fast viewing '
                       'there; dry-run unless --apply; copies only what is new when run again')
    s.add_argument('--work', required=True, help='the working folder of the project (only read)')
    s.add_argument('--to', required=True, help='where to put the copy: it goes into <to>/<project folder name>/')
    s.add_argument('--what', help='only these, comma separated: reconstruction, denoised_<method>, segmentation '
                                  '(default: all; the report is always copied)')
    s.add_argument('--apply', action='store_true', help='really copy (default: only show the plan)')
    s.set_defaults(func=cmd_copy_view)

    s = sub.add_parser('export', help='a movie (mp4, mov), GIF, picture (png) or TIFF stack of every tomogram of a '
                       'project, to show them without a viewer; into <work>/export/<version>_<format>/; dry-run unless --apply')
    s.add_argument('--work', required=True, help='the working folder of the project (only read, except export/)')
    s.add_argument('--format', default='mp4', help='mp4 (default), mov, gif, png (the middle) or tif (stack for Fiji)')
    s.add_argument('--version', help='which tomograms: reconstruction or denoised_<method> (default: the first '
                                     'denoised version, else the reconstruction)')
    s.add_argument('--compare', help='another version beside it, e.g. reconstruction')
    s.add_argument('--to', help='folder for the files (default: <work>/export); they go into a sub-folder '
                                '<version>[_vs_<other>]_<format> there')
    s.add_argument('--slices', type=int, help='only this many slices around the middle (default: all, the whole '
                                              'tomogram from bottom to top)')
    s.add_argument('--every', type=int, help='every n-th slice (default 4)')
    s.add_argument('--quality', default='standard', help='small (400 px), standard (800 px, default) or full (the '
                                                        "tomogram's own size, best for movies)")
    s.add_argument('--height', type=int, help='picture size in px, instead of the one of --quality')
    s.add_argument('--ms', type=int, help='time per frame in ms (default 80)')
    s.add_argument('--all', action='store_true', help='also the tilt series excluded in the Tomograms tab')
    s.add_argument('--redo', action='store_true', help='make again the files that exist')
    s.add_argument('--apply', action='store_true', help='really make them (default: only show the plan)')
    s.set_defaults(func=cmd_export)

    s = sub.add_parser('video', help='a ChimeraX movie of a tomogram with its segmentations (slice up through Z, '
                       'segmentations build up, turn, end angle, clip sweep), with the settings saved in the Video '
                       'tab; needs ChimeraX; into <work>/export/<version>_video/; dry-run unless --apply')
    s.add_argument('--work', required=True, help='the working folder of the project (only read, except export/)')
    s.add_argument('--ts', nargs='+', help='tilt series (default: those with saved settings in '
                                           '<work>/export/video_settings/)')
    s.add_argument('--like', help='use the saved settings of this tilt series for the others (levels, colours, '
                                  'angles), with their own Z ranges')
    s.add_argument('--version', help='which tomograms for tilt series without saved settings (default: the first '
                                     'denoised version)')
    s.add_argument('--to', help='folder for the movies (default: <work>/export)')
    s.add_argument('--apply', action='store_true', help='really make them (default: only show the plan)')
    s.set_defaults(func=cmd_video)

    s = sub.add_parser('maps', help='only the SerialEM map window: grid and lamella montages stitched as SerialEM shows '
                                    'them, where each tilt series was taken, zoom, contrast, Save PNG (no IMOD needed); '
                                    'needs a desktop')
    s.add_argument('folder', nargs='?', default=None, metavar='path',
                   help='the folder where SerialEM wrote the maps, or one map / image file (.mrc)')
    s.set_defaults(func=cmd_maps)
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):        # UTF-8 whatever the locale: tool output passes through as it is
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    return args.func(args) or 0


if __name__ == '__main__':
    sys.exit(main())
