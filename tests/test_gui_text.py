"""GUI text uses only characters every font has: on some machines (e.g. HPC nodes over ssh) Tk shows a character
the fonts lack as '\\u25be' instead of the character."""

import glob
import io
import os
import tokenize

import easiermode

GUI = ('gui.py', 'theme.py', 'setup_gui.py', 'tomo_gui.py', 'map_gui.py', 'projects_gui.py', 'viewer.py')


def test_gui_strings_are_latin1():
    here = os.path.dirname(easiermode.__file__)
    bad = []
    for name in GUI:
        path = os.path.join(here, name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding='utf-8') as fh:
            for tok in tokenize.generate_tokens(io.StringIO(fh.read()).readline):
                if tok.type == tokenize.STRING and any(ord(c) > 0xFF for c in tok.string):
                    bad.append('%s:%d %s' % (name, tok.start[0], tok.string[:40]))
    assert not bad, bad
