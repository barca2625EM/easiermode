# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""easiermode view / easiermode maps: only the viewers, no tools needed (scripts/easy_install.sh --viewer-only).

  easiermode view [folder]   the Maps, Tomograms, Export and Video tabs of easiermode gui alone (SerialEM maps with the
                             tilt series on them; tomograms, versions, segmentation on top, keep/exclude, GIFs;
                             movies / pictures of every tomogram and Copy for viewing).
                             folder: a working folder (opens Tomograms), or a folder with SerialEM maps or one
                             .mrc file (opens Maps)
  easiermode maps [path]     only the map window (stitched SerialEM grid and lamella maps); path: the folder where
                             SerialEM wrote the maps, or one map / image file (.mrc)

Only reads (except what the Tomograms tab writes into a working folder: thumbnails, tomogram_choice.txt, GIFs;
and what Export writes into the folder you choose, default <work>/export/).
"""

import os
import sys


def _window(title):
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError as e:
        print('ERROR: Tkinter is missing in this Python (%s): conda install -n easiermode tk' % e)
        return None
    if not os.environ.get('DISPLAY') and sys.platform.startswith('linux'):
        print('ERROR: no display. Start it in a desktop session (on the HPC: an Open OnDemand interactive desktop), '
              'not in a plain ssh login.')
        return None
    try:
        root = tk.Tk()
    except tk.TclError as e:
        print('ERROR: cannot open a window (%s). Use a desktop session.' % e)
        return None
    root.title(title)
    from . import theme
    fam = theme.apply(root, tk, ttk)
    return root, tk, ttk, filedialog, messagebox, fam


def maps_main(folder=None):
    """Only the map window."""
    got = _window('easiermode maps')
    if not got:
        return 1
    root, tk, ttk, filedialog, messagebox, fam = got
    from . import map_gui
    root.withdraw()
    top = map_gui.open_window(root, tk, ttk, filedialog, messagebox, fam,
                              os.path.abspath(os.path.expanduser(folder)) if folder else '')
    top.protocol('WM_DELETE_WINDOW', root.destroy)
    top.bind('<Destroy>', lambda e: e.widget is top and root.destroy())
    root.mainloop()
    return 0


def main(folder=None):
    """The Maps, Tomograms, Export and Video tabs alone."""
    got = _window('easiermode view')
    if not got:
        return 1
    root, tk, ttk, filedialog, messagebox, fam = got
    from . import theme, tomo_gui
    from .setup_gui import scroll_page
    root.geometry('1150x950')
    nb = ttk.Notebook(root)
    nb.pack(fill='both', expand=True, padx=10, pady=(4, 10))
    theme.tab_bar(root, nb, tk, fam, 'easiermode', 'viewer: tomograms and maps')

    def page(title):
        return scroll_page(root, nb, tk, ttk, title, theme.PAGE, 24, 6)

    def card(body, title, expand=False, right=None):
        c = tk.Frame(body, bg=theme.CARD, highlightthickness=1, highlightbackground=theme.LINE)
        c.pack(fill='both' if expand else 'x', expand=expand, pady=6)
        top = tk.Frame(c, bg=theme.CARD)
        top.pack(fill='x', padx=20, pady=(12, 4))
        inner = tk.Frame(c, bg=theme.CARD)
        how = dict(fill='both', expand=expand, padx=20, pady=(0, 14))
        inner.pack(**how)
        theme.fold(tk, c, top, inner, how, expand, fam, title, theme.TEXT, theme.CARD)
        return top, inner
    f = os.path.abspath(os.path.expanduser(folder)) if folder else ''
    project = bool(f) and os.path.isfile(os.path.join(f, 'easiermode.yaml'))
    work = tk.StringVar(value=f if project else '')
    from . import map_gui, mapview
    maps_show = map_gui.build_tab(root, nb, tk, ttk, filedialog, messagebox, fam,
                                  src=lambda: map_gui.project_src(work.get().strip() or show.src()),
                                  on_ts=lambda ts: show.open_ts(ts, show_tab=False),
                                  have=lambda: show.names())
    show = tomo_gui.build(root, nb, tk, ttk, messagebox, filedialog, page, card, fam, work)

    def goto_maps(path):
        nb.select(0)
        maps_show(path)
    show.goto_maps = goto_maps
    from . import export_gui
    export_show = export_gui.build(root, nb, tk, ttk, filedialog, messagebox, page, card, fam,
                                   lambda: show.work() or work.get())
    from . import video_gui
    video_show = video_gui.build(root, nb, tk, ttk, filedialog, messagebox, page, card, fam,
                                 lambda: show.work() or work.get())

    def changed(e):
        name = nb.tab(nb.select(), 'text')
        {'Maps': maps_show, 'Export': export_show, 'Video': video_show}.get(name, show)()
    nb.bind('<<NotebookTabChanged>>', changed, add='+')
    if f and not project and (os.path.isfile(f) or mapview.maps(f)):
        root.after(100, lambda: goto_maps(f))     # a map folder or a file: the Maps tab
    else:
        root.after(100, lambda: nb.select(1))
    root.mainloop()
    return 0
