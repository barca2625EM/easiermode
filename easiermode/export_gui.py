# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Export tab of easiermode gui (and easiermode view): take tomograms out of easiermode to show them.

- Movies and pictures (export.py, the same as `easiermode export`): one MP4 / MOV / GIF / PNG / TIFF per tomogram
  of a version, optionally beside another version; the plan first (how many, about how many MB), then made in the
  background with a progress line; Stop ends after the current one. Writes only into a sub-folder
  <version>_<format> of the folder you choose (default <work>/export/); the tomograms are only read.
- Copy for viewing (copyview.py): the window of the Projects tab, for the project shown here.
"""

import os
import threading

from . import export
from . import projects
from . import tomoview as tv


def build(root, nb, tk, ttk, filedialog, messagebox, page, card, FAM, current):
    """Add the tab. current(): the working folder of the project open elsewhere (Tomograms tab or Project tab).
    Returns on_show()."""
    body = page('Export')
    SMALL = (FAM, 10)
    GRAY, BLUE = '#6B7A90', '#4C7DF0'
    st = {'work': '', 'busy': False, 'stop': False, 'plan': None}

    # -- card: project --
    _, c0 = card(body, 'Project')
    c0.columnconfigure(1, weight=1)
    wvar = tk.StringVar(value='')
    ttk.Label(c0, text='Working folder').grid(row=0, column=0, sticky='w', padx=(0, 10))
    wbox = ttk.Combobox(c0, textvariable=wvar)
    wbox.grid(row=0, column=1, sticky='we')

    def browse():
        d = filedialog.askdirectory(initialdir=wvar.get() or os.path.expanduser('~'))
        if d:
            wvar.set(d)
            load()
    ttk.Button(c0, text='Browse...', command=browse).grid(row=0, column=2, padx=(6, 0))
    ttk.Button(c0, text='Open', command=lambda: load()).grid(row=0, column=3, padx=(6, 0))
    wbox.bind('<<ComboboxSelected>>', lambda e: load())
    wbox.bind('<Return>', lambda e: load())
    msg = tk.StringVar(value='')
    tk.Label(c0, textvariable=msg, font=SMALL, fg=GRAY, bg=c0['bg'] if 'bg' in c0.keys() else 'white',
             justify='left').grid(row=1, column=0, columnspan=4, sticky='w', pady=(6, 0))

    # -- card: movies and pictures --
    _, c1 = card(body, 'Movies and pictures of the tomograms (to show them without a viewer)')
    c1.columnconfigure(1, weight=1)
    bg = c1['bg'] if 'bg' in c1.keys() else 'white'
    tk.Label(c1, text='One file per tomogram, through Z (each frame the mean of 5 slices). MP4 opens on a Mac, '
                      'Windows, PowerPoint, Keynote, browsers and chats and is about 3x smaller than a GIF. Each '
                      'tomogram is read whole once: on a network share this is slow, so run it where the data are.',
             font=SMALL, fg=GRAY, bg=bg, justify='left', wraplength=900).grid(row=0, column=0, columnspan=4,
                                                                             sticky='w', pady=(0, 8))
    v = {'version': tk.StringVar(value=''), 'compare': tk.StringVar(value='(none)'),
         'format': tk.StringVar(value='mp4'), 'slices': tk.StringVar(value='all'), 'every': tk.StringVar(value='4'),
         'quality': tk.StringVar(value='standard'), 'ms': tk.StringVar(value='80'), 'to': tk.StringVar(value='')}
    allv, redo = tk.BooleanVar(value=False), tk.BooleanVar(value=False)
    ttk.Label(c1, text='Tomograms').grid(row=1, column=0, sticky='w')
    vbox = ttk.Combobox(c1, textvariable=v['version'], state='readonly', width=34)
    vbox.grid(row=1, column=1, sticky='w', pady=2)
    ttk.Label(c1, text='Beside them').grid(row=2, column=0, sticky='w')
    cbox = ttk.Combobox(c1, textvariable=v['compare'], state='readonly', width=34)
    cbox.grid(row=2, column=1, sticky='w', pady=2)
    ttk.Label(c1, text='Format').grid(row=3, column=0, sticky='w')
    fr = ttk.Frame(c1)
    fr.grid(row=3, column=1, columnspan=3, sticky='w', pady=2)
    for fmt in export.FORMATS:
        ttk.Radiobutton(fr, text=fmt.upper(), value=fmt, variable=v['format']).pack(side='left', padx=(0, 10))
    fmt_say = tk.StringVar(value='')
    tk.Label(fr, textvariable=fmt_say, font=SMALL, fg=GRAY, bg=bg).pack(side='left', padx=(6, 0))
    nums = ttk.Frame(c1)
    nums.grid(row=5, column=1, columnspan=3, sticky='w', pady=2)
    for k, lab in (('slices', 'slices around the middle (all = the whole tomogram)'), ('every', 'every n-th'),
                   ('ms', 'ms per frame')):
        ttk.Entry(nums, textvariable=v[k], width=6).pack(side='left')
        ttk.Label(nums, text=lab).pack(side='left', padx=(4, 14))
    ttk.Label(c1, text='Frames').grid(row=5, column=0, sticky='w')
    ttk.Label(c1, text='Quality').grid(row=4, column=0, sticky='w')
    qf = ttk.Frame(c1)
    qf.grid(row=4, column=1, columnspan=3, sticky='w', pady=2)
    for q, lab in (('small', 'Small (400 px)'), ('standard', 'Standard (800 px)'),
                   ('full', 'Full size (sharpest, biggest)')):
        ttk.Radiobutton(qf, text=lab, value=q, variable=v['quality']).pack(side='left', padx=(0, 12))
    ttk.Label(c1, text='Save into').grid(row=6, column=0, sticky='w')
    tk.Label(c1, text='(a sub-folder per version and format)', font=SMALL, fg=GRAY, bg=bg).grid(row=6, column=3,
                                                                                            sticky='w', padx=(6, 0))
    ttk.Entry(c1, textvariable=v['to']).grid(row=6, column=1, sticky='we', pady=2)

    def pick():
        q = filedialog.askdirectory(title='Folder for the files', initialdir=v['to'].get() or st['work'] or
                                    os.path.expanduser('~'))
        if q:
            v['to'].set(q)
    ttk.Button(c1, text='Browse...', command=pick).grid(row=6, column=2, padx=(6, 0))
    ticks = ttk.Frame(c1)
    ticks.grid(row=7, column=1, columnspan=3, sticky='w', pady=(2, 0))
    ttk.Checkbutton(ticks, text='also the excluded ones (Tomograms tab)', variable=allv).pack(side='left')
    ttk.Checkbutton(ticks, text='make again the files that exist', variable=redo).pack(side='left', padx=(14, 0))
    info = tk.StringVar(value='Open a project.')
    tk.Label(c1, textvariable=info, fg=BLUE, bg=bg, justify='left', wraplength=900).grid(
        row=8, column=0, columnspan=4, sticky='w', pady=(10, 6))
    btns = ttk.Frame(c1)
    btns.grid(row=9, column=0, columnspan=4, sticky='w')

    def opts():
        o = {}
        for k, key, lo in (('slices', 'half', 0), ('every', 'step', 1), ('ms', 'ms', 20)):
            t = v[k].get().strip().lower()
            x = 0 if k == 'slices' and t == 'all' else int(float(t))
            if x < lo:
                raise ValueError('%s: at least %d' % (k, lo))
            o[key] = x // 2 if k == 'slices' else x
        o['quality'] = v['quality'].get()
        return o

    def replan(*a):
        fmt_say.set(export.WHAT.get(v['format'].get(), ''))
        if st['busy']:
            return
        st['plan'] = None
        go.config(state='disabled')
        if not st['work']:
            info.set('Open a project first.')
            return
        try:
            st['plan'] = export.plan(st['work'], v['format'].get(), v['version'].get() or None, v['compare'].get(),
                                     v['to'].get().strip() or None, allv.get(), redo.get(), opts())
            info.set('\n'.join(export.describe(st['plan'])))
            go.config(state='normal' if st['plan']['jobs'] else 'disabled')
        except Exception as e:
            info.set('ERROR: %s' % e)

    def make():
        p = st['plan']
        if st['busy'] or not p or not p['jobs']:
            return
        st.update(busy=True, stop=False)
        go.config(state='disabled')
        stop_btn.config(state='normal')
        info.set('Making %d files ... (the first one starts now)' % len(p['jobs']))

        def say(i, n, ts, text):
            root.after(0, info.set, 'Making ... %d of %d done. Last: %s' % (i, n, text))

        def job():
            try:
                made, failed, stopped = export.run(p, say, stop=lambda: st['stop'])
                m = '%s %d files in %s.' % ('STOPPED after' if stopped else 'Done:', made, p['to'])
                if failed:
                    m += ' %d FAILED: %s' % (len(failed), '; '.join('%s: %s' % x for x in failed[:3]))
            except Exception as e:
                m = 'ERROR: %s' % e
            root.after(0, finished, m)
        threading.Thread(target=job, daemon=True).start()

    def finished(m):
        st['busy'] = False
        stop_btn.config(state='disabled')
        replan()
        info.set(m + '\n' + info.get())

    def stop():
        st['stop'] = True
        info.set('Stopping after the current file ...')

    def open_folder():
        f = (st['plan'] or {}).get('to') or v['to'].get().strip()
        if not f or not os.path.isdir(f):
            info.set('Nothing made there yet: %s' % (f or '(no folder)'))
            return
        import subprocess
        import sys
        try:
            subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', f])
        except OSError as e:
            info.set('Could not open %s: %s' % (f, e))
    go = ttk.Button(btns, text='Make', command=make, style='Accent.TButton')
    go.pack(side='left')
    stop_btn = ttk.Button(btns, text='Stop', command=stop, state='disabled')
    stop_btn.pack(side='left', padx=6)
    ttk.Button(btns, text='Open the folder', command=open_folder).pack(side='left')
    for x in list(v.values()) + [allv, redo]:
        x.trace_add('write', replan)

    # -- card: copy for viewing --
    _, c2 = card(body, 'Copy for viewing (the tomograms onto this computer, for fast looking)')
    tk.Label(c2, text='Copies the tomograms, denoised versions, segmentations and report of this project to a '
                      'folder you choose (e.g. on a laptop); the original is only read; copying again copies only '
                      'what is new.', font=SMALL, fg=GRAY, bg=c2['bg'] if 'bg' in c2.keys() else 'white',
             justify='left', wraplength=900).pack(anchor='w', pady=(0, 6))
    csay = tk.StringVar(value='')

    def copy_it():
        if not st['work']:
            csay.set('Open a project first.')
            return
        from . import projects_gui
        csay.set('Copy for viewing: choose where (the window that opened).')
        projects_gui.copy_window(root, tk, ttk, filedialog, messagebox, st['work'],
                                 lambda target: (projects.add(target), csay.set('Copied to %s' % target)))
    row = ttk.Frame(c2)
    row.pack(anchor='w')
    ttk.Button(row, text='Copy for viewing...', command=copy_it).pack(side='left')
    tk.Label(row, textvariable=csay, font=SMALL, fg=BLUE, bg=c2['bg'] if 'bg' in c2.keys() else 'white').pack(
        side='left', padx=10)

    def load(*a):
        w = os.path.abspath(os.path.expanduser(wvar.get().strip())) if wvar.get().strip() else ''
        if not w or not os.path.isdir(w):
            st['work'] = ''
            msg.set('Give the working folder of a project (the one with easiermode.yaml).')
            replan()
            return
        st['work'] = w
        projects.add(w)
        wbox['values'] = projects.recent()
        labels = [lab for lab, _ in tv.sources(w)]
        vbox['values'] = labels
        cbox['values'] = ['(none)'] + labels
        if v['version'].get() not in labels:
            try:
                v['version'].set(export.pick_version(w))
            except ValueError:
                v['version'].set('')
        if v['compare'].get() not in cbox['values']:
            v['compare'].set('(none)')
        v['to'].set(os.path.join(w, 'export'))
        msg.set('%d versions: %s' % (len(labels), ', '.join(labels)) if labels else 'No tomograms in this folder yet.')
        replan()

    def on_show():
        wbox['values'] = projects.recent()
        w = (current() or '').strip()
        if w and w != st.get('followed'):
            st['followed'] = w
            wvar.set(w)
            load()
        elif not st['work'] and wbox['values']:
            wvar.set(wbox['values'][0])
            load()
    return on_show
