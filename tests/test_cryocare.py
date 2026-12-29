# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""denoise.method cryocare: cryoCARE trained on the dataset's own odd/even half tomograms."""

import json
import os
import time

from easiermode import cryocare, post

RAW = os.path.join('warp_tiltseries', 'reconstruction')


def _tomos(tmp_path, names, halves=True):
    r = tmp_path / RAW
    for sub in ([''] + (['even', 'odd'] if halves else [])):
        (r / sub).mkdir(parents=True, exist_ok=True)
        for n in names:
            (r / sub / ('%s_10.00Apx.mrc' % n)).write_text('x')


def _env(tmp_path):
    e = tmp_path / 'envs' / 'cryocare' / 'bin'
    e.mkdir(parents=True)
    for s in cryocare.SCRIPTS:
        (e / s).write_text('')
    (tmp_path / 'envs' / 'easymode').mkdir()
    return str(tmp_path / 'envs' / 'cryocare')


def _cfg(tmp_path, **envs):
    return {'project': {'work': str(tmp_path)}, 'recon': {'tomo_apix': 10.0},
            'denoise': {'enabled': True, 'method': 'cryocare'}, 'envs': envs}


def test_env_is_found_next_to_the_easymode_env(tmp_path):
    env = _env(tmp_path)
    resolve = lambda x: x if x and os.path.isdir(x) else None
    assert cryocare.find_env(_cfg(tmp_path, easymode=str(tmp_path / 'envs' / 'easymode')), resolve)[0] == env
    assert cryocare.find_env(_cfg(tmp_path, easymode=str(tmp_path / 'envs' / 'easymode'),
                                  cryocare=str(tmp_path / 'nothing')), resolve)[0] is None


def test_training_uses_at_most_five_spread_tilt_series():
    names = ['TS_%02d_10.00Apx.mrc' % i for i in range(12)]
    t, note = cryocare.train_set(names)
    assert len(t) == 5 and t[0] == names[0] and t[-1] == names[-1] and 'no validation' in note
    assert cryocare.train_set(names[:3])[0] == names[:3]


def test_training_takes_tilt_series_that_passed_validation_first(tmp_path):
    names = ['TS_%02d_10.00Apx.mrc' % i for i in range(12)]
    passed = {'TS_%02d' % i for i in (1, 3, 4, 6, 8, 9, 11)}
    t, note = cryocare.train_set(names, passed)
    assert len(t) == 5 and all(n.rsplit('_', 1)[0] in passed for n in t) and t[0] == names[1] and t[-1] == names[11]
    t, note = cryocare.train_set(names, {'TS_02', 'TS_05'})      # too few passed: filled up from the rest
    assert len(t) == 5 and names[2] in t and names[5] in t and '3 more that did not pass' in note
    (tmp_path / 'validation').mkdir()
    (tmp_path / 'validation' / 'pass_list.txt').write_text('TS_02\nTS_05\n')
    assert cryocare.read_pass_list(str(tmp_path)) == {'TS_02', 'TS_05'}
    assert cryocare.read_pass_list(str(tmp_path / 'none')) is None


def test_configs_point_at_the_half_tomograms(tmp_path):
    _tomos(tmp_path, ['TS_1', 'TS_2'])
    names, missing = cryocare.tomograms(str(tmp_path), RAW, ['*_10.00Apx.mrc'])
    assert names == ['TS_1_10.00Apx.mrc', 'TS_2_10.00Apx.mrc'] and not missing
    cx, ct, cp = cryocare.write_configs(str(tmp_path), RAW, names, names[1:], 0, '/w/tmp')
    x, t, p = (json.load(open(f)) for f in (cx, ct, cp))
    assert x['even'][0].endswith(os.path.join('even', 'TS_1_10.00Apx.mrc')) and x['patch_shape'] == [72, 72, 72]
    assert t['epochs'] == 100 and t['train_data'] == x['path']
    assert p['path'] == cryocare.model_path(str(tmp_path)) and p['odd'] == [x['odd'][1]] and p['n_tiles'] == [4, 8, 8]


def test_model_is_stale_when_a_training_tomogram_is_newer(tmp_path):
    _tomos(tmp_path, ['TS_1'])
    w = str(tmp_path)
    assert cryocare.model_state(w, RAW)[0] == 'missing'
    os.makedirs(os.path.dirname(cryocare.model_path(w)))
    open(cryocare.model_path(w), 'w').close()
    json.dump({'tomograms': ['TS_1_10.00Apx.mrc']}, open(os.path.join(w, 'cryocare', 'trained_on.json'), 'w'))
    assert cryocare.model_state(w, RAW) == ('ok', ['TS_1_10.00Apx.mrc'])
    later = time.time() + 10
    os.utime(os.path.join(w, RAW, 'even', 'TS_1_10.00Apx.mrc'), (later, later))
    assert cryocare.model_state(w, RAW)[0] == 'stale'


