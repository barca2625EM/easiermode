# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Setup tab: what is installed already, and the easy_install.sh command it runs."""

import os

from easiermode import setup_gui as sg


def _conda(home):
    base = home / 'miniforge3'
    (base / 'etc' / 'profile.d').mkdir(parents=True)
    (base / 'etc' / 'profile.d' / 'conda.sh').write_text('')
    return base


def _repo(folder):
    (folder / 'scripts').mkdir(parents=True)
    (folder / 'environment.yml').write_text('')
    (folder / 'scripts' / 'easy_install.sh').write_text('')


def test_state_from_nothing_to_all_done(tmp_path):
    env = {'PATH': ''}
    folder = tmp_path / 'easiermode'
    s = sg.state(str(folder), env, str(tmp_path))
    assert s['conda'][0] == 'missing' and s['get'] == ('pending', 'will be cloned from GitHub into %s' % folder)
    base = _conda(tmp_path)
    _repo(folder)
    s = sg.state(str(folder), env, str(tmp_path))
    assert [s[k][0] for k in ('conda', 'get', 'env', 'tools', 'connect')] == ['done', 'done', 'pending', 'pending',
                                                                              'pending']
    (base / 'envs' / 'easiermode' / 'conda-meta').mkdir(parents=True)
    (folder / 'tools').mkdir()
    (folder / 'tools' / 'VERSIONS.txt').write_text('x')
    (tmp_path / '.easiermode').mkdir()
    (tmp_path / '.easiermode' / 'settings.yaml').write_text('envs:\n  easymode: %s/tools/envs/easymode\n' % folder)
    s = sg.state(str(folder), env, str(tmp_path))
    assert all(s[k][0] == 'done' for k in s), s
    assert sg.default_folder(str(tmp_path)) == str(folder)


def test_a_full_folder_that_is_not_easiermode_is_refused(tmp_path):
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data' / 'x.mrc').write_text('')
    assert sg.state(str(tmp_path / 'data'), {'PATH': ''}, str(tmp_path))['get'][0] == 'problem'


def test_conda_found_from_conda_exe(tmp_path):
    base = _conda(tmp_path / 'x')
    assert sg.find_conda({'CONDA_EXE': str(base / 'bin' / 'conda'), 'PATH': ''}, str(tmp_path)) == str(base)


def test_command_viewer_only():
    c = sg.command('/x/easiermode', apply=True, viewer=True)
    assert c[2:4] == ['--apply', '--viewer-only'] and '--tools' not in c
    assert '--viewer-only' not in sg.command('/x/easiermode', apply=True)


def test_command():
    c = sg.command(sg.REPO, False, False, None)
    assert c == ['bash', os.path.join(sg.REPO, 'scripts', 'easy_install.sh'), '--folder', sg.REPO]
    c = sg.command('/lab/easiermode', True, True, '/c', 'hpc')
    assert c[2:] == ['--apply', '--folder', '/lab/easiermode', '--site', 'hpc', '--no-missalignment', '--conda',
                     '/c/etc/profile.d/conda.sh']


def test_step_markers():
    st = None
    for line, want in (('hello\n', None), ('== get easiermode  (clone\n', 'get'), ('== 1/3 conda env\n', 'env'),
                       ('x\n', 'env'), ('== no GPU here\n', 'env'), ('== 2/3 tools\n', 'tools'),
                       ('== 3/3 connect\n', 'connect')):
        st = sg.step_of(line, st)
        assert st == want


