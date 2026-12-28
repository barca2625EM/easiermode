# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Projects tab of easiermode gui: the projects (working folders) you used before; double-click one to work on
it (the Project, Post, Maps and Tomograms tabs then all use it). Only reads the project folders; the list is
~/.easiermode/recent_projects.txt. Removing a project from the list deletes nothing."""

import os
import threading
import time

from . import copyview, foldersize, projects

COLS = (('name', 'Project', 200), ('last', 'Last run', 120), ('tomograms', 'Tomograms', 90),
        ('size', 'Size (measured)', 150), ('src', 'Raw data', 300), ('work', 'Working folder', 300))


def build(root, nb, tk, ttk, filedialog, messagebox, page, card, on_open, on_new):
    """Add the tab. on_open(work): open that project in the other tabs; on_new(): start a new project.
    Returns refresh() (call when the tab is shown)."""
    body = page('Projects')
    top, c = card(body, 'Your projects', expand=True)
    tk.Label(c, text='The projects you worked on, newest first. Double-click one (or "Open") to work on it: the '
                     'Project, Post, Maps and Tomograms tabs then all use it, and its raw data folder comes from '
                     'its easiermode.yaml. Older projects that are not in the list: "Add a project..." or "Look '
                     'for projects in a folder...". "Size..." measures how much space a project takes (only '
                     'when you click it; the last result stays in the list).', bg='white', fg='#3B4A5E', justify='left', wraplength=980
             ).pack(anchor='w', pady=(0, 8))
    bar = ttk.Frame(c)
    bar.pack(fill='x', pady=(0, 6))
    frame = ttk.Frame(c)
    frame.pack(fill='both', expand=True)
    tree = ttk.Treeview(frame, columns=[k for k, _, _ in COLS], show='headings', height=14, selectmode='browse')
    for k, title, w in COLS:
        tree.heading(k, text=title, anchor='w')
        tree.column(k, width=w, anchor='w', stretch=k in ('src', 'work'))
    sb = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.pack(side='left', fill='both', expand=True)
    sb.pack(side='left', fill='y')
    tree.tag_configure('gone', foreground='#A0A8B4')
    status = tk.StringVar(value='')
    tk.Label(c, textvariable=status, bg='white', fg='#4C7DF0', justify='left', wraplength=980).pack(
        anchor='w', pady=(6, 0))
    st = {'gen': 0, 'rows': {}}

    def chosen():
        sel = tree.selection()
        return sel[0] if sel else ''

    def refresh(*a):
        """Read the list, show it at once, then fill in each project's details in the background."""
        st['gen'] += 1
        gen = st['gen']
        works = projects.recent()
        st['sizes'] = {w: foldersize.saved(w) for w in works}
        keep = chosen()
        tree.delete(*tree.get_children())
        for w in works:
            tree.insert('', 'end', iid=w, values=(os.path.basename(w.rstrip('/')), '...', '',
                                                  foldersize.short(st['sizes'].get(w)), '', w))
        if keep in works:
            tree.selection_set(keep)
        if not works:
            status.set('No projects yet. Start one with "New project", or add the ones you made before with "Add a '
                       'project..." or "Look for projects in a folder...".')
            return
        status.set('Reading %d project folder%s ...' % (len(works), '' if len(works) == 1 else 's'))

        def job():
            for w in works:
                try:
                    r = projects.info(w)
                except Exception as e:                 # unreadable folder: say so in its row
                    r = {'work': w, 'name': os.path.basename(w.rstrip('/')), 'src': '', 'last': None,
                         'tomograms': None, 'state': 'cannot read: %s' % e}
                root.after(0, put, gen, r)
            root.after(0, done_reading, gen, works)
        threading.Thread(target=job, daemon=True).start()

    def put(gen, r):
        if gen != st['gen'] or not tree.exists(r['work']):
            return
        st['rows'][r['work']] = r
        if r['state']:
            vals = (r['name'], r['state'], '', foldersize.short(st['sizes'].get(r['work'])), r['src'], r['work'])
            tree.item(r['work'], values=vals, tags=('gone',))
        else:
            tree.item(r['work'], values=(r['name'], projects.when(r['last']), r['tomograms'],
                                         foldersize.short(st['sizes'].get(r['work'])), r['src'] or '?',
                                         r['work']), tags=())

    def done_reading(gen, works):
        if gen != st['gen']:
            return
        bad = [w for w in works if st['rows'].get(w, {}).get('state')]
        note, st['note'] = st.get('note', ''), ''
        status.set('%s%d project%s. Double-click one to open it.%s' % (
            note, len(works), '' if len(works) == 1 else 's',
            ' %d cannot be opened (grey: folder not found or no easiermode.yaml; on the HPC: is that storage '
            'mounted here?).' % len(bad) if bad else ''))

    def open_it(*a):
        w = chosen()
        if not w:
            status.set('Click a project first.')
            return
        if not projects.is_project(w):
            status.set('%s: %s. "Remove from the list" takes it away (deletes nothing).' % (
                w, 'folder not found' if not os.path.isdir(w) else 'no easiermode.yaml'))
            return
        status.set('Opening %s ...' % w)
        root.update_idletasks()
        try:
            projects.add(w)
            on_open(w)
        except Exception as e:
            status.set('Could not open %s: %s' % (w, e))
            return
        status.set('Opened %s (Project tab; Post, Maps and Tomograms use it too).' % w)

    def add_one():
        d = filedialog.askdirectory(title='The working folder of a project (with easiermode.yaml)',
                                    initialdir=os.path.expanduser('~'))
        if not d:
            status.set('Nothing added (no folder chosen).')
            return
        if projects.add(d):
            st['note'] = 'Added %s. ' % d
            refresh()
            tree.selection_set(os.path.abspath(d))
        else:
            status.set('%s has no easiermode.yaml: not a project folder. (Looking for several? "Look for '
                       'projects in a folder...")' % d)

    def look():
        d = filedialog.askdirectory(title='A folder that holds project folders', initialdir=os.path.expanduser('~'))
        if not d:
            status.set('Nothing looked at (no folder chosen).')
            return
        status.set('Looking in %s (and one level down) ...' % d)

        def job():
            found = projects.find(d)
            root.after(0, got, d, found)
        threading.Thread(target=job, daemon=True).start()

    def got(d, found):
        old = set(projects.recent())
        new = [p for p in found if p not in old]
        for p in reversed(new):
            projects.add(p)
        st['note'] = '%s: %d project%s found (in it and one level down), %d new in the list. ' % (
            d, len(found), '' if len(found) == 1 else 's', len(new))
        refresh()

    def remove():
        w = chosen()
        if not w:
            status.set('Click a project first.')
            return
        if not messagebox.askokcancel('Remove from the list?', 'Take this project out of the list?\n\n%s\n\nIts folder '
                                  'and files stay as they are (nothing is deleted).' % w):
            status.set('Not removed.')
            return
        projects.remove(w)
        st['note'] = 'Removed from the list (the folder is untouched): %s. ' % w
        refresh()

    def size_dialog():
        w = chosen()
        if not w:
            status.set('Click a project first, then "Size...".')
            return
        if not os.path.isdir(w):
            status.set('%s: folder not found (on the HPC: is that storage mounted here?).' % w)
            return
        status.set('Size of %s: see the window that opened.' % os.path.basename(w.rstrip('/')))

        def done(r):
            st.setdefault('sizes', {})[w] = r
            if tree.exists(w):
                tree.set(w, 'size', foldersize.short(r))
            status.set('Measured %s: %s.' % (os.path.basename(w.rstrip('/')), foldersize.gb(r['total'])))
        size_window(root, tk, ttk, w, done)

    ttk.Button(bar, text='Open', command=open_it, style='Accent.TButton').pack(side='left')
    ttk.Button(bar, text='New project', command=on_new).pack(side='left', padx=6)
    ttk.Button(bar, text='Add a project...', command=add_one).pack(side='left')
    ttk.Button(bar, text='Look for projects in a folder...', command=look).pack(side='left', padx=6)
    ttk.Button(bar, text='Remove from the list', command=remove).pack(side='left')
    ttk.Button(bar, text='Size...', command=size_dialog).pack(side='left', padx=6)
    ttk.Button(bar, text='Copy for viewing...', command=lambda: copy_dialog()).pack(side='left', padx=6)
    ttk.Button(bar, text='Refresh', command=refresh).pack(side='right')
    def copy_dialog():
        w = chosen()
        if not w:
            status.set('Click a project first, then "Copy for viewing...".')
            return
        if not projects.is_project(w):
            status.set('%s cannot be read (folder not found or no easiermode.yaml).' % w)
            return
        if copyview.copy_of(w):
            status.set('%s is already a copy for viewing; copy from the original (%s).' % (w, copyview.copy_of(w)))
            return
        status.set('Copy for viewing: choose where (the window that opened).')
        copy_window(root, tk, ttk, filedialog, messagebox, w, lambda target: (projects.add(target), refresh()))

    tree.bind('<Double-1>', open_it)
    tree.bind('<Return>', open_it)
    return refresh


