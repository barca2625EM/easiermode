"""The "Start?" time estimate: per tilt series rates, divided over the GPUs; checked against the measured run."""

import os

from easiermode import estimate


def test_matches_the_measured_run():
    t = estimate.text(139, 2, 'pretrained', ['cryocare_icecream'], 0, 'job', icecream_iterations=50000,
                      icecream_crop=72)  # as run
    total = [l for l in t if l.strip().startswith('total')][0]
    assert 'about 45 h' in total                           # measured: 45.7 h (09:54 on day 1 to 07:34 on day 3)
    assert any('MissAlignment' in l and '4.5 h' in l for l in t)
    assert 'interactive session' in t[-1]


def test_more_gpus_less_time_and_every_stage_listed():
    one = estimate.text(40, 1, 'off', ['iso'], 2, 'workstation')
    two = estimate.text(40, 2, 'off', ['iso'], 2, 'workstation')
    assert [l.split()[0] for l in one[1:]] == ['reconstruction', 'iso', 'segment', 'total']
    assert 'about 4.7 h' in one[1] and 'about 2.3 h' in two[1]   # 40 x 7 min on 1 / 2 GPUs
    assert 'login node' in estimate.text(40, 0, 'off', [], 0, 'login')[-1]
    assert 'unknown' in estimate.text(None, 2)[0]


def test_count_tilt_series(tmp_path):
    for n in ('TS_1_ts_001.mrc.mdoc', 'TS_1_ts_002.mrc.mdoc', 'TS_1_ts_003.mrc.mdoc', 'map.mrc.mdoc', 'x.tif'):
        (tmp_path / n).write_text('')
    assert estimate.count_tilt_series(str(tmp_path)) == 3
    (tmp_path / 'keep.txt').write_text('TS_1_ts_002\n')
    assert estimate.count_tilt_series(str(tmp_path), str(tmp_path / 'keep.txt')) == 1
    assert estimate.count_tilt_series(str(tmp_path / 'none')) is None
