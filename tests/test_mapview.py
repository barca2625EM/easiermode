# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
import numpy as np
import mrcfile

from easiermode import mapview as mv


def _montage(tmp_path, aligned=True):
    """2 x 1 pieces of 10 x 8 px, 2 px overlap, in 2 montage sections; the aligned coordinates move piece 2 by 1 px."""
    p = tmp_path / 'map.mrc'
    d = np.zeros((4, 8, 10), np.uint16)
    d[0], d[1], d[2], d[3] = 100, 200, 300, 400
    with mrcfile.new(str(p)) as m:
        m.set_data(d)
    lines = ['PixelSpacing = 75.9', 'ImageFile = map.mrc', 'ImageSize = 10 8', 'Montage = 1', '']
    for z, (x, y, s) in enumerate([(0, 0, 0), (8, 0, 0), (0, 0, 1), (8, 0, 1)]):
        lines += ['[ZValue = %d]' % z, 'PieceCoordinates = %d %d %d' % (x, y, s)]
        if aligned:
            lines.append('AlignedPieceCoordsVS = %d %d %d' % (x + (z % 2), y, s))
        lines.append('')
    lines += ['[MontSection = 1]', 'StagePosition = 10.5 -3', 'PixelSpacing = 75.9', '']
    (tmp_path / 'map.mrc.mdoc').write_text('\n'.join(lines))
    (tmp_path / 'ts.mrc').write_bytes(b'')
    (tmp_path / 'ts.mrc.mdoc').write_text('PixelSpacing = 1\nImageFile = ts.mrc\n\n[ZValue = 0]\nTiltAngle = 0\n')
    return str(p)


def test_pieces_maps_and_stage(tmp_path):
    p = _montage(tmp_path)
    assert mv.pieces(p + '.mdoc') == {0: [(0, 0, 0), (1, 9, 0)], 1: [(2, 0, 0), (3, 9, 0)]}
    assert mv.pieces(p + '.mdoc', 'PieceCoordinates')[0] == [(0, 0, 0), (1, 8, 0)]
    assert mv.maps(str(tmp_path)) == [(p, 2)]                   # ts.mrc is not a montage
    assert mv.stage_info(p + '.mdoc') == {1: (10.5, -3.0, 75.9)}


def test_stitch_places_and_blends(tmp_path):
    p = _montage(tmp_path)
    img, b = mv.stitch(p, 1, raw=True)
    assert b == 1 and img.shape == (8, 19)
    assert img[0, 0] == 300 and img[0, 18] == 400 and 300 < img[0, 9] < 400   # the overlap is a blend
    pic, _ = mv.stitch(p, 0)
    assert pic.dtype == np.uint8 and pic.shape == (8, 19) and pic[:, 0].max() < pic[:, 18].min()


def test_single_image_file(tmp_path):
    p = tmp_path / 'view.mrc'
    a = np.arange(48, dtype=np.float32).reshape(6, 8)
    with mrcfile.new(str(p)) as m:
        m.set_data(a)
    assert mv.sections(str(p)) == ('slice', [0])
    img, b = mv.picture(str(p), 0, raw=True)
    assert b == 1 and img.shape == (6, 8) and img[0, 0] == 40 and img[-1, 0] == 1e-3    # y up; real 0 kept


def _nav_and_targets(tmp_path):
    """A navigator with montage 2 of map.mrc (2 px per um, y flipped, centre at stage 10, 20), a PACEtomo targets
    file and one tilt series known only from its mdoc."""
    (tmp_path / 'nav.nav').write_text('AdocVersion = 2.00\n\n[Item = 1]\nType = 2\n'
                                      'MapFile = X:\\\\data\\\\map.mrc\nMapSection = 1\nStageXYZ = 10 20 0\n'
                                      'MapScaleMat = 2 0 0 -2\nMapWidthHeight = 19 8\n\n'
                                      '[Item = 2]\nType = 0\nStageXYZ = 1 1 0\n')
    (tmp_path / 'TS_1_tgts.txt').write_text('_set dataset = x\n\n_tgt = 001\ntgtfile = TS_1_tgt_001.mrc\n'
                                            'tsfile = TS_1_ts_001.mrc\nstageX = 10\nstageY = 20\n\n'
                                            '_tgt = 002\ntgtfile = TS_1_tgt_002.mrc\ntsfile = TS_1_ts_002.mrc\n'
                                            'SSX = 1\nstageX = 12\nstageY = 19.5\n\n'
                                            '_tgt = 003\ntsfile = TS_1_ts_003.mrc\nstageX = 40\nstageY = 20\n')
    (tmp_path / 'TS_9_ts_001.mrc.mdoc').write_text('ImageFile = TS_9_ts_001.mrc\n\n[ZValue = 0]\nTiltAngle = 30\n'
                                                   'StagePosition = 99 99\n\n[ZValue = 1]\nTiltAngle = 0.1\n'
                                                   'StagePosition = 11 20\n')


