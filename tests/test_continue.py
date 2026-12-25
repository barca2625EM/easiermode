"""GUI Continue: a run stopped part-way (Stop, a closed window, a killed job) is offered to `easiermode resume`;
a finished, failed or still running one is not, nor a stopped Post-tab run (its own options are not in the yaml)."""

import socket

from easiermode import gui, init

RECON = '2026-12-24 18:00:00  START  recon    steps=11111111 engine=easiermode job=none host=x log=r.log'


def _project(tmp_path, lines):
    work = tmp_path / 'work'
    if not (work / 'easiermode.yaml').is_file():
        (tmp_path / 'raw').mkdir()
        assert init.run_init(str(tmp_path / 'raw'), str(work), apply=True, apix=0.925, dose=3.7,
                             sets=['recon.fix_axis180=false']) == 0
    (work / 'easiermode_progress.log').write_text('\n'.join(lines) + '\n')
    return str(work)


def test_stopped_in_the_steps_is_offered(tmp_path):
    w = _project(tmp_path, [RECON, '2026-12-24 18:00:01  START  steps    11111111',
                            '2026-12-24 18:10:00  STOP   steps    11111111 code=130 (interrupted)',
                            '2026-12-24 18:10:01  STOP   recon    code=130'])
    ok, why = gui.continue_state(w)
    assert ok and 'step 1' in why


def test_killed_without_a_stop_line_is_offered(tmp_path):
    w = _project(tmp_path, [RECON, '2026-12-24 18:00:01  START  steps    11111111'])
    assert gui.continue_state(w)[0]


def test_finished_failed_and_new_are_not(tmp_path):
    w = _project(tmp_path, [RECON, '2026-12-24 18:00:01  START  steps    11111111',
                            '2026-12-24 18:10:00  FAIL   steps    11111111 code=1',
                            '2026-12-24 18:10:01  FAIL   recon    code=1'])
    assert gui.continue_state(w) == (False, '')
    (tmp_path / 'work' / 'easiermode_progress.log').write_text('')
    assert gui.continue_state(w) == (False, '')
    assert gui.continue_state(str(tmp_path / 'none')) == (False, '')


def test_post_inside_a_run_yes_post_tab_no(tmp_path):
    inside = [RECON, '2026-12-24 18:00:01  START  steps    11111111', '2026-12-24 19:00:00  DONE   steps    11111111',
              '2026-12-24 19:00:01  START  post', '2026-12-24 19:05:00  STOP   post     code=130 (interrupted)',
              '2026-12-24 19:05:01  STOP   recon    code=130']
    assert gui.continue_state(_project(tmp_path, inside))[0]
    alone = inside[:3] + ['2026-12-24 19:00:00  DONE   recon    code=0', '2026-12-24 20:00:00  START  post',
                          '2026-12-24 20:01:00  STOP   post     code=130 (interrupted)']
    ok, why = gui.continue_state(_project(tmp_path, alone))
    assert not ok and 'Post tab' in why


def test_a_run_going_on_elsewhere_is_not(tmp_path):
    w = _project(tmp_path, [RECON, '2026-12-24 18:00:01  START  steps    11111111'])
    (tmp_path / 'work' / '.easiermode_recon.lock').write_text('1\nanother-computer\n2026-12-24 18:00\nr.log\n')
    ok, why = gui.continue_state(w)
    assert not ok and 'going on' in why
    (tmp_path / 'work' / '.easiermode_recon.lock').write_text('999999999\n%s\n2026-12-24 18:00\nr.log\n' % socket.gethostname())
    assert gui.continue_state(w)[0]                      # a lock left by a killed process here: stale
