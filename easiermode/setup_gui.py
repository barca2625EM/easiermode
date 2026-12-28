# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Tools tab of easiermode gui: which tools easiermode uses (folder, versions), and install / connect them.

You give the easiermode folder: a new (empty) folder gets easiermode cloned from GitHub and its tools in
<folder>/tools; an easiermode folder that exists (e.g. your lab's, with tools/ inside) is used as it is. It runs
scripts/easy_install.sh --folder <folder> (a check first, then the same with --apply after you confirm) and shows
each step with its state and the output. Standard library only (no yaml, no easiermode env needed), so it also opens
BEFORE anything is installed: scripts/setup_gui.sh starts it with the conda base Python. A plain Tkinter window:
no web server, no tunnel; the install is a child of the window (closing the window stops it; run it again to
continue).
"""

import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = 'easiermode'
STEPS = (('get', 'easiermode folder', 'cloned from GitHub if new; seconds'),
         ('env', 'easiermode and its conda environment', 'about 1 GB, 3 min'),
         ('tools', 'the tools (all six, listed below)', 'about 35 GB, 30-60 min'),
         ('connect', 'write your easiermode settings', 'seconds'))
MARKS = (('== get easiermode', 'get'), ('== 1/3', 'env'), ('== 2/3', 'tools'), ('== 3/3', 'connect'))
SITES = (('workstation', 'Workstation'), ('hpc', 'HPC (Slurm)'))
BADGE = {'done': ('#e3f5e8', '#2E9E62'), 'running': ('#DCE6FD', '#4C7DF0'), 'pending': ('#EEF1F6', '#6B7A90'),
         'FAILED': ('#fde8e8', '#D64545'), 'missing': ('#fde8e8', '#D64545'), 'problem': ('#fde8e8', '#D64545')}


def find_conda(environ=None, home=None):
    """conda's base folder (the one with etc/profile.d/conda.sh), or None."""
    environ = os.environ if environ is None else environ
    home = home or os.path.expanduser('~')
    cands = []
    if environ.get('CONDA_EXE'):
        cands.append(os.path.dirname(os.path.dirname(environ['CONDA_EXE'])))
    exe = shutil.which('conda', path=environ.get('PATH'))
    if exe:
        cands.append(os.path.dirname(os.path.dirname(os.path.realpath(exe))))
    cands += [os.path.join(home, d) for d in ('miniforge3', 'miniconda3', 'anaconda3', 'mambaforge')]
    for c in cands:
        if os.path.isfile(os.path.join(c, 'etc', 'profile.d', 'conda.sh')):
            return c
    return None


def env_path(base, home=None):
    """The easiermode env folder if it exists (base/envs or ~/.conda/envs), else None."""
    home = home or os.path.expanduser('~')
    for d in ([os.path.join(base, 'envs')] if base else []) + [os.path.join(home, '.conda', 'envs')]:
        p = os.path.join(d, ENV)
        if os.path.isdir(os.path.join(p, 'conda-meta')):
            return p
    return None


def settings_tools(home=None):
    """The tools folder named in ~/.easiermode/settings.yaml (read as text: no yaml here), or ''."""
    p = os.path.join(home or os.path.expanduser('~'), '.easiermode', 'settings.yaml')
    try:
        text = open(p).read()
    except OSError:
        return ''
    m = re.search(r'^\s*easymode:\s*(\S+)', text, re.M)
    return os.path.dirname(os.path.dirname(m.group(1).rstrip('/'))) if m else ''


TOOL_NAMES = ('warp', 'easymode', 'AreTomo3', 'miss-alignment', 'cryoCARE', 'IceCream')


def versions(tools):
    """[(tool, version or None)] from <tools>/VERSIONS.txt (None: not in it)."""
    try:
        lines = open(os.path.join(tools, 'VERSIONS.txt')).read().splitlines()
    except OSError:
        return []
    got = {}
    for l in lines:
        w = l.split()
        if len(w) >= 2 and w[0] in TOOL_NAMES:
            got[w[0]] = w[1]
    return [(n, got.get(n)) for n in TOOL_NAMES]


def versions_text(tools):
    v = versions(tools)
    if not v:
        return 'no VERSIONS.txt in %s' % tools
    have = ['%s %s' % (n, x) for n, x in v if x]
    miss = [n for n, x in v if not x]
    return ', '.join(have) + ('   (not installed: %s)' % ', '.join(miss) if miss else '')


TOOL_COST = {'warp': 'about 13 GB, 15 min', 'easymode': 'about 5 GB, 10 min', 'AreTomo3': 'about 0.3 GB, 2 min',
             'miss-alignment': 'about 11 GB, 15 min', 'cryoCARE': 'about 5 GB, 10 min',
             'IceCream': 'about 8 GB, 10 min'}


def tested_versions(repo=None):
    """{tool: version} that scripts/install_tools.sh installs (the versions tested with easiermode)."""
    repo = repo or REPO
    text = ''
    for f in ('install_tools.sh', 'install_cryocare.sh', 'install_icecream.sh'):
        try:
            text += open(os.path.join(repo, 'scripts', f)).read() + '\n'
        except OSError:
            pass
    pats = {'warp': r'^WARP_VER=(\S+?);', 'easymode': r'\bEM_VER=(\S+?);', 'AreTomo3': r'^AT_URL=\S*/v([\d.]+)/',
            'miss-alignment': r'\bMA_VER=(\S+?);', 'cryoCARE': r'^CC_VER=(\S+?);',
            'IceCream': r'envs/icecream\s+IceCream ([\d.]+)'}
    got = {}
    for n, p in pats.items():
        m = re.search(p, text, re.M)
        if m:
            got[n] = m.group(1)
    return got


def tool_rows(tools, repo=None):
    """[(tool, installed or None, tested or None, action)] for the tool install <tools>;
    action: 'ok' (the tested version), 'update' (another version) or 'install' (missing)."""
    want = tested_versions(repo)
    rows = []
    for n, have in versions(tools):
        t = want.get(n)
        rows.append((n, have, t, 'install' if not have else 'ok' if (not t or have == t) else 'update'))
    return rows


def can_write(tools):
    """True if you may change this tool install (a lab's shared install is read-only for its users)."""
    return bool(tools) and os.access(tools, os.W_OK) and os.access(os.path.join(tools, 'envs'), os.W_OK)


def tool_command(tools, name, apply=False, conda_base=None):
    """argv of scripts/install_tools.sh that installs or updates one tool in <tools>."""
    a = ['bash', os.path.join(REPO, 'scripts', 'install_tools.sh'), '--root', tools, '--only', name]
    if conda_base:
        a += ['--conda', os.path.join(conda_base, 'etc', 'profile.d', 'conda.sh')]
    return a + (['--apply'] if apply else [])


def is_easiermode(folder):
    return os.path.isfile(os.path.join(folder, 'environment.yml')) and \
        os.path.isfile(os.path.join(folder, 'scripts', 'easy_install.sh'))


def default_folder(home=None):
    """The easiermode folder whose tools your settings use (if it is one), else the one this file is in."""
    t = settings_tools(home)
    if t and is_easiermode(os.path.dirname(t)):
        return os.path.dirname(t)
    return REPO


def other_tools(folder, home=None):
    """The finished tool install your settings use, when it is NOT <folder>/tools and <folder> (an easiermode folder)
    has no tools of its own (e.g. your lab's install): then Check/Install only re-connect to it. Else None."""
    linked = settings_tools(home)
    folder = os.path.abspath(os.path.expanduser(folder or REPO))
    tools = os.path.join(folder, 'tools')
    if (linked and os.path.isfile(os.path.join(linked, 'VERSIONS.txt')) and is_easiermode(folder)
            and not os.path.isfile(os.path.join(tools, 'VERSIONS.txt'))
            and os.path.realpath(linked) != os.path.realpath(tools)):
        return linked
    return None


def state(folder, environ=None, home=None):
    """{step: (state, detail)} of what is there already; state: done | pending | missing | problem."""
    base = find_conda(environ, home)
    env = env_path(base, home)
    folder = os.path.abspath(os.path.expanduser(folder or REPO))
    tools = os.path.join(folder, 'tools')
    if is_easiermode(folder):
        get = ('done', folder)
    elif os.path.exists(folder) and (not os.path.isdir(folder) or os.listdir(folder)):
        get = ('problem', '%s is not empty and not an easiermode folder: give a new folder' % folder)
    else:
        get = ('pending', 'will be cloned from GitHub into %s' % folder)
    linked = settings_tools(home)
    other = other_tools(folder, home)
    if other:                           # connected to another finished install: keep using it
        tools = other
    return {'conda': ('done', 'using the conda in %s' % base) if base else
            ('missing', 'no conda found: install Miniforge first (USER_GUIDE.md 3a), then open this again'),
            'get': get,
            'env': ('done', env) if env else ('pending', 'will be made from environment.yml'),
            'tools': ('done', 'in use: %s (%s)' % (tools, versions_text(tools))) if other else
            ('done', versions_text(tools)) if os.path.isfile(os.path.join(tools, 'VERSIONS.txt'))
            else ('pending', 'installed fresh into %s' % tools),
            'connect': ('done', 'your settings use %s' % linked) if linked and os.path.realpath(linked) ==
            os.path.realpath(tools) else ('pending', 'tells easymode where AreTomo3 is, then easiermode setup')}


def machine(environ=None):
    """(site, gpu text, note or '') for this machine. No GPU is fine: the install does not need one."""
    environ = os.environ if environ is None else environ
    site = 'hpc' if shutil.which('sbatch', path=environ.get('PATH')) else 'workstation'
    gpu = ''
    if shutil.which('nvidia-smi', path=environ.get('PATH')):
        try:
            out = subprocess.run(['nvidia-smi', '-L'], capture_output=True, text=True, timeout=20).stdout
            n = len([l for l in out.splitlines() if l.startswith('GPU ')])
            gpu = '%d GPU%s' % (n, 's' if n > 1 else '') if n else ''
        except (OSError, subprocess.SubprocessError):
            pass
    note = ''
    if sys.platform == 'darwin':
        return site, 'no NVIDIA GPU', ('A Mac: only the viewer can be installed here (to look at maps and tomograms); '
                                       'making tomograms needs Linux and an NVIDIA GPU.')
    if not gpu:
        note = ('No GPU on this machine: fine for installing (the GPU builds are installed anyway). The machines '
                'that later RUN the tools need an NVIDIA GPU with driver 570 or newer.')
    return site, gpu or 'no GPU', note


def command(folder, no_ma=False, apply=False, conda_base=None, site=None, tools=None, viewer=False):
    """argv of scripts/easy_install.sh for these settings (tools: a finished tool install to use instead;
    viewer: only the easiermode env, no tools, to look at maps and tomograms)."""
    a = ['bash', os.path.join(REPO, 'scripts', 'easy_install.sh')]
    if apply:
        a.append('--apply')
    if viewer:
        a.append('--viewer-only')
    a += ['--folder', os.path.abspath(os.path.expanduser(folder or REPO))]
    if site:
        a += ['--site', site]
    if tools:
        a += ['--tools', tools]
    if no_ma:
        a.append('--no-missalignment')
    if conda_base:
        a += ['--conda', os.path.join(conda_base, 'etc', 'profile.d', 'conda.sh')]
    return a


def failure_reason(text):
    """The most useful line of a log that failed: the last STOP line (the scripts name the cause there), else the
    FIRST ERROR line (later ones are often only its effect, e.g. "segment is not started"), else the last non-empty
    line (e.g. the last line of a Python traceback). '' for an empty log."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    stop = [ln for ln in lines if ln.startswith('STOP')]
    if stop:
        return stop[-1]
    err = [ln for ln in lines if ln.startswith('ERROR')]
    if err:
        return err[0]
    return lines[-1] if lines else ''


def fmt_elapsed(sec):
    """'3 s', '4 min 05 s', '1 h 02 min'."""
    sec = int(sec)
    if sec < 60:
        return '%d s' % sec
    if sec < 3600:
        return '%d min %02d s' % (sec // 60, sec % 60)
    return '%d h %02d min' % (sec // 3600, sec % 3600 // 60)


def log_path(home=None, now=None):
    """Where the output of an install is kept: ~/.easiermode/install_logs/install_<date>_<time>.log"""
    d = os.path.join(home or os.path.expanduser('~'), '.easiermode', 'install_logs')
    return os.path.join(d, 'install_%s.log' % time.strftime('%Y%m%d_%H%M%S', time.localtime(now)))


def step_of(line, current):
    """The step a line of easy_install.sh output starts (or current)."""
    for mark, step in MARKS:
        if line.startswith(mark):
            return step
    return current


OWN_WHEEL = ('Text', 'Treeview', 'Listbox', 'Canvas', 'TCombobox', 'Scrollbar', 'TScrollbar')


def scroll_page(root, nb, tk, ttk, title, bg, padx, pady):
    """A notebook tab whose content scrolls with a scroll bar on the right when the window is smaller than the
    content (it fills the tab, as before, when there is room). Returns the content frame. The mouse wheel scrolls
    the page, except over a box that scrolls by itself (text, lists, the tomogram grid)."""
    page = tk.Frame(nb, bg=bg)
    nb.add(page, text=title)
    canvas = tk.Canvas(page, bg=bg, highlightthickness=0)
    sb = ttk.Scrollbar(page, orient='vertical', command=canvas.yview)
    canvas.configure(yscrollcommand=sb.set)
    sb.pack(side='right', fill='y')
    canvas.pack(side='left', fill='both', expand=True)
    inner = tk.Frame(canvas, bg=bg)
    win = canvas.create_window((0, 0), window=inner, anchor='nw')

    def fit(e=None):
        w, h = canvas.winfo_width(), canvas.winfo_height()
        need = inner.winfo_reqheight()
        canvas.itemconfigure(win, width=w, height=max(h, need))
        canvas.configure(scrollregion=(0, 0, w, max(h, need)))
    canvas.bind('<Configure>', fit)
    inner.bind('<Configure>', lambda e: canvas.after_idle(fit))
    page._scroll_canvas = canvas
    page._scroll_fit = fit
    if not getattr(root, '_page_wheel', False):
        root._page_wheel = True

        def wheel(e):
            try:
                w = e.widget if not isinstance(e.widget, str) else root.nametowidget(e.widget)
                cur = root.nametowidget(nb.select())
            except Exception:
                return
            c = getattr(cur, '_scroll_canvas', None)
            if c is None or c.yview() == (0.0, 1.0):
                return
            x = w
            while x is not None and x is not cur:                  # a box that scrolls by itself: leave it
                if x is not c and x.winfo_class() in OWN_WHEEL and not getattr(x, '_wheel_scrolls_page', False):
                    return
                x = getattr(x, 'master', None)
            if x is None:                                         # not on this tab (a dialog, another window)
                return
            c.yview_scroll(-1 if (getattr(e, 'num', 0) == 4 or getattr(e, 'delta', 0) > 0) else 1, 'units')
        for ev in ('<Button-4>', '<Button-5>', '<MouseWheel>'):
            root.bind_all(ev, wheel, add='+')
    body = tk.Frame(inner, bg=bg)
    body.pack(fill='both', expand=True, padx=padx, pady=pady)
    return body


def refit(widget):
    """Tell the scrolling page that holds widget that its content changed height (a card grew, shrank or folded):
    the page's own size does not change then, so it would not notice by itself."""
    w = widget
    while w is not None:
        f = getattr(w, '_scroll_fit', None)
        if f:
            w.after_idle(f)
            return
        w = getattr(w, 'master', None)


def text_box(tk, ttk, parent, height, font):
    """The dark output box with its own scroll bar."""
    f = tk.Frame(parent, bg='#F7F9FC', highlightthickness=1, highlightbackground='#E3E8F0')
    f.pack(fill='both', expand=True)
    t = tk.Text(f, height=height, wrap='word', font=font, bg='#F7F9FC', fg='#33415C',
                insertbackground='#33415C', relief='flat', padx=12, pady=8, highlightthickness=0)
    sb = ttk.Scrollbar(f, orient='vertical', command=t.yview)
    t.configure(yscrollcommand=sb.set)
    sb.pack(side='right', fill='y')
    t.pack(side='left', fill='both', expand=True)
    return t


def build(root, nb, tk, ttk, messagebox, filedialog):
    """Add the Tools tab to the notebook nb. Returns (stop, busy) for closing the window."""
    body = scroll_page(root, nb, tk, ttk, 'Tools', '#F3F6FB', 40, 4)
    import tkinter.font as tkfont
    fam = tkfont.nametofont('TkDefaultFont').actual('family')     # a tuple ('TkDefaultFont', 10) is no font
    mono = tkfont.nametofont('TkFixedFont').actual('family')
    FONT = (fam, 11)
    BOLD = (fam, 11, 'bold')
    SMALL = (fam, 10)

    def card(title, expand=False):
        c = tk.Frame(body, bg='white', highlightthickness=1, highlightbackground='#E3E8F0')
        c.pack(fill='both' if expand else 'x', expand=expand, pady=6)
        top = tk.Frame(c, bg='white')
        top.pack(fill='x', padx=20, pady=(12, 4))
        inner = tk.Frame(c, bg='white')
        how = dict(fill='both', expand=expand, padx=20, pady=(0, 12))
        inner.pack(**how)
        try:
            from easiermode import theme
            theme.fold(tk, c, top, inner, how, expand, fam, title)    # click the title: fold / unfold
        except ImportError:
            tk.Label(top, text=title, font=(fam, 14, 'bold'), fg='#1F2A44', bg='white').pack(side='left')
        return top, inner

    # -- card 0: the tools in use now (moved to the bottom of the tab at the end of build) --
    _, c0 = card('Tools in use now')
    inuse = tk.StringVar(value='')
    inuse_v = tk.StringVar(value='')
    tk.Label(c0, textvariable=inuse, font=BOLD, bg='white', anchor='w').pack(fill='x')
    tbl = tk.Frame(c0, bg='white')
    tbl.pack(fill='x', pady=(4, 0))
    tk.Label(c0, textvariable=inuse_v, font=SMALL, fg='#6B7A90', bg='white', anchor='w', justify='left',
             wraplength=900).pack(fill='x', pady=(4, 0))
    tool_btns = []

    def show_inuse():
        t = settings_tools()
        inuse.set(t if t else 'none yet: press "Install everything (automatic)" below')
        for w in tbl.winfo_children():
            w.destroy()
        del tool_btns[:]
        rows = tool_rows(t) if t else []
        if not rows:
            inuse_v.set('')
            return
        mine = can_write(t)
        for j, h in enumerate(('tool', 'installed', 'tested with easiermode', '')):
            tk.Label(tbl, text=h, font=SMALL, fg='#6B7A90', bg='white', anchor='w').grid(row=0, column=j,
                                                                                       sticky='w', padx=(0, 24))
        for i, (n, have, want, act) in enumerate(rows, 1):
            tk.Label(tbl, text=n, font=BOLD, bg='white').grid(row=i, column=0, sticky='w', padx=(0, 24))
            tk.Label(tbl, text=have or 'not installed', font=FONT, bg='white',
                     fg='#1F2A44' if have else '#D64545').grid(row=i, column=1, sticky='w', padx=(0, 24))
            tk.Label(tbl, text=want or '?', font=FONT, bg='white').grid(row=i, column=2, sticky='w', padx=(0, 24))
            if act == 'ok':
                tk.Label(tbl, text='up to date', font=SMALL, bg='#e3f5e8', fg='#2E9E62', padx=6).grid(
                    row=i, column=3, sticky='w')
            elif not mine:
                tk.Label(tbl, text='read-only: ask who installed it', font=SMALL, fg='#6B7A90', bg='white').grid(
                    row=i, column=3, sticky='w')
            else:
                b = ttk.Button(tbl, text=('Install %s' if act == 'install' else 'Update to %s') % want,
                               command=lambda n=n, h=have, w=want: tool_job(t, n, h, w))
                b.grid(row=i, column=3, sticky='w', pady=1)
                tool_btns.append(b)
                tk.Label(tbl, text=TOOL_COST.get(n, ''), font=SMALL, fg='#6B7A90', bg='white').grid(
                    row=i, column=4, sticky='w', padx=(8, 0))
        inuse_v.set('Update / Install changes only that tool, to the version easiermode was tested with (the old '
                    'one is kept as <its folder>.bak_<date>).'
                    if mine else 'This install is read-only for you (a shared install): only the person who made '
                    'it can update its tools.')

    # -- card 1: install / connect --
    _, c1 = card('Install or connect')
    tk.Label(c1, text='First time? Just press "Install everything (automatic)" below: it checks, asks once, then '
                      'installs and connects everything. Only want to LOOK at maps and tomograms (no tools)? Press '
                      '"Viewer only". The folder: a new (empty) one gets easiermode and all '
                      'tools (30-60 min, about 40 GB, internet; no GPU needed); your lab\'s easiermode folder is '
                      'only connected (about 3 min). Finished steps are skipped; keep this window open until Done.',
             font=FONT, bg='white', justify='left', wraplength=860).grid(row=0, column=0, columnspan=3, sticky='w',
                                                                         pady=(0, 8))
    c1.columnconfigure(1, weight=1)
    folder = tk.StringVar(value=default_folder())
    no_ma = tk.BooleanVar(value=False)
    tk.Label(c1, text='easiermode folder', font=BOLD, bg='white').grid(row=2, column=0, sticky='w', padx=(0, 10))
    ttk.Entry(c1, textvariable=folder).grid(row=2, column=1, sticky='we', pady=2)

    def browse():
        d = filedialog.askdirectory(initialdir=os.path.dirname(folder.get().rstrip('/')) or REPO)
        if d:
            folder.set(d)
    ttk.Button(c1, text='Browse...', command=browse).grid(row=2, column=2, padx=(6, 0))
    hint = tk.StringVar(value='')
    tk.Label(c1, textvariable=hint, font=SMALL, fg='#6B7A90', bg='white', justify='left', wraplength=760).grid(
        row=3, column=1, columnspan=2, sticky='w')
    tk.Checkbutton(c1, text='without MissAlignment (11 GB less; only for a new install)', variable=no_ma,
                   font=SMALL, bg='white', activebackground='white', highlightthickness=0).grid(
        row=4, column=1, sticky='w')
    note = tk.StringVar(value='')
    tk.Label(c1, textvariable=note, font=SMALL, fg='#6B7A90', bg='white', justify='left', wraplength=860).grid(
        row=5, column=0, columnspan=3, sticky='w', pady=(4, 0))

    # -- card 2: steps, buttons --
    top2, c2 = card('Steps')
    pct = tk.StringVar(value='0 %')
    tk.Label(top2, textvariable=pct, font=BOLD, fg='#4C7DF0', bg='white').pack(side='right')
    elapsed = tk.StringVar(value='')
    tk.Label(top2, textvariable=elapsed, font=SMALL, fg='#6B7A90', bg='white').pack(side='right', padx=(0, 10))
    pbar = ttk.Progressbar(top2, maximum=100, length=200)
    pbar.pack(side='right', padx=8)
    badges, details = {}, {}
    c2.columnconfigure(0, weight=1, uniform='step')
    c2.columnconfigure(1, weight=1, uniform='step')
    for i, (key, title, cost) in enumerate(STEPS):          # 2 x 2: 1 2 / 3 4
        cell = tk.Frame(c2, bg='white', highlightthickness=1, highlightbackground='#E3E8F0')
        cell.grid(row=i // 2, column=i % 2, sticky='nsew', padx=(0 if i % 2 == 0 else 6, 0), pady=3)
        cell.columnconfigure(0, weight=1)
        tk.Label(cell, text='%d. %s' % (i + 1, title), font=BOLD, bg='white', anchor='w').grid(
            row=0, column=0, sticky='w', padx=8, pady=(4, 0))
        badges[key] = tk.Label(cell, text='', font=SMALL, width=10, padx=6, pady=1)
        badges[key].grid(row=0, column=1, sticky='e', padx=6, pady=(4, 0))
        tk.Label(cell, text=cost, font=SMALL, fg='#6B7A90', bg='white', anchor='w').grid(
            row=1, column=0, columnspan=2, sticky='w', padx=8)
        details[key] = tk.StringVar(value='')
        tk.Label(cell, textvariable=details[key], font=SMALL, fg='#6B7A90', bg='white', anchor='w').grid(
            row=2, column=0, columnspan=2, sticky='w', padx=8, pady=(0, 4))
    bar = tk.Frame(c2, bg='white')
    bar.grid(row=2, column=0, columnspan=2, sticky='w', pady=(8, 0))
    status = tk.StringVar(value='')

    # -- card 3: log --
    top3, c3 = card('Install log', expand=True)
    out = text_box(tk, ttk, c3, 4, (mono, 10))
    run = {'proc': None, 'checked': None, 'state': {}, 'log': None, 'log_path': None, 't0': None}

    def say(text):
        out.insert('end', text)
        out.see('end')
        if run['log']:
            try:
                run['log'].write(text)
                run['log'].flush()
            except OSError:
                run['log'] = None

    def open_log():
        """Keep what a real install prints in ~/.easiermode/install_logs/ (to send to whoever helps)."""
        close_log()
        p = log_path()
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            run['log'], run['log_path'] = open(p, 'w'), p
        except OSError:
            run['log'] = None

    def close_log():
        if run['log']:
            try:
                run['log'].close()
            except OSError:
                pass
        run['log'] = None

    def tick():
        if run['t0'] is not None:
            elapsed.set('running for ' + fmt_elapsed(time.time() - run['t0']))
            root.after(1000, tick)

    def begin_timer():
        if run['t0'] is None:
            run['t0'] = time.time()
            tick()

    def end_timer():
        if run['t0'] is not None:
            elapsed.set('took ' + fmt_elapsed(time.time() - run['t0']))
            run['t0'] = None

    def kept():
        if not run['log_path']:
            return ''
        home = os.path.expanduser('~')
        p = '~' + run['log_path'][len(home):] if run['log_path'].startswith(home + os.sep) else run['log_path']
        return ' The log is kept in %s.' % p

    def copy_log():
        if not out.get('1.0', 'end').strip():
            status.set('The log is empty.')
            return
        root.clipboard_clear()
        root.clipboard_append(out.get('1.0', 'end').strip())
        status.set('The log is copied: paste it in a message to whoever helps.' + kept())
    ttk.Button(top3, text='Copy log', command=copy_log).pack(side='right')

    def mark(step, st, detail=None):
        run['state'][step] = st
        bg, fg = BADGE.get(st, BADGE['pending'])
        badges[step].config(text=st, bg=bg, fg=fg)
        if detail is not None:
            details[step].set(detail if len(detail) < 72 else detail[:69] + '...')
        done = sum(1 for k, _, _ in STEPS if run['state'].get(k) == 'done') + \
            0.5 * sum(1 for k, _, _ in STEPS if run['state'].get(k) == 'running')
        pbar['value'] = 100.0 * done / len(STEPS)
        pct.set('%d %%' % round(pbar['value']))

    def show_state(*a):
        s = state(folder.get().strip())
        for key, _, _ in STEPS:
            mark(key, *s[key])
        if s['conda'][0] != 'done':             # this window runs on conda's Python, so this is rare
            note.set(s['conda'][1])
        f = os.path.abspath(os.path.expanduser(folder.get().strip() or REPO))
        other = other_tools(f)
        if other:
            hint.set('tools: your settings use %s, so it is kept (Check/Install only re-connect). To install new '
                     'tools instead, give a new (empty) folder.' % other)
        else:
            hint.set('tools: %s  (about 35 GB; on the HPC: storage the compute nodes can see). A new folder: '
                     'easiermode is cloned into it.' % os.path.join(f, 'tools'))
        return s

    def settings():
        return (folder.get().strip(), bool(no_ma.get()), bool(run.get('viewer')))

    def start(apply):
        s = show_state()
        out.delete('1.0', 'end')
        bad = [s[k][1] for k in ('conda', 'get') if s[k][0] in ('missing', 'problem')]   # conda: shown only if missing
        if bad:
            say('\n'.join(bad) + '\n')
            status.set('Fix this first: ' + bad[0])
            return False
        argv = command(folder.get().strip(), no_ma.get(), apply, find_conda(),
                       tools=None if run.get('viewer') else other_tools(folder.get().strip()),
                       viewer=bool(run.get('viewer')))
        if apply:
            open_log()
        say('$ %s\n' % ' '.join(argv))
        begin_timer()
        set_busy(True)
        status.set('Installing ... (keep this window open)' if apply else 'Checking ...')

        def job():
            env = dict(os.environ, PYTHONNOUSERSITE='1', PYTHONIOENCODING='utf-8')
            env.pop('PYTHONPATH', None)
            try:
                pr = subprocess.Popen(argv, cwd=REPO, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True, bufsize=1, env=env,
                                      encoding='utf-8', errors='replace', start_new_session=True)   # its own group: Stop ends conda/pip too
            except OSError as e:
                root.after(0, finish, apply, 1, 'ERROR: %s\n' % e, None)
                return
            run['proc'] = pr
            text, step = '', None
            for line in pr.stdout:
                text += line
                new = step_of(line, step) if apply else step
                if new != step:
                    if step:
                        root.after(0, mark, step, 'done')
                    root.after(0, mark, new, 'running')
                    root.after(0, status.set, 'Running: %s' % new)
                    step = new
                root.after(0, say, line)
            code = pr.wait()
            run['proc'] = None
            root.after(0, finish, apply, code, text, step)
        threading.Thread(target=job, daemon=True).start()
        return True

    def tool_job(tools, name, have, want):
        """Install or update one tool: install_tools.sh --only <name>, a check first, then the real run."""
        if run['proc']:
            return
        what = ('Update %s %s -> %s' % (name, have, want)) if have else ('Install %s %s' % (name, want))
        if not messagebox.askokcancel(what + '?', '%s in\n%s\n\n%s, internet. %s\nRun no jobs that use %s until '
                                      'it says Done. Keep this window open.' % (
                                          what, tools, TOOL_COST.get(name, ''),
                                          'The old one is kept as %s.bak_<date> and put back if it fails.' % name
                                          if have else '', name)):
            return
        out.delete('1.0', 'end')
        open_log()
        begin_timer()
        set_busy(True)
        status.set('%s: checking ...' % what)
        env = dict(os.environ, PYTHONNOUSERSITE='1', PYTHONIOENCODING='utf-8')
        env.pop('PYTHONPATH', None)
        if machine()[1] == 'no GPU':
            env.setdefault('CONDA_OVERRIDE_CUDA', '12.9')     # as easy_install.sh: no GPU needed to install

        def job():
            code, text = 1, ''
            for apply in (False, True):
                argv = tool_command(tools, name, apply, find_conda())
                root.after(0, say, '$ %s\n' % ' '.join(argv))
                if apply:
                    root.after(0, status.set, '%s: running ... (keep this window open)' % what)
                try:
                    pr = subprocess.Popen(argv, cwd=REPO, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                          stderr=subprocess.STDOUT, text=True, bufsize=1, env=env,
                                          encoding='utf-8', errors='replace', start_new_session=True)
                except OSError as e:
                    text += 'ERROR: %s\n' % e
                    root.after(0, say, 'ERROR: %s\n' % e)
                    break
                run['proc'] = pr
                for line in pr.stdout:
                    text += line
                    root.after(0, say, line)
                code = pr.wait()
                run['proc'] = None
                if code:
                    break
            root.after(0, tool_done, what, apply, code, text)
        threading.Thread(target=job, daemon=True).start()

    def tool_done(what, apply, code, text=''):
        end_timer()
        close_log()
        set_busy(False)
        show_inuse()
        show_state()
        if code == 0:
            status.set('Done: %s.' % what)
        elif not apply:
            why = failure_reason(text)
            status.set('%s: the check found a problem%s. Nothing was changed.' % (what, ': ' + why if why else
                                                                                  ' (see the log)'))
        else:
            why = failure_reason(text)
            status.set('%s stopped (exit %d)%s. The old version is back.%s' % (what, code, ': ' + why if why else '',
                                                                             kept()))

    def finish(apply, code, text, step):
        if run.pop('auto', False) and not apply and code == 0 and 'RESULT: dry-run' in text:
            run['checked'] = settings()
            end_timer()
            set_busy(False)
            root.after(100, install)            # the automatic button: the check passed, so install now
            return
        end_timer()
        if apply:
            close_log()
            if code == 0 and run.get('viewer'):
                show_state()
                status.set('Done: the viewer is installed. "Open the viewer", or in a terminal: conda activate '
                           'easiermode, then easiermode view <working folder or map folder>. To make tomograms '
                           'later: "Install everything (automatic)".')
            elif code == 0:
                auto_btn.config(text='Install everything (automatic)')
                show_state()
                show_inuse()
                status.set('Done. Next: "Open the full easiermode window", or in a terminal: conda activate '
                           'easiermode, then easiermode gui')
            else:
                if step:
                    mark(step, 'FAILED')
                why = failure_reason(text)
                auto_btn.config(text='Retry install')
                status.set('Stopped (exit %d)%s. Fix the cause, then press "Retry install": finished steps are '
                           'skipped. "Copy log" copies the log for whoever helps.%s' % (
                               code, ': ' + why if why else '', kept()))
            run['checked'] = None
        elif code == 0 and 'RESULT: dry-run' in text:
            run['checked'] = settings()
            status.set('Check passed: the plan is in the log. "Install" does it.')
        else:
            run['checked'] = None
            why = failure_reason(text)
            status.set('The check found a problem%s. Nothing was changed.' % (': ' + why if why else
                                                                               ' (see the log)'))
        set_busy(False)

    def install():
        if run['checked'] != settings():
            status.set('The settings changed since the check: press "Check" first.')
            set_busy(False)
            return
        s = show_state()
        if run.get('viewer'):
            if not messagebox.askokcancel('Install the viewer?', 'This makes only the easiermode conda environment '
                                          '(about 1 GB, 3 min, internet), no tools: enough to LOOK at SerialEM '
                                          'maps and tomograms (easiermode view), not to make tomograms.\n\nKeep '
                                          'this window open until it says Done.'):
                status.set('Not installed (cancelled). Nothing was changed.')
                return
            start(True)
            return
        todo = [title for key, title, _ in STEPS if s[key][0] != 'done']
        if not messagebox.askokcancel('Install?', 'This does:\n\n  %s\n\n%s\n\nKeep this window open until it says '
                                      'Done (closing it stops the install; run it again to continue).' % (
                                          '\n  '.join(todo) or 'nothing (all done)',
                                          'The tools take 30-60 min and about 35 GB.' if s['tools'][0] != 'done'
                                          else 'About 3 minutes.')):
            status.set('Not installed (cancelled). Nothing was changed.')
            return
        start(True)

    def stop():
        pr = run['proc']
        if pr and pr.poll() is None and messagebox.askokcancel('Stop?', 'Stop the install? Finished steps are '
                                                               'kept; run it again later to continue.'):
            os.killpg(pr.pid, signal.SIGTERM)

    def open_full(what='gui'):
        exe = os.path.join(env_path(find_conda()) or '', 'bin', 'easiermode')
        if not os.path.isfile(exe):
            status.set('easiermode is not installed yet.')
            return
        subprocess.Popen([exe, what], cwd=os.path.expanduser('~'), start_new_session=True)

    def set_busy(b):
        auto_btn.config(state='disabled' if b else 'normal')
        chk_btn.config(state='disabled' if b else 'normal')
        inst_btn.config(state='normal' if (run['checked'] and not b) else 'disabled')
        stop_btn.config(state='normal' if b else 'disabled')
        open_btn.config(state='normal' if (env_path(find_conda()) and not b) else 'disabled')
        view_btn.config(state='normal' if (env_path(find_conda()) and not b) else 'disabled')
        viewer_btn.config(state='disabled' if b else 'normal')
        for tb in tool_btns:
            tb.config(state='disabled' if b else 'normal')

    def automatic():
        """One button for a first-time user: Check, then (if it passed) the confirm dialog and Install."""
        s = show_state()
        if all(s[k][0] == 'done' for k, _, _ in STEPS):
            status.set('Everything is installed and connected already. To update one tool: "Tools in use now" above.')
            return
        if sys.platform == 'darwin':            # a Mac: the viewer is all that can be installed
            return viewer_only()
        run['viewer'] = False
        run['auto'] = True
        if not start(False):                    # stopped before it began (e.g. no conda)
            run.pop('auto', None)

    def viewer_only():
        """Only the easiermode env, no tools: check, then confirm and install (as the automatic button)."""
        run['viewer'] = True
        run['auto'] = True
        if not start(False):
            run.pop('auto', None)

    ttk.Style().configure('Big.TButton', font=BOLD, padding=(12, 6))
    auto_btn = ttk.Button(bar, text='Install everything (automatic)', style='Big.TButton', command=automatic)
    auto_btn.pack(side='left', padx=(0, 12))
    viewer_btn = ttk.Button(bar, text='Viewer only (1 GB, 3 min)', command=viewer_only)
    viewer_btn.pack(side='left', padx=(0, 12))
    bar = tk.Frame(c2, bg='white')                       # the other buttons on a second row
    bar.grid(row=3, column=0, columnspan=2, sticky='w', pady=(6, 0))
    chk_btn = ttk.Button(bar, text='Check (changes nothing)', command=lambda: (run.update(viewer=sys.platform == 'darwin'),
                                                                             start(False)))
    chk_btn.pack(side='left')                            # (status line below: row 4)
    inst_btn = ttk.Button(bar, text='Install', command=install)
    inst_btn.pack(side='left', padx=6)
    stop_btn = ttk.Button(bar, text='Stop', command=stop)
    stop_btn.pack(side='left')
    open_btn = ttk.Button(bar, text='Open the full easiermode window', command=open_full)
    open_btn.pack(side='left', padx=6)
    view_btn = ttk.Button(bar, text='Open the viewer', command=lambda: open_full('view'))
    view_btn.pack(side='left')
    tk.Label(c2, textvariable=status, font=FONT, fg='#4C7DF0', bg='white', justify='left', wraplength=960).grid(
        row=4, column=0, columnspan=2, sticky='w', pady=(6, 0))

    def describe(*a):
        st = show_state()
        if st['conda'][0] == 'done':
            n = machine()[2]
            note.set(n if st['tools'][0] != 'done' else '')
    folder.trace_add('write', describe)
    show_inuse()
    show_state()
    set_busy(False)
    root.after(200, describe)

    c0.master.pack_forget()                     # "Tools in use now" goes to the bottom of the tab
    c0.master.pack(fill='x', pady=4)

    def stop_on_close():
        pr = run['proc']
        if pr and pr.poll() is None:
            os.killpg(pr.pid, signal.SIGTERM)
    return stop_on_close, lambda: bool(run['proc'] and run['proc'].poll() is None)


def main():
    """The Tools tab alone, in its own window (also before easiermode is installed)."""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError as e:
        print('ERROR: this Python has no Tkinter (%s). Use the Python of your conda base: '
              '<conda>/bin/python %s' % (e, os.path.abspath(__file__)))
        return 1
    if not os.environ.get('DISPLAY') and sys.platform.startswith('linux'):
        print('ERROR: no display. Open this in a desktop session (on the HPC: an Open OnDemand interactive '
              'desktop), or use the terminal: bash %s/scripts/easy_install.sh' % REPO)
        return 1
    root = tk.Tk()
    root.title('easiermode tools')
    root.geometry('1100x1000')
    try:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from easiermode import theme              # also before easiermode is installed (plain conda Python)
        fam = theme.apply(root, tk, ttk)
    except Exception:
        theme = None
    nb = ttk.Notebook(root)
    nb.pack(fill='both', expand=True, padx=10, pady=(4, 10))
    if theme:
        theme.tab_bar(root, nb, tk, fam, 'easiermode', 'install and update the tools')
    stop, busy = build(root, nb, tk, ttk, messagebox, filedialog)

    def on_close():
        if busy() and not messagebox.askokcancel('Quit?', 'The install is still running. Quit and stop it?'):
            return
        stop()
        root.destroy()
    root.protocol('WM_DELETE_WINDOW', on_close)
    root.mainloop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
