# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode status: progress, last log line and failure counts on a fake half-finished project."""

import os
import time

from easiermode import cli
from easiermode.status import count_patterns, last_line
from test_v01 import make_raw


def test_count_patterns_across_blocks(tmp_path, monkeypatch):
    import easiermode.status as st
    monkeypatch.setattr(st, 'CHUNK', 7)                     # force matches across block borders
    p = tmp_path / 'x.log'
    p.write_text('ok\nAreTomo failed for TS_1\nx\nAreTomo failed again\nerror running WarpTools\n')
    c = count_patterns(str(p))
    assert c['AreTomo failed'] == 2 and c['error running'] == 1 and c['Failed to process'] == 0


def test_last_line_strips_colour_and_progress(tmp_path):
    p = tmp_path / 'x.log'
    p.write_text('first\n\x1b[42mWarpTools ts_stack\x1b[0m\n10%\r50%\r90% done\n\n')
    assert last_line(str(p)) == '90% done'


def test_status_half_finished(tmp_path, capsys):
    raw = str(tmp_path / 'raw')
    work = tmp_path / 'work'
    make_raw(raw)
    assert cli.main(['init', '--src', raw, '--work', str(work), '--raw-root', raw, '--apply']) == 0
    cfg = str(work / 'easiermode.yaml')
    assert cli.main(['link', '--config', cfg, '--apply']) == 0
    # 12 of 24 movies motion-corrected, TS_1 stacked + aligned, TS_2 stacked with a stale lock
    (work / 'warp_frameseries' / 'average').mkdir(parents=True)
    for i in range(24):
        (work / 'warp_frameseries' / ('m%d.xml' % i)).write_text('')   # Warp writes all XMLs up front
    for i in range(12):
        (work / 'warp_frameseries' / 'average' / ('m%d.mrc' % i)).write_text('')
    for ts, aln in (('TS_1_ts_001', True), ('TS_2_ts_002', False)):
        d = work / 'warp_tiltseries' / 'tiltstack' / ts
        d.mkdir(parents=True)
        (d / (ts + '.st')).write_text('')
        if aln:
            (d / (ts + '.aln')).write_text('')
        else:
            (d / '.lock').write_text('')
    (work / 'recon_align.log').write_text('start\nGPU 0: AreTomo failed for TS_2_ts_002 (exit 5).\nlast step\n')
    os.utime(str(work / 'recon_align.log'), (time.time() + 5, time.time() + 5))   # newest log
    capsys.readouterr()
    assert cli.main(['status', '--config', cfg]) == 0
    out = capsys.readouterr().out
    assert 'movies 12/24 ( 50%)' in out
    assert 'TS 1/2 ( 50%)' in out
    assert 'newest   : recon_align.log' in out
    assert 'last line: last step' in out
    assert 'AreTomo failed     1' in out and 'must be 0' in out
    assert '1 TS have a .lock but no AreTomo3 result' in out


def test_count_patterns_ignores_recon_summary(tmp_path):
    p = tmp_path / 'x.log'
    p.write_text('AreTomo failed for TS_1\n    AreTomo failed     0\n    error running      0\n')
    c = count_patterns(str(p))
    assert c['AreTomo failed'] == 1 and c['error running'] == 0


