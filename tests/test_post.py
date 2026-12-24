# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode post: denoise/segment switches, command lines, clean PATH, dry-run."""

import os

import pytest

from easiermode import cli, post


def _cfg(tmp_path, **sections):
    cfg = {'project': {'work': str(tmp_path)}, 'recon': {'tomo_apix': 10.0}, 'compute': {'gpus': [0, 1]},
           'envs': {}}
    cfg.update(sections)
    return cfg


def test_defaults_are_off(tmp_path):
    p = post.post_settings(_cfg(tmp_path))
    assert not p['denoise']['enabled'] and not p['segment']['enabled']
    assert p['denoise']['output'] == 'denoised_iso' and p['patterns'] == ['*_10.00Apx.mrc']


def test_command_line_overrides_config(tmp_path):
    cfg = _cfg(tmp_path, denoise={'enabled': True}, segment={'enabled': 'off'})
    p = post.post_settings(cfg, denoise=False, segment=True)
    assert not p['denoise']['enabled'] and p['segment']['enabled']
    p = post.post_settings(cfg)
    assert p['denoise']['enabled'] and not p['segment']['enabled']


def test_commands(tmp_path):
    cfg = _cfg(tmp_path, denoise={'enabled': True, 'method': 'ddw'},
               segment={'enabled': True, 'features': 'membrane, ribosome', 'input': 'denoised'})
    p = post.post_settings(cfg)
    d = post.denoise_command(p, [0, 1])
    assert d == ("easymode denoise --data 'warp_tiltseries/reconstruction/*_10.00Apx.mrc' "
                 "--output denoised_ddw --method ddw --tta 4 --gpu 0,1")
    g = post.segment_command(p, [0])
    assert g.startswith('easymode segment membrane ribosome --data ')
    assert "'denoised_ddw/*_10.00Apx.mrc' --output segmented_ddw --tta 2 --gpu 0" in g
    assert '--overwrite' not in d + g


def test_bad_values(tmp_path):
    with pytest.raises(post.PostError):
        post.post_settings(_cfg(tmp_path, denoise={'method': 'bm3d'}))
    with pytest.raises(post.PostError):
        post.post_settings(_cfg(tmp_path, segment={'enabled': True, 'features': []}))
    with pytest.raises(post.PostError):
        post.post_settings(_cfg(tmp_path, segment={'input': 'both'}))


def test_clean_env_drops_warp(tmp_path, monkeypatch):
    warp = tmp_path / 'envs' / 'warp'
    (warp / 'bin').mkdir(parents=True)
    monkeypatch.setenv('PATH', os.pathsep.join([str(warp / 'bin'), '/usr/bin']))
    env = post.clean_env([str(warp)])
    assert env['PATH'] == '/usr/bin'


