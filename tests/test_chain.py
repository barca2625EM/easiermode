# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""denoise.method cryocare_icecream: cryoCARE model -> cryoCARE on each half alone -> IceCream on those halves."""

import json
import os

from easiermode import chain, cryocare, icecream

from test_icecream import RAW, _Runner as _IceRunner, _tomos


class _Runner(_IceRunner):
    """Fakes cryoCARE (train writes the model, predict writes one file per 'even' entry) and IceCream."""

    def run(self, cmd, **k):
        if 'cryoCARE_' in cmd:
            self.cmds.append(cmd)
            conf = json.load(open(cmd.split('--conf ')[1].split()[0]))
            if 'cryoCARE_train.py' in cmd:
                os.makedirs(conf['path'], exist_ok=True)
                open(os.path.join(conf['path'], 'cryocare.tar.gz'), 'w').close()
            if 'cryoCARE_predict.py' in cmd:
                if 'halves_tmp' in conf['output']:
                    assert conf['even'] == conf['odd']      # one half alone
                os.makedirs(conf['output'])                 # cryoCARE refuses an existing folder
                for f in conf['even']:
                    open(os.path.join(conf['output'], os.path.basename(f)), 'w').write(f)
            return 0, ''
        return super().run(cmd, **k)


def test_chain_trains_cryocare_makes_halves_then_icecream_on_them(tmp_path):
    names = ['TS_%d' % i for i in range(1, 5)]
    _tomos(tmp_path, names)
    w = str(tmp_path)
    p = {'work': w, 'raw_dir': RAW, 'patterns': ['*_10.00Apx.mrc'],
         'denoise': {'output': 'denoised_cryocare_icecream', 'overwrite': False}}
    r = _Runner(w)
    assert chain.run(p, r, r, [0]) == 0
    files = ['%s_10.00Apx.mrc' % n for n in names]
    assert os.path.isfile(cryocare.model_path(w))
    assert sorted(os.listdir(os.path.join(w, 'denoised_cryocare'))) == files   # cryoCARE alone too, to compare
    for sub in ('even', 'odd'):
        got = sorted(os.listdir(os.path.join(w, chain.HALVES, sub)))
        assert got == files
        assert open(os.path.join(w, chain.HALVES, sub, files[0])).read().endswith('/%s/%s' % (sub, files[0]))
    conf = json.load(open(os.path.join(w, chain.DIR, 'train_config.yaml')))
    assert all('/%s/even/' % chain.HALVES in f for f in conf['data']['tomo0'])
    assert all('/%s/odd/' % chain.HALVES in f for f in conf['data']['tomo1'])
    pred = [c for c in r.cmds if ' predict ' in c and 'cryoCARE' not in c][0]
    assert '/%s/even/' % chain.HALVES in pred and '/icecream_cc/predict_smooth.py' in pred
    assert sorted(os.listdir(os.path.join(w, 'denoised_cryocare_icecream'))) == files
    assert not os.path.isdir(os.path.join(w, icecream.DIR, 'model'))         # plain IceCream's model untouched
    # again: nothing to redo
    r = _Runner(w)
    assert chain.run(p, r, r, [0]) == 0
    assert not [c for c in r.cmds if ' train ' in c or 'cryoCARE_train' in c or ' predict ' in c]
    # a new tomogram: only its halves and its IceCream prediction
    _tomos(tmp_path, ['TS_9'])
    r = _Runner(w)
    assert chain.run(p, r, r, [0]) == 0
    cc = [c for c in r.cmds if 'cryoCARE_predict' in c]
    assert len(cc) == 3 and json.load(open(os.path.join(w, 'cryocare', 'predict_odd_config.json')))['odd'] == [
        os.path.join(w, RAW, 'odd', 'TS_9_10.00Apx.mrc')]
    assert not [c for c in r.cmds if ' train ' in c or 'cryoCARE_train' in c]
    assert 'TS_9_10.00Apx.mrc' in os.listdir(os.path.join(w, 'denoised_cryocare'))


def test_chain_without_the_full_cryocare_tomograms(tmp_path):
    _tomos(tmp_path, ['TS_1', 'TS_2'])
    w = str(tmp_path)
    p = {'work': w, 'raw_dir': RAW, 'patterns': ['*_10.00Apx.mrc'],
         'denoise': {'output': 'denoised_cryocare_icecream', 'overwrite': False, 'cryocare_full': False}}
    r = _Runner(w)
    assert chain.run(p, r, r, [0]) == 0
    assert not os.path.isdir(os.path.join(w, 'denoised_cryocare'))
    assert len([c for c in r.cmds if 'cryoCARE_predict' in c]) == 2
    assert 'skipped (denoise.cryocare_full: false)' in '\n'.join(chain.plan(p, [0])[0])


