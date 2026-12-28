# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""The Maps tab of easiermode gui (and easiermode view / easiermode maps): SerialEM maps (grid and lamella montages)
stitched, without IMOD, with the tilt series drawn where they were taken.

build(...) puts the viewer into a frame (the Maps tab); open_window(...) puts it into a window of its own. Give the
folder where SerialEM wrote the maps (the raw dataset folder: project.src of easiermode.yaml) or one .mrc file (its
folder is listed and the file is shown; a file that is not a montage, e.g. a single view image, shows its slices).
Pick a map and, for a file with several montages (a polygon map: one per lamella), which one.

Tilt series: their stage positions (PACEtomo's *_tgts.txt, else the least tilted image of their .mdoc) are put on
the map with the map's navigator item (.nav in the same folder). "Fit to map" (on by default) then moves them all
by the same small amount when PACEtomo's target pictures (*_tgt_NNN.mrc) show the map picture is off from the stage
(mapfit.py); the line under the list says by how much, or why they were not moved. Click a marker or a name in the
list to select it;
double-click (or "View tomogram") opens its tomogram in a window of its own, when the project has one. A tomogram's
window has "Show on map": a map window opens on the finest map the tilt series lies on, with it in the middle.

"View pictures" (off by default): the pictures in the navigator with pixels as fine as the map's or finer (e.g.
PACEtomo's View picture of each area, TS_N_tgt_001_view.mrc, on a Search picture of a grid square, where cells are hard
to see, or on a lamella map, as the lamella was just before its tilt series)
are laid on the map where the navigator puts them (within about 0.5 um), outlined in blue. They are read only when
the box is ticked, once per map, at full size (up to LAY_SIZE), and drawn at the screen's pixels: zoomed in they are
as sharp as the file, not as coarse as the map under them; zoomed out a smoothly binned copy is used (no aliasing).

