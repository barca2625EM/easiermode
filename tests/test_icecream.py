# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""denoise.method icecream: IceCream trained on the dataset's own odd/even half tomograms and Warp's tilt angles."""

import glob
import json
import os
import subprocess

from easiermode import icecream, post

RAW = os.path.join('warp_tiltseries', 'reconstruction')
XML = ('<TiltSeries><Angles>-60.01\n-57.00\n-54.01\n0.00\n</Angles>'
       '<UseTilt>False\nTrue\nTrue\nTrue\n</UseTilt></TiltSeries>')


def _tomos(tmp_path, names, halves=True, xml=True):
    r = tmp_path / RAW
    for sub in ([''] + (['even', 'odd'] if halves else [])):
        (r / sub).mkdir(parents=True, exist_ok=True)
        for n in names:
            (r / sub / ('%s_10.00Apx.mrc' % n)).write_text('x')
    for n in names:
        if xml:
            (tmp_path / 'warp_tiltseries' / ('%s.xml' % n)).write_text(XML)


def _env(tmp_path):
    e = tmp_path / 'envs' / 'icecream' / 'bin'
    e.mkdir(parents=True)
    (e / 'icecream').write_text('')
    (tmp_path / 'envs' / 'easymode').mkdir(exist_ok=True)
    return str(tmp_path / 'envs' / 'icecream')


def _cfg(tmp_path, **envs):
    return {'project': {'work': str(tmp_path)}, 'recon': {'tomo_apix': 10.0},
            'denoise': {'enabled': True, 'method': 'icecream'}, 'envs': envs}


def test_env_is_found_next_to_the_easymode_env(tmp_path):
    env = _env(tmp_path)
    resolve = lambda x: x if x and os.path.isdir(x) else None
    assert icecream.find_env(_cfg(tmp_path, easymode=str(tmp_path / 'envs' / 'easymode')), resolve)[0] == env


def test_angles_are_the_tilts_warp_used(tmp_path):
    _tomos(tmp_path, ['TS_1'])
    paths, bad = icecream.write_angles(str(tmp_path), RAW, ['TS_1_10.00Apx.mrc', 'TS_2_10.00Apx.mrc'])
    assert open(paths['TS_1_10.00Apx.mrc']).read().split() == ['-57.00', '-54.01', '0.00']
    assert [b[0] for b in bad] == ['TS_2_10.00Apx.mrc']


def test_iterations_are_divided_by_the_gpus():
    assert icecream.iterations(1) == 20000 and icecream.iterations(2) == 10000 and icecream.iterations(3) == 7000
    assert icecream.iterations(1, 50000) == 50000 and icecream.iterations(3, 50000) == 15000
    assert icecream.iterations(8, 20000) == 2000 and icecream.iterations(1, 1000) == 1000


def test_predict_runs_one_process_per_gpu_in_one_activated_shell(tmp_path):
    cmd = icecream.parallel_command([('echo a', 'a.log'), ('echo b', 'b.log')])
    assert cmd.startswith('{ ') and cmd.endswith('exit $rc; }')
    out = subprocess.run(['bash', '-c', 'cd %s && %s' % (tmp_path, cmd)])
    assert out.returncode == 0 and open(tmp_path / 'a.log').read() == 'a\n' and open(tmp_path / 'b.log').read() == 'b\n'
    bad = icecream.parallel_command([('true', 'a.log'), ('exit 3', 'b.log')])
    assert subprocess.run(['bash', '-c', 'cd %s && %s' % (tmp_path, bad)]).returncode == 3
    assert icecream.split(list('abcde'), 2) == [['a', 'c', 'e'], ['b', 'd']]


class _Runner:
    def __init__(self, work):
        self.work, self.cmds, self.said = work, [], []

    def say(self, m=''):
        self.said.append(m)

    def run(self, cmd, **k):
        self.cmds.append(cmd)
        if ' train ' in cmd:
            conf = json.load(open(cmd.split('--config ')[1].split()[0]))
            md = conf['data']['save_dir']
            os.makedirs(os.path.join(md, 'model'), exist_ok=True)
            open(os.path.join(md, 'config.json'), 'w').write('{}')
            open(os.path.join(md, 'model', 'model_iteration_25000.pt'), 'w').close()
            rd = md
            os.makedirs(rd, exist_ok=True)
            for e in conf['data']['tomo0']:
                s = os.path.basename(e)[:-4]
                open(os.path.join(rd, '%s_%s_icecream.mrc' % (s, s)), 'w').close()
        if ' predict ' in cmd:
            out = cmd.split('--save-dir-reconstructions ')[1].split()[0].strip("'")
            os.makedirs(out, exist_ok=True)
            for part in cmd.split(' predict ')[1:]:
                part = part.split(' > ')[0]
                assert ' --tomo1 ' in part and '--tomo0 \'' in part
                evs = [x.split()[0] for x in part.split('--tomo0 ')[1:]]
                for e in evs:
                    s = os.path.basename(e.strip("'"))[:-4]
                    open(os.path.join(out, '%s_%s_icecream.mrc' % (s, s)), 'w').close()
        return 0, ''