def test_targets_and_positions_on_a_map(tmp_path):
    p = _montage(tmp_path)
    _nav_and_targets(tmp_path)
    nav = mv.nav_maps(str(tmp_path))
    assert list(nav) == [('map.mrc', 1)]                       # Windows path: the file name only
    t = mv.targets(str(tmp_path))
    assert t == {'TS_1_ts_001': (10.0, 20.0), 'TS_1_ts_002': (12.0, 19.5), 'TS_1_ts_003': (40.0, 20.0),
                 'TS_9_ts_001': (11.0, 20.0)}                  # the mdoc: its least tilted image
    assert mv.stage_to_map(nav[('map.mrc', 1)], 12, 19.5) == (13.5, 3.0)   # SerialEM's y runs down: turned over
    assert mv.frame(p, 1) == (0, 0, 19, 8)
    assert mv.to_picture(13.5, 3.0, (0, 0, 19, 8), 1) == (13.5, 5.0)      # rows from the top
    got = {ts: (c, r) for ts, c, r in mv.on_map(p, 1)}
    assert got == {'TS_1_ts_001': (9.5, 4.0), 'TS_1_ts_002': (13.5, 5.0), 'TS_9_ts_001': (11.5, 4.0)}
    assert mv.on_map(p, 0) == []                               # montage 1 is not in the navigator


def test_project_src(tmp_path):
    from easiermode import map_gui
    (tmp_path / 'easiermode.yaml').write_text('project:\n  name: x\n  src: /data/raw\n')
    assert map_gui.project_src(str(tmp_path)) == '/data/raw'
    assert map_gui.project_src(str(tmp_path / 'none')) == '' and map_gui.project_src('') == ''


def test_region_reads_a_part_again(tmp_path):
    p = _montage(tmp_path)
    whole, b = mv.stitch(p, 1, raw=True)
    part = mv.region(p, 1, (0, 0, 19, 8), 1)                  # everything, at full resolution
    assert part.shape == whole.shape and np.allclose(part, whole, rtol=1e-4)
    right = mv.region(p, 1, (12, 2, 18, 6), 1)                 # only the second piece: rows from the top
    assert right.shape == (4, 6) and np.allclose(right, 400)
    two = mv.region(p, 1, (0, 0, 18, 8), 2)                    # binned 2
    assert two.shape == (4, 9) and np.allclose(two[:, 0], 300) and np.allclose(two[:, -1], 400)
    v = tmp_path / 'view.mrc'
    a = np.arange(48, dtype=np.float32).reshape(6, 8) + 1
    with mrcfile.new(str(v)) as m:
        m.set_data(a)
    assert np.allclose(mv.region(str(v), 0, (2, 1, 5, 3), 1), a[::-1][1:3, 2:5])


def _item(name, scale, stage, wh, turn=0.0, raw=None, sec=0):
    """A navigator map item: scale map pixels per um, turned by turn degrees."""
    import math
    c, s = math.cos(math.radians(turn)) * scale, math.sin(math.radians(turn)) * scale
    it = {'Type': '2', 'MapFile': 'X:\\\\data\\\\' + name, 'MapSection': str(sec), 'MapMontage': '0',
          'MapScaleMat': '%g %g %g %g' % (c, -s, s, c), 'StageXYZ': '%g %g 0' % stage,
          'MapWidthHeight': '%d %d' % wh}
    if raw:
        it['RawStageXY'] = '%g %g' % raw
    return it


def _pattern(sx, sy):
    return 100 + np.sin(sx * 2.1) + np.cos(sy * 1.7 + sx * 0.3)


