"""easiermode level: turn finished tomograms so that a tilted lamella lies flat (Warp's CTF plane)."""

import math
import os

import mrcfile
import numpy as np
from scipy import ndimage

from easiermode import gui, level, tomoview

XML = '<TiltSeries><CTF PlaneNormal="%s" LevelAngleX="0" LevelAngleY="0" Bfactor="0"></CTF></TiltSeries>'


def _normal(deg_y, deg_x=0.0):
    n = np.array([math.tan(math.radians(deg_y)), math.tan(math.radians(deg_x)), 1.0])
    return tuple(n / np.linalg.norm(n))


def test_plane_normal_and_angles(tmp_path):
    p = tmp_path / 'TS_1.xml'
    p.write_text(XML % '-0.3408673, 0.008111221, 0.9400764')
    n = level.plane_normal(str(p))
    ay, ax = level.angles(n)
    assert round(ay, 1) == -19.9 and round(ax, 1) == 0.5
    p.write_text('<TiltSeries></TiltSeries>')
    assert level.plane_normal(str(p)) is None and level.plane_normal(str(tmp_path / 'none.xml')) is None


def test_direction_is_the_one_checked_on_data():
    """Cow brain TS_01_ts_003: Warp plane -19.9 deg; turning the XZ view by +19.9 deg (ndimage.rotate) made a
    tilted layer level. level_array must turn the same way."""
    v = ndimage.gaussian_filter(np.random.default_rng(0).normal(size=(60, 40, 80)).astype(np.float32), 2)
    out = level.level_array(v, _normal(-19.9))
    ref = ndimage.rotate(v, 19.9, axes=(2, 0), reshape=False, order=3, mode='constant', cval=float(v.mean()))
    assert np.corrcoef(out[10:50, :, 20:60].ravel(), ref[10:50, :, 20:60].ravel())[0, 1] > 0.99


def test_a_tilted_slab_becomes_flat():
    Z, Y, X = 80, 40, 120
    zz, yy, xx = np.mgrid[:Z, :Y, :X].astype(float)
    n = np.array(_normal(15, -8))
    d = (xx - (X - 1) / 2) * n[0] + (yy - (Y - 1) / 2) * n[1] + (zz - (Z - 1) / 2) * n[2]
    slab = (np.abs(d) < 5).astype(np.float32)
    def z_at(vol, y):                                               # z centre of the slab along one Y row
        return float(np.where(vol[:, y, 40:80].mean(axis=1) > 0.5)[0].mean())
    flat = level.level_array(slab, n, both=True)
    assert abs(z_at(flat, 8) - z_at(flat, 32)) < 0.5 and len(np.where(flat[:, 10:30, 40:80].mean(
        axis=(1, 2)) > 0.5)[0]) == 10                               # 10 slices thick everywhere = flat
    only_y = level.level_array(slab, n, both=False)
    assert abs(z_at(only_y, 8) - z_at(only_y, 32)) > 2              # still tilted about X


def _project(tmp_path, names=('TS_1', 'TS_2'), planes=('-0.34, 0.0, 0.94', None)):
    rec = tmp_path / 'warp_tiltseries' / 'reconstruction'
    rec.mkdir(parents=True)
    rng = np.random.default_rng(1)
    for n, pl in zip(names, planes):
        with mrcfile.new(str(rec / ('%s_10.00Apx.mrc' % n))) as m:
            m.set_data(rng.normal(size=(20, 24, 28)).astype(np.float16))
            m.voxel_size = 10.0
        if pl:
            (tmp_path / 'warp_tiltseries' / ('%s.xml' % n)).write_text(XML % pl)
    return {'project': {'work': str(tmp_path)}, 'recon': {'tomo_apix': 10.0}, 'site': 'workstation'}


def test_run_level(tmp_path):
    cfg = _project(tmp_path)
    assert level.run_level(cfg, 'raw') == 0
    assert not (tmp_path / 'raw_leveled').exists()                          # dry-run: nothing written
    assert level.run_level(cfg, 'raw', apply=True) == 1                     # TS_2 has no plane: said, not hidden
    out = tmp_path / 'raw_leveled' / 'TS_1_10.00Apx.mrc'
    with mrcfile.open(str(out)) as m:
        assert m.data.shape == (20, 24, 28) and m.data.dtype == np.float16 and float(m.voxel_size.x) == 10.0
    rows = (tmp_path / 'raw_leveled' / 'level_angles.csv').read_text().splitlines()
    assert rows[1] == 'TS_1_10.00Apx.mrc,tilt_axis,-19.89,0.00,19.89,0.00'
    assert level.todo(str(tmp_path), 'warp_tiltseries/reconstruction', 'raw_leveled', ['*_10.00Apx.mrc'],
                      ts=['TS_1'])[0] == []                                 # done
    assert level.todo(str(tmp_path), 'warp_tiltseries/reconstruction', 'raw_leveled', ['*_10.00Apx.mrc'],
                      ts=['TS_1'], both=True)[0] == ['TS_1_10.00Apx.mrc']    # other axes asked: again
    assert sorted(os.listdir(str(tmp_path / 'warp_tiltseries' / 'reconstruction'))) == [
        'TS_1_10.00Apx.mrc', 'TS_2_10.00Apx.mrc']                           # the input is not changed
    assert ('raw_leveled', 'raw_leveled') in tomoview.sources(str(tmp_path))


def test_folders_and_a_denoised_input_made_later(tmp_path):
    cfg = _project(tmp_path)
    cfg['denoise'] = {'enabled': True, 'method': 'cryocare_icecream'}
    assert level.folders(cfg, 'raw')[:2] == ('warp_tiltseries/reconstruction', 'raw_leveled')
    assert level.folders(cfg, 'icecream')[:2] == ('denoised_icecream', 'denoised_icecream_leveled')
    assert level.run_level(cfg, 'cryocare_icecream') == 0       # not denoised yet: the dry-run warns, Run makes it
    assert level.run_level(cfg, 'cryocare_icecream', apply=True) == 1


def test_gui_level(tmp_path):
    (tmp_path / 'easiermode.yaml').write_text('x: 1\n')
    p = dict(gui.POST_DEFAULTS, p_denoise_on=False, p_level=True, p_level_on='cryocare_icecream',
             p_method='cryocare_icecream', p_level_both=True, p_which='list', p_ts='TS_1_ts_003')
    assert gui.post_check(str(tmp_path), p) == []
    assert gui.post_commands('/w', p) == ['easiermode level --config /w/easiermode.yaml --input cryocare_icecream '
                                          '--both --ts TS_1_ts_003']
    p['p_level_on'] = 'ddw'
    assert any('Level the tomograms of ddw' in b for b in gui.post_check(str(tmp_path), p))
    assert gui.level_folder('raw') == 'raw_leveled/' and gui.level_folder('iso') == 'denoised_iso_leveled/'
    p = dict(gui.POST_DEFAULTS, p_denoise_on=False)
    assert any('nothing to do' in b for b in gui.post_check(str(tmp_path), p))
