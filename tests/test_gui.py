# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode gui: the command builder, loading a config and reading easiermode status (no window needed)."""

import os

from easiermode import gui


def _v(tmp_path, **k):
    v = dict(gui.DEFAULTS)
    (tmp_path / 'raw data').mkdir(exist_ok=True)
    v.update(src=str(tmp_path / 'raw data'), work=str(tmp_path / 'work') + '/', dose='3.7')
    v.update(k)
    return v


def test_commands_dry_run_first_then_apply(tmp_path):
    v = _v(tmp_path, denoise='icecream', segment=True, features='membrane, ribosome', missalignment='pretrained')
    assert gui.check(v) == []
    c = gui.commands(v)
    assert c['run'].startswith('easiermode run --src ') and "'%s'" % (tmp_path / 'raw data') in c['run']
    assert '--apply' not in c['run'] and c['run_apply'] == c['run'] + ' --apply'
    for part in ('--apix 0.925', '--dose 3.7', '--denoise icecream', '--segment membrane,ribosome',
                 '--missalignment pretrained', '--thickness 3000'):
        assert part in c['run']
    assert '--tilt-axis' not in c['run']                     # the default is not repeated
    assert c['post'] == 'easiermode post --config %s/easiermode.yaml --method icecream' % (tmp_path / 'work')
    assert c['post_apply'] == c['post'] + ' --apply'
    c = gui.commands(_v(tmp_path, tilt_axis='85.0'))
    assert "--tools-root '/opt/my tools'" in gui.commands(_v(tmp_path, tools_root='/opt/my tools'))['run']
    assert '--tools-root' not in c['run']
    assert '--tilt-axis 85.0' in c['run'] and '--segment off' in c['run'] and '--denoise off' in c['run']


def test_check_wants_full_paths_and_numbers(tmp_path):
    bad = gui.check(_v(tmp_path, src='raw', work='', apix='x', dose='500', features=''))
    text = ' | '.join(bad)
    assert 'raw data folder: give the full path' in text and 'working folder: empty' in text
    assert "pixel size: 'x' is not a number" in text and 'dose per tilt: 500 is outside' in text
    assert gui.check(_v(tmp_path, src=str(tmp_path / 'missing'))) != []
    assert 'segmentation' in ' '.join(gui.check(_v(tmp_path, segment=True, features=' , ')))


def test_settings_are_loaded_from_an_existing_config(tmp_path):
    p = tmp_path / 'easiermode.yaml'
    p.write_text('site: hpc\nproject:\n  src: /data/raw\n  work: /data/work\nacquisition:\n  apix: 0.925\n'
                 '  dose_per_tilt: 3.7\n  tilt_axis: -84.2\n  thickness: 4000\n  gain_ref: null\n'
                 'denoise:\n  enabled: true\n  method: cryocare\nsegment:\n  enabled: true\n'
                 '  features: [membrane, actin]\nmissalignment:\n  mode: pretrained\n')
    v = gui.from_config(str(p))
    # /data/work does not exist here: the folder of the easiermode.yaml is the working folder (a project made on
    # another computer, e.g. opened on a Mac through /Volumes/<share>)
    assert (v['src'], v['work'], v['dose'], v['thickness'], v['site']) == ('/data/raw', str(tmp_path), '3.7', '4000', 'hpc')
    assert (v['denoise'], v['segment'], v['features'], v['missalignment'], v['gain']) == (
        'cryocare', True, 'membrane,actin', 'pretrained', '')


def test_a_linux_project_opened_through_a_mounted_share(tmp_path, monkeypatch):
    vol = tmp_path / 'Volumes' / 'labshare'
    work = vol / 'scratch' / 'me' / 'proj'
    raw = vol / 'raw' / 'set1'
    work.mkdir(parents=True)
    raw.mkdir(parents=True)
    (work / 'easiermode.yaml').write_text('project:\n  src: /cluster/labshare/raw/set1\n'
                                          '  work: /cluster/labshare/scratch/me/proj\n')
    monkeypatch.setattr(gui.projects, 'mounted', lambda *a, **k: [('labshare', str(vol))])
    v = gui.from_config(str(work / 'easiermode.yaml'))
    assert (v['work'], v['src']) == (str(work), str(raw))


