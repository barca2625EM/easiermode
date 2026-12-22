# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
import sys

from easiermode import recon, slurm


def test_tool_progress_bars_stay_characters(tmp_path, monkeypatch):
    """A tool's tqdm bar (U+2588) arrives as the character, also where the locale is not UTF-8."""
    monkeypatch.setenv('PYTHONIOENCODING', 'ascii')
    script = tmp_path / 'bar.py'
    script.write_text('import sys\nsys.stderr.write("bar: \\u2588\\u2588\\n")\n')
    r = recon.Runner(str(tmp_path), str(tmp_path / 'run.log'), ['x'], '/dev/null')
    code, text = r.run('%s %s' % (sys.executable, script), warp=False, capture=True)
    assert code == 0 and 'bar: ██' in text and '\\u2588' not in text
    assert 'bar: ██' in (tmp_path / 'run.log').read_text(encoding='utf-8')


def test_slurm_job_sets_utf8(tmp_path):
    cfg = {'project': {'name': 'demo', 'work': str(tmp_path)}, '_path': str(tmp_path / 'easiermode.yaml')}
    text = slurm.script_text(cfg, 'recon', slurm.slurm_settings(cfg), 'true', 'T')
    assert text.index('export PYTHONIOENCODING=utf-8') < text.index('\ntrue\n')
