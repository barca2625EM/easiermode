# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Projects tab of easiermode gui: the projects (working folders) you used before; double-click one to work on
it (the Project, Post, Maps and Tomograms tabs then all use it). Only reads the project folders; the list is
~/.easiermode/recent_projects.txt. Removing a project from the list deletes nothing."""

import os
import threading
import time

from . import foldersize, projects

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
    ttk.Button(bar, text='Refresh', command=refresh).pack(side='right')
    tree.bind('<Double-1>', open_it)
    tree.bind('<Return>', open_it)
    return refresh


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
