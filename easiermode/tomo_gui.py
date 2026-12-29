# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Tomograms tab of easiermode gui (see tomoview.py for what it reads, writes and moves).

A grid of central slices of one project's tomograms (reconstruction or a denoised_*/ version) with the validation
numbers, a keep/exclude box per tilt series (saved at once in <work>/tomogram_choice.txt), a rating menu (Trash ..
Important, in <work>/tomogram_rating.txt; "Show rated" picks which ratings are shown), a large view (XY with a
Z slider, mouse-wheel zoom, XZ, open in 3dmod; "Compare with" shows a second version side by side at the same Z;
"Save GIF..." writes a GIF through Z to <work>/gifs/; "Destripe this" writes this tomogram without its horizontal
bands to <version>_destriped/), a line "also:" per tomogram naming its other versions, and a card to move excluded files or a whole denoised version to
<work>/_excluded/ (after showing what and how many GB; "Put everything back" undoes it). Nothing is ever deleted here.
"""

import base64
import io
import os
import shutil
import subprocess
import threading
import time

from . import projects
from . import tomoview as tv

CELL = 220          # thumbnail size (px)
MAX_PANELS = 5      # versions side by side in the large view
PLAY_FRAMES = 33    # Play: about this many pictures from bottom to top (12 slices apart for 400 slices)
PLAY_MS = 120       # Play: time per picture (as the GIFs)
DEPTHS = (1, 3, 5, 7, 11, 15, 21, 31, 51)   # Average: slices per XY picture
MAX_DEPTH = 201
SORTS = ('name', 'best CTF first', 'thinnest first', 'excluded first', 'best rated first')
NO_RATING = '-'     # the rating menu's entry for no rating


def recent_projects():
    """Project folders used before (newest first): projects.recent()."""
    return projects.recent()


def add_recent(work):
    projects.add(work)


def sort_key(how, metrics, choice, rating=None):
    def num(row, key, default):
        try:
            return float(row.get(key) or default)
        except (TypeError, ValueError):
            return default

    def key(item):
        ts = item[0]
        row = metrics.get(ts) or {}
        if how == SORTS[1]:
            return (num(row, 'ts_ctf_res', 1e9), ts)
        if how == SORTS[2]:
            return (num(row, 'thickness_A', 1e9), ts)
        if how == SORTS[3]:
            return (choice.get(ts) != 'exclude', ts)
        if how == SORTS[4]:
            r = (rating or {}).get(ts)
            return (-(tv.RATINGS.index(r) + 1) if r in tv.RATINGS else 0, ts)
        return ts
    return key


def build(root, nb, tk, ttk, messagebox, filedialog, page, card, FAM, work_var):
    """Add the tab. work_var: the Project/Post working folder (the start value). Returns on_show()."""
    body = page('Tomograms')
    SMALL, BOLD = (FAM, 10), (FAM, 11, 'bold')
    GRAY, RED, GREEN = '#6B7A90', '#D64545', '#2E9E62'
    st = {'work': '', 'items': [], 'metrics': {}, 'choice': {}, 'rating': {}, 'cells': {}, 'imgs': {}, 'gen': 0, 'shown': '',
          'vers': {}, 'compare': [], 'segs': {}, 'overlay': set(), 'destriping': set()}

    # -- card: project and what to show --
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
    row2 = ttk.Frame(c0)
    row2.grid(row=1, column=0, columnspan=4, sticky='we', pady=(6, 0))
    ttk.Label(row2, text='Show').pack(side='left')
    svar = tk.StringVar(value='reconstruction')
    sbox = ttk.Combobox(row2, textvariable=svar, state='readonly', width=30)
    sbox.pack(side='left', padx=(6, 16))
    sbox.bind('<<ComboboxSelected>>', lambda e: show())
    ttk.Label(row2, text='Sort').pack(side='left')
    ovar = tk.StringVar(value=SORTS[0])
    obox = ttk.Combobox(row2, textvariable=ovar, values=SORTS, state='readonly', width=16)
    obox.pack(side='left', padx=(6, 16))
    obox.bind('<<ComboboxSelected>>', lambda e: show())
    ttk.Button(row2, text='Exclude the flagged ones', command=lambda: exclude_flagged()).pack(side='left')
    ttk.Button(row2, text='Maps (SerialEM)...', command=lambda: open_maps()).pack(side='left', padx=(6, 0))
    ttk.Button(row2, text='Refresh', command=lambda: check_new(force=True)).pack(side='left', padx=(6, 0))
    row3 = ttk.Frame(c0)                               # which evaluations to show
    row3.grid(row=2, column=0, columnspan=4, sticky='we', pady=(6, 0))
    ttk.Label(row3, text='Show rated').pack(side='left')
    rvars = {}
    for r in tv.RATINGS[::-1] + (tv.UNRATED,):
        rvars[r] = tk.BooleanVar(value=True)
        ttk.Checkbutton(row3, text=r, variable=rvars[r], command=lambda: show()).pack(side='left', padx=(8, 0))

    def show_all_ratings():
        for v_ in rvars.values():
            v_.set(True)
        show()
    ttk.Button(row3, text='All', command=show_all_ratings).pack(side='left', padx=(12, 0))

    def project_src():
        from .map_gui import project_src as ps
        return ps(st['work'] or work_var.get().strip())

    def open_maps():
        """The Maps tab (or the map window when there is no Maps tab), on the raw dataset folder of the project."""
        where = project_src() or st['work'] or ''
        if getattr(on_show, 'goto_maps', None):
            on_show.goto_maps(where)
            return
        from . import map_gui
        map_gui.open_window(root, tk, ttk, filedialog, messagebox, FAM, where, on_ts=open_ts,
                            have=lambda: [t for t, _ in st['items']])

    def show_on_map(ts):
        """A map window on the finest map tilt series ts lies on (its lamella or grid-square map), ts in the middle."""
        where = project_src()
        if not where or not os.path.isdir(where):
            messagebox.showinfo('Show on map', 'The raw dataset folder of this project (project.src of '
                                'easiermode.yaml) cannot be found from here, so its maps cannot be shown.')
            return
        from . import map_gui
        map_gui.open_window(root, tk, ttk, filedialog, messagebox, FAM, where,
                            on_ts=lambda t: open_ts(t, show_tab=False), have=names,
                            ts=raw_of().get(ts, ts))       # the name SerialEM / PACEtomo gave it

    def raw_of():
        """{working-folder name: raw-data name} of the project (link report), read once per project."""
        w = st['work'] or (os.path.abspath(os.path.expanduser(work_var.get().strip())) if work_var.get().strip()
                           else '')
        if st.get('raw_of', (None,))[0] != w:
            st['raw_of'] = (w, tv.raw_names(w) if w else {})
        return st['raw_of'][1]

    def open_ts(ts, show_tab=True):
        """The large view (a window) of tilt series ts; False if the open project has no tomogram of it.
        show_tab: also switch to this tab (the Maps tab's "View tomogram" stays where it is)."""
        for t in nb.tabs():
            if show_tab and nb.tab(t, 'text') == 'Tomograms':
                nb.select(t)
        if not st['items']:
            if not wvar.get().strip() and work_var.get().strip():
                wvar.set(work_var.get().strip())
            st['shown'] = wvar.get().strip()
            load()
        have = dict(st['items'])
        if ts not in have:                                 # a name from the maps: the raw data's name
            back = {r: w for w, r in raw_of().items()}
            from .mapview import same_ts
            ts = back.get(ts) if back.get(ts) in have else same_ts(ts, list(have))
            if ts is None:
                return False
        root.after(50, lambda: large(ts))
        return True
    count = tk.StringVar(value='')
    tk.Label(row3, textvariable=count, font=BOLD, fg='#4C7DF0', bg='white').pack(side='right')
    updated = tk.StringVar(value='')
    tk.Label(row3, textvariable=updated, font=SMALL, fg=GREEN, bg='white').pack(side='right', padx=10)
    tk.Label(c0, text='Show: the reconstruction or a denoised version ("also:" under a picture = the other versions '
                      'of it). Double-click a picture for a large view; there "+ add a version to compare" puts more '
                      'versions beside it.\nUnticked = excluded: easiermode post skips it (saved at once in <working folder>/'
                      'tomogram_choice.txt). Nothing is deleted here.\nRating under each picture (Trash, Bad, Fine, '
                      'Good, Important): saved at once in <working folder>/tomogram_rating.txt; Trash also unticks keep '
                      '(excluded). "Show rated" picks which ones are shown.',
             font=SMALL, fg=GRAY, bg='white', justify='left').grid(row=3, column=0, columnspan=4, sticky='w',
                                                                  pady=(4, 0))

    # -- card: the grid (scrolls) --
    _, cg = card(body, 'Tomograms', expand=True)
    canvas = tk.Canvas(cg, bg='white', highlightthickness=0)
    sb = ttk.Scrollbar(cg, orient='vertical', command=canvas.yview)
    canvas.configure(yscrollcommand=sb.set)
    sb.pack(side='right', fill='y')
    canvas.pack(side='left', fill='both', expand=True)
    grid = tk.Frame(canvas, bg='white')
    canvas.create_window((0, 0), window=grid, anchor='nw')
    grid.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
    msg = tk.StringVar(value='')
    tk.Label(grid, textvariable=msg, font=(FAM, 10), fg=GRAY, bg='white').grid(row=0, column=0, sticky='w')

    def wheel(e):
        canvas.yview_scroll(-1 if (getattr(e, 'num', 0) == 4 or getattr(e, 'delta', 0) > 0) else 1, 'units')
    for w in (canvas, grid):
        w.bind('<Button-4>', wheel)
        w.bind('<Button-5>', wheel)
        w.bind('<MouseWheel>', wheel)

    # -- card: tidy up --
    _, ct = card(body, 'Tidy up (moves files to <working folder>/_excluded/; "Put everything back" undoes it)')
    ct.columnconfigure(1, weight=1)
    ex_text = tk.StringVar(value='')
    ver_text = tk.StringVar(value='')
    back_text = tk.StringVar(value='')
    ex_btn = ttk.Button(ct, text='Move the files of the excluded tilt series', command=lambda: move_excluded())
    ex_btn.grid(row=0, column=0, sticky='w', pady=2)
    tk.Label(ct, textvariable=ex_text, font=SMALL, fg=GRAY, bg='white', anchor='w').grid(row=0, column=1,
                                                                                         columnspan=2, sticky='w',
                                                                                         padx=8)
    vrow = ttk.Frame(ct)
    vrow.grid(row=1, column=0, sticky='w', pady=2)
    vvar = tk.StringVar(value='')
    vbox = ttk.Combobox(vrow, textvariable=vvar, state='readonly', width=30)
    vbox.pack(side='left')
    vbox.bind('<<ComboboxSelected>>', lambda e: version_size())
    ver_btn = ttk.Button(vrow, text='Move this version away', command=lambda: move_version())
    ver_btn.pack(side='left', padx=(6, 0))
    tk.Label(ct, textvariable=ver_text, font=SMALL, fg=GRAY, bg='white', anchor='w').grid(row=1, column=1,
                                                                                          sticky='w', padx=8)
    back_btn = ttk.Button(ct, text='Put everything back', command=lambda: put_back())
    back_btn.grid(row=2, column=0, sticky='w', pady=2)
    tk.Label(ct, textvariable=back_text, font=SMALL, fg=GRAY, bg='white', anchor='w', justify='left',
             wraplength=700).grid(row=2, column=1, sticky='w', padx=8)

    # ---------------- loading ----------------
    def photo(im):
        buf = io.BytesIO()
        im.save(buf, 'PNG')
        return tk.PhotoImage(data=base64.b64encode(buf.getvalue()))

    def load(*a):
        w = os.path.abspath(os.path.expanduser(wvar.get().strip())) if wvar.get().strip() else ''
        st['work'] = w
        if not w or not os.path.isdir(w):
            set_message('Give the working folder of a project (the one with easiermode.yaml).')
            return
        add_recent(w)
        wbox['values'] = recent_projects()
        srcs = tv.sources(w)
        st['srcs'] = srcs
        st['vers'] = tv.versions(w)
        st['sig'] = signature(w)
        st['fstate'] = file_state()
        updated.set('')
        sbox['values'] = [s for s, _ in srcs]
        if svar.get() not in sbox['values']:
            svar.set(srcs[0][0] if srcs else '')
        st['metrics'] = tv.metrics(w)
        st['segs'] = tv.segmentations(w)
        st['choice'] = tv.read_choice(w)
        st['rating'] = tv.read_rating(w)
        trash = sorted(t for t, r in st['rating'].items() if r == tv.TRASH and st['choice'].get(t) != 'exclude')
        if trash:                                       # rated Trash before Trash excluded, or by hand
            for t in trash:
                st['choice'][t] = 'exclude'
            try:
                tv.write_choice(w, st['choice'])
            except OSError as e:
                messagebox.showerror('Not saved', 'Cannot write %s: %s' % (os.path.join(w, tv.CHOICE), e))
        vbox['values'] = [s for s, _ in srcs if s.startswith('denoised_')]
        if vvar.get() not in vbox['values']:
            vvar.set('')
        show()
        tidy_text()
        if trash:
            msg.set('Rated Trash, so now excluded: %s' % ', '.join(trash[:10]) + (' ...' if len(trash) > 10 else ''))

    def signature(w):
        """Modification times of the work folder and its version folders: they change when a tomogram or a new
        version folder is written. A few stat calls (no listing, no recursion)."""
        out = []
        for rel in ['.'] + [r for _, r in st.get('srcs', [])] + ['warp_tiltseries/reconstruction']:
            try:
                out.append((rel, os.stat(os.path.join(w, rel)).st_mtime))
            except OSError:
                out.append((rel, None))
        return tuple(out)

    def file_state():
        """{version: {tilt series: (modification time, size)}} of the lists read now: also sees a tomogram that
        was written again under the same name (a remade or re-denoised one)."""
        out = {}
        for lab, d in st['vers'].items():
            out[lab] = {}
            for ts, p in d.items():
                try:
                    s_ = os.stat(p)
                    out[lab][ts] = (s_.st_mtime, s_.st_size)
                except OSError:
                    out[lab][ts] = None
        return out

    def check_new(*a, force=False):
        """New or changed tomograms since the lists were read (a denoising or destripe finished, a new version
        appeared, a tomogram was remade)? Then read the lists again, keeping the scroll position. Only when asked:
        the tab is opened, a Run / Post of this window finished, the large view's version menu is opened (these
        first look at a few folder times: cheap), or the Refresh button (force: always reads the lists, the
        validation numbers, keep/exclude and the segmentations again, because folder times are not reliable on a
        network share; and always says what it found). No timer."""
        w = st['work']
        if not w or not os.path.isdir(w):
            if force:
                updated.set('')
                msg.set('Refresh: open a project first (its working folder above).')
            return
        if not force and signature(w) == st.get('sig'):
            return
        if force:
            updated.set('checking ...')
            root.update_idletasks()
        old = {lab: set(d) for lab, d in st['vers'].items()}
        old_state = st.get('fstate') or {}
        old_other = (st.get('metrics'), st.get('choice'), st.get('segs'), st.get('rating'))
        refresh_lists(w)
        if force:
            st['metrics'] = tv.metrics(w)
            st['choice'] = tv.read_choice(w)
            st['rating'] = tv.read_rating(w)
        new = {lab: set(d) for lab, d in st['vers'].items()}
        added = sum(len(new[k] - old.get(k, set())) for k in new)
        gone = sum(len(old[k] - new.get(k, set())) for k in old)
        changed = 0
        ns = st['fstate']                                  # read again by refresh_lists
        changed = sum(1 for k in ns for t in ns[k] if t in old_state.get(k, {}) and ns[k][t] != old_state[k][t])
        other = force and (st.get('metrics'), st.get('choice'), st.get('segs'), st.get('rating')) != old_other
        if new == old and not changed and not other:
            updated.set('checked %s: nothing new' % time.strftime('%H:%M'))
            return
        if svar.get() not in sbox['values']:              # the version shown was moved away
            svar.set(st['srcs'][0][0] if st['srcs'] else '')
        show(keep_scroll=canvas.yview()[0])               # the cells again ("also:" lines), same place
        parts = ['%d new tomogram%s' % (added, '' if added == 1 else 's')] if added else []
        parts += ['%d written again' % changed] if changed else []
        parts += ['%d gone' % gone] if gone else []
        parts += ['report / keep / segmentations read again'] if other and not parts else []
        updated.set('updated %s: %s' % (time.strftime('%H:%M'), ', '.join(parts) or 'lists read again'))
        for f in list(st.get('on_news', [])):
            f()

    def refresh_lists(w):
        srcs = tv.sources(w)
        st['srcs'] = srcs
        st['vers'] = tv.versions(w)
        sbox['values'] = [s for s, _ in srcs]
        vbox['values'] = [s for s, _ in srcs if s.startswith('denoised_')]
        st['segs'] = tv.segmentations(w)
        st['sig'] = signature(w)
        st['fstate'] = file_state()

    def set_message(text):
        for c in list(st['cells'].values()):
            c['frame'].destroy()
        st['cells'] = {}
        msg.set(text)
        count.set('')

    def show(*a, keep_scroll=None):
        w = st['work']
        rel = dict(tv.sources(w)).get(svar.get()) if w else None
        if not rel:
            set_message('No tomograms in this folder yet (warp_tiltseries/reconstruction/ is empty).')
            return
        st['gen'] += 1
        gen = st['gen']
        allitems = tv.tomograms(w, rel)
        want = {r for r, v_ in rvars.items() if v_.get()}
        items = sorted([it for it in allitems if tv.rated_as(st['rating'], it[0]) in want],
                       key=sort_key(ovar.get(), st['metrics'], st['choice'], st['rating']))
        st['items'], st['rel'], st['n_all'] = items, rel, len(allitems)
        for c in list(st['cells'].values()):
            c['frame'].destroy()
        st['cells'], st['imgs'] = {}, {}
        msg.set('')
        for i, (ts, path) in enumerate(items):
            f = tk.Frame(grid, bg='white', highlightthickness=3)
            pic = tk.Label(f, text='...', width=CELL // 8, height=CELL // 18, bg='#EEF1F6', cursor='hand2')
            pic.pack()
            pic.bind('<Double-Button-1>', lambda e, ts=ts: large(ts))
            pic.bind('<Button-1>', lambda e, ts=ts: msg.set('Double-click to open %s in a large view' % ts))
            tk.Label(f, text=ts, font=BOLD, bg='white').pack(anchor='w', padx=4)
            tk.Label(f, text=tv.metric_text(st['metrics'].get(ts)), font=SMALL, fg=GRAY, bg='white',
                     wraplength=CELL, justify='left').pack(anchor='w', padx=4)
            others = tv.other_versions(st['vers'], ts, svar.get())
            if others:
                tk.Label(f, text='also: ' + ' · '.join(others), font=SMALL, fg='#4C7DF0', bg='white',
                         wraplength=CELL, justify='left').pack(anchor='w', padx=4)
            line_ = tk.Frame(f, bg='white')
            line_.pack(anchor='w', padx=4, fill='x')
            keep = tk.BooleanVar(value=st['choice'].get(ts) != 'exclude')
            ttk.Checkbutton(line_, text='keep', variable=keep, command=lambda ts=ts: toggled(ts)).pack(side='left')
            rate = tk.StringVar(value=st['rating'].get(ts) or NO_RATING)
            rbox = ttk.Combobox(line_, textvariable=rate, values=(NO_RATING,) + tv.RATINGS, state='readonly',
                                width=10)
            rbox.pack(side='right')
            rbox.bind('<<ComboboxSelected>>', lambda e, ts=ts, rate=rate: set_rating(ts, rate.get()))
            tk.Label(line_, text='rating', font=SMALL, fg=GRAY, bg='white').pack(side='right', padx=(0, 4))
            for wdg in (f, pic):
                wdg.bind('<Button-4>', wheel)
                wdg.bind('<Button-5>', wheel)
            st['cells'][ts] = {'frame': f, 'pic': pic, 'keep': keep, 'rate': rate}
            paint(ts)
        st['ncol'] = 0
        place()
        counts()
        if allitems and not items:
            msg.set('None of the %d tomograms has a rating ticked under "Show rated" (All: show every one).'
                    % len(allitems))
        if keep_scroll is None:
            canvas.yview_moveto(0)
        else:
            root.after_idle(lambda: canvas.yview_moveto(keep_scroll))

        def make():                                         # thumbnails in the background, shown as they come
            for ts, path in items:
                if gen != st['gen']:
                    return
                try:
                    p = tv.thumbnail(w, rel, ts, path, size=CELL)
                except Exception as e:                      # a broken file: say so on its card
                    root.after(0, lambda ts=ts, e=e: st['cells'].get(ts) and st['cells'][ts]['pic'].config(
                        text='cannot read:\n%s' % str(e)[:60]))
                    continue
                root.after(0, put_thumb, gen, ts, p)
        threading.Thread(target=make, daemon=True).start()

    def place(*a):
        """Put the cells in as many columns as fit (again when the window changes width)."""
        width = canvas.winfo_width()
        if width < CELL:                                    # not drawn yet: use the window's width
            width = max(root.winfo_width() - 80, 1000)
        ncol = max(1, width // (CELL + 24))
        if ncol == st.get('ncol'):
            return
        st['ncol'] = ncol
        for i, (ts, _) in enumerate(st['items']):
            if ts in st['cells']:
                st['cells'][ts]['frame'].grid(row=1 + i // ncol, column=i % ncol, padx=4, pady=4, sticky='n')
    canvas.bind('<Configure>', place)

    def put_thumb(gen, ts, p):
        if gen != st['gen'] or ts not in st['cells']:
            return
        img = tk.PhotoImage(file=p)
        st['imgs'][ts] = img
        st['cells'][ts]['pic'].config(image=img, text='', width=img.width(), height=img.height())

    def paint(ts):
        c = st['cells'].get(ts)
        if c:
            ex = not c['keep'].get()
            c['frame'].config(highlightbackground=RED if ex else 'white', highlightcolor=RED if ex else 'white')

    def counts():
        names = [ts for ts, _ in st['items']]
        n_ex = sum(1 for ts in names if st['choice'].get(ts) == 'exclude')
        shown = '' if len(names) == st.get('n_all', len(names)) else ' (of %d)' % st['n_all']
        count.set('%d tomograms%s: %d keep, %d excluded' % (len(names), shown, len(names) - n_ex, n_ex))

    def set_rating(ts, r):
        """Save the rating of ts at once (NO_RATING: none). Trash also excludes it (keep unticked, as if by
        hand); a Trash changed to another rating is kept again. The card stays until the next Show, also when
        "Show rated" would hide it now."""
        old = st['rating'].get(ts)
        if r in tv.RATINGS:
            st['rating'][ts] = r
        else:
            st['rating'].pop(ts, None)
        if ts in st['cells']:
            st['cells'][ts]['rate'].set(r if r in tv.RATINGS else NO_RATING)
        try:
            tv.write_rating(st['work'], st['rating'])
            msg.set('%s: %s (saved in %s)' % (ts, r if r in tv.RATINGS else 'no rating', tv.RATING))
        except OSError as e:
            messagebox.showerror('Not saved', 'Cannot write %s: %s' % (os.path.join(st['work'], tv.RATING), e))
            return
        if r == tv.TRASH and st['choice'].get(ts) != 'exclude':
            set_keep(ts, False)
            msg.set('%s: Trash, so excluded (easiermode post skips it; saved in %s and %s)' % (
                ts, tv.RATING, tv.CHOICE))
        elif old == tv.TRASH and r != tv.TRASH and st['choice'].get(ts) == 'exclude':
            set_keep(ts, True)
            msg.set('%s: %s, kept again (was excluded as Trash)' % (ts, r if r in tv.RATINGS else 'no rating'))

    def save():
        try:
            tv.write_choice(st['work'], st['choice'])
        except OSError as e:
            messagebox.showerror('Not saved', 'Cannot write %s: %s' % (os.path.join(st['work'], tv.CHOICE), e))
        counts()
        tidy_text()

    def toggled(ts):
        st['choice'][ts] = 'keep' if st['cells'][ts]['keep'].get() else 'exclude'
        paint(ts)
        save()

    def set_keep(ts, keep):
        st['choice'][ts] = 'keep' if keep else 'exclude'
        if ts in st['cells']:
            st['cells'][ts]['keep'].set(keep)
            paint(ts)
        save()

    def exclude_flagged():
        flagged = [ts for ts, _ in st['items'] if (st['metrics'].get(ts) or {}).get('flags')]
        if not flagged:
            messagebox.showinfo('Nothing flagged', 'The validation report flags none of these tomograms.')
            return
        if messagebox.askokcancel('Exclude flagged?', 'Exclude the %d tilt series the validation report flags?\n\n'
                                  '%s' % (len(flagged), '\n'.join(
                                      '%s  (%s)' % (ts, st['metrics'][ts]['flags']) for ts in flagged[:20]))):
            for ts in flagged:
                set_keep(ts, False)

    # ---------------- large view ----------------
    def rgb_photo(im):
        """Tk picture of an RGB PIL image (PPM)."""
        return tk.PhotoImage(data=b'P6 %d %d 255\n' % im.size + im.tobytes(), format='PPM')

    def gray_photo(im):
        """Tk picture of a grayscale PIL image (PGM: much faster than PNG)."""
        if im.mode != 'L':
            im = im.convert('L')
        return tk.PhotoImage(data=b'P5 %d %d 255\n' % im.size + im.tobytes(), format='PPM')

    def cached_stack(path, size):
        """tv.stack(), the last 8 kept in memory (about 80 MB each), so Previous/Next and Compare are quick."""
        return cached(path, size, tv.stack)

    def cached(path, size, fn):
        key = (path, size, os.path.getmtime(path), fn.__name__)
        cache = st.setdefault('stacks', {})
        if key not in cache:
            vol = fn(path, size)
            while len(cache) >= 8:
                cache.pop(next(iter(cache)))
            cache[key] = vol
        return cache[key]

    def large(ts, z0=None):
        names = [t for t, _ in st['items']]
        path = dict(st['items']).get(ts)
        if not path:
            return
        shown = svar.get()
        others = [lab for lab, d in st['vers'].items() if lab != shown and ts in d]
        cmps = [lab for lab in st['compare'] if lab in others][:MAX_PANELS - 1]
        segs = st['segs'].get(ts, {})
        top = tk.Toplevel(root)
        top.title('%s  (%s)' % (ts, ' vs '.join([shown] + cmps)))
        top.configure(bg='white')
        nz = tv.shape(path)[0]
        hdr = tk.Frame(top, bg='white')
        hdr.pack(fill='x', padx=10, pady=6)
        tk.Label(hdr, text=ts, font=(FAM, 12, 'bold'), bg='white').pack(side='left')
        tk.Label(hdr, text='  ' + tv.metric_text(st['metrics'].get(ts)), font=SMALL, fg=GRAY, bg='white').pack(
            side='left')
        ttk.Button(hdr, text='Show on map', command=lambda: show_on_map(ts)).pack(side='right', padx=(6, 0))
        keep = tk.BooleanVar(value=st['choice'].get(ts) != 'exclude')
        ttk.Checkbutton(hdr, text='keep', variable=keep, command=lambda: set_keep(ts, keep.get())).pack(
            side='right')
        lrate = tk.StringVar(value=st['rating'].get(ts) or NO_RATING)
        lrbox = ttk.Combobox(hdr, textvariable=lrate, values=(NO_RATING,) + tv.RATINGS, state='readonly', width=10)
        lrbox.pack(side='right', padx=(0, 12))
        lrbox.bind('<<ComboboxSelected>>', lambda e: (set_rating(ts, lrate.get()),
                                                      keep.set(st['choice'].get(ts) != 'exclude')))
        tk.Label(hdr, text='rating', font=SMALL, fg=GRAY, bg='white').pack(side='right', padx=(0, 4))

        def reopen():
            z = zvar.get()
            top.destroy()
            large(ts, z)
        addable = [lab for lab in others if lab not in cmps]
        avar = tk.StringVar(value='+ add a version to compare')
        abox = ttk.Combobox(hdr, textvariable=avar, values=addable, state='readonly', width=30)
        abox.pack(side='right', padx=(6, 16))
        abox.config(postcommand=lambda: check_new())    # finished meanwhile? (a few stat calls)

        def menu_state():
            if not addable or len(cmps) >= MAX_PANELS - 1:
                abox.config(state='disabled')
                if others:
                    avar.set('(all versions shown)' if not addable else '(at most %d pictures)' % MAX_PANELS)
                else:
                    avar.set('(no other version)')
            else:
                abox.config(state='readonly', values=addable)
                avar.set('+ add a version to compare')
        menu_state()

        def news():
            """Versions of ts made since the window opened (e.g. a denoising that finished): into the menu."""
            new = [lab for lab, d in st['vers'].items() if lab != shown and ts in d and lab not in others]
            if new and top.winfo_exists():
                others.extend(new)
                addable.extend(new)
                menu_state()
        refs_news = st.setdefault('on_news', [])
        refs_news.append(news)
        top.bind('<Destroy>', lambda e: e.widget is top and news in refs_news and refs_news.remove(news), add='+')

        def add(*a):
            if avar.get() in addable:
                st['compare'] = cmps + [avar.get()]
                reopen()
        abox.bind('<<ComboboxSelected>>', add)

        def remove(lab):
            st['compare'] = [c for c in cmps if c != lab]
            reopen()

        if segs:                                         # segmentation overlay: one tick per feature, own colour
            srow = tk.Frame(top, bg='white')
            srow.pack(fill='x', padx=10, pady=(0, 4))
            tk.Label(srow, text='Segmentation on top:', bg='white').pack(side='left')
            seg_on = {}
            for i, name in enumerate(sorted(segs)):
                rgb = tv.SEG_COLORS[i % len(tv.SEG_COLORS)]
                tk.Label(srow, text='  ', bg='#%02x%02x%02x' % rgb).pack(side='left', padx=(12, 3))
                seg_on[name] = (tk.BooleanVar(value=name in st['overlay']), rgb)
                ttk.Checkbutton(srow, text=name, variable=seg_on[name][0],
                                command=lambda: seg_toggled()).pack(side='left')
            tk.Label(srow, text='(the easymode result, painted on every picture at the same Z)', font=SMALL,
                     fg=GRAY, bg='white').pack(side='left', padx=12)
        else:
            seg_on = {}

        panels = [(shown, path, nz)] + [(lab, st['vers'][lab][ts], tv.shape(st['vers'][lab][ts])[0]) for lab in cmps]
        multi = len(panels) > 1
        main = tk.Frame(top, bg='white')
        main.pack(fill='both', padx=10)
        xy_labs, xz_labs = [], []
        if multi:                                        # one column per version: name, XY, XZ; one Z slider below
            room = top.winfo_screenwidth() - 60
            xy_size = int(max(240, min(540, room // len(panels) - 10, top.winfo_screenheight() - 580)))
            for i, (lab, _, _) in enumerate(panels):
                h = tk.Frame(main, bg='white')
                h.grid(row=0, column=i, sticky='w', padx=4)
                tk.Label(h, text=lab, font=BOLD, bg='white').pack(side='left')
                if i:
                    x = tk.Label(h, text=' x ', font=SMALL, fg=GRAY, bg='#EEF1F6', cursor='hand2')
                    x.pack(side='left', padx=6)
                    x.bind('<Button-1>', lambda e, lab=lab: remove(lab))
                xy_labs.append(tk.Label(main, bg='black'))
                xy_labs[-1].grid(row=1, column=i, padx=4, sticky='n')
                xz_labs.append(tk.Label(main, bg='black'))
                xz_labs[-1].grid(row=2, column=i, padx=4, pady=(4, 0), sticky='n')
            left = right = tk.Frame(top, bg='white')
            left.pack(fill='x', padx=10)
        else:                                            # XY (with Z) on the left, XZ and the buttons right
            left = tk.Frame(main, bg='white')
            left.pack(side='left', anchor='n')
            right = tk.Frame(main, bg='white')
            right.pack(side='left', anchor='n', padx=(12, 0))
            xy_labs.append(tk.Label(left, bg='black'))
            xy_labs[-1].pack()
            xy_size = 620
        zvar = tk.IntVar(value=nz // 2 if z0 is None else max(0, min(nz - 1, z0)))
        ztext = tk.StringVar(value='')
        ztxt = tk.StringVar(value='')
        zrow = tk.Frame(left, bg='white')
        zrow.pack(fill='x')
        tk.Label(zrow, text='Z', bg='white').pack(side='left')
        scale = ttk.Scale(zrow, from_=0, to=nz - 1, orient='horizontal')
        scale.set(zvar.get())
        scale.pack(side='left', fill='x', expand=True, padx=6)
        tk.Label(zrow, textvariable=ztxt, width=12, bg='white').pack(side='left')
        play_btn = ttk.Button(zrow, text='Play', width=6, command=lambda: toggle_play())
        play_btn.pack(side='left', padx=(0, 6))
        tk.Label(zrow, textvariable=ztext, width=10, fg='#4C7DF0', bg='white').pack(side='left')
        drow = tk.Frame(left, bg='white')                # average: each XY picture the mean of n slices
        drow.pack(fill='x')
        tk.Label(drow, text='Average', bg='white').pack(side='left')
        dvar = tk.StringVar(value=str(st.get('depth', 5)))
        dbox = ttk.Combobox(drow, textvariable=dvar, values=[str(x) for x in DEPTHS], width=4)
        dbox.pack(side='left', padx=6)
        apx = tv.apix(path)
        dtext = tk.StringVar(value='')
        tk.Label(drow, textvariable=dtext, font=SMALL, fg=GRAY, bg='white').pack(side='left')

        def depth():
            try:
                return max(1, min(MAX_DEPTH, int(float(dvar.get()))))
            except ValueError:
                return st.get('depth', 5)

        def depth_changed(*a):
            d = depth()
            st['depth'] = d
            dtext.set('slices around Z%s   ([ and ] keys: fewer / more)'
                      % (' = %.1f nm thick' % (d * apx / 10.0) if apx else ''))
            if dvar.get().strip() == str(d):
                draw()
        dbox.bind('<<ComboboxSelected>>', depth_changed)
        dbox.bind('<Return>', depth_changed)
        dbox.bind('<FocusOut>', depth_changed)

        def depth_step(k):
            d = depth()
            bigger = [x for x in DEPTHS if x > d]
            smaller = [x for x in DEPTHS if x < d]
            new = (bigger[0] if bigger else d) if k > 0 else (smaller[-1] if smaller else d)
            if new != d:
                dvar.set(str(new))
                depth_changed()
        if not multi:
            tk.Label(right, text='XZ (through the middle of Y; Z up)', font=SMALL, fg=GRAY, bg='white').pack(
                anchor='w')
            xz_labs.append(tk.Label(right, bg='black'))
            xz_labs[-1].pack(anchor='w')
        refs = {'job': None, 'vols': {}, 'lv': {}, 'slv': {}, 'segs': {}}
        view = {'zoom': 1.0, 'u': 0.5, 'v': 0.5}           # zoom and centre (0-1), the same for both pictures

        def draw():
            refs['job'] = None
            dp = depth()
            z = int(float(scale.get()))
            zvar.set(z)
            ztxt.set('%d / %d' % (z + 1, nz))
            for i, (lab, p, n) in enumerate(panels):
                zi = tv.z_in(z, nz, n)
                if view['zoom'] > 1:                     # zoomed: the full-resolution slice, only the part shown
                    if (i, dp) not in refs['lv']:
                        refs['lv'][(i, dp)] = tv.levels(p, dp)
                    im, view['u'], view['v'] = tv.zoom_image(p, zi, xy_size, view['zoom'], view['u'], view['v'],
                                                             refs['lv'][(i, dp)], depth=dp)
                else:
                    vol = refs['vols'].get(i)
                    if vol is not None:
                        if (i, dp) not in refs['slv']:
                            refs['slv'][(i, dp)] = tv.stack_levels(vol, dp)
                        im = tv.stack_image(vol, zi, xy_size, dp, refs['slv'][(i, dp)])
                    else:
                        im = tv.xy(p, zi, size=xy_size, depth=dp)
                layers = []
                for name, (on, rgb) in seg_on.items():
                    sv = refs['segs'].get(name)
                    if on.get() and sv is not None:
                        layers.append((tv.seg_image(sv, tv.z_in(z, nz, sv.shape[0]), im.size, view['zoom'],
                                                    view['u'], view['v']), rgb))
                refs['xy%d' % i] = rgb_photo(tv.overlay(im, layers)) if layers else gray_photo(im)
                xy_labs[i].config(image=refs['xy%d' % i])
            ztext.set('zoom %.1fx' % view['zoom'] if view['zoom'] > 1 else '')

        def zoom_at(e, factor):
            w, h = e.widget.winfo_width(), e.widget.winfo_height()
            fx = min(max(e.x / float(max(1, w)), 0), 1) - 0.5 if e else 0
            fy = min(max(e.y / float(max(1, h)), 0), 1) - 0.5 if e else 0
            z0 = view['zoom']
            z1 = min(8.0, max(1.0, z0 * factor))
            if z1 == z0:
                return
            pu, pv = view['u'] + fx / z0, view['v'] + fy / z0  # the point under the mouse stays under it
            view.update(zoom=z1, u=pu - fx / z1, v=pv - fy / z1)
            draw()

        def wheel_zoom(e):
            up = getattr(e, 'num', 0) == 4 or getattr(e, 'delta', 0) > 0
            zoom_at(e, 1.25 if up else 1 / 1.25)

        def press(e):
            refs['drag'] = (e.x, e.y, view['u'], view['v'])

        def move(e):
            if view['zoom'] <= 1 or 'drag' not in refs:
                return
            x0, y0, u0, v0 = refs['drag']
            w, h = e.widget.winfo_width(), e.widget.winfo_height()
            view.update(u=u0 - (e.x - x0) / float(max(1, w)) / view['zoom'],
                        v=v0 - (e.y - y0) / float(max(1, h)) / view['zoom'])
            if not refs['job']:
                refs['job'] = top.after_idle(draw)

        def reset_zoom(*a):
            view.update(zoom=1.0, u=0.5, v=0.5)
            draw()
        for lab_ in xy_labs:
            lab_.config(cursor='fleur')
            for ev in ('<Button-4>', '<Button-5>', '<MouseWheel>'):
                lab_.bind(ev, wheel_zoom)
            lab_.bind('<ButtonPress-1>', press)
            lab_.bind('<B1-Motion>', move)
            lab_.bind('<Double-Button-1>', reset_zoom)

        def draw_xz():
            """The XZ pictures, with the ticked segmentations painted on (through the same middle of Y)."""
            for i in range(len(panels)):
                im = refs.get('xzim%d' % i)
                if im is None:
                    continue
                layers = [(tv.seg_xz(refs['segs'][n], im.size), rgb) for n, (on, rgb) in seg_on.items()
                          if on.get() and n in refs['segs']]
                refs['xz%d' % i] = rgb_photo(tv.overlay(im, layers)) if layers else gray_photo(im)
                xz_labs[i].config(image=refs['xz%d' % i])

        def seg_toggled():
            st['overlay'] = {n for n, (on, _) in seg_on.items() if on.get()}
            need = [n for n in st['overlay'] if n not in refs['segs']]
            if need:
                smooth.set('reading the segmentation (%s) ...' % ', '.join(need))

                def read():
                    for n in need:
                        try:
                            sv = cached(segs[n], xy_size, tv.seg_stack)
                        except Exception as e:
                            root.after(0, smooth.set, 'cannot read %s: %s' % (segs[n], e))
                            continue
                        root.after(0, seg_got, n, sv)
                threading.Thread(target=read, daemon=True).start()
            draw()
            draw_xz()

        def seg_got(n, sv):
            if top.winfo_exists():
                refs['segs'][n] = sv
                smooth.set('')
                draw()
                draw_xz()

        def later():
            if len(refs['vols']) == len(panels):           # in memory: draw at once (under 10 ms)
                if not refs['job']:
                    refs['job'] = top.after_idle(draw)
                return
            if refs['job']:
                top.after_cancel(refs['job'])
            refs['job'] = top.after(120, draw)
        scale.config(command=lambda v: later())
        depth_changed()

        def preload():                                   # read the tomograms once, then the slider is smooth
            for i, (lab, p, n) in enumerate(panels):
                try:
                    vol = cached_stack(p, xy_size)
                except Exception:
                    return
                root.after(0, got, i, vol)

        def got(i, vol):
            if top.winfo_exists():
                refs['vols'][i] = vol
                if len(refs['vols']) == len(panels):
                    ztxt.set(ztxt.get())
                    smooth.set('')
                    draw()                               # the averaged picture with its own contrast
        smooth = tk.StringVar(value='reading the tomogram%s for smooth scrolling...' % ('s' if multi else ''))
        tk.Label(left, textvariable=smooth, font=SMALL, fg=GRAY, bg='white').pack(anchor='w')
        if any(on.get() for on, _ in seg_on.values()):    # ticked in the last window: read it again
            seg_toggled()
        threading.Thread(target=preload, daemon=True).start()
        for i, (lab, p, n) in enumerate(panels):         # XZ as wide as the XY picture (side by side) or 520 px
            size = refs['xy%d' % i].width() if multi else 520
            refs['xzim%d' % i] = tv.xz(p, size=size)
        draw_xz()
        tk.Label(right, text='Z slider or Up / Down keys: scroll through the XY slices%s. Mouse wheel on the picture: '
                             'zoom in / out (up to 8x, full resolution); drag: move; double-click: whole picture. '
                             'Average: each picture is the mean of that many slices (more = less noise, thicker slab; 1 = one slice). '
                             'Play: through Z and back (Space; Up / Down or the slider stop it). '
                             'Keys: Left / Right = previous / next tomogram, Esc = close.'
                             % (' (all pictures, same height and zoom)' if multi else ''),
                 font=SMALL, fg=GRAY, bg='white', wraplength=760 if multi else 500,
                 justify='left').pack(anchor='w', pady=(10, 0))
        bar = tk.Frame(right, bg='white')
        bar.pack(fill='x', pady=8)

        def go(step):
            i = names.index(ts) + step
            if 0 <= i < len(names):
                top.destroy()
                large(names[i])
        ttk.Button(bar, text='< Previous', command=lambda: go(-1)).pack(side='left')
        ttk.Button(bar, text='Next >', command=lambda: go(1)).pack(side='left', padx=6)
        imod = shutil.which('3dmod')
        b = ttk.Button(bar, text='Open in 3dmod', command=lambda: subprocess.Popen(
            [imod] + [p for _, p, _ in panels], start_new_session=True, stdin=subprocess.DEVNULL))
        b.pack(side='left', padx=6)
        if not imod:
            b.config(state='disabled')
            tk.Label(right, text='(3dmod not found: load IMOD first)', font=SMALL, fg=GRAY, bg='white').pack(
                anchor='w')
        ttk.Button(bar, text='Save GIF...', command=lambda: gif_dialog(top, ts, panels, nz, xy_size,
                                                                   zvar.get(), depth())).pack(side='left', padx=6)
        ttk.Button(bar, text='Close', command=top.destroy).pack(side='left', padx=6)
        destripe_row(top, right, ts, path, shown, cmps, reopen)

        def zstep(d):
            stop_play()
            scale.set(min(nz - 1, max(0, int(float(scale.get())) + d)))

        # -- Play: through Z and back, as the GIFs (about PLAY_FRAMES pictures each way, PLAY_MS apart) --
        play = {'job': None, 'dir': 1}

        def play_tick():
            play['job'] = None
            if not top.winfo_exists():
                return
            step = max(1, nz // PLAY_FRAMES)
            z = int(float(scale.get())) + play['dir'] * step
            if z >= nz - 1 or z <= 0:                    # turn round at the ends
                play['dir'] = -play['dir']
                z = max(0, min(nz - 1, z))
            scale.set(z)
            draw()
            play['job'] = top.after(PLAY_MS, play_tick)

        def toggle_play():
            if play['job']:
                stop_play()
                return
            if len(refs['vols']) < len(panels):
                smooth.set('Play: still reading the tomogram%s; it plays smoothly once that is done.'
                           % ('s' if multi else ''))
            play_btn.config(text='Pause')
            play['job'] = top.after(10, play_tick)

        def stop_play():
            if play['job']:
                top.after_cancel(play['job'])
                play['job'] = None
            if top.winfo_exists():
                play_btn.config(text='Play')
        scale.bind('<ButtonPress-1>', lambda e: stop_play(), add='+')
        top.bind('<space>', lambda e: e.widget is not dbox and toggle_play())
        top.bind('<Up>', lambda e: zstep(1))
        top.bind('<Down>', lambda e: zstep(-1))
        top.bind('<Left>', lambda e: go(-1))
        top.bind('<Right>', lambda e: go(1))
        top.bind('<Escape>', lambda e: top.destroy())
        top.bind('<bracketleft>', lambda e: e.widget is not dbox and depth_step(-1))
        top.bind('<bracketright>', lambda e: e.widget is not dbox and depth_step(1))

        # -- the pictures follow the window size --
        shape0 = tv.shape(path)                          # (z, y, x)

        def resized(e):
            if e.widget is not top:
                return
            if refs.get('fitjob'):
                top.after_cancel(refs['fitjob'])
            refs['fitjob'] = top.after(300, refit)

        def refit():
            """New picture size from the window size: the XY (and, side by side, the XZ under it) as large as the
            room allows. The picture is redrawn at once from the tomogram in memory, then read again at the new
            size in the background when that gives more detail."""
            nonlocal xy_size
            refs['fitjob'] = None
            if not top.winfo_exists():
                return
            W, H = top.winfo_width(), top.winfo_height()
            if W < 50 or H < 50:                         # not mapped yet
                return
            top.geometry('%dx%d' % (W, H))               # fixed from now on: new picture sizes must not resize the
            if refs.get('wh') is None:                   # window, or the next fit shrinks them again (a loop)
                refs['wh'] = (W, H)                      # the first size is the window as it opened
                return
            if (W, H) == refs['wh']:
                return
            refs['wh'] = (W, H)
            nz_, ny_, nx_ = shape0
            big = float(max(ny_, nx_))
            hx, wx = ny_ / big, nx_ / big                # picture height and width per unit of size
            pic_h = xy_labs[0].winfo_reqheight() + (xz_labs[0].winfo_reqheight() if multi else 0)
            other_h = top.winfo_reqheight() - pic_h      # everything that is not a picture (both as requested)
            if multi:
                s_w = ((W - 30) // len(panels) - 12) / wx
                s_h = (H - other_h - 12) / (hx + wx * nz_ / float(nx_))
            else:
                s_w = (W - right.winfo_reqwidth() - 40) / wx
                s_h = (H - other_h - 12) / hx
            s = int(max(240, min(2400, s_w, s_h)))
            if abs(s - xy_size) < 8:
                return
            old_b = -(-int(big) // max(1, xy_size))
            xy_size = s
            if multi:
                for i, (lab, p, n) in enumerate(panels):
                    refs['xzim%d' % i] = tv.xz(p, size=int(s * wx) if wx < 1 else s)
                draw_xz()
            draw()
            if -(-int(big) // s) != old_b:               # more (or less) detail: read the tomograms again
                smooth.set('reading the tomogram%s at the new size...' % ('s' if multi else ''))
                refs['vols'] = {}
                refs['slv'] = {}
                threading.Thread(target=preload, daemon=True).start()
        top.bind('<Configure>', resized, add='+')

    def destripe_target(ts, shown, cmps):
        """The versions on screen that "Destripe" can work on (denoised, not destriped yet): [label]. The first
        picture first; so with the reconstruction first and denoised versions beside it, those are offered."""
        return [lab for lab in [shown] + list(cmps) if lab.startswith('denoised_') and
                not lab.endswith('_destriped') and ts in st['vers'].get(lab, {})]

    def destripe_row(top, right, ts, path, shown, cmps, reopen):
        """'Destripe': remove the horizontal bands of only this tomogram (CPU, about 1 min), into
        <version>_destriped/, then shown side by side at once (later: "+ add a version to compare"). Works on a denoised version
        on screen (the first picture, or one beside it; a menu when there are several)."""
        row = tk.Frame(right, bg='white')
        row.pack(fill='x', pady=(0, 4))
        cands = destripe_target(ts, shown, cmps)
        pick = tk.StringVar(value=cands[0] if cands else shown)
        inner = {'f': None}

        def build_for(*a):
            if inner['f'] is not None:
                inner['f'].destroy()
            inner['f'] = tk.Frame(row, bg='white')
            inner['f'].pack(side='left', fill='x')
            lab_ = pick.get()
            p = st['vers'].get(lab_, {}).get(ts, path)
            destripe_one(top, inner['f'], ts, p, lab_, cmps, reopen, menu=(cands, pick) if len(cands) > 1 else None)
        pick.trace_add('write', build_for)
        build_for()

    def destripe_one(top, row, ts, path, shown, cmps, reopen, menu=None):
        from . import destripe as ds
        w = st['work']
        rel = dict(tv.sources(w)).get(shown, '')
        name = os.path.basename(path)
        lab = rel + '_destriped'
        say = tk.StringVar()
        b = ttk.Button(row, text='Destripe' if menu else 'Destripe this (%s)' % tv.short(shown)
                       if shown.startswith('denoised_') else 'Destripe this')
        b.pack(side='left')
        if menu:
            ttk.Combobox(row, textvariable=menu[1], values=menu[0], state='readonly', width=26).pack(side='left',
                                                                                                padx=(6, 0))
        lbl = tk.Label(row, textvariable=say, font=SMALL, fg=GRAY, bg='white', wraplength=420, justify='left')
        lbl.pack(side='left', padx=8)

        def compare():
            st['vers'] = tv.versions(w)
            if ts in st['vers'].get(lab, {}):
                st['compare'] = [c for c in cmps if c != lab][:MAX_PANELS - 2] + [lab]
                reopen()

        def as_compare(text):
            b.pack_forget()                              # done: nothing more to press here
            say.set(text + ('  Shown beside.' if lab in cmps else
                            '  To see it: "+ add a version to compare" above, %s.' % lab))

        def go():
            size = os.path.getsize(path)
            try:
                free = shutil.disk_usage(w).free
            except OSError:
                free = None
            if free is not None and free < size * 1.2:
                messagebox.showerror('Destripe', 'Not enough free space: the destriped tomogram needs %.1f GB, '
                                     'free there: %.1f GB.' % (size / 1e9, free / 1e9), parent=top)
                return
            if not messagebox.askokcancel('Destripe this?', 'Remove the horizontal bands of this one tomogram:\n\n'
                                          '%s\n\nThe result is written to\n%s\n(%.1f GB%s). The tomogram itself '
                                          'is not changed. CPU only, about 1 min.' % (
                                              os.path.join(rel, name), os.path.join(lab, name), size / 1e9,
                                              '' if free is None else '; free there: %.0f GB' % (free / 1e9)),
                                          parent=top):
                return
            st['destriping'].add(path)
            b.config(state='disabled')
            lbl.config(fg=GRAY)
            say.set('Destriping %s ... (CPU, about 1 min; you may close this window)' % ts)

            def run():
                try:
                    _, pc = ds.one(w, rel, name)
                    root.after(0, finished, '', pc)
                except Exception as e:
                    root.after(0, finished, str(e) or e.__class__.__name__, 0)
            threading.Thread(target=run, daemon=True).start()

        def finished(err, pc):
            st['destriping'].discard(path)
            if w == st['work']:                              # the new folder in the version menus
                st['vers'] = tv.versions(w)
                srcs = [s for s, _ in tv.sources(w)]
                sbox['values'] = srcs
                vbox['values'] = [s for s in srcs if s.startswith('denoised_')]
            if not top.winfo_exists():
                return
            if err:
                lbl.config(fg=RED)
                say.set('Destripe FAILED: %s (see easiermode_destripe_*.log in the project folder)' % err)
                b.config(state='normal')
                return
            lbl.config(fg=GREEN)
            as_compare('Done: %s/%s (the bands were %.1f%% of the tomogram\'s spread).' % (lab, name, pc))
            if w == st['work']:
                compare()                                # the window again, the destriped one beside

        b.config(command=go)
        why = ds.why_not(w, rel) if rel else 'no version folder'
        if why:
            b.config(state='disabled')
            say.set('(%s)' % why)
        elif path in st['destriping']:
            b.config(state='disabled')
            say.set('Destriping %s ... still running' % ts)
        elif ds.is_done(w, rel, name):
            as_compare('Already destriped: %s/%s' % (lab, name))
        else:
            say.set('Bands across the picture (bright / dark, the same in every Z)? Removes them from this '
                    'tomogram only.')

    def gif_dialog(parent, ts, panels, nz, xy_size, z_now, depth=5):
        """Small window: Z range, every n-th slice, size, speed, file; makes the GIF in the background."""
        d = tk.Toplevel(parent)
        d.title('Save GIF: %s' % ts)
        d.configure(bg='white')
        d.transient(parent)
        f = tk.Frame(d, bg='white')
        f.pack(padx=14, pady=10, fill='x')
        names = [lab for lab, _, _ in panels]
        tk.Label(f, text='%s: %s   (each picture: the mean of %d slice%s, as in the large view)'
                 % (ts, ' vs '.join(names), depth, '' if depth == 1 else 's'), font=BOLD, bg='white').grid(
            row=0, column=0, columnspan=4, sticky='w', pady=(0, 8))
        v = {k: tk.StringVar(value=str(x)) for k, x in (
            ('from', max(1, z_now + 1 - 100)), ('to', min(nz, z_now + 1 + 100)), ('step', 4), ('size', 400),
            ('ms', 80))}
        both = tk.BooleanVar(value=True)
        rows = (('Z from', 'from', 'slice number, 1 = bottom'), ('Z to', 'to', 'of %d slices' % nz),
                ('Every', 'step', 'n-th slice (more = fewer frames, smaller file)'),
                ('Height (px)', 'size', 'of each picture'), ('Frame time (ms)', 'ms', '80 ms = 12 frames per second'))
        for i, (lab, k, hint) in enumerate(rows, 1):
            tk.Label(f, text=lab, bg='white').grid(row=i, column=0, sticky='w')
            ttk.Entry(f, textvariable=v[k], width=8).grid(row=i, column=1, sticky='w', padx=6, pady=1)
            tk.Label(f, text=hint, font=SMALL, fg=GRAY, bg='white').grid(row=i, column=2, sticky='w')
        ttk.Checkbutton(f, text='back and forth (up, then down again)', variable=both).grid(
            row=6, column=0, columnspan=3, sticky='w', pady=(4, 0))
        shapes = [tv.shape(p) for _, p, _ in panels]
        tag = '_vs_'.join(names)
        path = tk.StringVar(value=os.path.join(st['work'], 'gifs', '%s_%s.gif' % (ts, tag)))
        tk.Label(f, text='Save as', bg='white').grid(row=7, column=0, sticky='w', pady=(8, 0))
        ttk.Entry(f, textvariable=path, width=70).grid(row=7, column=1, columnspan=2, sticky='we', padx=6,
                                                      pady=(8, 0))

        def pick():
            q = filedialog.asksaveasfilename(parent=d, defaultextension='.gif', filetypes=[('GIF', '*.gif')],
                                             initialdir=os.path.dirname(path.get()),
                                             initialfile=os.path.basename(path.get()))
            if q:
                path.set(q)
        ttk.Button(f, text='Browse...', command=pick).grid(row=7, column=3, pady=(8, 0))
        info = tk.StringVar(value='')
        tk.Label(f, textvariable=info, font=SMALL, fg='#4C7DF0', bg='white', justify='left').grid(
            row=8, column=0, columnspan=4, sticky='w', pady=(8, 0))

        def numbers():
            z0, z1, step, size, ms = (int(float(v[k].get())) for k in ('from', 'to', 'step', 'size', 'ms'))
            if not (1 <= min(z0, z1) and max(z0, z1) <= nz and step >= 1 and 50 <= size <= 1200 and ms >= 20):
                raise ValueError
            n = len(range(min(z0, z1), max(z0, z1) + 1, step))
            n = 2 * n - 2 if both.get() and n > 2 else n
            return z0 - 1, z1 - 1, step, size, ms, n

        def estimate(*a):
            try:
                z0, z1, step, size, ms, n = numbers()
                info.set('%d frames, %.1f s per loop, about %.0f MB' % (n, n * ms / 1000.0,
                                                                      tv.gif_mb(shapes, size, n)))
            except ValueError:
                info.set('Z from/to: 1 to %d; every >= 1; height 50-1200; frame time >= 20 ms' % nz)
        for k in v:
            v[k].trace_add('write', estimate)
        both.trace_add('write', estimate)
        estimate()
        bar = tk.Frame(d, bg='white')
        bar.pack(fill='x', padx=14, pady=(0, 12))

        def make():
            try:
                z0, z1, step, size, ms, n = numbers()
            except ValueError:
                return
            out = path.get().strip()
            if not out.lower().endswith('.gif'):
                out += '.gif'
            if os.path.exists(out) and not messagebox.askyesno('Replace?', '%s exists. Replace it?' % out, parent=d):
                return
            go.config(state='disabled')
            info.set('making %d frames...' % n)

            def work():
                try:
                    vols = [(cached_stack(p, max(xy_size, size)), n_) for _, p, n_ in panels]
                    frames = tv.gif_frames(vols, z0, z1, step, size, labels=names, both_ways=both.get(),
                                           depth=depth)
                    mb = tv.save_gif(frames, out, ms)
                    root.after(0, done, 'Saved %s\n(%d frames, %.1f MB)' % (out, len(frames), mb))
                except Exception as e:
                    root.after(0, done, 'Not saved: %s' % e)
            threading.Thread(target=work, daemon=True).start()

        def done(text):
            if d.winfo_exists():
                info.set(text)
                go.config(state='normal')
        go = ttk.Button(bar, text='Save GIF', command=make)
        go.pack(side='left')
        ttk.Button(bar, text='Close', command=d.destroy).pack(side='left', padx=6)

    # ---------------- tidy up ----------------
    def tidy_text():
        w = st['work']
        if not w:
            return
        ex = tv.excluded(w)
        items = tv.files_of(w, ex) if ex else []
        ex_text.set('%d excluded tilt series: %d files, %.1f GB (reconstruction with its halves, denoised and '
                    'segmented copies)' % (len(ex), len(items), tv.gb(items)) if ex else 'no tilt series excluded')
        ex_btn.config(state='normal' if items else 'disabled')
        version_size()
        back = tv.excluded_items(w)
        back_text.set('%s/_excluded/ holds %d files, %.1f GB. Delete it by hand when you are sure.' % (
            w, len(back), tv.gb(back)) if back else 'nothing moved away')
        back_btn.config(state='normal' if back else 'disabled')

    def version_size(*a):
        v = vvar.get()
        if not v or not st['work']:
            ver_text.set('pick a denoised version (e.g. the one you compared and do not need)')
            ver_btn.config(state='disabled')
            return
        items = tv.folder_items(st['work'], v)
        ver_text.set('%s: %.1f GB' % (' + '.join(r + '/' for r, _ in items), tv.gb(items)))
        ver_btn.config(state='normal')

    def confirm_move(title, items, extra=''):
        lines = '\n'.join('  ' + r for r, _ in items[:12]) + ('\n  ... (%d more)' % (len(items) - 12)
                                                              if len(items) > 12 else '')
        return messagebox.askokcancel(title, 'Move %d item(s), %.1f GB, to\n%s/_excluded/ (same folders inside):\n\n'
                                      '%s\n\n%sNothing is deleted: "Put everything back" undoes it.' % (
                                          len(items), tv.gb(items), st['work'], lines, extra))

    def move_excluded():
        ex = tv.excluded(st['work'])
        items = tv.files_of(st['work'], ex)
        if not items or not confirm_move('Move the excluded tilt series?', items,
                                         'Note: a later "easiermode run" makes missing tomograms again; take these '
                                         'tilt series out of the keep list (Project tab) if you never want them.\n\n'):
            return
        n = tv.move_away(st['work'], items)
        messagebox.showinfo('Moved', 'Moved %d files to %s/_excluded/.' % (n, st['work']))
        load()

    def move_version():
        v = vvar.get()
        items = tv.folder_items(st['work'], v)
        if not items or not confirm_move('Move %s away?' % v, items):
            return
        n = tv.move_away(st['work'], items)
        messagebox.showinfo('Moved', 'Moved %d folder(s) to %s/_excluded/.' % (n, st['work']))
        vvar.set('')
        load()

    def put_back():
        back = tv.excluded_items(st['work'])
        if not back or not messagebox.askokcancel('Put everything back?', 'Move the %d files (%.1f GB) in '
                                                  '%s/_excluded/ back where they were?' % (
                                                      len(back), tv.gb(back), st['work'])):
            return
        moved, left = tv.put_back(st['work'])
        messagebox.showinfo('Put back', 'Put back %d files.%s' % (moved, (
            ' %d were left in _excluded/ because a file of the same name exists again: %s' % (
                len(left), ', '.join(left[:5]))) if left else ''))
        load()

    def on_show():
        """Called when the tab is opened: start from the Project/Post working folder."""
        w = work_var.get().strip()
        add_recent(w)
        wbox['values'] = recent_projects()
        if w and w != st.get('followed'):              # another project was opened (Projects / Project tab)
            st['followed'] = w
            wvar.set(w)
        elif not wvar.get().strip() and (w or wbox['values']):
            wvar.set(w or wbox['values'][0])
        if wvar.get().strip() != st['shown']:
            st['shown'] = wvar.get().strip()
            root.after(50, load)
        else:
            root.after(50, check_new)                # same project: only what is new since
    tidy_text()
    on_show.open_ts = open_ts
    on_show.refresh = check_new
    def names():
        """The tilt series the project has a tomogram of (any version), also before this tab was opened."""
        w = st['work'] or (os.path.abspath(os.path.expanduser(work_var.get().strip())) if work_var.get().strip() else '')
        if not w or not os.path.isdir(w):
            return set(t for t, _ in st['items'])
        if w not in st.setdefault('names', {}):
            st['names'] = {w: set().union(*([set(d) for d in tv.versions(w).values()] or [set()]))}
        out = st['names'][w] | set(t for t, _ in st['items'])
        raw = raw_of()
        return out | set(raw[t] for t in out if t in raw)  # also the raw-data names (green on the maps)
    on_show.names = names
    on_show.src = lambda: project_src()
    on_show.work = lambda: st['work']               # the project open here (the Export tab starts from it)
    on_show.goto_maps = None          # set by the window that has a Maps tab
    return on_show
