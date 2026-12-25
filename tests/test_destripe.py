# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode destripe: slow brightness bands along Y (the same in every Z) are removed, structures stay."""

import os

import mrcfile
import numpy as np

from easiermode import cli, destripe

RAW = os.path.join('warp_tiltseries', 'reconstruction')


def _vol(seed=0):
    rng = np.random.default_rng(seed)
    nz, ny, nx = 40, 300, 600
    y = np.arange(ny)
    bands = 2.0 * np.sin(2 * np.pi * y / 150.0)                       # 150 px bands, same in every Z and X
    v = (rng.normal(0, 1, (nz, ny, nx)) + bands[None, :, None]).astype(np.float32)
    v[:, 100:103, 250:330] += 8.0                                     # a horizontal membrane over part of X
    v[:, :, 450:452] += 8.0                                           # a vertical one
    return v, bands


def _write(path, v):
    with mrcfile.new(path, data=v, overwrite=True) as m:
        m.voxel_size = 10.0


def test_bands_go_structures_stay(tmp_path):
    v, bands = _vol()
    src, dst = str(tmp_path / 'a.mrc'), str(tmp_path / 'b.mrc')
    _write(src, v)
    band_sd, _ = destripe.destripe_file(src, dst)
    assert 1.2 < band_sd < 1.6                                         # sin of amplitude 2: std 1.41
    with mrcfile.open(dst) as m:
        out = m.data.copy()
        assert abs(float(m.voxel_size.x) - 10.0) < 1e-3 and out.dtype == np.float32
    row = out[:, 20:280, 30:200].mean((0, 2))                          # away from both membranes and the Y ends
    assert np.std(row) < 0.15 and np.std(v[:, 20:280, 30:200].mean((0, 2))) > 1.0
    assert out[:, 100:103, 250:330].mean() - out[:, 90:97, 250:330].mean() > 7.0   # horizontal membrane kept
    assert out[:, :, 450:452].mean() - out[:, :, 460:470].mean() > 7.0             # vertical membrane kept
    assert abs(out.mean() - v.mean()) < 0.05


def test_bands_on_one_side_only_and_nothing_added(tmp_path):
    rng = np.random.default_rng(3)
    nz, ny, nx = 40, 300, 700
    band = 2.0 * np.sin(2 * np.pi * np.arange(ny) / 150.0)
    side = np.clip((np.arange(nx) - 200) / 300.0, 0, 1)                # no band on the left, full on the right
    v = (rng.normal(0, 1, (nz, ny, nx)) + band[None, :, None] * side[None, None, :]).astype(np.float32)
    v[10:14, 150:154, 100:600] += 6.0                                  # a layer in 4 slices only: not a band
    src, dst = str(tmp_path / 'a.mrc'), str(tmp_path / 'b.mrc')
    _write(src, v)
    destripe.destripe_file(src, dst)
    with mrcfile.open(dst) as m:
        out = m.data.copy()
    right = out[:, 20:280, 560:660].mean((0, 2))
    assert np.std(right) < 0.2 and np.std(v[:, 20:280, 560:660].mean((0, 2))) > 1.0
    assert np.std(out[:, 20:280, 30:150].mean((0, 2))) < 0.2            # the left side gets no new bands
    assert out[10:14, 150:154, 100:600].mean() - out[20:30, 150:154, 100:600].mean() > 5.0
    removed = v - out                                                  # the same in every Z, and smooth
    assert np.abs(removed - removed[0]).max() < 1e-3
    from scipy import ndimage
    hf = removed[0] - ndimage.gaussian_filter(removed[0], 2)
    assert np.abs(hf[10:-10, 10:-10]).max() < 0.01                    # no fine detail: it adds nothing


