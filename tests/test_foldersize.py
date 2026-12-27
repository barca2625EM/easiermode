"""Project size (Projects tab, "Size..."): one walk, links not followed, per folder, kept until measured again."""

import os

from easiermode import foldersize


def _write(path, n):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as fh:
        fh.write(b'x' * n)


def test_measure_per_folder_without_links(tmp_path):
    w = tmp_path / 'proj'
    raw = tmp_path / 'raw'
    _write(str(raw / 'movie.tif'), 5000)
    _write(str(w / 'warp_tiltseries' / 'tiltstack' / 'TS_1' / 'TS_1.st'), 3000)
    _write(str(w / 'warp_tiltseries' / 'reconstruction' / 'TS_1.mrc'), 1000)
    _write(str(w / 'warp_tiltseries' / 'TS_1.xml'), 10)
    _write(str(w / 'denoised_iso' / 'TS_1.mrc'), 2000)
    _write(str(w / 'easiermode.yaml'), 5)
    os.makedirs(str(w / 'raw_frames'))
    os.symlink(str(raw / 'movie.tif'), str(w / 'raw_frames' / 'movie.tif'))     # raw data: not counted
    os.symlink(str(raw), str(w / 'raw_link'))                                   # a linked folder: not walked
    r = foldersize.measure(str(w))
    assert r['total'] == 6015 and r['files'] == 5 and r['links'] == 2 and not r['stopped']
    names = [f['name'] for f in r['folders']]
    assert names[:2] == ['warp_tiltseries', 'denoised_iso'] and '(files in the folder itself)' in names
    wt = r['folders'][0]
    assert wt['size'] == 4010 and [(x['name'], x['size']) for x in wt['sub']] == [('tiltstack', 3000),
                                                                                   ('reconstruction', 1000)]
    assert foldersize.note('warp_frameseries').startswith('keep')
    assert foldersize.note('denoised_cryocare_icecream') == 'denoised tomograms (a result)'


def test_stop_and_cache(tmp_path):
    w = tmp_path / 'proj'
    for i in range(30):
        _write(str(w / 'a' / ('f%d' % i)), 10)
    home = str(tmp_path / 'home')
    seen = []
    r = foldersize.measure(str(w), progress=seen.append, stop=lambda: True, every=5)
    assert r['stopped'] and r['files'] == 5 and seen == [5]
    foldersize.save(r, home)
    assert foldersize.saved(str(w), home) is None                   # a stopped walk is not kept
    r = foldersize.measure(str(w))
    foldersize.save(r, home)
    assert foldersize.saved(str(w), home)['total'] == 300
    assert foldersize.short(foldersize.saved(str(w), home)).startswith('0 kB (')
    assert foldersize.gb(2.45e12) == '2.45 TB' and foldersize.gb(3.44e9) == '3.4 GB'
    assert not (w / 'easiermode_size.json').exists()                 # nothing written into the project
