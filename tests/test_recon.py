# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode recon: command lines built from the config (nothing is run), parsers, dry-run."""

import pytest

from easiermode import recon


def _cfg(tmp_path, **acq):
    a = dict(apix=0.925, dose_per_tilt=1.7, tilt_axis=-84.2, frames_per_tilt=20, thickness=3000,
             gain='/x/gain.mrc')
    a.update(acq)
    return {'project': {'work': str(tmp_path)}, 'acquisition': a, 'recon': {'bin': 1},
            'envs': {'aretomo3': '/opt/AreTomo3'}, 'compute': {'gpus': None}}


def _cmds(tmp_path, **acq):
    s = recon.recon_settings(_cfg(tmp_path, **acq))
    s['image_size'] = (11520, 8184)
    return s, recon.warp_commands(s, '.tif')


def test_settings_and_motion(tmp_path):
    s, c = _cmds(tmp_path)
    assert s['proc_apix'] == 1.85
    for k in ('settings_fs', 'settings_ts'):
        assert '--angpix 0.925 --bin 1 --exposure 1.7 --gain_path /x/gain.mrc' in c[k]
    assert '--tomo_dimensions 8184x11520x3243' in c['settings_ts']      # movie height x width x Z, as easymode
    assert '--m_grid 1x1x20' in c[1] and '--c_range_max 3.7' in c[1] and '--out_average_halves' in c[1]
    assert '--device_list' not in c[1]


def test_import_ctf_reconstruct(tmp_path):
    s, c = _cmds(tmp_path)
    assert '--override_axis -84.2' in c[2] and '--tilt_exposure 1.7' in c[2] and '--mdocs mdoc_clean' in c[2]
    assert '--range_high 5 ' in c[6]
    assert '--angpix 10 --dont_invert --halfmap_frames' in c[8]
    assert c[5].format(stack_apix='1.85').endswith('--alignment_angpix 1.85')


def test_gpus_and_no_gain(tmp_path):
    cfg = _cfg(tmp_path, gain=None)
    cfg['compute']['gpus'] = [0, 2]
    s = recon.recon_settings(cfg)
    s['image_size'] = (100, 50)
    c = recon.warp_commands(s, '.tif')
    assert '--gain_path' not in c['settings_fs'] and '--device_list 0 2' in c[1]


def test_aretomo_command(tmp_path):
    s, _ = _cmds(tmp_path)
    cmd = recon.aretomo_command(s, 'warp_tiltseries/tiltstack/TS_1', 0)
    assert '-TiltAxis -84.2 -1 -DarkTol 0.01' in cmd and '-AtBin 4' in cmd and '-TiltCor 1' in cmd
    assert cmd.startswith('/opt/AreTomo3 -InPrefix warp_tiltseries/tiltstack/TS_1/')
    import shlex                                     # an odd tilt-series name stays one argument (no shell code)
    odd = recon.aretomo_command(s, 'warp_tiltseries/tiltstack/TS 1;touch x', 0)
    words = shlex.split(odd)
    assert words[1:3] == ['-InPrefix', 'warp_tiltseries/tiltstack/TS 1;touch x/']


def test_missing_values(tmp_path):
    with pytest.raises(ValueError, match='dose_per_tilt'):
        recon.recon_settings(_cfg(tmp_path, dose_per_tilt=None))


def test_parse_steps_and_hand():
    assert recon.parse_steps('00011111') == [4, 5, 6, 7, 8]
    for bad in ('1111111', '1111111x', ''):
        with pytest.raises(ValueError):
            recon.parse_steps(bad)
    assert recon.parse_hand('x\nAverage correlation: -0.234\n') == -0.234
    assert recon.parse_hand('nothing') is None


def test_aln_rot_and_axis_groups(tmp_path):
    p = tmp_path / 'TS_1.aln'
    p.write_text('# AreTomo Alignment / Priims bprmMn\n# SEC ROT GMAG TX TY SMEAN SFIT SCALE BASE TILT\n'
                 '0 -84.10 1.0 1.0 2.0 1 1 1 0 -60\n1 -84.30 1.0 1.0 2.0 1 1 1 0 -57\n'
                 '2 -84.20 1.0 1.0 2.0 1 1 1 0 -54\n# Local Alignment\n0 1 2 3 4 5 6 7 8 9\n')
    assert recon.read_aln_rot(str(p)) == pytest.approx(-84.2)
    near, flipped = recon.axis_groups({'a': -84.0, 'b': 95.8, 'c': -83.5}, -84.2)
    assert near == ['a', 'c'] and flipped == ['b']