def test_status_missalignment_and_post_rows(tmp_path):
    """MissAlignment (iterations, TS in the running one) and denoise/segment rows; GUI parses them."""
    from easiermode.gui import output_rows, parse_status
    from easiermode.status import missalignment_stage, post_stages
    work = tmp_path / 'w'
    xml = work / 'warp_tiltseries'
    xml.mkdir(parents=True)
    for t in ('A', 'B'):
        (xml / (t + '.xml')).write_text('')
    ma = work / 'missalignment'
    for n, ts in ((1, 'AB'), (2, 'AB'), (3, 'A')):
        (ma / ('iter%d' % n)).mkdir(parents=True)
        for t in ts:
            (ma / ('iter%d' % n) / (t + '.xml')).write_text('')
    cfg = {'project': {'work': str(work)}, 'missalignment': {'mode': 'pretrained'},
           'denoise': {'enabled': True, 'method': 'iso'}, 'segment': {'enabled': True, 'features': ['membrane']}}
    row = missalignment_stage(cfg, str(work))
    assert row[1] == 'partial' and 'iterations 2/8' in row[2] and 'iteration 3: TS 1/2' in row[2]
    assert missalignment_stage({'project': {'work': str(work)}}, str(work))[1] == 'skipped'
    rec = xml / 'reconstruction'
    rec.mkdir()
    for t in ('A', 'B'):
        (rec / (t + '_10.00Apx.mrc')).write_text('')
    (work / 'denoised_iso').mkdir()
    (work / 'denoised_iso' / 'A_10.00Apx.mrc').write_text('')
    (work / 'denoised_ddw').mkdir()                     # an older run with another method: still listed by the GUI
    rows = post_stages(cfg, str(work), 2)
    assert rows[0] == ('denoise (iso)', 'partial', 'tomograms 1/2 ( 50%) -> denoised_iso/')
    assert rows[1][0] == 'segment (membrane)' and rows[1][1] == 'not started'
    text = 'Stages\n' + ''.join('    %-34s %-12s %s\n' % r for r in [row] + rows)
    parsed = parse_status(text)
    assert [r[0] for r in parsed] == ['MissAlignment', 'denoise (iso)', 'segment (membrane)']
    assert parsed[0][3] == 31 and parsed[1][3] == 50
    extra = output_rows(str(work), {'denoised_iso', 'segmented'})
    assert [r[0] for r in extra] == ['denoise -> denoised_ddw/']


def test_denoise_now_reads_the_newest_log(tmp_path):
    import time
    from easiermode import status
    w = tmp_path
    (w / 'cryocare' / 'halves_tmp').mkdir(parents=True)
    (w / 'icecream_cc').mkdir()
    t = time.time()
    (w / 'cryocare' / 'train.log').write_text('Epoch 1/100\n...\nEpoch 37/100\n200/200 [====] - loss: 4.0\n')
    assert status.denoise_now(str(w), 'cryocare_icecream', 10, now=t) == (
        'cryoCARE training: epoch 37/100 (36%) (step 2 of 7)', 36)
    (w / 'cryocare' / 'predict_odd.log').write_text('81%| 208/256 [02:02<00:28, 1.67it/s]\r')
    for i in range(4):
        (w / 'cryocare' / 'halves_tmp' / ('TS_%d.mrc' % i)).write_text('')
    os.utime(w / 'cryocare' / 'predict_odd.log', (t + 1, t + 1))
    assert status.denoise_now(str(w), 'cryocare_icecream', 10, now=t + 2) == (
        'cryoCARE on the odd halves: 4/10 tomograms (40%) (step 5 of 7)', 40)
    (w / 'icecream_cc' / 'train.log').write_text(
        'Training:  57%|#   | 14291/25000 [3:41:06<2:47:20,  1.07it/s, loss=0.09]\r'
        'Training:  57%|#   | 14292/25000 [3:41:07<2:48:08,  1.06it/s, loss=0.09]')
    os.utime(w / 'icecream_cc' / 'train.log', (t + 3, t + 3))
    assert status.denoise_now(str(w), 'cryocare_icecream', 10, now=t + 4) == (
        'IceCream training 14292/25000 (57%), about 2:48:08 left (step 6 of 7)', 57)
    assert status.denoise_now(str(w), 'cryocare_icecream', 10, now=t + 3 + 3600) == ('', None)   # old: not running
    assert status.denoise_now(str(w), 'iso', 10, now=t) == ('', None)


def test_running_denoise_row(tmp_path):
    from easiermode import status
    rec = tmp_path / 'warp_tiltseries' / 'reconstruction'
    rec.mkdir(parents=True)
    for i in range(3):
        (rec / ('TS_%d_10.00Apx.mrc' % i)).write_text('')
    (tmp_path / 'icecream').mkdir()
    (tmp_path / 'icecream' / 'train.log').write_text('Training: 10%| | 2500/25000 [0:40:00<6:00:00, 1.0it/s]')
    cfg = {'project': {'work': str(tmp_path)}, 'recon': {'tomo_apix': 10.0},
           'denoise': {'enabled': True, 'method': 'icecream'}}
    row = status.post_stages(cfg, str(tmp_path))[0]
    assert row[1] == 'running' and row[2].startswith('now: IceCream training 2500/25000 (10%)')
    assert row[2].endswith('tomograms 0/3 (  0%) -> denoised_icecream/')
