# SPDX-License-Identifier: GPL-3.0-or-later
import os

import pytest

from easiermode import tomoview as tv

np = pytest.importorskip('numpy')
mrcfile = pytest.importorskip('mrcfile')


def _tomo(path, nz=12, ny=40, nx=30):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    a = np.random.default_rng(0).normal(size=(nz, ny, nx)).astype(np.float32)
    with mrcfile.new(path, overwrite=True) as m:
        m.set_data(a)


def _project(tmp_path):
    w = str(tmp_path / 'proj')
    rec = os.path.join(w, tv.RECON)
    for ts in ('TS_1_ts_01', 'TS_1_ts_010', 'TS_2_ts_001'):
        f = '%s_10.00Apx.mrc' % ts
        _tomo(os.path.join(rec, f))
        for sub in ('even', 'odd', 'ctf'):
            _tomo(os.path.join(rec, sub, f), nz=4)
        open(os.path.join(rec, f[:-4] + '.png'), 'w').write('png')
        _tomo(os.path.join(w, 'denoised_iso', f))
        _tomo(os.path.join(w, 'segmented', '%s_10.00Apx__membrane.mrc' % ts), nz=4)
    _tomo(os.path.join(w, 'denoised_cryocare_icecream', 'TS_1_ts_01_10.00Apx.mrc'))
    _tomo(os.path.join(w, 'cryocare_halves', 'even', 'TS_1_ts_01_10.00Apx.mrc'), nz=4)
    _tomo(os.path.join(w, 'warp_frameseries', 'TS_1_ts_01_001.mrc'), nz=2)
    os.makedirs(os.path.join(w, 'validation'))
    open(os.path.join(w, 'validation', 'validation.csv'), 'w').write(
        'tilt_series,mdoc_tilts,used_tilts,thickness_A,ts_ctf_res,flags\n'
        'TS_1_ts_01,41,35,1887.0,22.6,ctf>10\nTS_2_ts_001,41,37,2886.0,7.8,\n')
    return w


def _files(w):
    out = set()
    for d, _, fs in os.walk(w):
        for f in fs:
            p = os.path.join(d, f)
            out.add((os.path.relpath(p, w), os.path.getsize(p)))
    return out


def test_sources_metrics_thumbnail(tmp_path):
    w = _project(tmp_path)
    assert [s for s, _ in tv.sources(w)] == ['reconstruction', 'denoised_cryocare_icecream', 'denoised_iso']
    assert [t for t, _ in tv.tomograms(w, tv.RECON)] == ['TS_1_ts_01', 'TS_1_ts_010', 'TS_2_ts_001']
    m = tv.metrics(w)
    assert tv.metric_text(m['TS_1_ts_01']) == 'CTF 22.6 A, 189 nm, 35/41 tilts, flag: ctf>10'
    assert tv.metric_text(None) == 'no validation report'
    p = tv.thumbnail(w, tv.RECON, 'TS_1_ts_01', tv.tomograms(w, tv.RECON)[0][1], size=20)
    assert p == os.path.join(w, 'thumbnails', 'reconstruction', 'TS_1_ts_01.png') and os.path.getsize(p) > 0
    assert max(tv.xz(tv.tomograms(w, tv.RECON)[0][1], size=20).size) <= 20


def test_choice_round_trip(tmp_path):
    w = _project(tmp_path)
    assert tv.read_choice(w) == {} and tv.excluded(w) == []
    tv.write_choice(w, {'TS_1_ts_01': 'exclude', 'TS_2_ts_001': 'keep'})
    assert tv.excluded(w) == ['TS_1_ts_01']


