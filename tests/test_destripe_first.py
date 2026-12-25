"""denoise.destripe_first: the tomograms and their even/odd halves are destriped first (recon_destripe_first/), the
denoiser reads them there and writes denoised_<method>_destripe_first/; no name meets the other results."""

import os

import mrcfile
import numpy as np
import yaml

from easiermode import chain, config, destripe, gui, init, post

REC = os.path.join('warp_tiltseries', 'reconstruction')


def _vol(seed):
    rng = np.random.default_rng(seed)
    v = rng.normal(size=(16, 280, 80)).astype(np.float32)
    v += np.sin(np.arange(280) * 2 * np.pi / 140)[None, :, None].astype(np.float32)   # bands 140 px apart, every Z
    return v


def _project(tmp_path, names=('TS_1', 'TS_2'), halves=True):
    for i, n in enumerate(names):
        for sub in ('', 'even', 'odd') if halves else ('',):
            d = tmp_path / REC / sub
            d.mkdir(parents=True, exist_ok=True)
            with mrcfile.new(str(d / ('%s_10.00Apx.mrc' % n))) as m:
                m.set_data(_vol(i * 3 + len(sub)).astype(np.float16))
                m.voxel_size = 10.0
    return {'project': {'work': str(tmp_path)}, 'recon': {'tomo_apix': 10.0}, 'compute': {'gpus': [0]},
            'envs': {'easymode': 'easymode', 'cryocare': 'cc', 'icecream': 'ic'}}


def test_names_never_meet(tmp_path):
    cfg = _project(tmp_path)
    for m in post.DENOISE_METHODS:
        cfg['denoise'] = {'enabled': True, 'method': m, 'destripe_first': True}
        p = post.post_settings(cfg)
        assert p['denoise']['output'] == 'denoised_%s_destripe_first' % m
        assert p['raw_dir'] == REC                                    # plan and checks stay on Warp's tomograms
        assert not p['denoise']['output'].endswith('_destriped')      # not taken for a destripe-after folder
    assert chain.cc_output(p) == 'denoised_cryocare_destripe_first'
    assert chain.hroot(p) == 'cryocare_halves_destripe_first'
    cfg['denoise'] = {'enabled': True, 'method': 'cryocare_icecream', 'output': 'mine', 'destripe_first': True}
    assert post.post_settings(cfg)['denoise']['output'] == 'mine_destripe_first'     # a named folder too
    cfg['denoise'] = {'enabled': True, 'method': 'cryocare_icecream'}
    p = post.post_settings(cfg)
    assert (p['denoise']['output'], chain.cc_output(p), chain.hroot(p)) == (
        'denoised_cryocare_icecream', 'denoised_cryocare', 'cryocare_halves')                 # off: as before
    assert {destripe.FIRST_DIR, 'raw_destriped'} == {destripe.FIRST_DIR, destripe.folders(cfg, 'raw')[1]}
    assert destripe.FIRST_DIR != destripe.folders(cfg, 'raw')[1]


def test_run_first_keeps_times_and_redoes_a_remade_tomogram(tmp_path):
    _project(tmp_path, names=('TS_1',))
    pats = ['*_10.00Apx.mrc']
    lines = []
    assert destripe.run_first(str(tmp_path), REC, pats, lines.append) == 0
    for sub in ('', 'even', 'odd'):
        s, d = tmp_path / REC / sub / 'TS_1_10.00Apx.mrc', tmp_path / destripe.FIRST_DIR / sub / 'TS_1_10.00Apx.mrc'
        assert os.path.getmtime(d) == os.path.getmtime(s)            # stands for the file it was made from
        with mrcfile.open(str(d)) as m, mrcfile.open(str(s)) as o:
            assert m.data.dtype == np.float32 and m.data.shape == o.data.shape
            before = np.asarray(o.data, np.float32).mean(axis=(0, 2)).std()
            assert m.data.mean(axis=(0, 2)).std() < 0.3 * before      # the bands are gone
    assert destripe.first_todo(str(tmp_path), REC, pats)[0] == []
    assert destripe.run_first(str(tmp_path), REC, pats, lines.append) == 0 and 'up to date' in lines[-1]
    src = tmp_path / REC / 'odd' / 'TS_1_10.00Apx.mrc'
    os.utime(str(src), (os.path.getmtime(src) + 100,) * 2)          # remade (e.g. reconstructed again)
    assert [os.path.relpath(s, str(tmp_path)) for s, _ in destripe.first_todo(str(tmp_path), REC, pats)[0]] == [
        os.path.join(REC, 'odd', 'TS_1_10.00Apx.mrc')]
    assert os.listdir(str(tmp_path / REC / 'even')) == ['TS_1_10.00Apx.mrc']    # Warp's files are still there


