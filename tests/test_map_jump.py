# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Maps <-> tomograms: the finest map a tilt series lies on (a tomogram's "Show on map"), and View pictures as fine
as the map (PACEtomo's View picture on a lamella map taken at View magnification)."""
import numpy as np

from easiermode import mapview as mv
from test_mapview import _item, _write


def test_where_is_the_finest_map(tmp_path):
    grid = _item('grid.mrc', 1.0, (0.0, 0.0), (400, 300))                      # 1 um pixels: the whole grid
    lam = _item('lam.mrc', 10.0, (5.0, 5.0), (400, 300))                       # 0.1 um pixels around (5, 5)
    for n in ('grid.mrc', 'lam.mrc'):
        _write(tmp_path / n, np.ones((300, 400)))
    nav = {('grid.mrc', 0): grid, ('lam.mrc', 0): lam}
    tgts = {'TS_1_ts_001': (6.0, 4.0), 'TS_2_ts_001': (100.0, -50.0), 'TS_3_ts_001': (900.0, 0.0)}
    d = str(tmp_path)
    assert mv.where(d, 'TS_1_ts_001', nav, tgts) == (str(tmp_path / 'lam.mrc'), 0)    # on both: the lamella map
    assert mv.where(d, 'TS_2_ts_001', nav, tgts) == (str(tmp_path / 'grid.mrc'), 0)   # only on the grid map
    assert mv.where(d, 'TS_3_ts_001', nav, tgts) is None                               # on no map
    assert mv.where(d, 'TS_9_ts_001', nav, tgts) is None                               # no position known
    assert mv.where(d, 'TS_01_ts_001', nav, tgts) == (str(tmp_path / 'lam.mrc'), 0)   # padded working-folder name


def test_padded_names_match_the_map_names():
    """easiermode link pads TS numbers when widths differ (TS_5 next to TS_10 -> TS_05): the map still finds them."""
    from easiermode import map_gui
    assert mv.ts_key('TS_05_ts_003') == mv.ts_key('TS_5_ts_003') == 'TS_5_ts_003'
    assert mv.same_ts('TS_05_ts_003', ['TS_5_ts_003', 'TS_50_ts_003']) == 'TS_5_ts_003'
    assert mv.same_ts('TS_5_ts_003', {'TS_05_ts_003'}) == 'TS_05_ts_003'
    assert mv.same_ts('TS_5_ts_003', ['TS_15_ts_003', 'TS_5_ts_030']) is None
    assert map_gui.match('TS_5_ts_001', {'TS_05_ts_001'}) == 'TS_05_ts_001'


def test_view_picture_as_fine_as_the_map_is_laid(tmp_path):
    lam = _item('poly_map.mrc', 10.0, (0.0, 0.0), (400, 300))
    view = _item('TS_2_tgt_001_view.mrc', 10.0, (2.0, 1.0), (300, 200), raw=(2.0, 1.0))
    coarse = _item('search.mrc', 2.0, (1.0, 1.0), (300, 200))                  # coarser than the map: not laid
    for n in ('poly_map.mrc', 'TS_2_tgt_001_view.mrc', 'search.mrc'):
        _write(tmp_path / n, np.ones((300, 400)))
    nav = {('poly_map.mrc', 0): lam, ('TS_2_tgt_001_view.mrc', 0): view, ('search.mrc', 0): coarse}
    f = mv.finer(nav, str(tmp_path / 'poly_map.mrc'), 0, str(tmp_path))
    assert [p for p, _, _ in f] == [str(tmp_path / 'TS_2_tgt_001_view.mrc')]


def test_link_report_names(tmp_path):
    """The link report pairs the working-folder names with the raw-data names, whatever the naming."""
    from easiermode import tomoview
    (tmp_path / 'easiermode_link_report.csv').write_text(
        'ts,raw_name,status\nTS_05_ts_003,TS_5_ts_003,OK\nTS_10_ts_001,TS_10_ts_001,OK\n')
    assert tomoview.raw_names(str(tmp_path)) == {'TS_05_ts_003': 'TS_5_ts_003'}
    assert tomoview.raw_names(str(tmp_path / 'none')) == {}