def test_move_excluded_and_put_back(tmp_path):
    w = _project(tmp_path)
    before = _files(w)
    items = tv.files_of(w, ['TS_1_ts_01'])
    got = sorted(r for r, _ in items)
    # its reconstruction + halves + ctf + png, denoised and segmented copies, cryoCARE halves; NOT TS_1_ts_010
    assert len(got) == 9, got
    assert not any('TS_1_ts_010' in r or 'warp_frameseries' in r for r in got)
    assert tv.move_away(w, items) == 9
    assert not os.path.exists(os.path.join(w, tv.RECON, 'TS_1_ts_01_10.00Apx.mrc'))
    assert os.path.isfile(os.path.join(w, '_excluded', tv.RECON, 'TS_1_ts_01_10.00Apx.mrc'))
    assert os.path.isfile(os.path.join(w, tv.RECON, 'TS_1_ts_010_10.00Apx.mrc'))
    assert len(tv.excluded_items(w)) == 9
    moved, left = tv.put_back(w)
    assert (moved, left) == (9, [])
    after = {f for f in _files(w) if not f[0].startswith('_excluded')}
    assert after == before


def test_move_a_version_and_refusals(tmp_path):
    w = _project(tmp_path)
    items = tv.folder_items(w, 'denoised_cryocare_icecream')
    assert [r for r, _ in items] == ['denoised_cryocare_icecream', 'cryocare_halves']
    assert tv.move_away(w, items) == 2
    assert not os.path.exists(os.path.join(w, 'cryocare_halves'))
    assert 'denoised_cryocare_icecream' not in dict(tv.sources(w))
    with pytest.raises(ValueError):
        tv.folder_items(w, 'warp_frameseries')
    with pytest.raises(ValueError):
        tv.move_away(w, [('warp_frameseries/TS_1_ts_01_001.mrc', 0)])
    with pytest.raises(ValueError):
        tv.move_away(w, [('../elsewhere', 0)])
    assert tv.put_back(w) == (2, [])
    assert os.path.isdir(os.path.join(w, 'cryocare_halves', 'even'))


def test_post_skips_excluded(tmp_path):
    from easiermode import post
    w = _project(tmp_path)
    cfg = {'project': {'work': w}, 'recon': {'tomo_apix': 10.0}}
    assert post.post_settings(cfg)['patterns'] == ['*_10.00Apx.mrc']
    tv.write_choice(w, {'TS_1_ts_01': 'exclude'})
    p = post.post_settings(cfg)
    assert p['skipped'] == ['TS_1_ts_01']
    assert p['patterns'] == ['TS_1_ts_010_10.00Apx.mrc', 'TS_2_ts_001_10.00Apx.mrc']
    assert post.post_settings(cfg, ts=['TS_1_ts_01'])['patterns'] == ['TS_1_ts_01_10.00Apx.mrc']   # named wins


def test_versions_and_compare_helpers(tmp_path):
    w = _project(tmp_path)
    v = tv.versions(w)
    assert list(v) == ['reconstruction', 'denoised_cryocare_icecream', 'denoised_iso']
    assert tv.other_versions(v, 'TS_1_ts_01', 'reconstruction') == ['cryocare_icecream', 'iso']
    assert tv.other_versions(v, 'TS_2_ts_001', 'denoised_iso') == ['recon']
    assert tv.short('denoised_icecream_destriped') == 'icecream_destriped'
    assert tv.z_in(5, 11, 11) == 5 and tv.z_in(5, 11, 21) == 10 and tv.z_in(10, 11, 1) == 0


def test_stack_for_smooth_scrolling(tmp_path):
    w = _project(tmp_path)
    p = tv.tomograms(w, tv.RECON)[0][1]                        # 12 x 40 x 30
    vol = tv.stack(p, size=20)
    assert vol.dtype == np.uint8 and vol.shape == (12, 20, 15)
    im = tv.stack_image(vol, 6, size=40)
    assert im.size == (30, 40) and im.mode == 'L'
    assert tv.stack_image(vol, 99, size=40).size == (30, 40)  # z past the end: the last slice


