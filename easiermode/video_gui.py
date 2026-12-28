# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Video tab of easiermode gui (and easiermode view): a ChimeraX movie of one tomogram with its segmentations.

Set the looks while watching a preview picture (ChimeraX draws it in 1-3 s, off screen): the tomogram as a slice
(a plane: contrast, step, Z range) and each segmentation as a surface (level, colour, step, dust; easymode's are
listed, other .mrc files can be added), the end angle and the clip sweep. Then Make movie (video.py: the same as
`easiermode video`). Copy to this computer first makes it fast when the project is on a network share. Writes only
into <work>/export/ (settings, movies) and the local copy folder; the tomograms are only read.
"""

import os
import threading

from . import projects
from . import tomoview as tv
from . import video


def build(root, nb, tk, ttk, filedialog, messagebox, page, card, FAM, current):
    """Add the tab. current(): the working folder of the project open elsewhere. Returns on_show()."""
    from tkinter import colorchooser
    body = page('Video')
    SMALL = (FAM, 10)
    GRAY, BLUE, RED = '#6B7A90', '#4C7DF0', '#C0392B'
    st = {'work': '', 's': None, 'busy': False, 'stop': False, 'pv_busy': False, 'pv_again': False,
          'after': None, 'loading': False, 'photo': None}
    png = os.path.join(os.path.expanduser('~'), '.easiermode', 'video_preview.png')

    def bgof(w):
        return w['bg'] if 'bg' in w.keys() else 'white'

    # ---------------- project ----------------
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
            load_project()
    ttk.Button(c0, text='Browse...', command=browse).grid(row=0, column=2, padx=(6, 0))
    ttk.Button(c0, text='Open', command=lambda: load_project()).grid(row=0, column=3, padx=(6, 0))
    wbox.bind('<<ComboboxSelected>>', lambda e: load_project())
    wbox.bind('<Return>', lambda e: load_project())
    ttk.Label(c0, text='ChimeraX').grid(row=1, column=0, sticky='w', pady=(6, 0))
    cxvar = tk.StringVar(value=video.chimerax() or '')
    ttk.Entry(c0, textvariable=cxvar).grid(row=1, column=1, sticky='we', pady=(6, 0))

    def pick_cx():
        f = filedialog.askopenfilename(title='The ChimeraX program')
        if f:
            cxvar.set(f)
    ttk.Button(c0, text='Browse...', command=pick_cx).grid(row=1, column=2, padx=(6, 0), pady=(6, 0))
    msg = tk.StringVar(value='')
    tk.Label(c0, textvariable=msg, font=SMALL, fg=GRAY, bg=bgof(c0), justify='left', wraplength=900).grid(
        row=2, column=0, columnspan=4, sticky='w', pady=(6, 0))

    def cx_changed(*a):
        p = cxvar.get().strip()
        if p and os.path.exists(p):
            os.environ['EASIERMODE_CHIMERAX'] = p
    cxvar.trace_add('write', cx_changed)
    cx_changed()

    # ---------------- tomogram ----------------
    _, c1 = card(body, 'Tomogram (a slice moving through Z)')
    bg1 = bgof(c1)
    v = {k: tk.StringVar(value='') for k in ('ts', 'version', 'step', 'lo', 'hi', 'z0', 'z1', 's0', 's1',
                                            'ex', 'ey', 'ez', 'zoom', 'c0', 'c1', 'size')}
    endtomo, spin, clipon, slow = (tk.BooleanVar(value=True), tk.BooleanVar(value=True), tk.BooleanVar(value=True),
                                   tk.BooleanVar(value=False))
    uselocal = tk.BooleanVar(value=False)
    localdir = tk.StringVar(value=video.LOCAL)
    r = ttk.Frame(c1)
    r.grid(row=0, column=0, sticky='w', pady=2)
    ttk.Label(r, text='Tilt series').pack(side='left')
    tsbox = ttk.Combobox(r, textvariable=v['ts'], state='readonly', width=22)
    tsbox.pack(side='left', padx=(6, 16))
    ttk.Label(r, text='Version').pack(side='left')
    vbox = ttk.Combobox(r, textvariable=v['version'], state='readonly', width=28)
    vbox.pack(side='left', padx=(6, 16))
    ttk.Label(r, text='Step').pack(side='left')
    ttk.Combobox(r, textvariable=v['step'], values=('1', '2', '4'), state='readonly', width=3).pack(
        side='left', padx=(6, 0))
    r = ttk.Frame(c1)
    r.grid(row=1, column=0, sticky='w', pady=2)
    ttk.Label(r, text='Contrast: black at').pack(side='left')
    ttk.Entry(r, textvariable=v['lo'], width=9).pack(side='left', padx=4)
    ttk.Label(r, text='white at').pack(side='left')
    ttk.Entry(r, textvariable=v['hi'], width=9).pack(side='left', padx=4)
    ttk.Button(r, text='Auto', command=lambda: redo_auto(('contrast',))).pack(side='left', padx=(6, 0))
    r = ttk.Frame(c1)
    r.grid(row=2, column=0, sticky='w', pady=2)
    ttk.Label(r, text='Z: the slice goes from').pack(side='left')
    ttk.Entry(r, textvariable=v['z0'], width=5).pack(side='left', padx=4)
    ttk.Label(r, text='to').pack(side='left')
    ttk.Entry(r, textvariable=v['z1'], width=5).pack(side='left', padx=4)
    ttk.Label(r, text='   segmentations shown from').pack(side='left')
    ttk.Entry(r, textvariable=v['s0'], width=5).pack(side='left', padx=4)
    ttk.Label(r, text='to').pack(side='left')
    ttk.Entry(r, textvariable=v['s1'], width=5).pack(side='left', padx=4)
    ttk.Button(r, text='Auto', command=lambda: redo_auto(('z',))).pack(side='left', padx=(6, 0))
    zsay = tk.StringVar(value='')
    tk.Label(r, textvariable=zsay, font=SMALL, fg=GRAY, bg=bg1).pack(side='left', padx=8)
    r = ttk.Frame(c1)
    r.grid(row=3, column=0, sticky='w', pady=(8, 2))
    ttk.Checkbutton(r, text='Work on a copy on this computer (much faster when the project is on a network share)',
                    variable=uselocal, command=lambda: reload_ts()).pack(side='left')
    r = ttk.Frame(c1)
    r.grid(row=4, column=0, sticky='w', pady=2)
    ttk.Label(r, text='   copy into').pack(side='left')
    ttk.Entry(r, textvariable=localdir, width=60).pack(side='left', padx=4)

    def pick_local():
        d = filedialog.askdirectory(initialdir=localdir.get() or os.path.expanduser('~'))
        if d:
            localdir.set(d)
    ttk.Button(r, text='Browse...', command=pick_local).pack(side='left')
    lsay = tk.StringVar(value='')
    tk.Label(c1, textvariable=lsay, font=SMALL, fg=GRAY, bg=bg1, justify='left', wraplength=900).grid(
        row=5, column=0, sticky='w')

    # ---------------- segmentations ----------------
    _, c2 = card(body, 'Segmentations (surfaces)')
    bg2 = bgof(c2)
    seg_frame = ttk.Frame(c2)
    seg_frame.pack(anchor='w', fill='x')
    seg_rows = []          # [{'on', 'level', 'dust', 'step', 'color', 'g'}]

    def add_file():
        if not st['s']:
            return
        fs = filedialog.askopenfilenames(title='Segmentation files (.mrc)', initialdir=st['work'] or
                                         os.path.expanduser('~'), filetypes=[('MRC', '*.mrc *.rec *.map'),
                                                                             ('all', '*')])
        for f in fs:
            try:
                g = video.segmentation(f, len(st['s']['segs']))
                g['added'] = True
                st['s']['segs'].append(g)
            except Exception as e:
                messagebox.showerror('Segmentation', '%s:\n%s' % (f, e))
        if fs:
            show_segs()
            if uselocal.get():
                reload_ts(keep=True)
            else:
                changed()
    row = ttk.Frame(c2)
    row.pack(anchor='w', pady=(8, 0))
    ttk.Button(row, text='Add a segmentation file...', command=add_file).pack(side='left')
    tk.Label(row, text='e.g. from AIS or Amira; another grid or pixel size is put on the tomogram\'s grid. Level: '
                       'the surface is drawn where the value is above it (easymode: 0-255, about 128).',
             font=SMALL, fg=GRAY, bg=bg2, justify='left', wraplength=700).pack(side='left', padx=10)

    def show_segs():
        for w in seg_frame.winfo_children():
            w.destroy()
        seg_rows.clear()
        s = st['s']
        if not s:
            return
        for j, txt in enumerate(('Show', 'Name', 'Level', 'Colour', 'Dust (A)', 'Step', '')):
            ttk.Label(seg_frame, text=txt, font=SMALL).grid(row=0, column=j, sticky='w', padx=(0, 10))
        if not s['segs']:
            ttk.Label(seg_frame, text='No segmentations of this tilt series: add a file, or the movie shows only '
                                      'the tomogram.').grid(row=1, column=0, columnspan=7, sticky='w')
        for i, g in enumerate(s['segs']):
            d = {'g': g, 'on': tk.BooleanVar(value=g.get('on', True)), 'level': tk.StringVar(value='%g' % g['level']),
                 'dust': tk.StringVar(value='%g' % g['dust']), 'step': tk.StringVar(value=str(g['step']))}
            ttk.Checkbutton(seg_frame, variable=d['on']).grid(row=i + 1, column=0, sticky='w')
            ttk.Label(seg_frame, text=g['name']).grid(row=i + 1, column=1, sticky='w', padx=(0, 10))
            ttk.Entry(seg_frame, textvariable=d['level'], width=7).grid(row=i + 1, column=2, sticky='w')
            sw = tk.Label(seg_frame, text='      ', bg=g['color'], relief='solid', bd=1, cursor='hand2')
            sw.grid(row=i + 1, column=3, sticky='w')

            def pick_color(e=None, g=g, sw=sw):
                c = colorchooser.askcolor(color=g['color'], title='Colour of %s' % g['name'])
                if c and c[1]:
                    g['color'] = c[1]
                    sw.config(bg=c[1])
                    changed()
            sw.bind('<Button-1>', pick_color)
            ttk.Entry(seg_frame, textvariable=d['dust'], width=7).grid(row=i + 1, column=4, sticky='w')
            ttk.Combobox(seg_frame, textvariable=d['step'], values=('1', '2', '4'), state='readonly',
                         width=3).grid(row=i + 1, column=5, sticky='w')
            if g.get('added'):
                ttk.Button(seg_frame, text='Remove', command=lambda g=g: (st['s']['segs'].remove(g), show_segs(),
                                                                          changed())).grid(row=i + 1, column=6)
            for k in ('on', 'level', 'dust', 'step'):
                d[k].trace_add('write', changed)
            seg_rows.append(d)

    # ---------------- angles and clip ----------------
    _, c3 = card(body, 'End view and clip')
    bg3 = bgof(c3)
    r = ttk.Frame(c3)
    r.pack(anchor='w', pady=2)
    ttk.Label(r, text='End angle (from the top view): turn around').pack(side='left')
    for k, ax in (('ex', 'x'), ('ey', 'y'), ('ez', 'z')):
        ttk.Label(r, text=ax).pack(side='left', padx=(8, 0))
        ttk.Entry(r, textvariable=v[k], width=5).pack(side='left', padx=4)
    ttk.Label(r, text='degrees;   zoom').pack(side='left', padx=(8, 0))
    ttk.Entry(r, textvariable=v['zoom'], width=5).pack(side='left', padx=4)
    r = ttk.Frame(c3)
    r.pack(anchor='w', pady=2)
    ttk.Checkbutton(r, text='the bottom slice of the tomogram in the end view', variable=endtomo).pack(side='left')
    ttk.Checkbutton(r, text='turn the segmentations once around (12 s)', variable=spin).pack(side='left', padx=14)
    r = ttk.Frame(c3)
    r.pack(anchor='w', pady=2)
    ttk.Checkbutton(r, text='clip sweep at the end angle, from', variable=clipon).pack(side='left')
    ttk.Entry(r, textvariable=v['c0'], width=7).pack(side='left', padx=4)
    ttk.Label(r, text='to').pack(side='left')
    ttk.Entry(r, textvariable=v['c1'], width=7).pack(side='left', padx=4)
    ttk.Label(r, text='A').pack(side='left')
    ttk.Button(r, text='Auto', command=lambda: redo_auto(('clip',))).pack(side='left', padx=(6, 0))
    tk.Label(c3, text='Clip position: 0 = through the middle; a higher number cuts more of the front away.',
             font=SMALL, fg=GRAY, bg=bg3).pack(anchor='w')

    # ---------------- preview ----------------
    _, c4 = card(body, 'Preview (drawn by ChimeraX, a few seconds)')
    bg4 = bgof(c4)
    scene = tk.StringVar(value='stack')
    r = ttk.Frame(c4)
    r.pack(anchor='w', pady=2)
    for sc, lab in (('stack', 'Slice at Z + segmentations'), ('segments', 'Segmentations alone'),
                    ('end', 'End view'), ('clip', 'End view, clipped')):
        ttk.Radiobutton(r, text=lab, value=sc, variable=scene, command=lambda: changed()).pack(side='left',
                                                                                               padx=(0, 12))
    r = ttk.Frame(c4)
    r.pack(anchor='w', fill='x', pady=2)
    ttk.Label(r, text='Z').pack(side='left')
    zvar = tk.IntVar(value=0)
    zscale = tk.Scale(r, from_=0, to=100, orient='horizontal', variable=zvar, length=380, showvalue=True,
                      bg=bg4, highlightthickness=0)
    zscale.pack(side='left', padx=(4, 20))
    ttk.Label(r, text='Clip').pack(side='left')
    cvar = tk.IntVar(value=0)
    cscale = tk.Scale(r, from_=-3000, to=3000, resolution=10, orient='horizontal', variable=cvar, length=300,
                      showvalue=True, bg=bg4, highlightthickness=0)
    cscale.pack(side='left', padx=4)
    zscale.bind('<ButtonRelease-1>', lambda e: changed())
    cscale.bind('<ButtonRelease-1>', lambda e: (scene.set('clip'), changed()))
    r = ttk.Frame(c4)
    r.pack(anchor='w', pady=(4, 2))
    autov, quickv = tk.BooleanVar(value=True), tk.BooleanVar(value=True)
    ttk.Button(r, text='Preview', command=lambda: draw()).pack(side='left')
    ttk.Checkbutton(r, text='draw again on every change', variable=autov).pack(side='left', padx=12)
    ttk.Checkbutton(r, text='quick (surfaces at step 2; the movie uses your step)', variable=quickv,
                    command=lambda: changed()).pack(side='left')
    pvsay = tk.StringVar(value='')
    tk.Label(r, textvariable=pvsay, fg=BLUE, bg=bg4, justify='left', wraplength=600).pack(side='left', padx=8)
    pic = tk.Label(c4, bg='black', width=96, height=27)
    pic.pack(anchor='w', pady=(6, 0))

    # ---------------- movie ----------------
    _, c5 = card(body, 'Movie')
    bg5 = bgof(c5)
    r = ttk.Frame(c5)
    r.pack(anchor='w', pady=2)
    ttk.Label(r, text='Size').pack(side='left')
    for sz in ('1280x720', '1920x1080', '3840x2160'):
        ttk.Radiobutton(r, text=sz, value=sz, variable=v['size']).pack(side='left', padx=(6, 6))
    ttk.Checkbutton(r, text='slower through Z (2 frames per slice)', variable=slow).pack(side='left', padx=12)
    info = tk.StringVar(value='Open a project.')
    tk.Label(c5, textvariable=info, fg=BLUE, bg=bg5, justify='left', wraplength=900).pack(anchor='w', pady=(8, 6))
    btns = ttk.Frame(c5)
    btns.pack(anchor='w')

    # ---------------- logic ----------------
    def num(k, typ=float):
        return typ(float(v[k].get().strip()))

    def gather():
        """The settings from the fields (raises ValueError with a readable message)."""
        s = st['s']
        if not s:
            raise ValueError('choose a tilt series')
        try:
            s['step'] = int(v['step'].get() or 1)
            s['contrast'] = [num('lo'), num('hi')]
            nz = s['shape'][0]
            z0, z1, s0, s1 = (num(k, int) for k in ('z0', 'z1', 's0', 's1'))
            s['end'] = {'x': num('ex'), 'y': num('ey'), 'z': num('ez'), 'zoom': num('zoom'), 'tomo': endtomo.get()}
            s['clip'] = {'on': clipon.get(), 'from': num('c0', int), 'to': num('c1', int)}
        except ValueError:
            raise ValueError('a number is missing or not a number')
        if not (0 <= z0 < z1 < nz):
            raise ValueError('Z of the slice: 0 <= from < to <= %d' % (nz - 1))
        if not (0 <= s0 <= s1 < nz):
            raise ValueError('Z of the segmentations: 0 <= from <= to <= %d' % (nz - 1))
        s['tomo_z'], s['seg_z'] = [z0, z1], [s0, s1]
        s['spin'] = spin.get()
        s['size'] = v['size'].get() or '1920x1080'
        s['per_slice'] = 2 if slow.get() else 1
        for d in seg_rows:
            g = d['g']
            try:
                g.update(on=d['on'].get(), level=float(d['level'].get()), dust=float(d['dust'].get()),
                         step=int(d['step'].get() or 1))
            except ValueError:
                raise ValueError('%s: level and dust must be numbers' % g['name'])
        return s

    def fill():
        """The fields from st['s']."""
        s = st['s']
        st['loading'] = True
        try:
            nz = s['shape'][0]
            v['step'].set(str(s['step']))
            v['lo'].set('%.4g' % s['contrast'][0])
            v['hi'].set('%.4g' % s['contrast'][1])
            for k, x in zip(('z0', 'z1', 's0', 's1'), s['tomo_z'] + s['seg_z']):
                v[k].set(str(x))
            e = s['end']
            for k, x in (('ex', e['x']), ('ey', e['y']), ('ez', e['z']), ('zoom', e.get('zoom', 1))):
                v[k].set('%g' % x)
            endtomo.set(e.get('tomo', True))
            spin.set(s.get('spin', True))
            clipon.set(s['clip'].get('on', True))
            v['c0'].set(str(s['clip']['from']))
            v['c1'].set(str(s['clip']['to']))
            v['size'].set(s.get('size', '1920x1080'))
            slow.set(s.get('per_slice', 1) > 1)
            zsay.set('(the tomogram has %d slices, 0-%d)' % (nz, nz - 1))
            zscale.config(to=nz - 1)
            zvar.set((s['seg_z'][0] + s['seg_z'][1]) // 2)
            m = max(abs(s['clip']['from']), abs(s['clip']['to'])) * 2 or 3000
            cscale.config(from_=-m, to=m)
            cvar.set(0)
            show_segs()
        finally:
            st['loading'] = False

    def say_length():
        try:
            s = gather()
            n = video.frames(s)
            info.set('The movie: about %d s (%d frames at 30 per second), %s, into %s' % (
                n // 30, n, s['size'], video.out_dir(st['work'], s)))
            go.config(state='normal' if not st['busy'] else 'disabled')
            return True
        except ValueError as e:
            info.set('ERROR: %s' % e)
            go.config(state='disabled')
            return False

    def changed(*a):
        if st['loading'] or not st['s']:
            return
        if not say_length():
            return
        if autov.get():
            if st['after']:
                root.after_cancel(st['after'])
            st['after'] = root.after(700, draw)

    def draw():
        st['after'] = None
        if not st['s'] or not say_length():
            return
        if st['pv_busy']:
            st['pv_again'] = True
            return
        if not video.chimerax():
            pvsay.set('ChimeraX not found: give the program above (Browse...).')
            return
        s = gather()
        import copy
        s = copy.deepcopy(s)
        sc, z, c, quick = scene.get(), zvar.get(), cvar.get(), quickv.get()
        st['pv_busy'] = True
        pvsay.set('Drawing ...')
        os.makedirs(os.path.dirname(png), exist_ok=True)

        def job():
            import time
            t0 = time.time()
            try:
                ok, m = video.preview(s, png, sc, z, c, quick=quick)
            except Exception as e:
                ok, m = False, str(e)
            root.after(0, drawn, ok, m, time.time() - t0)
        threading.Thread(target=job, daemon=True).start()

    def drawn(ok, m, sec):
        st['pv_busy'] = False
        if ok:
            from PIL import Image
            im = Image.open(png).convert('RGB')
            im.thumbnail((960, 540))
            st['photo'] = tk.PhotoImage(data=b'P6 %d %d 255\n' % im.size + im.tobytes(), format='PPM')
            pic.config(image=st['photo'], width=im.size[0], height=im.size[1])
            pvsay.set('Done (%.1f s): %s' % (sec, video.SCENE_TEXT.get(scene.get(), '')))
        else:
            pvsay.set('ERROR: %s' % m)
        if st['pv_again']:
            st['pv_again'] = False
            draw()

    def redo_auto(what):
        if not st['s']:
            return
        try:
            gather()
        except ValueError:
            pass
        video.auto(st['s'], what)
        fill()
        changed()

    def reload_ts(keep=False):
        """Load the settings of the chosen tilt series (saved, else defaults); keep: the current ones (only make
        or drop the local copy)."""
        ts, ver = v['ts'].get(), v['version'].get()
        if not st['work'] or not ts:
            return
        if keep and st['s']:
            try:
                s = video.original(gather())
            except ValueError:
                s = video.original(st['s'])
        else:
            s = video.load(st['work'], ts)
            how = 'saved settings'
            if s and s.get('added'):
                how += ' + new segmentations found: %s' % ', '.join(s['added'])
            if not s or (ver and s.get('version') != ver) or not os.path.exists(s.get('tomo', '')):
                try:
                    s = video.defaults(st['work'], ts, ver or None)
                    how = 'default settings'
                except Exception as e:
                    info.set('ERROR: %s' % e)
                    return
            lsay.set('%s, %s' % (how, s['tomo']))
        if not uselocal.get():
            st['s'] = s
            v['version'].set(s['version'])
            fill()
            changed()
            return
        st['busy'] = True
        go.config(state='disabled')
        dest = localdir.get().strip() or video.LOCAL

        def job():
            try:
                t = video.local_copy(s, dest, say=lambda m: root.after(0, lsay.set, m))
                root.after(0, copied, t, None)
            except Exception as e:
                root.after(0, copied, s, e)
        threading.Thread(target=job, daemon=True).start()

    def copied(s, err):
        st['busy'] = False
        st['s'] = s
        v['version'].set(s['version'])
        lsay.set('ERROR copying: %s (working on the original files)' % err if err else
                 'Working on the copy in %s (the original is only read).' % s.get('local', ''))
        fill()
        changed()

    def save_settings():
        try:
            p = video.save(st['work'], gather())
            info.set('Saved: %s (easiermode video uses it, and this tab opens it next time).' % p)
        except Exception as e:
            info.set('ERROR: %s' % e)

    def make():
        if st['busy'] or not st['s']:
            return
        try:
            s = gather()
        except ValueError as e:
            info.set('ERROR: %s' % e)
            return
        if not video.chimerax():
            info.set('ChimeraX not found: give the program above (Browse...).')
            return
        import copy
        s = copy.deepcopy(s)
        video.save(st['work'], s)
        st.update(busy=True, stop=False)
        go.config(state='disabled')
        stop_btn.config(state='normal')
        n = video.frames(s)
        import time
        t0 = time.time()

        def tick():
            if st['busy']:
                info.set('Making the movie with ChimeraX ... %d s so far (%d frames; its window closes by itself).'
                         % (time.time() - t0, n))
                root.after(1000, tick)

        def job():
            try:
                ok, m = video.make(st['work'], s, stop=lambda: st['stop'])
                m = ('Done (%d s): %s' % (time.time() - t0, m)) if ok else 'FAILED: %s' % m
            except Exception as e:
                m = 'ERROR: %s' % e
            root.after(0, finished, m)
        tick()
        threading.Thread(target=job, daemon=True).start()

    def finished(m):
        st['busy'] = False
        stop_btn.config(state='disabled')
        go.config(state='normal')
        info.set(m)

    def stop():
        st['stop'] = True
        info.set('Stopping ...')

    def open_folder():
        if not st['s']:
            return
        f = video.out_dir(st['work'], st['s'])
        if not os.path.isdir(f):
            info.set('Nothing made yet: %s' % f)
            return
        import subprocess
        import sys
        try:
            subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', f])
        except OSError as e:
            info.set('Could not open %s: %s' % (f, e))
    ttk.Button(btns, text='Save settings', command=save_settings).pack(side='left')
    go = ttk.Button(btns, text='Make movie', command=make, style='Accent.TButton', state='disabled')
    go.pack(side='left', padx=6)
    stop_btn = ttk.Button(btns, text='Stop', command=stop, state='disabled')
    stop_btn.pack(side='left')
    ttk.Button(btns, text='Open the folder', command=open_folder).pack(side='left', padx=6)

    for k in ('step', 'lo', 'hi', 'z0', 'z1', 's0', 's1', 'ex', 'ey', 'ez', 'zoom', 'c0', 'c1', 'size'):
        v[k].trace_add('write', changed)
    for x in (endtomo, spin, clipon, slow):
        x.trace_add('write', changed)
    tsbox.bind('<<ComboboxSelected>>', lambda e: reload_ts())
    vbox.bind('<<ComboboxSelected>>', lambda e: reload_ts())

    def load_project(*a):
        w = os.path.abspath(os.path.expanduser(wvar.get().strip())) if wvar.get().strip() else ''
        if not w or not os.path.isdir(w):
            st['work'] = ''
            msg.set('Give the working folder of a project (the one with easiermode.yaml).')
            return
        st['work'] = w
        projects.add(w)
        wbox['values'] = projects.recent()
        labels = [lab for lab, _ in tv.sources(w)]
        vbox['values'] = labels
        seg = tv.segmentations(w)
        names = sorted({ts for _, rel in tv.sources(w) for ts, _ in tv.tomograms(w, rel)})
        tsbox['values'] = names
        cx = video.chimerax()
        msg.set('%d tilt series, %d with segmentations; versions: %s. ChimeraX: %s' % (
            len(names), len(seg), ', '.join(labels) or 'none', cx or 'NOT FOUND (install it or give it above)'))
        if v['ts'].get() not in names:
            v['ts'].set(next((n for n in names if n in seg), names[0] if names else ''))
        v['version'].set('')
        reload_ts()

    def on_show():
        wbox['values'] = projects.recent()
        w = (current() or '').strip()
        if w and w != st.get('followed'):
            st['followed'] = w
            wvar.set(w)
            load_project()
        elif not st['work'] and wbox['values']:
            wvar.set(wbox['values'][0])
            load_project()
    return on_show