def _write(path, a):
    with mrcfile.new(str(path), overwrite=True) as m:
        m.set_data(a[::-1].astype(np.float32))           # files have rows y up


def _picture_of(item, wh):
    """What a camera at the item's place sees of _pattern (rows from the top)."""
    W, H = wh
    rr, cc = np.mgrid[0:H, 0:W]
    sx, sy = mv.map_to_stage(item, cc + 0.5, H - rr - 0.5)
    return _pattern(sx, sy)


def test_stage_and_map_round_trip():
    it = _item('m.mrc', 13.0, (5.0, -2.0), (400, 300), turn=30)
    sx, sy = mv.map_to_stage(it, *mv.stage_to_map(it, 7.5, -1.25))
    assert abs(sx - 7.5) < 1e-9 and abs(sy + 1.25) < 1e-9


def test_finer_picture_laid_where_the_navigator_puts_it(tmp_path):
    mi = _item('maps.mrc', 10.0, (0.0, 0.0), (400, 300))                       # 0.1 um pixels: 40 x 30 um
    vi = _item('TS_1_tgt_001_view.mrc', 50.0, (3.0, -2.0), (300, 200), turn=170, raw=(3.0, -2.0))
    ti = _item('TS_1_tgt_001.mrc', 1000.0, (3.0, -2.0), (300, 200))            # a target picture: not laid
    far = _item('far.mrc', 50.0, (300.0, 0.0), (300, 200))                      # not on this map
    _write(tmp_path / 'maps.mrc', _picture_of(mi, (400, 300)))
    _write(tmp_path / 'TS_1_tgt_001_view.mrc', _picture_of(vi, (300, 200)))
    _write(tmp_path / 'TS_1_tgt_001.mrc', np.ones((200, 300)))
    _write(tmp_path / 'far.mrc', np.ones((200, 300)))
    nav = {('maps.mrc', 0): mi, ('TS_1_tgt_001_view.mrc', 0): vi, ('TS_1_tgt_001.mrc', 0): ti, ('far.mrc', 0): far}
    m = str(tmp_path / 'maps.mrc')
    assert mv.maps(str(tmp_path)) == []                                         # no montage, no navigator
    assert [p for p, _ in mv.maps(str(tmp_path), nav)] == [str(tmp_path / 'far.mrc'), m]   # not PACEtomo's pictures
    f = mv.finer(nav, m, 0, str(tmp_path))
    assert [p for p, _, _ in f] == [str(tmp_path / 'TS_1_tgt_001_view.mrc')]
    vp, vs, item = f[0]
    src, bv = mv.picture(vp, vs, raw=True)
    img, b = mv.picture(m, 0, raw=True)
    frm = mv.frame(m, 0)
    rr, cc = np.mgrid[0:img.shape[0], 0:img.shape[1]]
    vals, inside = mv.lay(src, bv, mv.frame(vp, vs), item, mi, frm, b, cc, rr)
    assert 2200 < inside.sum() < 2600                                           # 6 x 4 um = 60 x 40 map pixels
    assert np.abs(vals[inside] - img[inside]).mean() < 0.2                      # the same place on both (half a
    off, _ = mv.lay(src, bv, mv.frame(vp, vs), item, mi, frm, b, cc + 10, rr)   # pixel apart), 1 um off: far worse
    assert np.abs(off[inside] - img[inside]).mean() > 0.6
    cs = np.array(mv.outline(item, mv.frame(vp, vs), mi, frm, b))
    assert np.allclose(cs.mean(axis=0), mv.to_picture(*mv.stage_to_map(mi, 3.0, -2.0), frm=frm, b=b), atol=0.6)


def test_raw_stage_is_used_for_laid_pictures(tmp_path):
    mi = _item('maps.mrc', 10.0, (0.0, 0.0), (400, 300))
    vi = _item('a_view.mrc', 50.0, (3.0, -2.0), (300, 200), raw=(4.0, -2.0))
    for n in ('maps.mrc', 'a_view.mrc'):
        _write(tmp_path / n, np.ones((300, 400)))
    f = mv.finer({('maps.mrc', 0): mi, ('a_view.mrc', 0): vi}, str(tmp_path / 'maps.mrc'), 0, str(tmp_path))
    assert f[0][2]['StageXYZ'] == '4 -2' and vi['StageXYZ'] == '3 -2 0'        # the item itself is not changed
