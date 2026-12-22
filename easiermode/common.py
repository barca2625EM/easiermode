# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Small helpers shared by all easiermode commands (logging, paths, number formatting)."""

import datetime
import os
import socket
import statistics

from . import __version__


class Log:
    """Print to the terminal and keep the lines, so they can be appended to a log file."""

    def __init__(self):
        self.lines = []

    def __call__(self, msg=''):
        print(msg)
        self.lines.append(msg)

    def header(self, command, mode=None, **fields):
        """Standard header: easiermode version, command, mode, time, host, user, then key: value lines."""
        self('=' * 78)
        line = 'easiermode %s   command: %s' % (__version__, command)
        if mode:
            line += '   mode: %s' % mode
        self(line)
        self('time: %s   host: %s   user: %s' % (
            datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            socket.gethostname(), os.environ.get('USER', '?')))
        width = max([len(k) for k in fields] + [0])
        for k, v in fields.items():
            self('%s: %s' % (k.ljust(width), v))
        self('=' * 78)

    def append_to(self, path):
        with open(path, 'a', encoding='utf-8', errors='replace') as fh:
            fh.write('\n'.join(self.lines) + '\n\n')


def is_under(path, root):
    """True if path (after resolving links) is root or inside root."""
    path = os.path.realpath(path)
    root = os.path.realpath(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def to_float(s):
    try:
        return float(str(s).split()[0])
    except (ValueError, IndexError):
        return None


def fmt(x, nd=2):
    if x is None:
        return 'n/a'
    return ('%.' + str(nd) + 'f') % x


def median_or_none(values):
    v = [x for x in values if x is not None]
    return statistics.median(v) if v else None


def pass_fail(ok):
    return 'PASS' if ok else 'FAIL'
