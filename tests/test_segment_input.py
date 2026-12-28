"""Which tomograms are segmented (segment.input: raw or a denoise method) and where the result goes
(segmented/ for raw, segmented_<method>/ for a method), in post, init --set and the GUI."""

import yaml

from easiermode import config, gui, init, post


def _cfg(tmp_path, **sections):
    cfg = {'project': {'work': str(tmp_path)}, 'recon': {'tomo_apix': 10.0}, 'compute': {'gpus': [0]},
           'envs': {'easymode': 'easymode', 'cryocare': 'cc', 'icecream': 'ic'}}
    cfg.update(sections)
    return cfg


def _plan(tmp_path, monkeypatch, cfg):
    monkeypatch.setattr(post, 'list_gpus', lambda: ['GPU 0: x'])
    monkeypatch.setattr(post, 'resolve_env', lambda v: '/fake/envs/' + str(v) if v else None)
    rec = tmp_path / 'warp_tiltseries' / 'reconstruction'
    rec.mkdir(parents=True, exist_ok=True)
    (rec / 'TS_1_10.00Apx.mrc').write_text('')
    lines = []
    p, problems, _ = post.plan(cfg, lines.append)
    return p, problems, '\n'.join(lines)


def test_input_and_output_folder(tmp_path):
    seg = {'enabled': True, 'features': ['membrane']}
    den = {'enabled': True, 'method': ['icecream', 'cryocare_icecream']}
    p = post.post_settings(_cfg(tmp_path, denoise=den, segment=dict(seg, input='raw')))
    assert p['segment']['source'] is None and p['segment']['output'] == 'segmented'
    assert post.segment_input_dir(p) == 'warp_tiltseries/reconstruction'
    p = post.post_settings(_cfg(tmp_path, denoise=den, segment=dict(seg, input='denoised')))
    assert p['segment']['source'] == 'icecream' and p['segment']['output'] == 'segmented_icecream'
    p = post.post_settings(_cfg(tmp_path, denoise=den, segment=dict(seg, input='cryocare_icecream')))
    assert p['segment']['output'] == 'segmented_cryocare_icecream'
    p = post.post_settings(_cfg(tmp_path, segment=dict(seg, input='iso', output='mine')))
    assert p['segment']['output'] == 'mine'                  # a folder the user named stays


def test_several_methods_segment_the_chosen_one(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, denoise={'enabled': True, 'method': ['iso', 'ddw']},
               segment={'enabled': True, 'features': ['membrane'], 'input': 'ddw'})
    p, problems, text = _plan(tmp_path, monkeypatch, cfg)
    assert not problems
    last = p['multi'][-1]
    assert post.segment_input_dir(last) == 'denoised_ddw'
    assert "--data 'denoised_ddw/*_10.00Apx.mrc' --output segmented_ddw" in post.segment_command(last, [0])
    cfg['segment']['input'] = 'denoised'                     # = the first method
    p, problems, _ = _plan(tmp_path, monkeypatch, cfg)
    assert post.segment_input_dir(p['multi'][-1]) == 'denoised_iso'


def test_an_existing_denoised_folder_is_used(tmp_path, monkeypatch):
    for d in ('denoised_cryocare', 'denoised_cryocare_2'):   # _2: made after the tomograms were remade
        (tmp_path / d).mkdir()
        (tmp_path / d / 'TS_1_10.00Apx.mrc').write_text('')
    cfg = _cfg(tmp_path, denoise={'enabled': False},
               segment={'enabled': True, 'features': ['membrane'], 'input': 'cryocare'})
    p, problems, _ = _plan(tmp_path, monkeypatch, cfg)
    assert not problems and post.segment_input_dir(p) == 'denoised_cryocare_2'
    cfg['segment']['input'] = 'ddw'                          # none there, not made now: a problem before any GPU work
    assert any('segment on ddw' in x for x in _plan(tmp_path, monkeypatch, cfg)[1])


def test_cryocare_icecream_also_makes_cryocare(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, denoise={'enabled': True, 'method': 'cryocare_icecream'},
               segment={'enabled': True, 'features': ['membrane'], 'input': 'cryocare'})
    p, problems, _ = _plan(tmp_path, monkeypatch, cfg)
    assert not any('segment on' in x for x in problems)
    assert post.segment_input_dir(p) == 'denoised_cryocare'


