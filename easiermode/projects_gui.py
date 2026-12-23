# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Projects tab of easiermode gui: the projects (working folders) you used before; double-click one to work on
it (the Project, Post, Maps and Tomograms tabs then all use it). Only reads the project folders; the list is
~/.easiermode/recent_projects.txt. Removing a project from the list deletes nothing."""

import os
import threading

from . import projects

COLS = (('name', 'Project', 200), ('last', 'Last run', 120), ('tomograms', 'Tomograms', 90),
        ('src', 'Raw data', 330), ('work', 'Working folder', 330))


def build(root, nb, tk, ttk, filedialog, messagebox, page, card, on_open, on_new):
    """Add the tab. on_open(work): open that project in the other tabs; on_new(): start a new project.
    Returns refresh() (call when the tab is shown)."""
    body = page('Projects')
    top, c = card(body, 'Your projects', expand=True)
    tk.Label(c, text='The projects you worked on, newest first. Double-click one (or "Open") to work on it: the '
                     'Project, Post, Maps and Tomograms tabs then all use it, and its raw data folder comes from '
                     'its easiermode.yaml. Older projects that are not in the list: "Add a project..." or "Look '
                     'for projects in a folder...".', bg='white', fg='#3B4A5E', justify='left', wraplength=980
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
        keep = chosen()
        tree.delete(*tree.get_children())
        for w in works:
            tree.insert('', 'end', iid=w, values=(os.path.basename(w.rstrip('/')), '...', '', '', w))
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
            vals = (r['name'], r['state'], '', r['src'], r['work'])
            tree.item(r['work'], values=vals, tags=('gone',))
        else:
            tree.item(r['work'], values=(r['name'], projects.when(r['last']), r['tomograms'], r['src'] or '?',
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

    ttk.Button(bar, text='Open', command=open_it, style='Accent.TButton').pack(side='left')
    ttk.Button(bar, text='New project', command=on_new).pack(side='left', padx=6)
    ttk.Button(bar, text='Add a project...', command=add_one).pack(side='left')
    ttk.Button(bar, text='Look for projects in a folder...', command=look).pack(side='left', padx=6)
    ttk.Button(bar, text='Remove from the list', command=remove).pack(side='left')
    ttk.Button(bar, text='Refresh', command=refresh).pack(side='right')
    tree.bind('<Double-1>', open_it)
    tree.bind('<Return>', open_it)
    return refresh