STATUS = """Stages   (MissAlignment mode: off - skipped)
    link (raw_frames + mdoc_clean)     done         3 TS, links 123/123 (100%), mdocs 3
    1 motion + CTF (frame series)      partial      movies 61/123 (49%)
    2 ts_import (tomostar)             not started  TS 0/3 (0%)
    MissAlignment                      skipped      mode off
    8 reconstruction                   not started  

Progress journal (easiermode_progress.log, last 6 of 32 lines):
"""


def test_status_is_read_into_stages_and_an_overall_percent(tmp_path):
    rows = gui.parse_status(STATUS)
    assert [r[0] for r in rows] == ['link (raw_frames + mdoc_clean)', '1 motion + CTF (frame series)',
                                    '2 ts_import (tomostar)', 'MissAlignment', '8 reconstruction']
    assert [r[1] for r in rows] == ['done', 'partial', 'not started', 'skipped', 'not started']
    assert [r[3] for r in rows] == [100, 49, 0, None, 0]
    assert gui.overall(rows) == round((100 + 49) / 4.0)
    assert 'No easiermode.yaml' in gui.run_status(str(tmp_path))


def test_denoised_and_segmented_folders_are_counted(tmp_path):
    rec = tmp_path / 'warp_tiltseries' / 'reconstruction'
    rec.mkdir(parents=True)
    for i in range(4):
        (rec / ('TS_%d.mrc' % i)).write_text('x')
    (tmp_path / 'denoised_icecream').mkdir()
    for i in range(3):
        (tmp_path / 'denoised_icecream' / ('TS_%d.mrc' % i)).write_text('x')
    (tmp_path / 'denoised_cryocare').mkdir()
    for i in range(4):
        (tmp_path / 'denoised_cryocare' / ('TS_%d.mrc' % i)).write_text('x')
    (tmp_path / 'segmented').mkdir()
    rows = gui.output_rows(str(tmp_path))
    assert rows[0] == ('denoise -> denoised_cryocare/', 'done', 'tomograms 4/4', 100)
    assert rows[1] == ('denoise -> denoised_icecream/', 'partial', 'tomograms 3/4', 75)
    assert rows[2][0] == 'segment -> segmented/' and rows[2][3] is None


def _post(**k):
    p = dict(gui.POST_DEFAULTS)
    p.update(k)
    return p


def test_post_commands(tmp_path):
    (tmp_path / 'easiermode.yaml').write_text('project: {}\n')
    w = str(tmp_path)
    conf = '%s/easiermode.yaml' % w
    assert gui.post_check(w, _post()) == []
    assert gui.post_commands(w, _post()) == ['easiermode post --config %s --method cryocare --denoise --no-destripe-first '
                                             '--no-segment' % conf]
    c = gui.post_commands(w + '/', _post(p_method='cryocare_icecream', p_segment=True, p_features='membrane, actin',
                                         p_destripe=True, p_which='best'))
    assert c == ['easiermode post --config %s --method cryocare_icecream --denoise --no-destripe-first --segment --features '
                 'membrane,actin --segment-input denoised --best 5' % conf,
                 'easiermode destripe --config %s --method cryocare_icecream' % conf]
    c = gui.post_commands(w, _post(p_denoise_on=False, p_segment=True, p_seg_input='raw', p_which='list',
                                   p_ts='TS_1_ts_001 TS_2_*'))
    assert c == ["easiermode post --config %s --method cryocare --no-denoise --segment --features membrane "
                 "--segment-input raw --ts TS_1_ts_001 'TS_2_*'" % conf]


def test_split_features():
    assert gui.split_features(' membrane, actin ,,ribosome membrane') == ['membrane', 'actin', 'ribosome']
    assert gui.split_features('') == []


