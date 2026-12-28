"""The Projects list: add, remove, details of a project, finding projects one level down."""

import os
import time

from easiermode import projects


def _project(folder, name='p', src='/raw/x', n=2):
    os.makedirs(os.path.join(folder, projects.RECON))
    with open(os.path.join(folder, 'easiermode.yaml'), 'w') as fh:
        fh.write('project:\n  name: %s\n  src: %s\n  work: %s\n' % (name, src, folder))
    for i in range(n):
        open(os.path.join(folder, projects.RECON, 'TS_%d_10.00Apx.mrc' % i), 'w').close()
    open(os.path.join(folder, 'easiermode_recon_20261220.log'), 'w').close()
    return folder


def test_add_remove_keeps_folders(tmp_path):
    home = str(tmp_path / 'home')
    a = _project(str(tmp_path / 'a'))
    b = _project(str(tmp_path / 'b'))
    assert projects.recent(home) == []
    assert projects.add(a, home) and projects.add(b, home)
    assert projects.recent(home) == [b, a]                     # newest first
    projects.add(a, home)
    assert projects.recent(home) == [a, b]                     # no doubles
    assert not projects.add(str(tmp_path), home)               # no easiermode.yaml: not a project
    projects.remove(a, home)
    assert projects.recent(home) == [b] and os.path.isdir(a)   # out of the list, folder untouched


def test_info(tmp_path):
    a = _project(str(tmp_path / 'a'), name='brain', src='/raw/brain', n=3)
    r = projects.info(a)
    assert (r['name'], r['src'], r['tomograms'], r['state']) == ('brain', '/raw/brain', 3, '')
    assert r['last'] and abs(r['last'] - time.time()) < 60
    assert projects.info(str(tmp_path / 'gone'))['state'] == 'folder not found'
    os.makedirs(str(tmp_path / 'empty'))
    assert projects.info(str(tmp_path / 'empty'))['state'] == 'no easiermode.yaml'


def test_find_one_level_down(tmp_path):
    a = _project(str(tmp_path / 'a'))
    _project(str(tmp_path / 'x' / 'deep'))                      # two levels down: not looked at
    os.makedirs(str(tmp_path / 'plain'))
    assert projects.find(str(tmp_path)) == [a]
    assert projects.find(a) == [a]


def test_when():
    now = time.mktime((2026, 12, 23, 15, 0, 0, 0, 0, -1))
    assert projects.when(now - 3600, now) == 'today 14:00'
    assert projects.when(now - 86400, now) == 'yesterday'
    assert projects.when(now - 30 * 86400, now) == '2026-11-23'
    assert projects.when(None) == ''


def test_here_finds_the_same_share(tmp_path):
    share = tmp_path / 'Volumes' / 'labshare'
    (share / 'data' / 'run1').mkdir(parents=True)
    shares = [('labshare', str(share))]
    assert projects.here('/cluster/labshare/data/run1', shares) == str(share / 'data' / 'run1')
    assert projects.here('/run/user/1/gvfs/smb-share:server=s,share=labshare/data/run1', shares) == \
        str(share / 'data' / 'run1')
    assert projects.here('/cluster/other/data/run1', shares) == '/cluster/other/data/run1'   # not found: as it was
    assert projects.here(str(tmp_path), shares) == str(tmp_path)                             # exists: unchanged
    v = tmp_path / 'V'
    (v / 'a').mkdir(parents=True)
    assert projects.mounted(str(v), str(tmp_path / 'nogvfs')) == [('a', str(v / 'a'))]