def test_set_segment_input(tmp_path):
    assert config.advanced_value('segment.input', 'cryocare_icecream') == ('cryocare_icecream', '')
    assert config.advanced_value('segment.input', 'bm3d')[0] is None
    src, work = tmp_path / 'raw', tmp_path / 'work'
    src.mkdir()
    assert init.run_init(str(src), str(work), apply=True, apix=0.925, dose=3.7,
                         sets=['segment.input=cryocare_icecream']) == 0
    assert yaml.safe_load((work / 'easiermode.yaml').read_text())['segment']['input'] == 'cryocare_icecream'


def test_gui_segment_on(tmp_path):
    v = dict(gui.DEFAULTS, src='/raw', work=str(tmp_path), apix='0.925', segment=True, denoise='cryocare_icecream')
    assert 'segment.input' not in gui.commands(v)['run']                  # raw: nothing to add
    v['seg_input'] = 'cryocare_icecream'
    assert '--set segment.input=cryocare_icecream' in gui.commands(v)['run']
    assert not [b for b in gui.check(v) if 'Segment on' in b]
    v['seg_input'] = 'cryocare'                                            # written by cryocare_icecream too
    assert not [b for b in gui.check(v) if 'Segment on' in b]
    v['seg_input'] = 'ddw'                                                 # not ticked under Denoise
    assert any('Segment on ddw' in b for b in gui.check(v))
    v = dict(v, seg_input='raw', seg_input_loaded='iso')                   # set back to raw: said explicitly
    assert '--set segment.input=raw' in gui.commands(v)['run']
    assert gui.seg_choices(['iso', 'ddw']) == ['raw', 'iso', 'ddw']           # only the ticked methods
    assert gui.seg_choices(['cryocare_icecream', 'iso']) == ['raw', 'cryocare_icecream', 'cryocare', 'iso']
    assert gui.seg_folder('raw') == 'segmented/' and gui.seg_folder('denoised', ['iso']) == 'segmented_iso/'
    p = dict(gui.POST_DEFAULTS, p_segment=True, p_seg_input='cryocare_icecream')
    assert any('Segment on cryocare_icecream' in b for b in gui.post_check(str(tmp_path), p))  # cryocare ticked
    p['p_method'] = 'cryocare_icecream'
    assert not [b for b in gui.post_check(str(tmp_path), p) if 'Segment on' in b]
    assert '--segment-input cryocare_icecream' in gui.post_commands(str(tmp_path), p)[0]


def test_cryocare_left_out_with_cryocare_icecream():
    assert gui.without_doubles(['cryocare', 'cryocare_icecream', 'iso']) == ['cryocare_icecream', 'iso']
    assert gui.without_doubles(['cryocare', 'iso']) == ['cryocare', 'iso']


def test_segment_destriped_folders_made_before(tmp_path, monkeypatch):
    for f in ('denoised_cryocare_destripe_first', 'denoised_iso_destriped', 'denoised_cryocare_icecream_destripe_first'):
        (tmp_path / f).mkdir()
        (tmp_path / f / 'TS_1_10.00Apx.mrc').write_text('')
    (tmp_path / 'denoised_ddw').mkdir()                                   # empty: not offered
    here = gui.denoised_here(str(tmp_path), fresh=True)
    assert list(here) == ['cryocare_destripe_first', 'cryocare_icecream_destripe_first', 'iso_destriped']
    assert post.split_input('cryocare_icecream_destripe_first') == ('cryocare_icecream', '_destripe_first')
    assert post.split_input('cryocare_x') is None
    seg = {'enabled': True, 'features': ['membrane'], 'input': 'cryocare_destripe_first'}
    for first in (False, True):         # with destripe_first on, the name is not doubled
        cfg = _cfg(tmp_path, denoise={'enabled': False, 'method': 'cryocare', 'destripe_first': first}, segment=seg)
        p, problems, text = _plan(tmp_path, monkeypatch, cfg)
        assert not problems, problems
        assert "membrane --data 'denoised_cryocare_destripe_first/*_10.00Apx.mrc' --output " \
               "segmented_cryocare_destripe_first" in text
    cfg = _cfg(tmp_path, denoise={'enabled': False, 'method': 'iso'}, segment=dict(seg, input='iso_destripe_first'))
    assert _plan(tmp_path, monkeypatch, cfg)[1]                           # no such folder: a problem
    from easiermode import level
    assert level.folders(_cfg(tmp_path), 'iso_destriped')[0] == 'denoised_iso_destriped'