def test_post_check(tmp_path):
    w = str(tmp_path)
    assert 'no easiermode.yaml' in ' '.join(gui.post_check(w, _post()))
    (tmp_path / 'easiermode.yaml').write_text('project: {}\n')
    assert 'nothing to do' in ' '.join(gui.post_check(w, _post(p_denoise_on=False)))
    assert gui.post_check(w, _post(p_denoise_on=False, p_destripe=True)) == []
    assert gui.post_commands(w, _post(p_denoise_on=False, p_destripe=True)) == [
        'easiermode destripe --config %s/easiermode.yaml --method cryocare' % w]
    assert 'feature' in ' '.join(gui.post_check(w, _post(p_segment=True, p_features='')))
    assert 'whole number' in ' '.join(gui.post_check(w, _post(p_which='best', p_best='0')))
    assert "'a;rm'" in ' '.join(gui.post_check(w, _post(p_which='list', p_ts='TS_1 a;rm')))
    assert gui.post_check('relative', _post()) == ['working folder: give the full path']


def test_dry_run_result_and_cost_are_read():
    ok = 'plan\n    cost: GPU [0]; IceCream about 4 min per tomogram\nRESULT: dry-run. Nothing was run.\n'
    assert gui.dry_run_ok(ok) and gui.cost_lines(ok) == ['cost: GPU [0]; IceCream about 4 min per tomogram']
    assert not gui.dry_run_ok('ERROR: no tomograms\nRESULT: dry-run. Nothing was run.\n')
    assert not gui.dry_run_ok('RESULT: done\n') and not gui.dry_run_ok('')


def test_missalignment_train_is_offered():
    assert gui.MISSALIGN == ('off', 'pretrained', 'train')
    assert all(m in gui.MISSALIGN_HELP for m in gui.MISSALIGN)


def test_run_clock_reads_steps_and_warp_counters():
    c = gui.RunClock(now=1000.0)
    assert c.text(1000.0) == ''
    assert not c.feed('easiermode run: step 6/6  recon\n', 1000.0)
    assert not c.feed('STEP 1/8  fs_motion_and_ctf   (09:54:19)\n', 1060.0)
    assert 'running for' in c.text(1120.0)
    assert c.feed('0/5530\n', 1070.0)
    assert c.feed('10/5530, previous metadata found for 0\n', 1070.0)
    assert c.feed('30/5530, 03:35:41 remaining\n', 1660.0)        # 10 min after the step started
    t = c.text(1660.0)
    assert 'run step 6/6 recon > step 1/8 fs_motion_and_ctf' in t
    assert '30 of 5530 done (1 %)' in t
    assert 'about 3 h 46 min in total, 3 h 36 min left' in t
    assert 'Whole run so far: 11 min' in t
    assert c.feed('110/110, 3 failed, 00:00 remaining\n', 1700.0)
    assert '3 failed' in c.text(1700.0)
    assert not c.feed('3/3 tilt series have an alignment\n', 1700.0)   # a real line stays in the box
    assert not c.feed('== STEP 2/8  ts_import (10:00:00)\n', 1800.0)
    assert c.inner == (2, 8, 'ts_import') and c.count is None


def test_fmt_dur():
    assert gui.fmt_dur(20) == 'under 1 min'
    assert gui.fmt_dur(12 * 60) == '12 min'
    assert gui.fmt_dur(3 * 3600 + 36 * 60) == '3 h 36 min'


def test_run_clock_finished_line():
    c = gui.RunClock(now=0.0)
    assert c.finished(3 * 3600 + 600, 0).startswith('Finished after 3 h 10 min (started ')
    assert 'with exit code 1' in c.finished(60, 1)