def test_plan_needs_half_tomograms_and_the_env(tmp_path):
    _tomos(tmp_path, ['TS_1'], halves=False)
    cfg = _cfg(tmp_path, easymode=str(tmp_path / 'envs' / 'easymode'))
    p, problems, _ = post.plan(cfg, lambda *a: None, gpu_check=False)
    assert any('cryoCARE env not found' in x for x in problems) and any('half tomograms' in x for x in problems)
    _env(tmp_path)
    _tomos(tmp_path, ['TS_1'])
    lines = []
    p, problems, _ = post.plan(cfg, lines.append, gpu_check=False)
    assert not problems and p['denoise']['output'] == 'denoised_cryocare'
    assert any('train a model on 1 tilt series' in x and ': TS_1 (' in x for x in lines)


class _Runner:
    def __init__(self, work):
        self.work, self.cmds, self.said = work, [], []

    def say(self, m=''):
        self.said.append(m)

    def run(self, cmd, **k):
        self.cmds.append(cmd)
        if 'cryoCARE_train.py' in cmd:
            os.makedirs(os.path.dirname(cryocare.model_path(self.work)), exist_ok=True)
            open(cryocare.model_path(self.work), 'w').close()
        if 'cryoCARE_predict.py' in cmd:
            conf = json.load(open(cmd.split('--conf ')[1].split()[0]))
            os.makedirs(conf['output'], exist_ok=True)
            for e in conf['even']:
                open(os.path.join(conf['output'], os.path.basename(e)), 'w').close()
        return 0, ''


def test_run_trains_once_then_only_predicts_new_tomograms(tmp_path):
    _tomos(tmp_path, ['TS_1', 'TS_2'])
    w = str(tmp_path)
    os.makedirs(os.path.join(w, 'cryocare', 'model'))
    p = {'work': w, 'raw_dir': RAW, 'patterns': ['*_10.00Apx.mrc'],
         'denoise': {'output': 'denoised_cryocare', 'overwrite': False}}
    r = _Runner(w)
    assert cryocare.run(p, r, 0) == 0
    assert [c.split()[0] for c in r.cmds] == list(cryocare.SCRIPTS)
    assert sorted(os.listdir(os.path.join(w, 'denoised_cryocare'))) == ['TS_1_10.00Apx.mrc', 'TS_2_10.00Apx.mrc']
    assert not os.path.exists(os.path.join(w, 'cryocare', 'predict_tmp'))
    _tomos(tmp_path, ['TS_3'])                  # a new tilt series later: no training, predict only TS_3
    r = _Runner(w)
    assert cryocare.run(p, r, 0) == 0
    assert len(r.cmds) == 1 and 'cryoCARE_predict.py' in r.cmds[0]
    assert len(os.listdir(os.path.join(w, 'denoised_cryocare'))) == 3


def test_sbatch_post_job_passes_the_method():
    from easiermode import slurm
    c = slurm.job_command('post', '/w/easiermode.yaml', None, True, None, 'cryocare')
    assert c.endswith('post --config /w/easiermode.yaml --denoise --method cryocare --apply')
    assert '--method' not in slurm.job_command('recon', '/w/easiermode.yaml', '11111111', None, None, 'cryocare')


def test_hand_picked_training_set_is_used_and_a_change_retrains(tmp_path):
    _tomos(tmp_path, ['TS_1', 'TS_2', 'TS_3'])
    w = str(tmp_path)
    os.makedirs(os.path.join(w, 'cryocare', 'model'))
    p = {'work': w, 'raw_dir': RAW, 'patterns': ['*_10.00Apx.mrc'],
         'denoise': {'output': 'denoised_cryocare', 'overwrite': False, 'cryocare_train': ['TS_3']}}
    r = _Runner(w)
    assert cryocare.run(p, r, 0) == 0
    assert json.load(open(os.path.join(w, 'cryocare', 'extract_config.json')))['even'] == [
        os.path.join(w, RAW, 'even', 'TS_3_10.00Apx.mrc')]
    r = _Runner(w)
    assert cryocare.run(p, r, 0) == 0 and not r.cmds          # same choice, all done: nothing to run
    p['denoise']['cryocare_train'] = ['TS_1', 'TS_3']
    r = _Runner(w)
    assert cryocare.run(p, r, 0) == 0 and 'cryoCARE_train.py' in ' '.join(r.cmds)
    # the new model's tomograms go to a new folder; the earlier ones and the earlier model stay
    assert p['denoise']['output'] == 'denoised_cryocare_2'
    assert len(os.listdir(os.path.join(w, 'denoised_cryocare'))) == 3
    assert len(os.listdir(os.path.join(w, 'denoised_cryocare_2'))) == 3
    assert [x for x in os.listdir(os.path.join(w, 'cryocare')) if x.startswith('model_')]
    p['denoise']['cryocare_train'] = ['TS_9']
    assert cryocare.run(p, _Runner(w), 0) == 1