def test_gif(tmp_path):
    from PIL import Image
    w = _project(tmp_path)
    p = tv.tomograms(w, tv.RECON)[0][1]                        # 12 x 40 x 30
    vol = tv.stack(p, size=40)
    frames = tv.gif_frames([(vol, 12), (vol, 12)], 2, 9, step=3, size=40, labels=['a', 'b'], both_ways=True)
    assert len(frames) == 4                                     # z 2, 5, 8, then 5 again
    assert frames[0].size == (30 + 6 + 30, 40 + 20)
    out = os.path.join(w, 'gifs', 'x.gif')
    assert tv.save_gif(frames, out, ms=50) > 0
    g = Image.open(out)
    assert g.n_frames == 4 and not os.path.exists(out + '.part')
    assert tv.gif_mb([(12, 40, 30)], 40, 10) > 0


def test_zoom_image(tmp_path):
    w = _project(tmp_path)
    p = tv.tomograms(w, tv.RECON)[0][1]                        # 12 x 40 x 30
    lv = tv.levels(p)
    assert lv[1] > lv[0]
    im, u, v = tv.zoom_image(p, 6, 40, 4, 0.0, 1.0, lv)        # asked at a corner: moved inside
    assert im.size == tv.xy(p, 6, size=40).size == (30, 40)
    assert (u, v) == (0.125, 0.875)
    im1, _, _ = tv.zoom_image(p, 6, 40, 1, 0.5, 0.5, lv)       # zoom 1 = the whole slice
    assert im1.size == (30, 40)



def test_average_of_more_slices(tmp_path):
    """Average n slices: less noise, the contrast set for the mean, so it is not flat grey."""
    import mrcfile
    rng = np.random.default_rng(0)
    d = rng.normal(0, 1, (40, 32, 32)).astype(np.float32)
    d[:, 8:24, 8:24] += 1.0                                    # a square through all Z
    p = str(tmp_path / 'TS_1_ts_01_10.00Apx.mrc')
    with mrcfile.new(p) as m:
        m.set_data(d)
    assert tv.apix(p) == 10.0
    vol = tv.stack(p, size=32)
    one = np.asarray(tv.stack_image(vol, 20, 32, 1, tv.stack_levels(vol, 1)), float)
    flat = np.asarray(tv.stack_image(vol, 20, 32, 21), float)              # mean, not stretched again
    many = np.asarray(tv.stack_image(vol, 20, 32, 21, tv.stack_levels(vol, 21)), float)
    assert flat.std() < one.std() * 0.8 and many.std() > flat.std() * 1.5
    inside, outside = many[10:22, 10:22], np.r_[many[:6].ravel(), many[-6:].ravel()]
    assert (inside.mean() - outside.mean()) / outside.std() > 3 * (
        (one[10:22, 10:22].mean() - np.r_[one[:6].ravel(), one[-6:].ravel()].mean())
        / np.r_[one[:6].ravel(), one[-6:].ravel()].std())                 # the square stands out much more
    assert tv.stack_image(vol, 0, 32, 21).size == (32, 32)                  # a whole slab at the bottom too
    lv = tv.levels(p, 21)
    im, _, _ = tv.zoom_image(p, 20, 32, 2, 0.5, 0.5, lv, depth=21)
    assert im.size == (32, 32)
    frames = tv.gif_frames([(vol, 40)], 5, 30, step=10, size=32, depth=11)
    assert len(frames) == 3