def test_run_trains_on_all_gpus_then_predicts_the_rest_split_over_gpus(tmp_path):
    names = ['TS_%d' % i for i in range(1, 9)]
    _tomos(tmp_path, names)
    w = str(tmp_path)
    p = {'work': w, 'raw_dir': RAW, 'patterns': ['*_10.00Apx.mrc'],
         'denoise': {'output': 'denoised_icecream', 'overwrite': False}}
    r = _Runner(w)
    assert icecream.run(p, r, [0, 1]) == 0
    train = [c for c in r.cmds if ' train ' in c]
    assert len(train) == 1 and '--device 0,1' in train[0]
    conf = json.load(open(os.path.join(w, 'icecream', 'train_config.yaml')))
    assert len(conf['data']['tomo0']) == 5 and conf['train_params']['iterations'] == 10000
    assert conf['data']['angles'][0].endswith('TS_1.tlt')
    pred = [c for c in r.cmds if ' predict ' in c]
    assert len(pred) == 1 and '--device 0' in pred[0] and '--device 1' in pred[0]   # both GPUs at once
    # all 8 through the smooth-window script, the training run's own outputs (mosaic) are not used
    assert pred[0].count('--tomo0 ') == 8 and pred[0].count('predict_smooth.py') == 2 and ' icecream predict' not in pred[0]
    assert open(os.path.join(w, 'icecream', 'predict_smooth.py')).read() == icecream.SMOOTH_SCRIPT
    assert sorted(os.listdir(os.path.join(w, 'denoised_icecream'))) == ['%s_10.00Apx.mrc' % n for n in names]
    assert not glob.glob(os.path.join(w, 'icecream', 'predict_tmp'))
    _tomos(tmp_path, ['TS_9'])                    # a new tilt series later: no training, predict only TS_9
    r = _Runner(w)
    assert icecream.run(p, r, [0, 1]) == 0
    assert len(r.cmds) == 1 and ' predict ' in r.cmds[0] and '--device 1' not in r.cmds[0]
    p['denoise']['icecream_train'] = ['TS_2', 'TS_3']     # another training set: new model, new folder
    r = _Runner(w)
    assert icecream.run(p, r, [0]) == 0
    assert p['denoise']['output'] == 'denoised_icecream_2' and [x for x in os.listdir(os.path.join(w, 'icecream'))
                                                              if x.startswith('model_')]


def test_plan_shows_icecream_and_its_cost(tmp_path):
    _tomos(tmp_path, ['TS_1'])
    cfg = _cfg(tmp_path, easymode=str(tmp_path / 'envs' / 'easymode'))
    (tmp_path / 'envs' / 'easymode').mkdir(parents=True)
    p, problems, _ = post.plan(cfg, lambda *a: None, gpu_check=False)
    assert any('IceCream env not found' in x for x in problems)
    _env(tmp_path)
    lines = []
    cfg['denoise']['icecream_train'] = 'TS_1'
    p, problems, _ = post.plan(cfg, lines.append, gpu_check=False)
    assert not problems and p['denoise']['output'] == 'denoised_icecream'
    assert any('IceCream: train a model on 1 tilt series' in x and 'denoise.icecream_train' in x for x in lines)
    cfg['denoise']['icecream_iterations'] = 10
    assert post.plan(cfg, lines.append, gpu_check=False)[1]


def test_train_command_nccl(monkeypatch):
    monkeypatch.delenv('NCCL_P2P_DISABLE', raising=False)
    one = icecream.train_command('c.yaml', [0], 'icecream/train.log')
    two = icecream.train_command('c.yaml', [0, 1], 'icecream/train.log')
    assert one == 'icecream train --config c.yaml --device 0 > icecream/train.log 2>&1'
    assert two.startswith('NCCL_P2P_DISABLE=1 icecream train ') and '--device 0,1' in two
    monkeypatch.setenv('NCCL_P2P_DISABLE', '0')                # the user's own setting wins
    assert not icecream.train_command('c.yaml', [0, 1], 'l').startswith('NCCL')