def test_plan_and_commands(tmp_path, monkeypatch):
    cfg = _project(tmp_path)
    monkeypatch.setattr(post, 'list_gpus', lambda: ['GPU 0: x'])
    monkeypatch.setattr(post, 'resolve_env', lambda v: '/fake/envs/' + str(v) if v else None)
    cfg['denoise'] = {'enabled': True, 'method': 'iso', 'destripe_first': True}
    lines = []
    p, problems, _ = post.plan(cfg, lines.append)
    text = '\n'.join(lines)
    assert not problems
    assert 'before denoising' in text and destripe.FIRST_DIR in text
    assert "--data '%s/*_10.00Apx.mrc'" % destripe.FIRST_DIR in text and '--output denoised_iso_destripe_first' in text
    cfg['segment'] = {'enabled': True, 'features': ['membrane'], 'input': 'cryocare'}   # segment only, later
    cfg['denoise'] = {'enabled': False, 'destripe_first': True}
    (tmp_path / 'denoised_cryocare').mkdir()
    (tmp_path / 'denoised_cryocare' / 'TS_1_10.00Apx.mrc').write_text('')
    assert any('denoised_cryocare_destripe_first/' in x for x in post.plan(cfg, lines.append)[1])  # not the other
    (tmp_path / 'denoised_cryocare_destripe_first').mkdir()
    (tmp_path / 'denoised_cryocare_destripe_first' / 'TS_1_10.00Apx.mrc').write_text('')
    p, problems, _ = post.plan(cfg, lines.append)
    assert not problems and post.segment_input_dir(p) == 'denoised_cryocare_destripe_first'


def test_set_and_gui(tmp_path):
    assert config.advanced_value('denoise.destripe_first', 'true') == ('true', '')
    src, work = tmp_path / 'raw', tmp_path / 'work'
    src.mkdir()
    assert init.run_init(str(src), str(work), apply=True, apix=0.925, dose=3.7,
                         sets=['denoise.destripe_first=true']) == 0
    y = yaml.safe_load((work / 'easiermode.yaml').read_text())
    assert y['denoise']['destripe_first'] is True
    v = gui.from_config(str(work / 'easiermode.yaml'))
    assert v['ds_first'] is True
    assert '--set denoise.destripe_first=true' in gui.commands(v)['run']
    v['ds_first'] = False                                                 # unticked: said explicitly
    assert '--set denoise.destripe_first=false' in gui.commands(v)['run']
    v = dict(gui.DEFAULTS, src='/raw', work=str(tmp_path), apix='0.925')
    assert 'destripe_first' not in gui.commands(v)['run']                 # never set: nothing added
    (tmp_path / 'easiermode.yaml').write_text('x: 1\n')
    p = dict(gui.POST_DEFAULTS, p_destripe_first=True)
    assert gui.post_check(str(tmp_path), p) == []
    assert ' --destripe-first ' in gui.post_commands(str(tmp_path), p)[0]
    p['p_denoise_on'] = False
    p['p_segment'] = True
    assert any('Destripe first' in b for b in gui.post_check(str(tmp_path), p))
