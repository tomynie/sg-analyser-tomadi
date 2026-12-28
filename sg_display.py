"""'⚙ Display…' (V10): tick what the window shows under the images and which views the panels offer.
Display only: nothing here changes a measurement or an export. Saved in the user config ('display')."""
import tkinter as tk
from tkinter import ttk

INFO = {'cells': 'Number of cells', 'maxima': 'Raw maxima → counted', 'isolated': 'Isolated areas measured',
        'watershed': 'Watershed areas measured', 'progressive': 'Progressive split areas measured',
        'calibration': 'Pixel size (µm/pixel)'}
VIEWS = ('Original', 'Background corrected', 'Spot response (4x)', 'Raw maxima', 'Maxima', 'Threshold',
         'Conservative', 'Watershed', 'Progressive split', 'Progressive split V2', 'Half-max (EXPERIMENTAL)')
DEFAULT = {'info': ['cells', 'maxima', 'isolated', 'watershed', 'progressive', 'calibration'],
           'legend': True, 'hints': True, 'views': list(VIEWS)}


def clean(d):
    """A valid display setting from whatever the config holds (unknown keys dropped, defaults filled)."""
    d = d if isinstance(d, dict) else {}
    out = dict(DEFAULT)
    if isinstance(d.get('info'), list):
        out['info'] = [k for k in INFO if k in d['info']]
    for k in ('legend', 'hints'):
        if isinstance(d.get(k), bool):
            out[k] = d[k]
    if isinstance(d.get('views'), list):
        out['views'] = [v for v in VIEWS if v in d['views']] or ['Original']
    return out


def info_text(parts, prefs):
    return ' | '.join(parts[k] for k in INFO if k in prefs['info'] and k in parts)


def dialog(root, prefs, on_apply):
    win = tk.Toplevel(root)
    win.title('Display | XULAB')
    win.transient(root)
    win.grab_set()
    body = ttk.Frame(win, padding=16)
    body.pack(fill='both', expand=True)
    ttk.Label(body, text='Display', style='Header.TLabel').pack(anchor='w')
    ttk.Label(body, text='What the window shows. Measurements and exported files never change.',
              wraplength=520).pack(anchor='w', pady=(4, 10))
    cols = ttk.Frame(body)
    cols.pack(fill='x')
    left, right = ttk.Frame(cols), ttk.Frame(cols)
    left.pack(side='left', anchor='n', padx=(0, 30))
    right.pack(side='left', anchor='n')
    ttk.Label(left, text='Line under the images', style='Subtle.TLabel').pack(anchor='w', pady=(0, 3))
    iv = {k: tk.BooleanVar(value=k in prefs['info']) for k in INFO}
    for k, label in INFO.items():
        ttk.Checkbutton(left, text=label, variable=iv[k]).pack(anchor='w')
    ttk.Label(left, text='Bottom bar', style='Subtle.TLabel').pack(anchor='w', pady=(10, 3))
    lv, hv = tk.BooleanVar(value=prefs['legend']), tk.BooleanVar(value=prefs['hints'])
    ttk.Checkbutton(left, text='Colour legend', variable=lv).pack(anchor='w')
    ttk.Checkbutton(left, text='Mouse hints', variable=hv).pack(anchor='w')
    ttk.Label(right, text='Views offered in the image panels', style='Subtle.TLabel').pack(anchor='w', pady=(0, 3))
    vv = {k: tk.BooleanVar(value=k in prefs['views']) for k in VIEWS}
    for k in VIEWS:
        ttk.Checkbutton(right, text=k, variable=vv[k]).pack(anchor='w')

    def apply(new=None):
        on_apply(clean(new or {'info': [k for k in INFO if iv[k].get()], 'legend': lv.get(), 'hints': hv.get(),
                               'views': [k for k in VIEWS if vv[k].get()]}))
        win.destroy()
    bar = ttk.Frame(body)
    bar.pack(fill='x', pady=(14, 0))
    ttk.Button(bar, text='Show everything', command=lambda: apply(dict(DEFAULT))).pack(side='left')
    ttk.Button(bar, text='Apply', style='Accent.TButton', command=apply).pack(side='right')
    ttk.Button(bar, text='Cancel', command=win.destroy).pack(side='right', padx=6)
    win.update_idletasks()
    win.minsize(win.winfo_reqwidth(), win.winfo_reqheight())
    return win