def test_dry_run_without_link(tmp_path, capsys):
    rc = recon.run_recon(_cfg(tmp_path), apply=False)
    out = capsys.readouterr().out
    assert rc == 1 and 'run easiermode link --apply first' in out and 'Nothing was run' in out


def test_conda_sh_for_prefix_env_falls_back_to_own_conda(tmp_path, monkeypatch):
    """Envs made with `conda create -p` (install_tools.sh) have no conda.sh above them: use easiermode's conda."""
    import sys
    from easiermode.recon import conda_sh_for
    base = tmp_path / 'myconda'
    (base / 'etc' / 'profile.d').mkdir(parents=True)
    (base / 'etc' / 'profile.d' / 'conda.sh').write_text('')
    (base / 'envs' / 'easiermode').mkdir(parents=True)
    monkeypatch.setattr(sys, 'prefix', str(base / 'envs' / 'easiermode'))
    monkeypatch.delenv('CONDA_EXE', raising=False)
    env = tmp_path / 'tools' / 'envs' / 'warp'
    env.mkdir(parents=True)
    assert conda_sh_for(str(env)) == str(base / 'etc' / 'profile.d' / 'conda.sh')


def test_motion_uses_20_time_points_for_any_frame_count(tmp_path):
    for frames in (None, 51, 20):                      # None = mixed 20/51 frames (link leaves it empty)
        s, c = _cmds(tmp_path, frames_per_tilt=frames)
        assert '--m_grid 1x1x20 ' in c[1]


def test_volume_size_swapped_by_the_old_engine_is_found(tmp_path):
    """Seen 2026-12-15: the easiermode engine passed width x height; K3 tomograms were cropped along the tilt axis."""
    from easiermode.recon import _volume_swapped
    d = tmp_path / 'warp_tiltseries'
    d.mkdir()
    xml = d / 'TS_1_ts_001.xml'
    xml.write_text('<TiltSeries VolumeDimensionsAngstrom="10656, 7570.2, 2999.7751" />')
    assert _volume_swapped(str(tmp_path), (11520, 8184), 0.925)
    xml.write_text('<TiltSeries VolumeDimensionsAngstrom="7570.2, 10656, 1" />')
    assert not _volume_swapped(str(tmp_path), (11520, 8184), 0.925)
    assert not _volume_swapped(str(tmp_path / 'nothing'), (11520, 8184), 0.925)


def test_few_failed_reads_the_progress_counter_of_ts_import_alignments():
    from easiermode.recon import few_failed
    out = ('4/110, 2 failed, 00:10 remainingFailed to process TS_03.tomostar\n'
           '109/110, 3 failed, 00:00 remaining110/110, 3 failed, 00:00 remaining\nFinished processing in 00:00:20\n')
    assert few_failed(out) == (107, 3)
    assert few_failed('5/110, 3 failed, 00:08 remaining') is None      # did not reach the end
    assert few_failed('110/110, 60 failed, 00:00 remaining') is None   # too many failed
    assert few_failed('Finished: 3975 processed, 2 failed') == (3975, 2)


def test_aretomo_axis_modes():
    from easiermode import recon, wrapper
    s = {'aretomo': '/x/AreTomo3', 'tilt_cor': 1, 'atbin': 4, 'axis': -84.2}
    assert recon.aretomo_command(dict(s, axis_mode='fixed'), 'd', 0).endswith('-TiltAxis -84.2 -1 -DarkTol 0.01')
    assert recon.aretomo_command(dict(s, axis_mode='refine'), 'd', 0).endswith('-TiltAxis -84.2 -DarkTol 0.01')
    assert '-TiltAxis' not in recon.aretomo_command(dict(s, axis_mode='search'), 'd', 0)
    assert recon.aretomo_command(s, 'd', 0, mode='search').endswith('-Gpu 0 -DarkTol 0.01')