def test_tools_in_another_folder_are_kept(tmp_path):
    folder = tmp_path / 'easiermode'
    _repo(folder)
    lab = tmp_path / 'lab_tools'
    (lab / 'envs' / 'easymode').mkdir(parents=True)
    (lab / 'VERSIONS.txt').write_text('warp 2\n')
    (tmp_path / '.easiermode').mkdir()
    (tmp_path / '.easiermode' / 'settings.yaml').write_text('envs:\n  easymode: %s/envs/easymode\n' % lab)
    assert sg.other_tools(str(folder), str(tmp_path)) == str(lab)
    s = sg.state(str(folder), {'PATH': ''}, str(tmp_path))
    assert s['tools'][0] == 'done' and str(lab) in s['tools'][1] and s['connect'][0] == 'done'
    assert sg.other_tools(str(tmp_path / 'new'), str(tmp_path)) is None      # a new folder: fresh tools
    (folder / 'tools').mkdir()
    (folder / 'tools' / 'VERSIONS.txt').write_text('x')
    assert sg.other_tools(str(folder), str(tmp_path)) is None                # its own tools win
    assert sg.command(str(folder), tools=str(lab))[-2:] == ['--tools', str(lab)]


def test_tested_versions_come_from_the_install_scripts():
    v = sg.tested_versions()
    assert set(v) == set(sg.TOOL_NAMES), v
    assert all(v[n][0].isdigit() for n in v), v


def test_tool_rows_and_command(tmp_path):
    want = sg.tested_versions()
    (tmp_path / 'envs').mkdir()
    (tmp_path / 'VERSIONS.txt').write_text('header\nwarp            %s py311\neasymode        0.9  (tf)\n'
                                           % want['warp'])
    rows = {n: (have, act) for n, have, _, act in sg.tool_rows(str(tmp_path))}
    assert rows['warp'] == (want['warp'], 'ok')
    assert rows['easymode'] == ('0.9', 'update')
    assert rows['IceCream'] == (None, 'install')
    assert sg.can_write(str(tmp_path))
    c = sg.tool_command(str(tmp_path), 'easymode', True, '/c')
    assert c[2:] == ['--root', str(tmp_path), '--only', 'easymode', '--conda', '/c/etc/profile.d/conda.sh', '--apply']


def test_failure_reason():
    assert sg.failure_reason('') == ''
    assert sg.failure_reason('a\nSTOP: no disk\nb\n') == 'STOP: no disk'
    assert sg.failure_reason('a\nERROR: x\nSTOP: y\nb\n') == 'STOP: y'                # STOP names the cause
    assert sg.failure_reason('ERROR: IceCream predict: exit 2\nERROR: denoise failed\nend\n') == \
        'ERROR: IceCream predict: exit 2'                                              # the first error is the cause
    assert sg.failure_reason('WARNING: kept\n\n  ValueError: bad\n\n') == 'ValueError: bad'


def test_fmt_elapsed_and_log_path(tmp_path):
    assert [sg.fmt_elapsed(x) for x in (3, 245, 3720)] == ['3 s', '4 min 05 s', '1 h 02 min']
    p = sg.log_path(str(tmp_path), now=0)
    assert p.startswith(str(tmp_path / '.easiermode' / 'install_logs' / 'install_')) and p.endswith('.log')


def test_a_mac_gets_the_viewer_only(tmp_path, monkeypatch):
    monkeypatch.setattr(sg.sys, 'platform', 'darwin')
    assert 'only the viewer' in sg.machine({'PATH': ''})[2]
    # easy_install.sh on a Mac (uname says Darwin): dry-run of a new folder, the viewer only, nothing made
    import subprocess
    shim = tmp_path / 'bin'
    shim.mkdir()
    (shim / 'uname').write_text('#!/bin/sh\necho Darwin\n')
    (shim / 'uname').chmod(0o755)
    new = tmp_path / 'sub' / '..' / 'em'
    out = subprocess.run(['bash', os.path.join(sg.REPO, 'scripts', 'easy_install.sh'), '--folder', str(new)],
                         capture_output=True, text=True, env=dict(os.environ, PATH='%s:%s' % (shim, os.environ['PATH'])))
    assert out.returncode == 0, out.stdout + out.stderr
    assert 'a Mac: only the viewer' in out.stdout and 'viewer: about 1 GB' in out.stdout
    assert 'into %s)' % (tmp_path / 'em') in out.stdout              # .. removed without GNU readlink -m
    assert not (tmp_path / 'em').exists() and 'dry-run' in out.stdout