def test_smooth_window_script_blends_cubes_without_steps():
    compile(icecream.SMOOTH_SCRIPT, 'predict_smooth.py', 'exec')
    assert 'initialize_window = smooth_window' in icecream.SMOOTH_SCRIPT and 'from icecream.cli import app' in icecream.SMOOTH_SCRIPT
    import numpy as np
    n = 72                                   # IceCream's cube; its stride is n // 2
    x = np.sin(np.pi * (np.arange(n) + 0.5) / n) ** 2
    total = np.zeros(10 * n)
    for start in range(0, 9 * n + 1, n // 2):
        total[start:start + n] += x
    assert np.allclose(total[n:-n], 1.0)     # inside the volume the weights add up to 1: no brightness steps


def test_predict_cube_size_option(tmp_path):
    _tomos(tmp_path, ['TS_1'])
    a = {'TS_1': str(tmp_path / 'TS_1.tlt')}
    small = icecream.predict_command(str(tmp_path), RAW, ['TS_1'], a, 0, '/out', crop=72)
    assert '--crop-size' not in small                                      # IceCream's own
    big = icecream.predict_command(str(tmp_path), RAW, ['TS_1'], a, 1, '/out')
    assert ' --device 1 --crop-size 144 --batch-size 1 --tomo0 ' in big     # the default


def test_predict_in_groups_writes_each_group_when_done(tmp_path):
    """A real shell with a fake python on PATH: each icecream predict call writes its results at its end."""
    import subprocess
    import sys
    names = ['TS_%d' % i for i in range(1, 8)]
    _tomos(tmp_path, names)
    w = str(tmp_path)
    b = tmp_path / 'bin'
    b.mkdir()
    (b / 'python').write_text(
        '#!%s\nimport os, sys\na = sys.argv[1:]\n'
        'out = a[a.index("--save-dir-reconstructions") + 1]\n'
        't0 = [a[i + 1] for i, x in enumerate(a) if x == "--tomo0"]\n'
        'open(os.path.join(os.path.dirname(os.path.dirname(out)), "calls.txt"), "a").write("%%d\\n" %% len(t0))\n'
        'if any("TS_6_" in t for t in t0): sys.exit(5)\n'
        'os.makedirs(out, exist_ok=True)\n'
        'for t in t0:\n'
        '    s = os.path.basename(t)[:-4]\n'
        '    open(os.path.join(out, s + "_" + s + "_icecream.mrc"), "w").write("x")\n' % sys.executable)
    (b / 'python').chmod(0o755)

    class Shell:
        def __init__(self):
            self.said = []

        def say(self, m=''):
            self.said.append(m)

        def run(self, cmd, **k):
            env = dict(os.environ, PATH=str(b) + os.pathsep + os.environ['PATH'])
            return subprocess.run(cmd, shell=True, cwd=w, env=env, executable='/bin/bash').returncode, ''

    md = icecream.model_dir(w, icecream.DIR)                    # a trained model: predict only
    os.makedirs(os.path.join(md, 'model'))
    open(os.path.join(md, 'model', 'model_iteration_10.pt'), 'w').close()
    open(os.path.join(md, 'config.json'), 'w').close()
    with open(icecream.model_path(w, icecream.DIR), 'w') as fh:
        json.dump({'tomograms': ['TS_1_10.00Apx.mrc'], 'iterations': 10, 'gpus': [0]}, fh)
    p = {'work': w, 'raw_dir': RAW, 'patterns': ['*_10.00Apx.mrc'],
         'denoise': {'output': 'denoised_icecream', 'overwrite': False}}
    old = icecream.GROUP
    icecream.GROUP = 2
    try:
        r = Shell()
        code = icecream.run(p, r, [0, 1])
        assert code == 5, r.said
    finally:
        icecream.GROUP = old
    # GPU 0: TS_1,3,5,7 in 2 calls; GPU 1: TS_2,4,6 in 2 calls, the second (TS_6) fails; the others are written
    assert sorted(open(os.path.join(w, 'calls.txt')).read().split()) == ['1', '2', '2', '2']
    assert sorted(os.listdir(os.path.join(w, 'denoised_icecream'))) == [
        '%s_10.00Apx.mrc' % n for n in names if n != 'TS_6']
    assert any('exit 5, 6 of 7 tomograms written' in x for x in r.said)
    assert not os.path.isdir(os.path.join(w, icecream.DIR, 'predict_tmp'))


def test_train_command_quotes_paths():
    import shlex
    from easiermode import icecream
    c = icecream.train_command('/my data/ic/train config.json', [0], '/my data/ic/train.log')
    words = shlex.split(c)
    assert '/my data/ic/train config.json' in words and words[-2:] == ['/my data/ic/train.log', '2>&1']


def test_cpu_threads_are_shared_out_between_the_processes(monkeypatch, tmp_path):
    """Each parallel predict process gets its share of the CPUs (OMP_NUM_THREADS), not all of them; a value the user
    set in OMP_NUM_THREADS is kept."""
    monkeypatch.setattr(os, 'sched_getaffinity', lambda pid: set(range(64)), raising=False)
    assert icecream.cpu_threads(4) == 16 and icecream.cpu_threads(1) == 64 and icecream.cpu_threads(100) == 1
    monkeypatch.delenv('OMP_NUM_THREADS', raising=False)
    cmd = icecream.gpu_command(str(tmp_path), 'rec', ['a.mrc'], {'a.mrc': 'a.tlt'}, 2, 'tmp', 'out', threads=16)
    assert cmd.startswith('( export OMP_NUM_THREADS=16 MKL_NUM_THREADS=16; rc=0; ')
    out = subprocess.run(['bash', '-c', '( %src=0; echo $OMP_NUM_THREADS; exit $rc )' % icecream.thread_env(16)],
                         capture_output=True, text=True)
    assert out.stdout.strip() == '16'
    monkeypatch.setenv('OMP_NUM_THREADS', '8')
    assert icecream.thread_env(16) == ''
    assert 'OMP_NUM_THREADS' not in icecream.gpu_command(str(tmp_path), 'rec', ['a.mrc'], {'a.mrc': 'a.tlt'}, 2,
                                                         'tmp', 'out', threads=16)
