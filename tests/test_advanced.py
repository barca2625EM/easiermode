"""Advanced settings (the GUI's Advanced card, easiermode run/init --set): checks, the config lines, the WarpTools
commands, the lamella pretilt, and what a change makes run again."""

import json
import os

import yaml

from easiermode import config, gui, init, progress, recon


def test_values_are_checked():
    v = config.advanced_value
    assert v('recon.m_grid', '3X3x20') == ('3x3x20', '')
    assert v('recon.pretilt', 'auto') == ('auto', '') and v('recon.pretilt', '-15') == ('-15', '')
    assert v('compute.gpus', '0, 1') == ('[0, 1]', '') and v('recon.defocus_min', '') == ('null', '')
    assert v('recon.halfmaps', 'no') == ('false', '')
    for key, bad in (('recon.m_grid', '3x3'), ('recon.bin', '5'), ('recon.pretilt', '60'), ('recon.tilt_cor', '2'),
                     ('recon.nothing', '1')):
        assert v(key, bad)[0] is None and v(key, bad)[1]


def test_set_writes_the_line_and_keeps_its_comment():
    t = config.render_template('p', '/src', '/work', raw_root='/', site='workstation',
                               envs={'easymode': 'e', 'warp': 'w', 'missalignment': 'm', 'aretomo3': '/a'})
    t2 = init.set_lines(t, {('recon', 'pretilt'): 'auto', ('recon', 'm_grid'): '3x3x20', ('compute', 'gpus'): '[0, 1]'})
    c = yaml.safe_load(t2)
    assert c['recon']['pretilt'] == 'auto' and c['recon']['m_grid'] == '3x3x20' and c['compute']['gpus'] == [0, 1]
    line = [l for l in t2.split('\n') if l.startswith('  m_grid:')][0]
    assert '# WarpTools motion model' in line
    assert yaml.safe_load(t)['recon']['pretilt'] == 0            # untouched template: the defaults


def test_init_set_then_kept_on_the_next_init(tmp_path):
    src, work = tmp_path / 'raw', tmp_path / 'work'
    src.mkdir()
    assert init.run_init(str(src), str(work), apply=True, apix=0.925, dose=3.7, sets=['recon.pretilt=auto']) == 0
    cfg = yaml.safe_load((work / 'easiermode.yaml').read_text())
    assert cfg['recon']['pretilt'] == 'auto'
    assert init.run_init(str(src), str(work), apply=True) == 0      # no --set now: the value stays
    assert yaml.safe_load((work / 'easiermode.yaml').read_text())['recon']['pretilt'] == 'auto'
    assert init.run_init(str(src), str(work), apply=True, sets=['recon.pretilt=0']) == 0
    assert yaml.safe_load((work / 'easiermode.yaml').read_text())['recon']['pretilt'] == 0
    assert init.run_init(str(src), str(work), apply=True, sets=['recon.bin=9']) == 1


def _s(tmp_path, **rec):
    cfg = {'project': {'work': str(tmp_path)},
           'acquisition': dict(apix=0.925, dose_per_tilt=1.7, tilt_axis=-84.2, thickness=3000, gain=None),
           'recon': dict(bin=1, **rec), 'envs': {'aretomo3': '/a'}, 'compute': {'gpus': None}}
    s = recon.recon_settings(cfg)
    s['image_size'] = (11520, 8184)
    return s


def test_motion_and_ctf_options_reach_warptools(tmp_path):
    c = recon.warp_commands(_s(tmp_path), '.tif')[1]
    assert '--m_grid 1x1x20 --c_grid 2x2x1 --c_defocus_max 8' in c and '--c_range_max 3.7' in c
    assert '--c_defocus_min' not in c
    c = recon.warp_commands(_s(tmp_path, m_grid='3x3x20', c_grid='5x5x1', defocus_min=1, ctf_res=5), '.tif')[1]
    assert '--m_grid 3x3x20 --c_grid 5x5x1 --c_defocus_min 1 --c_defocus_max 8' in c and '--c_range_max 5' in c


def _mdoc(path, angles_in_order):
    """An mdoc whose sections are sorted by angle (as the cleaned ones), tilts numbered in acquisition order."""
    rows = sorted(enumerate(angles_in_order, 1), key=lambda x: x[1])
    with open(path, 'w') as fh:
        for z, (n, a) in enumerate(rows):
            fh.write('[ZValue = %d]\nTiltAngle = %.2f\nSubFramePath = TS_1_ts_001_tilt_%03d_angle_TS_1_ts_001_%.1f_'
                     'Dec22_14.01.15.tif\n\n' % (z, a + 0.004, n, a))