def test_plan_lists_the_three_steps(tmp_path):
    _tomos(tmp_path, ['TS_1', 'TS_2'])
    p = {'work': str(tmp_path), 'raw_dir': RAW, 'patterns': ['*_10.00Apx.mrc'],
         'denoise': {'output': 'denoised_cryocare_icecream', 'overwrite': False, 'icecream_iterations': 20000}}
    lines, problems = chain.plan(p, [0, 1])
    text = '\n'.join(lines)
    assert problems == [] and 'train it (about 1 h' in text and '2 tomograms -> cryocare_halves' in text
    assert 'denoised_cryocare/: 2 to do' in text
    assert '10000 iterations on 2 GPU(s)' in text and 'denoised_cryocare_icecream/: 2 tomograms' in text


def test_cryocare_iso_runs_cryocare_then_iso_on_its_tomograms(tmp_path):
    from easiermode.post import denoise_command
    _tomos(tmp_path, ['TS_1', 'TS_2'])
    w = str(tmp_path)
    p = {'work': w, 'raw_dir': RAW, 'patterns': ['*_10.00Apx.mrc'],
         'denoise': {'output': 'denoised_cryocare_iso', 'overwrite': False, 'method': 'cryocare_iso', 'tta': 4}}
    lines, problems = chain.iso_plan(p, [0], denoise_command)
    text = '\n'.join(lines)
    assert problems == [] and 'train it (about 1 h' in text and 'denoised_cryocare/: 2 to do' in text
    assert "--data 'denoised_cryocare/*_10.00Apx.mrc' --output denoised_cryocare_iso --method iso" in text
    r = _Runner(w)
    assert chain.iso_run(p, r, r, [0], denoise_command) == 0
    assert sorted(os.listdir(os.path.join(w, 'denoised_cryocare'))) == ['TS_1_10.00Apx.mrc', 'TS_2_10.00Apx.mrc']
    iso = [c for c in r.cmds if c.startswith('easymode denoise')]
    assert len(iso) == 1 and "'denoised_cryocare/" in iso[0] and '--method iso' in iso[0]
    assert not os.path.isdir(os.path.join(w, chain.HALVES))              # no halves for this one
    assert p['denoise']['method'] == 'cryocare_iso'                      # p itself unchanged


def test_cryocare_iso_in_the_gui_lists():
    from easiermode import gui
    assert gui.without_doubles(['cryocare', 'cryocare_iso']) == ['cryocare_iso']
    assert gui.seg_choices(['cryocare_iso']) == ['raw', 'cryocare_iso', 'cryocare']


def test_cryocare_iso_uses_the_newest_cryocare_folder_and_a_new_one_after_training(tmp_path):
    import shutil
    import time
    from easiermode.post import denoise_command
    _tomos(tmp_path, ['TS_1', 'TS_2'])
    w = str(tmp_path)

    def settings():
        return {'work': w, 'raw_dir': RAW, 'patterns': ['*_10.00Apx.mrc'],
                'denoise': {'output': 'denoised_cryocare_iso', 'overwrite': False, 'method': 'cryocare_iso', 'tta': 4}}
    r = _Runner(w)
    assert chain.iso_run(settings(), r, r, [0], denoise_command) == 0
    # the cryoCARE tomograms are in denoised_cryocare_2/ (e.g. made by method cryocare): found and used
    shutil.move(os.path.join(w, 'denoised_cryocare'), os.path.join(w, 'denoised_cryocare_2'))
    os.makedirs(os.path.join(w, 'denoised_cryocare'))
    p = settings()
    text = '\n'.join(chain.iso_plan(p, [0], denoise_command)[0])
    assert 'denoised_cryocare_2/: 0 to do' in text and "--data 'denoised_cryocare_2/" in text
    r = _Runner(w)
    assert chain.iso_run(p, r, r, [0], denoise_command) == 0
    assert not [c for c in r.cmds if 'cryoCARE_' in c]
    assert "--data 'denoised_cryocare_2/" in [c for c in r.cmds if c.startswith('easymode denoise')][0]
    # the tomograms were remade: cryoCARE trains again into a new folder and iso reads that one
    later = time.time() + 100
    for sub in ('', 'even', 'odd'):
        for n in ('TS_1', 'TS_2'):
            os.utime(os.path.join(w, RAW, sub, '%s_10.00Apx.mrc' % n), (later, later))
    p = settings()
    assert 'denoised_cryocare_3/: 2 to do' in '\n'.join(chain.iso_plan(p, [0], denoise_command)[0])
    r = _Runner(w)
    assert chain.iso_run(p, r, r, [0], denoise_command) == 0
    assert [c for c in r.cmds if 'cryoCARE_train' in c]
    assert sorted(os.listdir(os.path.join(w, 'denoised_cryocare_3'))) == ['TS_1_10.00Apx.mrc', 'TS_2_10.00Apx.mrc']
    assert "--data 'denoised_cryocare_3/" in [c for c in r.cmds if c.startswith('easymode denoise')][0]
