"""Fit to map: the target pictures find the common shift of the markers; unrelated pictures move nothing."""

import numpy as np
import mrcfile
from scipy import ndimage as ndi

from easiermode import mapfit

ITEM = {'MapScaleMat': '100 0 0 100'}          # 100 map pixels per um: 10 nm per pixel


def _map(seed=1):
    rng = np.random.default_rng(seed)
    return (ndi.gaussian_filter(rng.normal(size=(1000, 1000)), 3) * 100 + 1000).astype(np.float32)


def _write(path, a):
    with mrcfile.new(str(path), overwrite=True) as m:
        m.set_data(a[::-1].astype(np.float32))      # files have rows y up
        m.voxel_size = 100.0                        # 10 nm per pixel, as the map


def test_names_and_chance():
    assert mapfit.picture_name('TS_6_ts_004') == 'TS_6_tgt_004.mrc'
    assert mapfit.picture_name('Position_3') == ''
    assert mapfit.chance(10, 0, 0.1) == 1.0
    assert mapfit.chance(10, 8, 0.02) < 1e-10


def test_finds_the_common_shift(tmp_path):
    img = _map()
    marks = []
    for i, (c, r) in enumerate([(250, 250), (700, 260), (300, 720), (720, 700), (500, 480)]):
        rr, cc = r - 30, c + 12                     # where the picture really is: 0.3 um up, 0.12 um right
        _write(tmp_path / ('TS_1_tgt_%03d.mrc' % (i + 1)), img[rr - 30:rr + 30, cc - 40:cc + 40])
        marks.append(('TS_1_ts_%03d' % (i + 1), float(c), float(r)))
    r = mapfit.fit(img, 1, marks, ITEM, str(tmp_path))
    assert r['ok'], r['why']
    assert (r['dx'], r['dy']) == (12.0, -30.0)
    assert abs(r['down_um'] + 0.30) < 1e-6 and r['agree'] == 5 and r['used'] == 5


def test_unrelated_pictures_move_nothing(tmp_path):
    img, other = _map(1), _map(2)
    marks = []
    for i, (c, r) in enumerate([(250, 250), (700, 260), (300, 720), (720, 700), (500, 480)]):
        _write(tmp_path / ('TS_1_tgt_%03d.mrc' % (i + 1)), other[r - 30:r + 30, c - 40:c + 40])
        marks.append(('TS_1_ts_%03d' % (i + 1), float(c), float(r)))
    r = mapfit.fit(img, 1, marks, ITEM, str(tmp_path))
    assert not r['ok'] and r['why']


def test_too_few_or_too_coarse(tmp_path):
    img = _map()
    assert 'only 0 target pictures' in mapfit.fit(img, 1, [('TS_1_ts_001', 500., 500.)], ITEM, str(tmp_path))['why']
    assert 'too coarse' in mapfit.fit(img, 1, [], {'MapScaleMat': '2 0 0 2'}, str(tmp_path))['why']