def test_command_is_dry_run_first_then_writes_and_resumes(tmp_path):
    work = tmp_path
    (work / 'denoised_cryocare').mkdir()
    (work / RAW).mkdir(parents=True)
    for i in (1, 2):
        _write(str(work / 'denoised_cryocare' / ('TS_%d_10.00Apx.mrc' % i)), _vol(i)[0])
    cfgp = work / 'easiermode.yaml'
    cfgp.write_text('project:\n  name: t\n  src: %s\n  work: %s\n  raw_root: %s\nrecon:\n  tomo_apix: 10.0\n'
                    'denoise:\n  method: cryocare\n' % (work, work, work))
    cfg = {'project': {'work': str(work)}, 'recon': {'tomo_apix': 10.0}, 'denoise': {'method': 'cryocare'}}
    assert destripe.run_destripe(cfg) == 0 and not (work / 'denoised_cryocare_destriped').exists()
    assert destripe.run_destripe(cfg, apply=True) == 0
    assert sorted(os.listdir(work / 'denoised_cryocare_destriped')) == ['TS_1_10.00Apx.mrc', 'TS_2_10.00Apx.mrc']
    left, names = destripe.todo(str(work), 'denoised_cryocare', 'denoised_cryocare_destriped', ['*_10.00Apx.mrc'])
    assert not left and len(names) == 2
    assert destripe.folders(cfg, 'raw')[:2] == (RAW, 'raw_destriped')
    assert cli.main(['destripe', '--config', str(cfgp), '--input', 'raw']) == 1   # no raw tomograms here


def test_one_tomogram_from_the_viewer(tmp_path, monkeypatch):
    monkeypatch.delenv('SLURM_JOB_ID', raising=False)
    monkeypatch.setattr('easiermode.config.detect_site', lambda: 'workstation')
    work = str(tmp_path)
    (tmp_path / 'easiermode.yaml').write_text('project:\n  work: %s\n' % work)
    os.makedirs(os.path.join(work, 'denoised_iso'))
    v, _ = _vol()
    src = os.path.join(work, 'denoised_iso', 'TS_1_10.00Apx.mrc')
    _write(src, v)
    _write(os.path.join(work, 'denoised_iso', 'TS_2_10.00Apx.mrc'), v)
    assert destripe.why_not(work, 'denoised_iso') == ''
    assert 'denoised version' in destripe.why_not(work, RAW)
    assert 'already' in destripe.why_not(work, 'denoised_iso_destriped')
    assert not destripe.is_done(work, 'denoised_iso', 'TS_1_10.00Apx.mrc')
    with mrcfile.open(src) as m:
        before = m.data.copy()
    out, pc = destripe.one(work, 'denoised_iso', 'TS_1_10.00Apx.mrc')
    assert out == os.path.join(work, 'denoised_iso_destriped', 'TS_1_10.00Apx.mrc') and pc > 50
    assert os.listdir(os.path.join(work, 'denoised_iso_destriped')) == ['TS_1_10.00Apx.mrc']   # only this one
    assert destripe.is_done(work, 'denoised_iso', 'TS_1_10.00Apx.mrc')
    with mrcfile.open(src) as m:
        assert np.array_equal(m.data, before)                          # the tomogram itself is not changed
    logs = [f for f in os.listdir(work) if f.startswith('easiermode_destripe_')]
    assert len(logs) == 1 and 'RESULT: done' in open(os.path.join(work, logs[0])).read()
    left, names = destripe.todo(work, 'denoised_iso', 'denoised_iso_destriped', ['*.mrc'])
    assert left == ['TS_2_10.00Apx.mrc']                               # the command later does only the rest


def test_not_on_a_copy_or_a_login_node(tmp_path, monkeypatch):
    work = str(tmp_path)
    (tmp_path / 'easiermode.yaml').write_text('viewer_copy:\n  from_work: /elsewhere\n')
    monkeypatch.setattr('easiermode.config.detect_site', lambda: 'workstation')
    assert 'copy for viewing' in destripe.why_not(work, 'denoised_iso')
    (tmp_path / 'easiermode.yaml').write_text('project: {}\n')
    monkeypatch.setattr('easiermode.config.detect_site', lambda: 'hpc')
    monkeypatch.delenv('SLURM_JOB_ID', raising=False)
    assert 'interactive session' in destripe.why_not(work, 'denoised_iso')
    monkeypatch.setenv('SLURM_JOB_ID', '123')
    assert destripe.why_not(work, 'denoised_iso') == ''