def test_run_clock_headline_and_pretty_stage():
    from easiermode.gui import RunClock, pretty_stage
    c = RunClock(0.0)
    assert c.headline() == ''
    c.feed('easiermode run: step 6/6  recon', 1.0)
    assert c.headline() == 'Step 6 of 6  ·  recon'
    c.feed('STEP 1/8  motion + CTF (fs_motion_and_ctf)   (10:00:00)', 2.0)
    assert c.headline() == 'Reconstruction step 1 of 8  ·  motion + CTF (fs_motion_and_ctf)'
    c.feed('  38/38', 3.0)
    c.feed('==== segment: membrane, microtubule ====', 4.0)            # after the tomograms: not 'step 8 of 8'
    assert c.headline() == 'After the reconstruction  ·  segment: membrane, microtubule'
    assert 'segment: membrane' in c.text(5.0) and '38 of 38' not in c.text(5.0)
    c.feed('==== denoise: cryoCARE (cryocare env only, warp env removed from PATH) ====', 6.0)
    assert c.headline() == 'After the reconstruction  ·  denoise: cryoCARE'
    assert gui.overall([('a', 'done', '', 100)] * 10 + [('s', 'running', '', 95)]) == 99   # not rounded up to 100
    assert gui.overall([('a', 'done', '', 100)] * 2) == 100
    assert pretty_stage('2 ts_import (tomostar)') == 'Tilt-series import'
    assert pretty_stage('denoise (iso)') == 'Denoise (iso)'
    assert pretty_stage('segment') == 'Segmentation'
    assert pretty_stage('MissAlignment') == 'MissAlignment'


def test_several_denoise_methods(tmp_path):
    assert gui.method_text('icecream, cryocare_icecream,off,icecream') == ['icecream', 'cryocare_icecream']
    v = _v(tmp_path, denoise='icecream,cryocare_icecream')
    c = gui.commands(v)
    assert '--denoise icecream,cryocare_icecream' in c['run'] and '--method icecream,cryocare_icecream' in c['post']
    w = str(tmp_path)
    (tmp_path / 'easiermode.yaml').write_text('project: {}\n')
    p = _post(p_method='icecream,iso', p_destripe=True)
    out = gui.post_commands(w, p)
    assert '--method icecream,iso' in out[0] and len(out) == 3 and out[2].endswith('--method iso')
    assert 'tick at least one method' in ' '.join(gui.post_check(w, _post(p_method='')))
    (tmp_path / 'easiermode.yaml').write_text('denoise:\n  enabled: true\n  method: [icecream, iso]\n')
    assert gui.from_config(str(tmp_path / 'easiermode.yaml'))['denoise'] == 'icecream,iso'


def test_post_icecream_options(tmp_path):
    w = str(tmp_path)
    (tmp_path / 'easiermode.yaml').write_text('x')
    c = gui.post_commands(w, _post(p_method='icecream', p_ic_iter='10000', p_ic_crop='144'))[0]
    assert '--icecream-iterations 10000 --icecream-crop 144' in c
    assert '--icecream' not in gui.post_commands(w, _post(p_ic_iter='10000'))[0]      # cryocare: not used
    assert any('IceCream training' in b for b in gui.post_check(w, _post(p_method='icecream', p_ic_iter='500')))


def test_segment_on_tomograms_denoised_before(tmp_path):
    w = str(tmp_path)
    (tmp_path / 'easiermode.yaml').write_text('x')
    p = _post(p_denoise_on=False, p_method='', p_segment=True, p_seg_input='cryocare')
    assert any('no cryocare tomograms' in b for b in gui.post_check(w, p))       # nothing denoised yet
    for f in ('denoised_cryocare', 'denoised_cryocare_2', 'denoised_cryocare_iso'):
        os.makedirs(os.path.join(w, f))
    open(os.path.join(w, 'denoised_cryocare_2', 'TS_1_10.00Apx.mrc'), 'w').close()
    here = gui.denoised_here(w, fresh=True)
    assert here == {'cryocare': ('denoised_cryocare_2', 1)}             # empty folders are not offered
    assert gui.seg_choices([], here) == ['raw', 'cryocare']
    assert not [b for b in gui.post_check(w, p) if 'Segment on' in b]
    c = gui.post_commands(w, p)[0]
    assert '--no-denoise' in c and '--segment-input cryocare' in c