def test_pretilt_auto_reads_the_first_tilt(tmp_path):
    os.makedirs(tmp_path / 'mdoc_clean')
    _mdoc(str(tmp_path / 'mdoc_clean' / 'TS_1_ts_001.mrc.mdoc'), [-15, -12, -18, -9, -21, -6])
    assert recon.first_tilt_angle(str(tmp_path / 'mdoc_clean' / 'TS_1_ts_001.mrc.mdoc')) == -15.0
    s = _s(tmp_path, pretilt='auto')
    off, why = recon.pretilt_offset(s, 'TS_1_ts_001')
    assert off == 15.0 and 'first tilt at -15' in why
    assert recon.pretilt_offset(_s(tmp_path, pretilt=-15), 'x')[0] == 15.0
    _mdoc(str(tmp_path / 'mdoc_clean' / 'TS_1_ts_002.mrc.mdoc'), [0.0, 3, -3])       # dose-symmetric from 0
    assert recon.pretilt_offset(s, 'TS_1_ts_002')[0] == 0.0


def test_pretilt_shifts_the_angles_once(tmp_path):
    d = tmp_path / 'TS_1'
    d.mkdir()
    (d / 'TS_1.rawtlt').write_text('-60.00\n-57.00\n30.00\n')
    assert recon.apply_pretilt(str(d), 'TS_1', 15.0) == [-45.0, -42.0, 45.0]
    assert recon.apply_pretilt(str(d), 'TS_1', 15.0) == [-45.0, -42.0, 45.0]       # again: not shifted twice
    assert recon.apply_pretilt(str(d), 'TS_1', 0.0) == [-60.0, -57.0, 30.0]        # back to the stage angles
    (d / 'TS_1.rawtlt').write_text('-61.00\n-58.00\n29.00\n')                       # a new ts_stack
    assert recon.apply_pretilt(str(d), 'TS_1', 15.0) == [-46.0, -43.0, 44.0]
    assert json.load(open(str(d / 'TS_1.pretilt.json')))['stage'] == [-61.0, -58.0, 29.0]


def _finished(tmp_path, cfg):
    w = str(tmp_path)
    progress.record(w, 'START', 'recon', 'steps=11111111 engine=easiermode')
    progress.record(w, 'DONE', 'recon', 'code=0')
    progress.write_snapshot(w, cfg)


def _cfg(tmp_path, **rec):
    return {'project': {'work': str(tmp_path)},
            'acquisition': {'apix': 0.925, 'dose_per_tilt': 3.7, 'tilt_axis': -84.2, 'thickness': 3000},
            'recon': dict({'bin': 1, 'tomo_apix': 10.0}, **rec), 'missalignment': {'mode': 'off'},
            'denoise': {'enabled': False}, 'segment': {'enabled': False}}


def test_what_a_change_runs_again(tmp_path):
    _finished(tmp_path, _cfg(tmp_path))                     # a project from before these settings
    new = dict(m_grid='1x1x20', c_grid='2x2x1', defocus_min=None, defocus_max=8, ctf_res=None, min_intensity=0.3,
               pretilt=0)
    assert progress.rerun_plan(_cfg(tmp_path, **new))['action'] == 'nothing'      # the defaults: no change
    assert progress.rerun_plan(_cfg(tmp_path, **dict(new, pretilt='auto')))['steps'] == '01111111'
    assert progress.rerun_plan(_cfg(tmp_path, **dict(new, m_grid='3x3x20')))['steps'] == '11111111'


def test_gui_sends_only_what_differs():
    v = dict(gui.DEFAULTS, src='/raw', work='/w', apix='0.925')
    assert '--set' not in gui.commands(v)['run']
    v['adv:recon.pretilt'] = 'auto'
    assert "--set recon.pretilt=auto" in gui.commands(v)['run']
    v = dict(gui.DEFAULTS, src='/raw', work='/w', apix='0.925', adv_loaded='recon.m_grid')   # loaded 3x3x20, set back
    assert "--set recon.m_grid=1x1x20" in gui.commands(v)['run']
    assert any('Advanced' in b for b in gui.check(dict(v, **{'adv:recon.bin': '7'})))


def test_gui_reads_them_from_a_project(tmp_path):
    t = config.render_template('p', '/src', str(tmp_path), raw_root='/', site='workstation',
                               envs={'easymode': 'e', 'warp': 'w', 'missalignment': 'm', 'aretomo3': '/a'})
    t = init.set_lines(t, {('recon', 'pretilt'): '-15', ('compute', 'gpus'): '[0, 1]'})
    (tmp_path / 'easiermode.yaml').write_text(t)
    v = gui.from_config(str(tmp_path / 'easiermode.yaml'))
    assert v['adv:recon.pretilt'] == '-15' and v['adv:compute.gpus'] == '0,1' and v['adv:recon.m_grid'] == '1x1x20'
    assert v['adv:recon.defocus_max'] == '8' and v['adv:recon.halfmaps'] == 'true'
    assert set(v['adv_loaded'].split(',')) == {'recon.pretilt', 'compute.gpus'}
