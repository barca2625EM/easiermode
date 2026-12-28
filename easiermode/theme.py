# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
"""Look of the easiermode windows: one soft colour palette, larger fonts, flat rounded-looking ttk widgets.

apply(root, tk, ttk) is called once per window, before any widget is made. It returns the font family in use.
"""

PAGE = '#F3F6FB'      # window background
CARD = '#FFFFFF'      # cards
LINE = '#E3E8F0'      # card borders, separators
TEXT = '#1F2A44'      # main text
SUB = '#6B7A90'       # hints, secondary text
ACC = '#4C7DF0'       # accent (buttons, running stage, bars)
ACC2 = '#DCE6FD'      # light accent (bar background, selected rows)
SOFT = '#E8EEF9'      # light buttons, tabs
OK = '#3BB273'        # done
WAIT = '#C9D2E0'      # waiting
BAD = '#D64545'       # errors

FAMILIES = ('Noto Sans', 'Ubuntu', 'Cantarell', 'DejaVu Sans', 'Liberation Sans', 'Helvetica Neue')
BASE = 11             # body font size (points)


def family(tkfont, root):
    have = set(tkfont.families(root))
    for f in FAMILIES:
        if f in have:
            return f
    return tkfont.nametofont('TkDefaultFont', root).actual('family')


def apply(root, tk, ttk):
    """Fonts, colours and ttk styles for root. Returns the font family."""
    import sys
    import tkinter.font as tkfont
    if sys.platform == 'darwin':     # Tk on a Mac counts 72 points per inch: fonts would be a quarter smaller
        try:
            root.tk.call('tk', 'scaling', 96 / 72.0)
        except tk.TclError:
            pass
    fam = family(tkfont, root)
    for name, size, weight in (('TkDefaultFont', BASE, 'normal'), ('TkTextFont', BASE, 'normal'),
                               ('TkMenuFont', BASE, 'normal'), ('TkHeadingFont', BASE, 'bold'),
                               ('TkCaptionFont', BASE + 1, 'bold'), ('TkTooltipFont', BASE - 1, 'normal')):
        try:
            tkfont.nametofont(name, root).configure(family=fam, size=size, weight=weight)
        except tk.TclError:
            pass
    try:
        tkfont.nametofont('TkFixedFont', root).configure(size=BASE - 1)
    except tk.TclError:
        pass
    root.configure(bg=PAGE)
    sty = ttk.Style(root)
    if 'clam' in sty.theme_names():
        sty.theme_use('clam')
    sty.configure('.', background=CARD, foreground=TEXT, font=(fam, BASE), bordercolor=LINE, lightcolor=CARD,
                  darkcolor=CARD, troughcolor=PAGE, focuscolor=ACC2, selectbackground=ACC2, selectforeground=TEXT)
    sty.configure('TNotebook', background=PAGE, borderwidth=0, tabmargins=(0, 4, 0, 0))
    sty.configure('TNotebook.Tab', background=SOFT, foreground=TEXT, padding=(18, 8), borderwidth=0,
                  font=(fam, BASE + 1))
    sty.map('TNotebook.Tab', background=[('selected', ACC)], foreground=[('selected', 'white')],
            font=[('selected', (fam, BASE + 1, 'bold'))], expand=[('selected', (0, 0, 0, 0))])
    sty.configure('TButton', background=SOFT, foreground=TEXT, padding=(14, 6), borderwidth=0, relief='flat')
    sty.map('TButton', background=[('disabled', '#F1F3F7'), ('pressed', ACC2), ('active', ACC2)],
            foreground=[('disabled', '#A9B3C2')])
    sty.configure('Accent.TButton', background=ACC, foreground='white', font=(fam, BASE, 'bold'), width=8,
                  anchor='center')
    sty.map('Accent.TButton', background=[('disabled', '#B9CBF5'), ('pressed', '#3A66D6'), ('active', '#3F70E6')],
            foreground=[('disabled', 'white')])
    sty.configure('TEntry', fieldbackground='white', bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, padding=5)
    sty.map('TEntry', bordercolor=[('focus', ACC)], lightcolor=[('focus', ACC)])
    sty.configure('TCombobox', fieldbackground='white', background=SOFT, bordercolor=LINE, lightcolor=LINE,
                  darkcolor=LINE, arrowcolor=TEXT, padding=4)
    sty.map('TCombobox', fieldbackground=[('readonly', 'white')], bordercolor=[('focus', ACC)])
    for w in ('TCheckbutton', 'TRadiobutton'):
        sty.configure(w, background=CARD, indicatorbackground='white', indicatorforeground=ACC)
        sty.map(w, background=[('active', CARD)], indicatorbackground=[('selected', ACC2)])
    sty.configure('TFrame', background=CARD)
    sty.configure('TLabel', background=CARD, foreground=TEXT)
    sty.configure('Hint.TLabel', foreground=SUB, font=(fam, BASE - 1))
    sty.configure('Bold.TLabel', font=(fam, BASE, 'bold'))
    sty.configure('Treeview', background='white', fieldbackground='white', rowheight=int(BASE * 2.6),
                  bordercolor=LINE)
    sty.configure('Treeview.Heading', background=SOFT, foreground=TEXT, relief='flat', font=(fam, BASE, 'bold'))
    sty.map('Treeview', background=[('selected', ACC2)], foreground=[('selected', TEXT)])
    sty.configure('Vertical.TScrollbar', background=SOFT, troughcolor=PAGE, bordercolor=PAGE, arrowcolor=SUB,
                  lightcolor=SOFT, darkcolor=SOFT)
    sty.configure('Horizontal.TProgressbar', background=ACC, troughcolor=ACC2, bordercolor=ACC2, lightcolor=ACC,
                  darkcolor=ACC)
    return fam


