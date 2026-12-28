"""copy-view: what is copied, skipping what is there, the copy is marked and refused by commands."""

import os

import pytest

from easiermode import config as cfgmod
from easiermode import copyview


def _project(work, src):
    for rel, size in (('warp_tiltseries/reconstruction/TS_1_10.00Apx.mrc', 100),
                      ('warp_tiltseries/reconstruction/even/TS_1_10.00Apx.mrc', 100),    # half: not copied
                      ('warp_tiltseries/tiltstack/TS_1/TS_1.st', 300),                   # stack: not copied
                      ('warp_frameseries/a.mrc', 300),                                    # frames: not copied
                      ('denoised_iso/TS_1_10.00Apx.mrc', 50), ('denoised_ddw/TS_1_10.00Apx.mrc', 50),
                      ('segmented/TS_1_10.00Apx__membrane.mrc', 10), ('validation/validation.csv', 5),
                      ('thumbnails/reconstruction/TS_1.png', 5), ('tomogram_choice.txt', 3)):
        p = os.path.join(work, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'wb') as fh:
            fh.write(b'x' * size)
    with open(os.path.join(work, 'easiermode.yaml'), 'w') as fh:
        fh.write('project:\n  name: t\n  src: %s\n  work: %s\n' % (src, work))


def test_plan_copy_again_and_marked(tmp_path):
    work, to, src = str(tmp_path / 'proj'), str(tmp_path / 'laptop'), str(tmp_path / 'raw')
    os.makedirs(src)
    _project(work, src)
    p = copyview.plan(work, to)
    assert p['target'] == os.path.join(to, 'proj') and not p['problems']
    assert [g for g, _, _, _ in p['groups']] == ['reconstruction', 'denoised_ddw', 'denoised_iso', 'segmentation',
                                                 'report']
    assert p['todo'] == 100 + 50 + 50 + 10 + 5 + 5 + 3
    n, done, errors = copyview.copy(p)
    assert (n, errors) == (7, [])
    t = p['target']
    assert os.path.isfile(os.path.join(t, 'denoised_iso/TS_1_10.00Apx.mrc'))
    assert not os.path.exists(os.path.join(t, 'warp_frameseries'))
    assert not os.path.exists(os.path.join(t, 'warp_tiltseries/reconstruction/even'))
    assert not os.path.exists(os.path.join(t, 'warp_tiltseries/tiltstack'))
    assert copyview.copy_of(t) == work
    with pytest.raises(cfgmod.ConfigError, match='copy for viewing'):
        cfgmod.load(os.path.join(t, 'easiermode.yaml'))
    p2 = copyview.plan(work, to)                     # again: nothing new
    assert p2['todo'] == 0 and p2['target'] == t
    assert copyview.plan(work, t)['target'] == t     # choosing the copy itself: the same copy
    p3 = copyview.plan(work, str(tmp_path / 'laptop2'), what=['denoised_iso'])
    assert [g for g, _, _, _ in p3['groups']] == ['denoised_iso', 'report']


def test_refuses_bad_places(tmp_path):
    work, src = str(tmp_path / 'proj'), str(tmp_path / 'raw')
    os.makedirs(src)
    _project(work, src)
    assert copyview.plan(work, work)['problems']                       # into itself
    assert copyview.plan(work, src)['problems']                        # into the raw data
    other = tmp_path / 'x' / 'proj'
    other.mkdir(parents=True)
    (other / 'something').write_text('y')
    assert 'not a copy of this project' in copyview.plan(work, str(tmp_path / 'x'))['problems'][0]
    with pytest.raises(ValueError):
        copyview.copy(copyview.plan(work, work))
