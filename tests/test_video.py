"""easiermode video: settings, the ChimeraX scripts, the local copy; a real preview only where ChimeraX is."""

import os

import mrcfile
import numpy as np
import pytest

from easiermode import video


def _project(tmp_path, seg_shape=None):
    w = tmp_path / 'proj'
    rng = np.random.default_rng(0)
    for d in ('warp_tiltseries/reconstruction', 'denoised_cryocare', 'segmented'):
        os.makedirs(str(w / d), exist_ok=True)
    for d in ('warp_tiltseries/reconstruction', 'denoised_cryocare'):
        with mrcfile.new(str(w / d / 'TS_1_10.00Apx.mrc')) as m:
            m.set_data(rng.normal(size=(40, 60, 50)).astype(np.float32))
            m.voxel_size = 10.0
    seg = np.zeros(seg_shape or (40, 60, 50), np.uint8)
    seg[12:25, 20:40, 10:30] = 255                        # something between slices 12 and 24
    with mrcfile.new(str(w / 'segmented' / 'TS_1_10.00Apx__membrane.mrc')) as m:
        m.set_data(seg)
        m.voxel_size = 10.0
    return str(w)


def test_defaults_and_scripts(tmp_path):
    w = _project(tmp_path)
    s = video.defaults(w, 'TS_1')
    assert s['version'] == 'denoised_cryocare' and s['shape'] == [40, 60, 50]
    g = s['segs'][0]
    assert g['name'] == 'membrane' and g['level'] == 128 and g['on']
    assert s['seg_z'] == [12, 24] and s['tomo_z'] == [0, 39]
    m = video.movie_script(s, '/x/out.mp4')
    assert 'movie record size 1920,1080' in m and 'movie encode output "/x/out.mp4"' in m
    assert 'volume #2 style surface step 1 level 128' in m and 'resample' not in m
    assert 'perframe "volume #1 planes z,$1 ; volume #2 region 0,0,$1,49,59,24" range 24,12 frames 13' in m
    assert 'turn y 1 360' in m and 'clip near' in m and m.rstrip().endswith('exit')
    s['spin'], s['clip']['on'], s['per_slice'] = False, False, 2
    m2 = video.movie_script(s, '/x/out.mp4')
    assert 'turn y' not in m2 and 'clip near' not in m2 and 'frames 80' in m2      # 2 frames per slice
    assert video.frames(s) < video.frames(video.defaults(w, 'TS_1'))
    for sc in video.SCENES:
        p = video.preview_script(s, '/x/p.png', sc, z=20, clip=0)
        assert 'save "/x/p.png" width 960 height 540' in p
    assert 'volume #1 hide' in video.preview_script(s, '/x/p.png', 'segments')
    with pytest.raises(ValueError):
        video.defaults(w, 'TS_9')


def test_other_grid_is_resampled(tmp_path):
    w = _project(tmp_path, seg_shape=(20, 30, 25))
    s = video.defaults(w, 'TS_1')
    assert s['seg_z'] == [25, 39]                     # slices 12-24 of 20 become slices of the 40 of the tomogram
    assert 'volume resample #2 onGrid #1' in video.movie_script(s, '/x/o.mp4')


def test_save_like_and_local_copy(tmp_path):
    w = _project(tmp_path)
    s = video.defaults(w, 'TS_1')
    s['segs'][0].update(color='#123456', level=100)
    s['end']['x'] = -45
    loc = video.local_copy(s, str(tmp_path / 'cache'))
    assert loc['tomo'].startswith(str(tmp_path / 'cache')) and os.path.exists(loc['segs'][0]['path'])
    assert video.local_copy(loc, str(tmp_path / 'cache'))['tomo'] == loc['tomo']        # nothing copied again
    p = video.save(w, loc)                                   # saved with the original paths
    back = video.load(w, 'TS_1')
    assert p.endswith(os.path.join('export', 'video_settings', 'TS_1.json'))
    assert back['tomo'] == s['tomo'] and back['segs'][0]['path'] == s['segs'][0]['path']
    assert 'src' not in back['segs'][0] and 'local' not in back
    o = video.like(w, 'TS_1', 'TS_1')
    assert o['segs'][0]['color'] == '#123456' and o['end']['x'] == -45
    assert video.run_video(w, out=lambda *a: None) == 0                     # dry run of the saved one


@pytest.mark.skipif(not video.chimerax() or not os.environ.get('DISPLAY'), reason='no ChimeraX or no screen here')
def test_preview_with_chimerax(tmp_path):
    w = _project(tmp_path)
    s = video.defaults(w, 'TS_1')
    png = str(tmp_path / 'p.png')
    ok, m = video.preview(s, png, 'end')
    assert ok, m
    from PIL import Image
    assert Image.open(png).size == video.PREVIEW


def test_saved_settings_get_new_segmentations(tmp_path):
    w = _project(tmp_path)
    s = video.defaults(w, 'TS_1')
    video.save(w, s)
    t = os.path.getmtime(video.settings_path(w, 'TS_1'))
    os.utime(video.settings_path(w, 'TS_1'), (t - 100, t - 100))     # saved before the new segmentation
    seg = np.zeros((40, 60, 50), np.int8)
    seg[15:20, 10:30, 10:30] = 126
    os.makedirs(os.path.join(w, 'segmented_cryocare_iso'))
    with mrcfile.new(os.path.join(w, 'segmented_cryocare_iso', 'TS_1_10.00Apx__microtubule.mrc')) as m:
        m.set_data(seg)
    back = video.load(w, 'TS_1')
    assert back['added'] == ['microtubule (segmented_cryocare_iso)']
    assert [g['name'] for g in back['segs']] == ['membrane', 'microtubule (segmented_cryocare_iso)']
    assert back['segs'][1]['level'] == 63 and back['segs'][1]['on']
    assert 'added' not in video.original(back)
    back['segs'].pop(1)                                               # removed on purpose and saved: stays out
    video.save(w, back)
    assert video.load(w, 'TS_1')['added'] == []