def fold(tk, frame, top, inner, inner_pack, expand, fam, title, fg=TEXT, bg=CARD):
    """Card title with a fold arrow: a click on the arrow or the title hides the card's content (and shows it
    again). frame: the card; inner: its content, packed with inner_pack."""
    st = {'open': True}
    arrow = tk.Canvas(top, width=14, height=14, bg=bg, highlightthickness=0, cursor='hand2')
    arrow.pack(side='left', padx=(0, 8))           # drawn, not a font character: some fonts have no triangles

    def draw(open_):
        arrow.delete('all')
        pts = (2, 4, 12, 4, 7, 11) if open_ else (4, 2, 11, 7, 4, 12)    # pointing down (open) / right (folded)
        arrow.create_polygon(*pts, fill=SUB, outline=SUB)
    draw(True)
    lab = tk.Label(top, text=title, font=(fam, 14, 'bold'), fg=fg, bg=bg, cursor='hand2')
    lab.pack(side='left')

    def toggle(e=None):
        if st['open']:
            inner.pack_forget()
            frame.pack_configure(expand=False, fill='x')
            top.pack_configure(pady=(12, 12))
            draw(False)
        else:
            inner.pack(**inner_pack)
            frame.pack_configure(expand=expand, fill='both' if expand else 'x')
            top.pack_configure(pady=(12, 4))
            draw(True)
        st['open'] = not st['open']
        w = frame                                       # a scrolling page: its scroll range follows the fold
        while w is not None:
            if getattr(w, '_scroll_fit', None):
                w.after_idle(w._scroll_fit)
                break
            w = getattr(w, 'master', None)
    for w in (arrow, lab):
        w.bind('<Button-1>', toggle)
    return toggle


def tab_bar(root, nb, tk, fam, title='easiermode', subtitle='raw movies -> tomograms'):
    """Replace the notebook's tabs by a soft header: the name, then one rounded button per tab (the chosen one
    blue). Call after the notebook is packed; returns redraw() (also run on every tab change)."""
    import tkinter.font as tkfont
    from tkinter import ttk
    sty = ttk.Style(root)
    sty.layout('Pill.TNotebook.Tab', [])                  # no ttk tabs: the header below does it
    sty.configure('Pill.TNotebook', background=PAGE, borderwidth=0, tabmargins=0)
    nb.configure(style='Pill.TNotebook')
    cv = tk.Canvas(root, bg=PAGE, highlightthickness=0, height=104)
    cv.pack(fill='x', before=nb, padx=10, pady=(8, 0))
    f_norm, f_bold = tkfont.Font(root, family=fam, size=BASE + 1), tkfont.Font(root, family=fam, size=BASE + 1,
                                                                              weight='bold')

    def pill(x0, y0, x1, y1, r, **kw):
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1,
               x0, y1 - r, x0, y0 + r, x0, y0]
        return cv.create_polygon(pts, smooth=True, **kw)

    def redraw(e=None):
        cv.delete('all')
        cv.create_text(14, 26, text=title, font=(fam, 20, 'bold'), fill=TEXT, anchor='w')
        cv.create_text(16 + tkfont.Font(root, family=fam, size=20, weight='bold').measure(title) + 10, 29,
                       text=subtitle, font=(fam, BASE + 1), fill=SUB, anchor='w')
        try:
            cur = nb.index('current')
        except tk.TclError:
            cur = -1
        x = 14
        for i, t in enumerate(nb.tabs()):
            text = nb.tab(t, 'text')
            on = i == cur
            w = (f_bold if on else f_norm).measure(text) + 40
            tag = 'tab%d' % i
            pill(x, 58, x + w, 96, 19, fill=ACC if on else SOFT, outline='', tags=(tag,))
            cv.create_text(x + w / 2, 77, text=text, font=f_bold if on else f_norm, fill='white' if on else TEXT,
                           tags=(tag,))
            cv.tag_bind(tag, '<Button-1>', lambda e, j=i: nb.select(j))
            cv.tag_bind(tag, '<Enter>', lambda e: cv.config(cursor='hand2'))
            cv.tag_bind(tag, '<Leave>', lambda e: cv.config(cursor=''))
            x += w + 10
    nb.bind('<<NotebookTabChanged>>', redraw, add='+')
    root.after_idle(redraw)
    return redraw