def test_cryocare_train_setting_is_read_and_checked(tmp_path):
    _env(tmp_path)
    _tomos(tmp_path, ['TS_1', 'TS_2'])
    cfg = _cfg(tmp_path, easymode=str(tmp_path / 'envs' / 'easymode'))
    cfg['denoise']['cryocare_train'] = 'TS_2, TS_1'
    lines = []
    p, problems, _ = post.plan(cfg, lines.append, gpu_check=False)
    assert p['denoise']['cryocare_train'] == ['TS_2', 'TS_1'] and not problems
    assert any('chosen in denoise.cryocare_train' in x for x in lines)
    cfg['denoise']['cryocare_train'] = ['TS_7']
    assert any('TS_7' in x for x in post.plan(cfg, lines.append, gpu_check=False)[1])


class _ShellRunner(_Runner):
    """Runs the command in a real shell, with a fake cryoCARE_predict.py first on PATH."""

    def __init__(self, work, bindir):
        super().__init__(work)
        self.bindir = bindir

    def run(self, cmd, **k):
        import subprocess
        self.cmds.append(cmd)
        env = dict(os.environ, PATH=self.bindir + os.pathsep + os.environ['PATH'])
        r = subprocess.run(cmd, shell=True, cwd=self.work, env=env, executable='/bin/bash')
        return r.returncode, ''


def _fake_predict(tmp_path, fail_gpu=None):
    import sys
    b = tmp_path / 'bin'
    b.mkdir()
    s = b / 'cryoCARE_predict.py'
    s.write_text('#!%s\nimport json, os, sys, time\nc = json.load(open(sys.argv[2]))\n'
                 'print("gpu", c["gpu_id"], len(c["even"]))\n'
                 'if c["gpu_id"] == %r: sys.exit(3)\n'
                 'os.makedirs(c["output"])\ntime.sleep(0.3)\n'
                 'for e in c["even"]: open(os.path.join(c["output"], os.path.basename(e)), "w").write(str(c["gpu_id"]))\n'
                 % (sys.executable, fail_gpu))
    s.chmod(0o755)
    return str(b)


def test_predict_runs_one_process_per_gpu_at_the_same_time(tmp_path):
    names = ['TS_%d' % i for i in range(1, 6)]
    _tomos(tmp_path, names)
    w = str(tmp_path)
    os.makedirs(os.path.dirname(cryocare.model_path(w)))
    open(cryocare.model_path(w), 'w').close()
    with open(os.path.join(w, 'cryocare', 'trained_on.json'), 'w') as fh:
        json.dump({'tomograms': ['TS_1_10.00Apx.mrc']}, fh)
    p = {'work': w, 'raw_dir': RAW, 'patterns': ['*_10.00Apx.mrc'],
         'denoise': {'output': 'denoised_cryocare', 'overwrite': False}}
    r = _ShellRunner(w, _fake_predict(tmp_path))
    t = time.time()
    assert cryocare.run(p, r, [0, 1, 3]) == 0
    assert time.time() - t < 0.8                               # the three processes ran at the same time
    out = os.path.join(w, 'denoised_cryocare')
    assert sorted(os.listdir(out)) == ['%s_10.00Apx.mrc' % n for n in names]
    assert {open(os.path.join(out, f)).read() for f in os.listdir(out)} == {'0', '1', '3'}
    for g, n in ((0, 2), (1, 2), (3, 1)):
        c = json.load(open(os.path.join(w, 'cryocare', 'predict_gpu%d_config.json' % g)))
        assert c['gpu_id'] == g and len(c['even']) == n
        assert open(os.path.join(w, 'cryocare', 'predict_gpu%d.log' % g)).read().startswith('gpu %d' % g)
    assert not [x for x in os.listdir(os.path.join(w, 'cryocare')) if 'tmp' in x]
    assert any('GPU 0: 2, GPU 1: 2, GPU 3: 1' in x for x in r.said)


def test_predict_on_one_gpu_failing_is_reported(tmp_path):
    from easiermode import chain
    names = ['TS_%d' % i for i in range(1, 5)]
    _tomos(tmp_path, names)
    w = str(tmp_path)
    r = _ShellRunner(w, _fake_predict(tmp_path, fail_gpu=1))
    files = ['%s_10.00Apx.mrc' % n for n in names]
    assert chain.make_halves(w, RAW, files, r, [0, 1]) == 3
    assert sorted(os.listdir(os.path.join(w, chain.HALVES, 'even'))) == [files[0], files[2]]   # GPU 0's share
    said = '\n'.join(r.said)
    assert 'exit 3, 2 of 4 written' in said and 'predict_even_gpu1.log' in said and 'gpu 1 2' in said
    assert not os.path.isdir(os.path.join(w, chain.HALVES, 'odd'))                   # stopped after the even halves
