"""easiermode export: one movie / GIF / picture / TIFF per tomogram; plan first, excluded and existing ones kept out."""

import os

import mrcfile
import numpy as np
import pytest
from PIL import Image

from easiermode import export


def _tomo(path, seed):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rng = np.random.default_rng(seed)
    with mrcfile.new(path, overwrite=True) as m:
        m.set_data(rng.normal(size=(40, 60, 50)).astype(np.float32))


def _project(tmp_path):
    w = tmp_path / 'proj'
    for i, ts in enumerate(('TS_1', 'TS_2', 'TS_3')):
        _tomo(str(w / 'warp_tiltseries' / 'reconstruction' / ('%s_10.00Apx.mrc' % ts)), i)
        if ts != 'TS_3':
            _tomo(str(w / 'denoised_cryocare' / ('%s_10.00Apx.mrc' % ts)), 10 + i)
    (w / 'tomogram_choice.txt').write_text('TS_2 exclude\n')
    return str(w)


def test_plan(tmp_path):
    w = _project(tmp_path)
    p = export.plan(w, 'gif')
    assert p['version'] == 'denoised_cryocare' and [j[0] for j in p['jobs']] == ['TS_1']
    assert p['skip_excluded'] == ['TS_2'] and p['to'] == os.path.join(w, 'export', 'denoised_cryocare_gif')
    p = export.plan(w, 'png', 'reconstruction', compare='denoised_cryocare', all_ts=True)
    assert [j[0] for j in p['jobs']] == ['TS_1', 'TS_2'] and p['missing'] == ['TS_3']
    with pytest.raises(ValueError):
        export.plan(w, 'avi')
    assert export.run_export(w, 'gif', version='denoised_nothing') == 1


def test_gif_png_tif(tmp_path):
    w = _project(tmp_path)
    assert export.run_export(w, 'gif', compare='reconstruction') == 0             # dry-run: nothing written
    assert not os.path.exists(os.path.join(w, 'export'))
    for fmt in ('gif', 'png', 'tif'):
        assert export.run_export(w, fmt, compare='reconstruction', apply=True) == 0
    def f(fmt):
        return os.path.join(w, 'export', 'denoised_cryocare_vs_reconstruction_' + fmt,
                            'TS_1_denoised_cryocare_vs_reconstruction.' + fmt)
    g = Image.open(f('gif'))
    assert g.n_frames > 5 and g.size[0] > g.size[1]                              # two panels side by side
    assert Image.open(f('png')).size == g.size
    import tifffile
    assert tifffile.imread(f('tif')).ndim == 3
    assert export.plan(w, 'gif', compare='reconstruction')['skip_exist'] == ['TS_1']   # kept, not made again


@pytest.mark.skipif(not export.ffmpeg(), reason='no ffmpeg here')
def test_mp4(tmp_path):
    w = _project(tmp_path)
    assert export.run_export(w, 'mp4', apply=True) == 0
    out = os.path.join(w, 'export', 'denoised_cryocare_mp4', 'TS_1_denoised_cryocare.mp4')
    assert os.path.getsize(out) > 1000 and not os.path.exists(out + '.part.mp4')
    with open(out, 'rb') as fh:
        assert b'ftyp' in fh.read(32)