def test_post_dry_run(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(post, 'list_gpus', lambda: ['GPU 0: x'])
    monkeypatch.setattr(post, 'resolve_env', lambda v: '/fake/envs/' + str(v) if v else None)
    rec = tmp_path / 'warp_tiltseries' / 'reconstruction'
    rec.mkdir(parents=True)
    (rec / 'TS_1_10.00Apx.mrc').write_text('')
    (tmp_path / 'easiermode.yaml').write_text(
        'project: {src: /x, work: %s}\nenvs: {easymode: easymode}\ncompute: {gpus: [0]}\n'
        'denoise: {enabled: true}\nsegment: {enabled: false}\n' % tmp_path)
    assert cli.main(['post', '--config', str(tmp_path / 'easiermode.yaml'), '--segment']) == 0
    out = capsys.readouterr().out
    assert '[denoise   RUN ] easymode denoise' in out and '[segment   RUN ] easymode segment membrane' in out
    assert 'Nothing was run' in out
    assert not list(tmp_path.glob('easiermode_post_*.log'))


def test_post_segment_on_missing_denoised(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(post, 'list_gpus', lambda: ['GPU 0: x'])
    monkeypatch.setattr(post, 'resolve_env', lambda v: '/fake/envs/' + str(v) if v else None)
    cfg = _cfg(tmp_path, envs={'easymode': 'easymode'}, segment={'enabled': True, 'input': 'denoised'})
    rec = tmp_path / 'warp_tiltseries' / 'reconstruction'
    rec.mkdir(parents=True)
    (rec / 'TS_1_10.00Apx.mrc').write_text('')
    assert post.run_post(cfg) == 1
    assert 'segment on iso: denoised_iso/ has no tomograms' in capsys.readouterr().out


def test_method_list():
    assert post.method_list('icecream, iso') == ['icecream', 'iso']
    assert post.method_list(['ddw', 'ddw', 'iso']) == ['ddw', 'iso']
    with pytest.raises(post.PostError):
        post.method_list('icecream,bm3d')
    with pytest.raises(post.PostError):
        post.method_list('')


def test_several_methods_plan_in_order(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(post, 'list_gpus', lambda: ['GPU 0: x'])
    monkeypatch.setattr(post, 'resolve_env', lambda v: '/fake/envs/' + str(v) if v else None)
    rec = tmp_path / 'warp_tiltseries' / 'reconstruction'
    rec.mkdir(parents=True)
    (rec / 'TS_1_10.00Apx.mrc').write_text('')
    cfg = _cfg(tmp_path, envs={'easymode': 'easymode'}, compute={'gpus': [0]},
               denoise={'enabled': True, 'method': ['ddw', 'iso'], 'output': 'mine'},
               segment={'enabled': True, 'input': 'denoised'})
    lines = []
    p, problems, warnings = post.plan(cfg, lines.append)
    assert problems == [] and [q['denoise']['method'] for q in p['multi']] == ['ddw', 'iso']
    assert [q['denoise']['output'] for q in p['multi']] == ['denoised_ddw', 'denoised_iso']   # own folders
    text = '\n'.join(lines)
    assert text.count('[validate  RUN ]') == 1 and text.count('[segment   RUN ]') == 1
    assert text.index('--method ddw') < text.index('--method iso') < text.index('[segment   RUN ]')
    assert "'denoised_ddw/*_10.00Apx.mrc'" in post.segment_command(p['multi'][-1], [0])    # the first method's
    assert not p['multi'][0]['segment']['enabled']


def test_several_methods_run_one_after_the_other(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, envs={'easymode': 'easymode'}, compute={'gpus': [0]},
               denoise={'enabled': True, 'method': 'ddw,iso,n2n'}, segment={'enabled': True, 'input': 'denoised'})
    monkeypatch.setattr(post, 'list_gpus', lambda: ['GPU 0: x'])
    monkeypatch.setattr(post, 'resolve_env', lambda v: '/fake/envs/' + str(v) if v else None)
    p, problems, _ = post.plan(cfg, lambda t: None, after_recon=True)
    ran = []

    def one(cfg, q, log_path):
        ran.append((q['denoise']['method'], q.get('first'), q['segment']['enabled']))
        return 1 if q['denoise']['method'] == 'ddw' else 0
    monkeypatch.setattr(post, '_run_one', one)
    log = str(tmp_path / 'post.log')
    assert post.run_stages(cfg, p, log) == 1                     # ddw failed: reported, the others still ran
    assert ran == [('ddw', True, False), ('iso', False, False), ('n2n', False, False)]   # segment left out: its
    text = open(log).read()                                                             # input (ddw) failed
    assert 'ddw FAILED, iso done, n2n done' in text and 'segment left out' in text

    ran.clear()
    monkeypatch.setattr(post, '_run_one', lambda c, q, l: ran.append(q['denoise']['method']) or 130)
    p, _, _ = post.plan(cfg, lambda t: None, after_recon=True)
    assert post.run_stages(cfg, p, log) == 130 and ran == ['ddw']       # Ctrl+C stops the rest