Mouse wheel: zoom; drag: move; double-click on the map: whole map; the sliders set the contrast; "Save PNG..."
writes what is shown (with the markers when they are on). The map files are only read.
"""

import math
import os
import threading

from . import mapfit
from . import mapview as mv

VIEW_W, VIEW_H = 820, 560
LAY_SIZE = 4096          # laid pictures (View pictures) are kept binned to this longest side (K3 View: unbinned)
LAY = '#7FD1FF'
MAX_SIZE = 4096          # stitched maps are binned to this longest side; zoomed in, the part shown is read again
ZOOM_PX = 8              # the most zoom: one pixel of the file is this many screen pixels
LAY_ZOOM_PX = 4          # with View pictures on: one pixel of the finest of them is up to this many screen pixels
HAVE, NOT = '#3BB273', '#F2C14E'     # marker colours: tomogram in the project / not (yet)
PICK = '#FF5A5A'


def project_src(work):
    """The raw dataset folder of a project (project.src of <work>/easiermode.yaml), '' if none."""
    y = os.path.join(os.path.expanduser(work or ''), 'easiermode.yaml')
    if not work or not os.path.isfile(y):
        return ''
    try:
        import yaml
        with open(y) as fh:
            src = str(((yaml.safe_load(fh) or {}).get('project') or {}).get('src') or '')
        from .projects import here
        return here(src)                    # the same share mounted elsewhere (e.g. /Volumes/<share> on a Mac)
    except Exception:
        return ''


def match(ts, names):
    """The tomogram of names for tilt series ts (same name, or the same with the zeros easiermode link adds to the
    TS number: TS_5_ts_003 on the map = TS_05_ts_003 in the working folder), or None."""
    return mv.same_ts(ts, names)


def build(parent, root, tk, ttk, filedialog, messagebox, FAM, folder='', on_ts=None, have=None, bg='white',
          close=None, goto_ts=None):
    """The viewer in frame parent. on_ts(ts): open that tilt series' tomogram (True if it did); have(): the tilt
    series names the project has tomograms of (green markers). close: a Close button calls it (a window).
    goto_ts: open on the map this tilt series lies on, with it selected.
    Returns open_path(path, ts=None): show a folder or a .mrc file (looks at once); ts: and go to that tilt series."""
    import numpy as np
    from PIL import Image, ImageDraw
    GRAY = '#6B7A90'
    st = {'maps': [], 'want': '', 'img': None, 'sample': None, 'gen': 0, 'cache': {}, 'photo': None,
          'zoom': 1.0, 'u': 0.5, 'v': 0.5, 'marks': [], 'pick': None, 'navs': {}, 'view': None}

    row = tk.Frame(parent, bg=bg)
    row.pack(fill='x', pady=(0, 4))
    tk.Label(row, text='Folder', bg=bg).pack(side='left')
    fvar = tk.StringVar(value='')
    fbox = ttk.Entry(row, textvariable=fvar, width=60)
    fbox.pack(side='left', padx=6, fill='x', expand=True)
    fbox.bind('<Return>', lambda e: scan())

    def browse():
        d = filedialog.askdirectory(parent=parent, initialdir=fvar.get() or os.path.expanduser('~'))
        if d:
            fvar.set(d)
            scan()
    ttk.Button(row, text='Browse...', command=browse).pack(side='left')

    def open_file():
        f = filedialog.askopenfilename(parent=parent, initialdir=fvar.get() or os.path.expanduser('~'),
                                       filetypes=[('MRC', '*.mrc *.st *.map'), ('all', '*')])
        if f:
            open_path(f)
    ttk.Button(row, text='Open a file...', command=open_file).pack(side='left', padx=(6, 0))
    ttk.Button(row, text='Look', command=lambda: scan()).pack(side='left', padx=(6, 0))

    row2 = tk.Frame(parent, bg=bg)
    row2.pack(fill='x', pady=4)
    tk.Label(row2, text='Map', bg=bg).pack(side='left')
    mvar = tk.StringVar(value='')
    mbox = ttk.Combobox(row2, textvariable=mvar, state='readonly', width=36)
    mbox.pack(side='left', padx=(6, 16))
    slab = tk.StringVar(value='Montage')
    tk.Label(row2, textvariable=slab, bg=bg).pack(side='left')
    svar = tk.StringVar(value='')
    sbox = ttk.Combobox(row2, textvariable=svar, state='readonly', width=6)
    sbox.pack(side='left', padx=6)
    ttk.Button(row2, text='<', width=3, command=lambda: step(-1)).pack(side='left')
    ttk.Button(row2, text='>', width=3, command=lambda: step(1)).pack(side='left', padx=(4, 0))
    marks_on = tk.BooleanVar(value=True)
    ttk.Checkbutton(row2, text='Tilt series', variable=marks_on, command=lambda: redraw()).pack(side='left',
                                                                                                 padx=(16, 0))
    names_on = tk.BooleanVar(value=True)
    ttk.Checkbutton(row2, text='names', variable=names_on, command=lambda: redraw()).pack(side='left', padx=(6, 0))
    fit_on = tk.BooleanVar(value=True)
    ttk.Checkbutton(row2, text='Fit to map', variable=fit_on, command=lambda: fit_changed()).pack(side='left',
                                                                                                  padx=(6, 0))
    views_on = tk.BooleanVar(value=False)
    ttk.Checkbutton(row2, text='View pictures', variable=views_on, command=lambda: views_changed()).pack(
        side='left', padx=(6, 0))
    info = tk.StringVar(value='')
    tk.Label(row2, textvariable=info, font=(FAM, 10), fg=GRAY, bg=bg).pack(side='left', padx=12)

    mid = tk.Frame(parent, bg=bg)
    mid.pack(fill='both', expand=True, pady=4)
    cv = tk.Canvas(mid, width=VIEW_W, height=VIEW_H, bg='black', highlightthickness=0, cursor='fleur')
    cv.pack(side='left', fill='both', expand=True)
    side = tk.Frame(mid, bg=bg)
    side.pack(side='left', fill='y', padx=(8, 0))
    lab = tk.StringVar(value='Tilt series on this map')
    tk.Label(side, textvariable=lab, font=(FAM, 10, 'bold'), bg=bg).pack(anchor='w')
    lst = tk.Listbox(side, width=22, height=18, exportselection=False, activestyle='none')
    lst.pack(fill='y', expand=True, pady=(2, 4))
    opn = ttk.Button(side, text='View tomogram', command=lambda: open_pick())
    opn.pack(fill='x')
    if on_ts is None:
        opn.state(['disabled'])
    tk.Label(side, text='green: has a tomogram\nyellow: no tomogram yet', font=(FAM, 9), fg=GRAY, bg=bg,
             justify='left').pack(anchor='w', pady=(4, 0))
    fitmsg = tk.StringVar(value='')
    tk.Label(side, textvariable=fitmsg, font=(FAM, 9), fg=GRAY, bg=bg, justify='left', wraplength=180).pack(
        anchor='w', pady=(6, 0))
    vmsg = tk.StringVar(value='')
    tk.Label(side, textvariable=vmsg, font=(FAM, 9), fg=GRAY, bg=bg, justify='left', wraplength=180).pack(
        anchor='w', pady=(6, 0))

    row3 = tk.Frame(parent, bg=bg)
    row3.pack(fill='x', pady=(4, 0))
    tk.Label(row3, text='Contrast  dark', bg=bg).pack(side='left')
    lo = tk.DoubleVar(value=1.0)
    hi = tk.DoubleVar(value=99.8)
    ttk.Scale(row3, from_=0, to=60, variable=lo, command=lambda v: redraw()).pack(side='left', padx=6)
    tk.Label(row3, text='bright', bg=bg).pack(side='left')
    ttk.Scale(row3, from_=40, to=100, variable=hi, command=lambda v: redraw()).pack(side='left', padx=6)
    ttk.Button(row3, text='Auto', command=lambda: auto()).pack(side='left', padx=6)
    ttk.Button(row3, text='Save PNG...', command=lambda: save_png()).pack(side='left', padx=6)
    if close:
        ttk.Button(row3, text='Close', command=close).pack(side='left', padx=6)
    tk.Label(row3, text='wheel: zoom   drag: move   double-click: whole map / open a tilt series   Auto: contrast '
                        'of what is shown', font=(FAM, 10),
             fg=GRAY, bg=bg).pack(side='left', padx=12)

    def alive():
        try:
            return bool(parent.winfo_exists())
        except tk.TclError:
            return False

    def message(text):
        cv.delete('all')
        cv.create_text(max(cv.winfo_width(), VIEW_W) // 2, max(cv.winfo_height(), VIEW_H) // 2, text=text,
                       fill='white', font=(FAM, 12), width=VIEW_W - 80)

    def open_path(path, ts=None):
        path = os.path.abspath(os.path.expanduser(path)) if path else ''
        st['goto_ts'] = ts
        fvar.set(path)
        scan()

    def scan():
        d = os.path.expanduser(fvar.get().strip())
        if not d:
            message('Give the folder where SerialEM wrote the maps (the raw dataset folder), then "Look"; or '
                    '"Open a file..." for one map or image.')
            return
        if os.path.isfile(d):                            # a file path: list its folder, show this file
            st['want'], d = os.path.abspath(d), os.path.dirname(os.path.abspath(d))
            fvar.set(d)
        message('looking for SerialEM maps in %s ...' % d)

        def job():
            if d not in st['navs']:                       # navigator and targets: read once per folder
                try:
                    st['navs'][d] = (mv.nav_maps(d), mv.targets(d))
                except Exception:
                    st['navs'][d] = ({}, {})
            found = mv.maps(d, st['navs'][d][0]) if d else []      # with single-picture maps the navigator has
            loc = None
            if st.get('goto_ts'):                         # the finest map the wanted tilt series lies on
                try:
                    loc = mv.where(d, st['goto_ts'], st['navs'][d][0], st['navs'][d][1], found)
                except Exception:
                    loc = None
            root.after(0, scanned, d, found, loc)
        threading.Thread(target=job, daemon=True).start()

    def scanned(d, found, loc=None):
        if not alive():
            return
        st['folder'] = d
        want = st.pop('want', '')
        st['want'] = ''
        if want and want not in [p for p, _ in found]:       # a file that is not a montage: shown by itself
            try:
                found = [(want, len(mv.sections(want)[1]))] + found
            except Exception as e:
                message('cannot read %s: %s' % (want, e))
                return
        st['maps'] = found
        mbox['values'] = ['%s  (%d %s)' % (os.path.basename(p), n, ('montage' if mv.is_montage(p) else 'slice') +
                                           ('' if n == 1 else 's')) for p, n in found]
        if not found:
            mvar.set('')
            sbox['values'] = []
            set_marks([])
            st.update(fit=None, marks0=[])
            fitmsg.set('')
            message('No SerialEM montage maps (a .mrc with its .mdoc saying Montage = 1) in\n%s' % d)
            return
        nav = st['navs'].get(d, ({}, {}))[0]
        known = [j for j, (p, _) in enumerate(found) if any(k[0] == os.path.basename(p) for k in nav)]
        i = [p for p, _ in found].index(want) if want in [p for p, _ in found] else (known or [0])[0]
        if loc and loc[0] in [p for p, _ in found]:
            i = [p for p, _ in found].index(loc[0])
            st['goto_sec'] = loc[1]
        elif st.get('goto_ts'):
            st['why'] = '(%s: not on a map of the navigator here)' % st['goto_ts']   # said after the map is shown
            st['goto_ts'] = None
        mbox.current(i)                                   # first a map the navigator knows (with tilt series)
        pick()

    def current():
        i = mbox.current()
        return st['maps'][i] if 0 <= i < len(st['maps']) else (None, 0)

    def pick(*a):
        p, n = current()
        if not p:
            return
        kind, secs = mv.sections(p)
        slab.set('Montage' if kind == 'montage' else 'Slice')
        sbox['values'] = [str(s + 1) for s in secs]
        g = st.pop('goto_sec', None)
        svar.set(str(g + 1) if g is not None and str(g + 1) in sbox['values'] else sbox['values'][0])
        load()
    mbox.bind('<<ComboboxSelected>>', pick)
    sbox.bind('<<ComboboxSelected>>', lambda e: load())

    def step(d):
        vals = list(sbox['values'])
        if svar.get() in vals:
            i = vals.index(svar.get()) + d
            if 0 <= i < len(vals):
                svar.set(vals[i])
                load()

    def load():
        p, n = current()
        if not p or not svar.get():
            return
        sec = int(svar.get()) - 1
        st['gen'] += 1
        gen = st['gen']
        key = (p, sec, os.path.getmtime(p))
        if key in st['cache']:
            show(gen, p, sec, *st['cache'][key])
            return
        message('reading %s, %s %d ...' % (os.path.basename(p), slab.get().lower(), sec + 1))
        nav, tgts = st['navs'].get(st.get('folder'), ({}, {}))

        def job():
            try:
                img, b = mv.picture(p, sec, max_size=MAX_SIZE, raw=True)
            except Exception as e:
                root.after(0, lambda: alive() and message('cannot read %s: %s' % (p, e)))
                return
            try:
                marks = mv.on_map(p, sec, nav=nav, tgts=tgts, b=b) if nav and tgts else []
            except Exception:
                marks = []
            root.after(0, done, gen, key, p, sec, img, b, marks)
        threading.Thread(target=job, daemon=True).start()

    def done(gen, key, p, sec, img, b, marks):
        if not alive():
            return
        st['cache'] = {key: (img, b, marks)}           # one map in memory (up to about 70 MB)
        show(gen, p, sec, img, b, marks)

    def show(gen, p, sec, img, b, marks):
        if gen != st['gen']:
            return
        st['img'] = img
        st.update(src=(p, sec, b), imgid=st.get('imgid', 0) + 1, hi=None)
        cov = img[::4, ::4]
        st['sample'] = np.sort(cov[cov != 0].ravel()) if (cov != 0).any() else np.array([0.0, 1.0])
        st.update(zoom=1.0, u=0.5, v=0.5)
        px = mv.stage_info(p + '.mdoc').get(sec, (0, 0, 0))[2] if mv.is_montage(p) else 0
        h, w = img.shape
        info.set('%d x %d px shown (binned %d)%s%s' % (w, h, b, ', %.1f um wide' % (w * b * px / 1e4) if px else '',
                                                       '   ' + st.pop('why') if st.get('why') else ''))
        set_marks(marks)
        st['lays_now'] = None
        ts = st.pop('goto_ts', None)
        ts = mv.same_ts(ts, [t for t, _, _ in marks]) if ts else None    # the name the map uses
        if ts:
            select(ts, centre=True)
        redraw()
        start_fit(gen, p, sec, img, b, marks)
        start_views(gen)

    # ---- fit the markers to the map picture (mapfit) ----
    def start_fit(gen, p, sec, img, b, marks):
        st['marks0'], st['fit'] = marks, None
        if not marks:
            fitmsg.set('')
            return
        key = (p, sec, b)
        if key in st.setdefault('fits', {}):
            fitted(gen, st['fits'][key])
            return
        item = st['navs'].get(st.get('folder'), ({}, {}))[0].get((os.path.basename(p), sec))
        fitmsg.set('Fit to map: comparing the target pictures with the map ...')

        def job():
            try:
                r = mapfit.fit(img, b, marks, item, os.path.dirname(p)) if item else \
                    {'ok': False, 'why': 'the map is not in the navigator'}
            except Exception as e:
                r = {'ok': False, 'why': 'error: %s' % e}
            root.after(0, lambda: alive() and fitted(gen, r, key))
        threading.Thread(target=job, daemon=True).start()

    def fitted(gen, r, key=None):
        if key:
            st['fits'][key] = r
        if gen != st['gen']:
            return
        st['fit'] = r
        apply_fit()

    def apply_fit():
        r, m0 = st.get('fit'), st.get('marks0') or []
        if r and r.get('ok') and fit_on.get():
            st['marks'] = [(ts, c + r['dx'], rr + r['dy']) for ts, c, rr in m0]
            ud, lr = r['down_um'], r['right_um']
            fitmsg.set('Fit to map: points moved %.2f um %s, %.2f um %s to match the map (%d of %d target pictures '
                       'agree). Grey dots: where the stage says.' % (abs(ud), 'down' if ud > 0 else 'up', abs(lr),
                                                                     'right' if lr > 0 else 'left', r['agree'],
                                                                     r['used']))
        else:
            st['marks'] = list(m0)
            if r and r.get('ok'):
                fitmsg.set('Fit to map is off: points where the stage says (the map would move them %.2f um).' %
                           math.hypot(r['down_um'], r['right_um']))
            elif r:
                fitmsg.set('Points not moved: %s.' % r.get('why', ''))
        redraw()

    def fit_changed():
        if st.get('fit') is None:
            fitmsg.set('Fit to map: %s; open a map to use it.' % ('on' if fit_on.get() else 'off'))
            return
        apply_fit()

    # ---- finer navigator pictures (View pictures) laid on the map ----
    def start_views(gen):
        """Tick on: find the finer pictures on the shown map, read them (once per map) and lay them on it."""
        st['lays_now'] = None
        if not views_on.get() or st['img'] is None:
            vmsg.set('')
            return
        p, sec, b = st['src']
        key = (p, sec, b)
        if key in st.setdefault('lays', {}):
            views_read(gen, key, st['lays'][key], '')
            return
        nav = st['navs'].get(st.get('folder'), ({}, {}))[0]
        mitem = nav.get((os.path.basename(p), sec))
        if not mitem:
            vmsg.set('View pictures: this map is not in the navigator (.nav), so where they go is not known.')
            return
        try:
            found = mv.finer(nav, p, sec)
        except Exception as e:
            vmsg.set('View pictures: error: %s' % e)
            return
        if not found:
            st['lays'][key] = []
            views_read(gen, key, [], '')
            return
        img, frm = st['img'], mv.frame(p, sec)
        vmsg.set('View pictures: reading 0 of %d ...' % len(found))

        def job():
            out, bad = [], []
            for i, (vp, vs, vi) in enumerate(found):
                root.after(0, lambda i=i: alive() and gen == st['gen'] and
                           vmsg.set('View pictures: reading %d of %d ...' % (i + 1, len(found))))
                try:
                    out.append(lay_one(vp, vs, vi, mitem, frm, b, img))
                except Exception as e:
                    bad.append('%s (%s)' % (os.path.basename(vp), e))
            root.after(0, lambda: alive() and views_read(gen, key, [v for v in out if v], '; '.join(bad)))
        threading.Thread(target=job, daemon=True).start()

    def lay_one(vp, vs, vi, mitem, frm, b, img):
        """One finer picture, ready to draw: its picture, where it goes, and its contrast turned to the map's."""
        src, bv = mv.picture(vp, vs, max_size=LAY_SIZE, raw=True)
        frmv = mv.frame(vp, vs)
        corners = mv.outline(vi, frmv, mitem, frm, b)
        cs, rs = [c for c, _ in corners], [r for _, r in corners]
        H, W = img.shape
        c0, c1 = max(0, int(min(cs))), min(W, int(max(cs)) + 2)
        r0, r1 = max(0, int(min(rs))), min(H, int(max(rs)) + 2)
        if c1 <= c0 or r1 <= r0:
            return None
        rr, cc = np.mgrid[r0:r1, c0:c1]
        vals, ins = mv.lay(src, bv, frmv, vi, mitem, frm, b, cc, rr)
        under = img[r0:r1, c0:c1]
        ok = ins & (under != 0)
        g, o = 1.0, 0.0
        if ok.sum() > 50:                          # the picture's 5..95 % range -> the map's there
            v5, v95 = np.percentile(vals[ok], (5, 95))
            m5, m95 = np.percentile(under[ok], (5, 95))
            g = (m95 - m5) / max(v95 - v5, 1e-6)
            o = m5 - g * v5
        pyr = [(src, bv)]                          # smoothly binned copies, for zoomed-out views (no aliasing)
        while min(pyr[-1][0].shape) >= 64:
            a = pyr[-1][0]
            h2, w2 = a.shape[0] // 2, a.shape[1] // 2
            pyr.append((a[:2 * h2, :2 * w2].reshape(h2, 2, w2, 2).mean(axis=(1, 3)), pyr[-1][1] * 2))
        span = math.hypot(corners[1][0] - corners[0][0], corners[1][1] - corners[0][1])   # its width on the map
        return {'name': os.path.basename(vp), 'src': src, 'bv': bv, 'frm': frmv, 'item': vi, 'mitem': mitem,
                'mfrm': frm, 'b': b, 'g': g, 'o': o, 'box': (c0, r0, c1, r1), 'corners': corners, 'pyr': pyr,
                'px_per_map_px': src.shape[1] / max(span, 1e-6)}

    def views_read(gen, key, lays, bad):
        st['lays'] = {key: lays}                    # the pictures of one map in memory
        if gen != st['gen'] or not views_on.get():
            return
        st['lays_now'] = lays
        if lays:
            names = []
            for v in lays:                          # TS_6_tgt_001_view.mrc -> TS_6; other files by name, once
                n = v['name'].split('_tgt_')[0]
                if n not in names:
                    names.append(n)
            vmsg.set('View pictures: %d laid on this map (outlined in blue): %s%s' % (
                len(lays), ', '.join(names[:6]) + (' ...' if len(names) > 6 else ''),
                '. Not read: %s' % bad if bad else ''))
        else:
            vmsg.set('View pictures: none on this map%s.' % (' (not read: %s)' % bad if bad else
                                                             ' (no navigator picture with much finer pixels lies '
                                                             'on it)'))
        redraw()

    def views_changed():
        if st['img'] is None:
            vmsg.set('View pictures: %s; open a map to use it.' % ('on' if views_on.get() else 'off'))
            return
        if views_on.get():
            start_views(st['gen'])
        else:
            st['lays_now'] = None
            vmsg.set('')
            redraw()

    def lay_shift():
        """The laid pictures move with the tilt series markers when Fit to map moved them."""
        r = st.get('fit')
        return (r['dx'], r['dy']) if r and r.get('ok') and fit_on.get() else (0.0, 0.0)

    def laid(crop, key):
        """crop (the shown part: picture pixels x0, y0, cw, ch of key) with the laid pictures drawn in."""
        lays = st.get('lays_now') if views_on.get() else None
        if not lays:
            return crop
        dx, dy = lay_shift()
        hi_ = st.get('hi')
        ck = (key, crop.shape, id(lays), dx, dy, bool(hi_ and hi_[0] == key))     # map read again since: redo
        if st.get('comp') and st['comp'][0] == ck:
            return st['comp'][1]
        _, x0, y0, cw, ch = key
        R, C = crop.shape
        out = np.array(crop, dtype=np.float32, copy=True)
        for v in lays:
            c0, r0, c1, r1 = v['box']
            c0, c1, r0, r1 = c0 + dx, c1 + dx, r0 + dy, r1 + dy
            if c1 < x0 or c0 > x0 + cw or r1 < y0 or r0 > y0 + ch:
                continue
            j0, j1 = max(0, int((c0 - x0) * C / cw)), min(C, int((c1 - x0) * C / cw) + 2)
            i0, i1 = max(0, int((r0 - y0) * R / ch)), min(R, int((r1 - y0) * R / ch) + 2)
            if j1 <= j0 or i1 <= i0:
                continue
            jj, ii = np.meshgrid(np.arange(j0, j1), np.arange(i0, i1))
            cols = x0 + (jj + 0.5) * cw / float(C) - 0.5 - dx
            rows = y0 + (ii + 0.5) * ch / float(R) - 0.5 - dy
            pyr = v.get('pyr') or [(v['src'], v['bv'])]
            ratio = v.get('px_per_map_px', 1.0) * cw / float(C)        # picture pixels per pixel drawn
            lv = min(len(pyr) - 1, int(math.log2(ratio))) if ratio >= 2 else 0
            src, bv = pyr[lv]
            vals, ins = mv.lay(src, bv, v['frm'], v['item'], v['mitem'], v['mfrm'], v['b'], cols, rows)
            sub = out[i0:i1, j0:j1]
            sub[ins] = np.maximum(vals[ins] * v['g'] + v['o'], 1e-3)
        st['comp'] = (ck, out)
        return out

    # ---- tilt series markers and list ----
    def colour(ts):
        try:
            names = set(have() if have else ())
        except Exception:
            names = set()
        return HAVE if match(ts, names) else NOT

    def set_marks(marks):
        st['marks'], st['pick'] = marks, None
        lst.delete(0, 'end')
        for i, (ts, _, _) in enumerate(marks):
            lst.insert('end', ts)
            lst.itemconfigure(i, foreground='#2E7D4F' if colour(ts) == HAVE else '#1F2A44')
        p, _ = current()
        if marks:
            lab.set('Tilt series on this map: %d' % len(marks))
        elif p and not st['navs'].get(st.get('folder'), ({}, {}))[0]:
            lab.set('No navigator (.nav) here:\nno tilt series positions')
        else:
            lab.set('No tilt series on this map')

    def select(ts, centre=False):
        st['pick'] = ts
        names = [t for t, _, _ in st['marks']]
        if ts in names:
            i = names.index(ts)
            lst.selection_clear(0, 'end')
            lst.selection_set(i)
            lst.see(i)
            if centre and st['img'] is not None:
                _, c, r = st['marks'][i]
                H, W = st['img'].shape
                st.update(zoom=max(st['zoom'], 4.0), u=c / float(W), v=r / float(H))
        redraw()

    def open_pick():
        ts = st['pick']
        if not ts or on_ts is None:
            return
        try:
            ts = match(ts, set(have())) or ts if have else ts     # the working folder's name of it
        except Exception:
            pass
        if not on_ts(ts):
            info.set('%s: no tomogram of it in the project (open the project in the Tomograms tab first)' % ts)

    lst.bind('<<ListboxSelect>>', lambda e: lst.curselection() and select(lst.get(lst.curselection()[0]), True))
    lst.bind('<Double-Button-1>', lambda e: open_pick())

    def scale(width, height):
        """Screen pixels per picture pixel: the whole map fits at zoom 1."""
        H, W = st['img'].shape
        return min(width / float(W), height / float(H)) * st['zoom']

    def max_zoom(width, height):
        """Zoom in until one pixel of the file is ZOOM_PX screen pixels (at least 16x); with View pictures on,
        also until one pixel of the finest of them is LAY_ZOOM_PX screen pixels."""
        b = st.get('src', (None, 0, 1))[2]
        H, W = st['img'].shape
        fit = min(width / float(W), height / float(H))
        lays = st.get('lays_now') if views_on.get() else None
        finest = max([v.get('px_per_map_px', 1.0) for v in lays or []] or [0.0])
        return max(16.0, ZOOM_PX * b / fit, LAY_ZOOM_PX * finest / fit)

    def picture(width, height, k=None):
        """What the canvas (width x height) shows: the part of the map at the current zoom; zoomed in, it fills the
        canvas (also for a long, narrow lamella map). k given (Save PNG): the part shown now, at k screen pixels
        per picture pixel. Keeps st['view'] = (x0, y0, cw, ch, k) to put the markers on it."""
        img = st['img']
        H, W = img.shape
        if k is not None:
            x0, y0, cw, ch, _ = st['view']
        else:
            k = scale(width, height)
            cw, ch = max(2, min(W, int(round(width / k)))), max(2, min(H, int(round(height / k))))
            u = min(max(st['u'], cw / 2.0 / W), 1 - cw / 2.0 / W)
            v = min(max(st['v'], ch / 2.0 / H), 1 - ch / 2.0 / H)
            st['u'], st['v'] = u, v
            x0 = min(max(0, int(u * W - cw / 2.0)), W - cw)
            y0 = min(max(0, int(v * H - ch / 2.0)), H - ch)
        st['view'] = (x0, y0, cw, ch, k)
        key = (st.get('imgid'), x0, y0, cw, ch)
        hi_ = st.get('hi')
        if hi_ and hi_[0] == key:              # this part read again from the file, sharper
            crop = hi_[1]
        else:
            crop = img[y0:y0 + ch, x0:x0 + cw]
            sharpen(key, k)
        size = (max(1, int(cw * k)), max(1, int(ch * k)))
        if views_on.get() and st.get('lays_now'):  # laid pictures: drawn at the screen's pixels, not the map's
            scr = laid(to_screen(crop, size), key)
            l, h = levels()
            g = (np.clip((scr - l) / (h - l), 0, 1) * 255).astype(np.uint8)
            g[scr == 0] = 0
            return Image.fromarray(g)
        l, h = levels()
        g = (np.clip((crop - l) / (h - l), 0, 1) * 255).astype(np.uint8)
        g[crop == 0] = 0
        if g.shape[1] > size[0] * 1.5:
            how = Image.LANCZOS
        else:
            how = Image.BICUBIC if g.shape[1] < size[0] else Image.LANCZOS
        return Image.fromarray(g).resize(size, how)

    def to_screen(crop, size):
        """crop (float, 0 = no data) resized to size (w, h) as floats; the no-data parts stay 0."""
        a = np.asarray(crop, dtype=np.float32)
        how = Image.LANCZOS if a.shape[1] > size[0] else Image.BICUBIC
        out = np.array(Image.fromarray(a, mode='F').resize(size, how), dtype=np.float32)
        hole = np.asarray(Image.fromarray((a == 0).astype(np.uint8) * 255).resize(size, Image.NEAREST)) > 0
        out[(out <= 0) & ~hole] = 1e-3
        out[hole] = 0
        return out

    def sharpen(key, k):
        """Zoomed in on a binned map: read the shown part again from the file at about one file pixel per screen
        pixel (after the mouse rests 0.25 s), then draw that instead."""
        p, sec, b = st.get('src', (None, 0, 1))
        if not p or b <= 1 or k <= 1.2:
            return
        b2 = max(1, int(b / k))
        if b2 >= b:
            return
        st['want_hi'] = key
        if st.get('hi_timer'):
            try:
                cv.after_cancel(st['hi_timer'])
            except tk.TclError:
                pass
        _, x0, y0, cw, ch = key

        def go():
            st['hi_timer'] = None
            if st.get('want_hi') != key:
                return

            def job():
                try:
                    a = mv.region(p, sec, (x0 * b, y0 * b, (x0 + cw) * b, (y0 + ch) * b), b2)
                except Exception:
                    return
                root.after(0, got, key, a)
            threading.Thread(target=job, daemon=True).start()
        st['hi_timer'] = cv.after(250, go)

    def got(key, a):
        if not alive() or st.get('want_hi') != key:
            return
        st['hi'] = (key, a)
        redraw()

    def auto():
        """Contrast from the part shown now (zoomed in: that part, not the whole map)."""
        if st['img'] is None or not st.get('view'):
            return
        x0, y0, cw, ch, _ = st['view']
        hi_ = st.get('hi')
        a = hi_[1] if hi_ and hi_[0] == (st.get('imgid'), x0, y0, cw, ch) else st['img'][y0:y0 + ch, x0:x0 + cw]
        a = a[::max(1, a.shape[0] // 400), ::max(1, a.shape[1] // 400)]
        if (a != 0).any():
            st['sample'] = np.sort(a[a != 0].ravel())
        lo.set(1.0)
        hi.set(99.8)
        redraw()

    def levels():
        s = st['sample']
        a, z = sorted((lo.get(), hi.get()))
        q = lambda pc: float(s[min(len(s) - 1, max(0, int(pc / 100.0 * (len(s) - 1))))])
        l, h = q(a), q(z)
        return l, h if h > l else l + 1

    def placed(ox, oy):
        """[(ts, x, y)] of the markers inside the shown part, in the coordinates of the shown picture + (ox, oy)."""
        x0, y0, cw, ch, k = st['view']
        return [(ts, ox + (c - x0) * k, oy + (r - y0) * k) for ts, c, r in st['marks']
                if x0 <= c <= x0 + cw and y0 <= r <= y0 + ch]

    def redraw():
        if st['img'] is None:
            return
        w, h = max(cv.winfo_width(), 200), max(cv.winfo_height(), 200)
        im = picture(w, h)
        st['photo'] = tk.PhotoImage(data=b'P5 %d %d 255\n' % im.size + im.tobytes(), format='PPM')
        cv.delete('all')
        cv.create_image(w // 2, h // 2, image=st['photo'])
        ox, oy = w // 2 - im.size[0] // 2, h // 2 - im.size[1] // 2
        if views_on.get() and st.get('lays_now'):
            x0, y0, cw, ch, k = st['view']
            dx, dy = lay_shift()
            for v in st['lays_now']:
                pts = []
                for c, r in v['corners']:
                    pts += [ox + (c + dx - x0) * k, oy + (r + dy - y0) * k]
                cv.create_polygon(*pts, outline=LAY, fill='', width=1)
        if marks_on.get():
            boxes = []                                    # names drawn so far: a name that would cover one is left out
            pts = placed(ox, oy)
            fr = st.get('fit')
            if fr and fr.get('ok') and fit_on.get():
                x0, y0, cw, ch, k = st['view']
                for ts, c, rr in st.get('marks0') or []:
                    if x0 <= c <= x0 + cw and y0 <= rr <= y0 + ch:
                        x, y = ox + (c - x0) * k, oy + (rr - y0) * k
                        cv.create_oval(x - 2, y - 2, x + 2, y + 2, fill='#9AA5B8', outline='')
            pts.sort(key=lambda m: m[0] != st['pick'])     # the picked one first: its name is always shown
            for ts, x, y in pts:
                c = PICK if ts == st['pick'] else colour(ts)
                r = 9 if ts == st['pick'] else 6
                cv.create_oval(x - r, y - r, x + r, y + r, outline=c, width=2, tags=('mark', 'ts=' + ts))
                if names_on.get() or ts == st['pick']:
                    b = (x + r + 3, y - 7, x + r + 3 + 7 * len(ts), y + 7)
                    if ts == st['pick'] or not any(b[0] < q[2] and q[0] < b[2] and b[1] < q[3] and q[1] < b[3]
                                                   for q in boxes):
                        boxes.append(b)
                        cv.create_text(x + r + 3, y, text=ts, fill=c, anchor='w', font=(FAM, 9, 'bold'),
                                       tags=('mark', 'ts=' + ts))
        if st['zoom'] > 1:
            px = st['view'][4] / float(st.get('src', (None, 0, 1))[2])
            cv.create_text(10, 10, text='zoom %.1fx  (%s)' % (st['zoom'], '%.1f screen px per file pixel' % px
                                                              if px >= 1 else '1 screen px = %.1f file pixels' % (1 / px)),
                           fill='#DCE6FD', anchor='nw', font=(FAM, 10))

    def under(e):
        """The tilt series of the marker under the mouse, or None."""
        for i in cv.find_overlapping(e.x - 3, e.y - 3, e.x + 3, e.y + 3):
            for t in cv.gettags(i):
                if t.startswith('ts='):
                    return t[3:]
        return None

    def wheel(e):
        if st['img'] is None:
            return
        up = getattr(e, 'num', 0) == 4 or getattr(e, 'delta', 0) > 0
        z0 = st['zoom']
        w, h = max(cv.winfo_width(), 1), max(cv.winfo_height(), 1)
        z1 = min(max_zoom(w, h), max(1.0, z0 * (1.25 if up else 0.8)))
        H, W = st['img'].shape
        x0, y0, cw, ch, k0 = st['view']            # the point under the mouse stays under it
        ox, oy = w / 2.0 - cw * k0 / 2.0, h / 2.0 - ch * k0 / 2.0
        ix, iy = x0 + (e.x - ox) / k0, y0 + (e.y - oy) / k0
        st['zoom'] = z1
        k1 = scale(w, h)
        st.update(u=(ix - (e.x - w / 2.0) / k1) / W, v=(iy - (e.y - h / 2.0) / k1) / H)
        redraw()

    def press(e):
        st['drag'] = (e.x, e.y, st['u'], st['v'])
        ts = under(e) if marks_on.get() else None
        if ts:
            select(ts)

    def move(e):
        if st['img'] is None or 'drag' not in st or st['zoom'] <= 1:
            return
        x0, y0, u0, v0 = st['drag']
        H, W = st['img'].shape
        k = scale(max(cv.winfo_width(), 1), max(cv.winfo_height(), 1))
        st.update(u=u0 - (e.x - x0) / k / W, v=v0 - (e.y - y0) / k / H)
        redraw()

    def double(e):
        ts = under(e) if marks_on.get() else None
        if ts:
            select(ts)
            open_pick()
        else:
            st.update(zoom=1.0, u=0.5, v=0.5)
            redraw()
    for ev in ('<Button-4>', '<Button-5>', '<MouseWheel>'):
        cv.bind(ev, wheel)
    cv._wheel_scrolls_page = False
    cv.bind('<ButtonPress-1>', press)
    cv.bind('<B1-Motion>', move)
    cv.bind('<Double-Button-1>', double)
    cv.bind('<Configure>', lambda e: redraw())

    def save_png():
        if st['img'] is None:
            return
        p, n = current()
        name = '%s_%s%s%s.png' % (os.path.splitext(os.path.basename(p))[0], slab.get().lower(), svar.get(),
                                  '_zoom' if st['zoom'] > 1 else '')
        out = filedialog.asksaveasfilename(parent=parent, defaultextension='.png', initialfile=name,
                                           filetypes=[('PNG', '*.png')])
        if not out:
            return
        x0, y0, cw, ch, k = st['view']
        hi_ = st.get('hi')
        b, b2 = st.get('src', (None, 0, 1))[2], 0
        if hi_ and hi_[0] == (st.get('imgid'), x0, y0, cw, ch):
            b2 = max(1, int(round(b * cw / float(hi_[1].shape[1]))))
        im = picture(0, 0, k=b / float(b2) if b2 else 1.0)       # the part shown, at the file's own pixels
        im = im.convert('RGB')
        if marks_on.get():
            dr = ImageDraw.Draw(im)
            r = max(4, int(min(im.size) / 150))
            for ts, x, y in placed(0, 0):
                c = PICK if ts == st['pick'] else colour(ts)
                dr.ellipse((x - r, y - r, x + r, y + r), outline=c, width=max(1, r // 3))
                if names_on.get() or ts == st['pick']:
                    dr.text((x + r + 2, y - r), ts, fill=c)
        im.save(out)
        redraw()
        info.set('saved %s' % out)

    parent.bind('<Prior>', lambda e: step(-1), add='+')
    parent.bind('<Next>', lambda e: step(1), add='+')
    message('Give the folder where SerialEM wrote the maps (the raw dataset folder), then "Look"; or '
            '"Open a file..." for one map or image.')
    if folder:
        parent.after(100, lambda: open_path(folder, goto_ts))
    return open_path


def open_window(root, tk, ttk, filedialog, messagebox, FAM, folder='', on_ts=None, have=None, ts=None):
    """The viewer in a window of its own (easiermode maps; "Show on map" of a tomogram: ts, on its map)."""
    top = tk.Toplevel(root)
    top.title('Maps (SerialEM)' + (': %s' % ts if ts else ''))
    top.configure(bg='white')
    box = tk.Frame(top, bg='white')
    box.pack(fill='both', expand=True, padx=10, pady=10)
    build(box, root, tk, ttk, filedialog, messagebox, FAM, folder, on_ts=on_ts, have=have, close=top.destroy,
          goto_ts=ts)
    top.bind('<Escape>', lambda e: top.destroy())
    return top


def build_tab(root, nb, tk, ttk, filedialog, messagebox, FAM, src=None, on_ts=None, have=None, title='Maps'):
    """The Maps tab of a notebook. src(): the raw dataset folder of the open project ('' if none): shown when the
    tab is opened and the folder box is still empty, or the project changed. Returns on_show(path=None)."""
    from . import theme
    page = tk.Frame(nb, bg=theme.PAGE)
    nb.add(page, text=title)
    c = tk.Frame(page, bg=theme.CARD, highlightthickness=1, highlightbackground=theme.LINE)
    c.pack(fill='both', expand=True, padx=24, pady=12)
    tk.Label(c, text='SerialEM maps', font=(FAM, 12, 'bold'), fg=theme.TEXT, bg=theme.CARD).pack(
        anchor='w', padx=20, pady=(12, 0))
    tk.Label(c, text='Grid and lamella maps of the raw dataset folder, stitched like SerialEM shows them, and where '
                     'each tilt series was taken (from the navigator .nav and PACEtomo *_tgts.txt).',
             font=(FAM, 10), fg=theme.SUB, bg=theme.CARD, justify='left', wraplength=900).pack(
        anchor='w', padx=20, pady=(0, 6))
    inner = tk.Frame(c, bg=theme.CARD)
    inner.pack(fill='both', expand=True, padx=20, pady=(0, 14))
    open_path = build(inner, root, tk, ttk, filedialog, messagebox, FAM, '', on_ts=on_ts, have=have,
                      bg=theme.CARD)
    seen = {'src': None}

    def on_show(path=None):
        if path:
            seen['src'] = path
            open_path(path)
            return
        s = ''
        try:
            s = src() if src else ''
        except Exception:
            s = ''
        if s and s != seen['src']:
            seen['src'] = s
            open_path(s)
    return on_show