def copy_window(root, tk, ttk, filedialog, messagebox, work, on_done):
    """The "Copy for viewing" window: where to (you choose), what (ticks with sizes), then copy with a progress bar.
    on_done(target) after a copy."""
    d = tk.Toplevel(root)
    d.title('Copy for viewing: %s' % os.path.basename(work.rstrip('/')))
    d.configure(bg='white')
    f = tk.Frame(d, bg='white')
    f.pack(fill='both', expand=True, padx=16, pady=12)
    tk.Label(f, text='Copies what the viewer needs (tomograms, denoised versions, segmentations, report) so you can '
                     'look at them fast on this computer. Not copied: movies, frames, tilt stacks, half tomograms, '
                     'models; the SerialEM maps are read from the raw data folder. The original is only read. '
                     'Copying again copies only what is new.', bg='white', fg='#3B4A5E', justify='left',
             wraplength=720).grid(row=0, column=0, columnspan=3, sticky='w', pady=(0, 8))
    tk.Label(f, text='From', bg='white').grid(row=1, column=0, sticky='w')
    tk.Label(f, text=work, bg='white').grid(row=1, column=1, columnspan=2, sticky='w')
    tk.Label(f, text='Copy to', bg='white').grid(row=2, column=0, sticky='w', pady=4)
    to = tk.StringVar(value=last_place())
    ttk.Entry(f, textvariable=to, width=70).grid(row=2, column=1, sticky='we', pady=4)
    f.columnconfigure(1, weight=1)

    def browse():
        q = filedialog.askdirectory(parent=d, title='Where to put the copy', initialdir=to.get() or
                                    os.path.expanduser('~'))
        if q:
            to.set(q)
        else:
            info.set('No folder chosen; still: %s' % (to.get() or '(none)'))
    ttk.Button(f, text='Browse...', command=browse).grid(row=2, column=2, padx=(6, 0))
    into = tk.StringVar(value='')
    tk.Label(f, textvariable=into, bg='white', fg='#6B7A90').grid(row=3, column=1, columnspan=2, sticky='w')
    box = tk.Frame(f, bg='white')
    box.grid(row=4, column=0, columnspan=3, sticky='w', pady=(8, 4))
    info = tk.StringVar(value='Reading the project ...')
    tk.Label(f, textvariable=info, bg='white', fg='#4C7DF0', justify='left', wraplength=720).grid(
        row=5, column=0, columnspan=3, sticky='w')
    pbar = ttk.Progressbar(f, maximum=100)
    pbar.grid(row=6, column=0, columnspan=3, sticky='we', pady=(6, 0))
    btns = tk.Frame(f, bg='white')
    btns.grid(row=7, column=0, columnspan=3, sticky='w', pady=(10, 0))
    st = {'ticks': {}, 'plan': None, 'busy': False, 'stop': False, 'gen': 0}

    def chosen_groups():
        return [g for g, v in st['ticks'].items() if v.get()]

    def replan(*a):
        """Size of what is ticked, at the place given (in the background: it looks at the files)."""
        if st['busy']:
            return
        st['gen'] += 1
        gen, place, what = st['gen'], to.get().strip(), chosen_groups() if st['ticks'] else None
        if not place:
            into.set('')
            info.set('Choose where to put the copy ("Browse...").')
            go.config(state='disabled')
            return
        info.set('Working out the size ...')

        def job():
            try:
                p = copyview.plan(work, place, what)
            except Exception as e:
                root.after(0, lambda: info.set('Cannot plan the copy: %s' % e))
                return
            root.after(0, planned, gen, p)
        threading.Thread(target=job, daemon=True).start()

    def planned(gen, p):
        if gen != st['gen'] or not d.winfo_exists():
            return
        st['plan'] = p
        if not st['ticks']:                         # first time: one tick per group (report always)
            for i, (g, n, size, need) in enumerate(p['groups']):
                if g == 'report':
                    continue
                v = tk.BooleanVar(value=True)
                st['ticks'][g] = v
                tk.Checkbutton(box, text='%s  (%d files, %s)' % (g, n, copyview.gb(size)), variable=v,
                               command=replan, bg='white', activebackground='white', highlightthickness=0).grid(
                    row=i // 2, column=i % 2, sticky='w', padx=(0, 24))
        into.set('the copy goes into: %s' % p['target'])
        txt = 'To copy now: %s; free there: %s.' % (copyview.gb(p['todo']), copyview.gb(p['free'])
                                                     if p['free'] is not None else 'unknown')
        if p['problems']:
            info.set(txt + '  PROBLEM: ' + p['problems'][0])
            go.config(state='disabled')
        elif not p['todo']:
            info.set(txt + '  Everything ticked is copied already.')
            go.config(state='disabled')
        else:
            info.set(txt + '  "Copy" starts it.')
            go.config(state='normal')

    def start():
        p = st['plan']
        if not p or p['problems']:
            return
        if not messagebox.askokcancel('Copy?', 'Copy %s into\n%s ?\n\nKeep this window open until it says Done '
                                      '(Stop keeps what is copied; Copy again goes on).' % (
                                          copyview.gb(p['todo']), p['target']), parent=d):
            info.set('Not copied (cancelled).')
            return
        remember_place(to.get().strip())
        st.update(busy=True, stop=False)
        go.config(state='disabled')
        stop_btn.config(state='normal')
        info.set('Copying ... (keep this window open)')
        t0 = time.time()

        def progress(done, total, name):
            root.after(0, show_progress, done, total, name, t0)

        def job():
            try:
                n, done, errors = copyview.copy(p, progress, lambda: st['stop'])
            except Exception as e:
                root.after(0, finished, p, 0, 0, ['%s' % e])
                return
            root.after(0, finished, p, n, done, errors)
        threading.Thread(target=job, daemon=True).start()

    def show_progress(done, total, name, t0):
        if not d.winfo_exists():
            return
        pbar['value'] = 100.0 * done / total if total else 100
        dt = time.time() - t0
        left = (total - done) * dt / done if done else 0
        info.set('Copying ... %s of %s (%d %%), %s; about %d min left' % (
            copyview.gb(done), copyview.gb(total), pbar['value'], name, int(left / 60 + 0.5)))

    def finished(p, n, done, errors):
        st['busy'] = False
        if not d.winfo_exists():
            return
        stop_btn.config(state='disabled')
        if errors:
            info.set('Stopped with %d error%s (first: %s). %d files (%s) were copied; "Copy" again goes on.' % (
                len(errors), '' if len(errors) == 1 else 's', errors[0], n, copyview.gb(done)))
        elif st['stop']:
            info.set('Stopped: %d files (%s) copied. "Copy" again goes on with the rest.' % (n, copyview.gb(done)))
        else:
            pbar['value'] = 100
            info.set('Done: %d files (%s) in %s. It is in the Projects list (marked "copy"): double-click it.' % (
                n, copyview.gb(done), p['target']))
        on_done(p['target'])
        root.after(1500, replan) if not errors and st['stop'] else None

    def stop():
        st['stop'] = True
        info.set('Stopping after the file being copied ...')
    go = ttk.Button(btns, text='Copy', command=start, style='Accent.TButton', state='disabled')
    go.pack(side='left')
    stop_btn = ttk.Button(btns, text='Stop', command=stop, state='disabled')
    stop_btn.pack(side='left', padx=6)
    ttk.Button(btns, text='Close', command=lambda: (stop() if st['busy'] else None, d.destroy())).pack(side='left')
    to.trace_add('write', lambda *a: d.after(400, replan))
    replan()
    return d


PLACE = os.path.join('~', '.easiermode', 'copy_for_viewing_to.txt')


def last_place():
    """The folder the last copy went to ('' if none)."""
    try:
        with open(os.path.expanduser(PLACE)) as fh:
            return fh.read().strip()
    except OSError:
        return ''


def remember_place(folder):
    try:
        os.makedirs(os.path.dirname(os.path.expanduser(PLACE)), exist_ok=True)
        with open(os.path.expanduser(PLACE), 'w') as fh:
            fh.write(folder + '\n')
    except OSError:
        pass


def size_window(root, tk, ttk, work, on_done):
    """The "Size" window of a project: the last result (if any) and "Measure now". on_done(result) after a
    measurement that ran to the end."""
    d = tk.Toplevel(root)
    d.title('Size: %s' % os.path.basename(work.rstrip('/')))
    d.configure(bg='white')
    d.geometry('1080x560')
    f = tk.Frame(d, bg='white')
    f.pack(fill='both', expand=True, padx=16, pady=12)
    tk.Label(f, text='How much space this project takes, per folder (click a folder to see what is in it). '
                     'Measuring reads only the file list, never the files, and changes nothing; links to the raw '
                     'movies are not counted. On a network disk a big project can take a few minutes.',
             bg='white', fg='#3B4A5E', justify='left', wraplength=1040).pack(anchor='w', pady=(0, 6))
    tk.Label(f, text=work, bg='white', fg='#6B7A90').pack(anchor='w')
    info = tk.StringVar(value='')
    tk.Label(f, textvariable=info, bg='white', fg='#4C7DF0', justify='left', wraplength=1040).pack(
        anchor='w', pady=(6, 6))
    fr = ttk.Frame(f)
    fr.pack(fill='both', expand=True)
    tv = ttk.Treeview(fr, columns=('size', 'files', 'note'), height=14)
    tv.heading('#0', text='Folder', anchor='w')
    tv.column('#0', width=250, anchor='w')
    for k, t, w, a in (('size', 'Size', 90, 'e'), ('files', 'Files', 80, 'e'), ('note', 'What it is', 620, 'w')):
        tv.heading(k, text=t, anchor=a)
        tv.column(k, width=w, anchor=a, stretch=k == 'note')
    sb = ttk.Scrollbar(fr, orient='vertical', command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    tv.pack(side='left', fill='both', expand=True)
    sb.pack(side='left', fill='y')
    btns = tk.Frame(f, bg='white')
    btns.pack(anchor='w', pady=(10, 0))
    st = {'busy': False, 'stop': False}

    def show(r):
        tv.delete(*tv.get_children())
        if not r:
            info.set('Not measured yet. "Measure now" starts it.')
            return
        for i, x in enumerate(r['folders']):
            top = tv.insert('', 'end', text=x['name'], values=(foldersize.gb(x['size']), '{:,}'.format(x['files']),
                                                              foldersize.note(x['name'])))
            for y in x['sub']:
                tv.insert(top, 'end', text=y['name'], values=(foldersize.gb(y['size']), '{:,}'.format(y['files']),
                                                             foldersize.note(x['name'] + '/' + y['name'])))
        info.set('%s: %s in %s files%s (measured %s, took %.0f s).' % (
            'STOPPED, sizes so far' if r.get('stopped') else 'Total', foldersize.gb(r['total']),
            '{:,}'.format(r['files']), ', %s links to raw data not counted' % '{:,}'.format(r['links'])
            if r['links'] else '', foldersize.when(r['when']), r['seconds']))

    def measure():
        if st['busy']:
            return
        st.update(busy=True, stop=False)
        go.config(state='disabled')
        stop_btn.config(state='normal')
        info.set('Measuring ... (it reads only the file list)')
        t0 = time.time()

        def job():
            try:
                r = foldersize.measure(work, progress=lambda n: root.after(0, counting, n, t0),
                                       stop=lambda: st['stop'])
            except Exception as e:
                root.after(0, failed, e)
                return
            if not r['stopped']:
                foldersize.save(r)
            root.after(0, finished, r)
        threading.Thread(target=job, daemon=True).start()

    def counting(n, t0):
        if st['busy'] and d.winfo_exists():
            info.set('Measuring ... %s files so far (%.0f s). "Stop" ends it.' % ('{:,}'.format(n), time.time() - t0))

    def failed(e):
        st['busy'] = False
        if d.winfo_exists():
            info.set('ERROR: could not measure: %s' % e)
            go.config(state='normal')
            stop_btn.config(state='disabled')

    def finished(r):
        st['busy'] = False
        if not r['stopped']:
            on_done(r)
        if not d.winfo_exists():
            return
        go.config(state='normal')
        stop_btn.config(state='disabled')
        show(r)
        if r['stopped']:
            info.set(info.get() + ' Not kept (stopped); "Measure now" measures again.')
        else:
            info.set('Done. ' + info.get())

    def stop():
        st['stop'] = True
        info.set('Stopping ...')

    def close():
        st['stop'] = True
        d.destroy()

    go = ttk.Button(btns, text='Measure now', command=measure, style='Accent.TButton')
    go.pack(side='left')
    stop_btn = ttk.Button(btns, text='Stop', command=stop, state='disabled')
    stop_btn.pack(side='left', padx=6)
    ttk.Button(btns, text='Close', command=close).pack(side='left')
    d.protocol('WM_DELETE_WINDOW', close)
    show(foldersize.saved(work))
    return d