def test_segmentations_seg_stack_and_overlay(tmp_path):
    import numpy as np
    import mrcfile
    from PIL import Image
    from easiermode import tomoview as tv
    (tmp_path / 'segmented').mkdir()
    (tmp_path / 'segmented_iso').mkdir()
    seg = np.zeros((4, 8, 6), np.uint16)
    seg[:, 2:4, :] = 254
    for p in (tmp_path / 'segmented' / 'TS_1_10.00Apx__membrane.mrc',
              tmp_path / 'segmented_iso' / 'TS_1_10.00Apx__actin.mrc'):
        with mrcfile.new(str(p)) as m:
            m.set_data(seg)
    (tmp_path / 'segmented' / 'notes.mrc').write_bytes(b'')
    got = tv.segmentations(str(tmp_path))
    assert set(got) == {'TS_1'} and set(got['TS_1']) == {'membrane', 'actin (segmented_iso)'}
    vol = tv.seg_stack(got['TS_1']['membrane'], 8)
    assert vol.shape == (4, 8, 6) and vol.max() == 254 and vol[0, 8 - 3, 0] == 254   # y flipped
    im = tv.seg_image(vol, 1, (12, 16))
    assert im.size == (12, 16)
    rgb = tv.overlay(Image.new('L', (12, 16), 100), [(im, (255, 0, 0))])
    px = np.asarray(rgb)
    assert rgb.mode == 'RGB' and px[0, 0].tolist() == [100, 100, 100] and px[16 - 6, 0, 0] > 180 and px[16 - 6, 0, 1] < 50


def test_seg_xz_is_z_up():
    import numpy as np
    from easiermode import tomoview as tv
    vol = np.zeros((4, 6, 5), np.uint8)
    vol[3, 3, :] = 255                                   # top slice, middle row
    im = np.asarray(tv.seg_xz(vol, (10, 8)))
    assert im.shape == (8, 10) and im[0].max() > 100 and im[-1].max() == 0


def test_rating_is_saved_and_read(tmp_path):
    w = str(tmp_path)
    assert tv.read_rating(w) == {}
    tv.write_rating(w, {'TS_1': 'Good', 'TS_2': 'Trash', 'TS_3': '-'})
    assert tv.read_rating(w) == {'TS_1': 'Good', 'TS_2': 'Trash'}
    with open(os.path.join(w, tv.RATING), 'a') as fh:
        fh.write('TS_4 important   # by hand, any case\nTS_5 great\n')
    r = tv.read_rating(w)
    assert r['TS_4'] == 'Important' and 'TS_5' not in r
    assert tv.rated_as(r, 'TS_9') == tv.UNRATED and tv.rated_as(r, 'TS_1') == 'Good'
    assert tv.read_choice(w) == {}                         # keep / exclude are not touched


def test_best_rated_first():
    from easiermode import tomo_gui
    items = [('TS_1', ''), ('TS_2', ''), ('TS_3', ''), ('TS_4', '')]
    key = tomo_gui.sort_key(tomo_gui.SORTS[4], {}, {}, {'TS_2': 'Bad', 'TS_3': 'Important', 'TS_4': 'Trash'})
    assert [t for t, _ in sorted(items, key=key)] == ['TS_3', 'TS_2', 'TS_4', 'TS_1']


def test_destripe_first_copies_are_moved_too(tmp_path):
    w = _project(tmp_path)
    f = 'TS_1_ts_01_10.00Apx.mrc'
    for rel in ('recon_destripe_first', 'recon_destripe_first/even', 'recon_destripe_first/odd',
                'cryocare_halves_destripe_first/even', 'cryocare_halves_destripe_first/odd',
                'denoised_cryocare_destripe_first'):
        _tomo(os.path.join(w, rel, f), nz=4)
    _tomo(os.path.join(w, 'recon_destripe_first', 'TS_1_ts_010_10.00Apx.mrc'), nz=4)
    before = _files(w)
    got = sorted(r for r, _ in tv.files_of(w, ['TS_1_ts_01']))
    assert len(got) == 15, got                        # the 9 of before + these 6
    assert os.path.join('recon_destripe_first', 'even', f) in got
    assert os.path.join('cryocare_halves_destripe_first', 'odd', f) in got
    assert not any('TS_1_ts_010' in r for r in got)
    assert tv.move_away(w, tv.files_of(w, ['TS_1_ts_01'])) == 15
    assert tv.put_back(w) == (15, [])
    assert {x for x in _files(w) if not x[0].startswith('_excluded')} == before
