"""'Outputs…' window next to Run batch analysis (V10): tick the files to write, save the choice under a name."""
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import sg_outputs as so

PRESETS = {'All outputs': so.ALL,
           'Prism only': ('prism_pzfx', 'graphs_png'),
           'Excel + figures': ('condition_workbooks', 'global_workbook', 'graphs_png', 'graphs_pdf'),
           'Quick check (no control images)': tuple(k for k in so.ALL if k != 'control_images')}


def dialog(root, selected, profiles, on_apply):
    """selected: current keys; profiles: {name: keys} saved by the lab; on_apply(selected, profiles)."""
    win = tk.Toplevel(root)
    win.title('Outputs | XULAB')
    win.transient(root)
    win.grab_set()
    body = ttk.Frame(win, padding=16)
    body.pack(fill='both', expand=True)
    ttk.Label(body, text='Files written by the batch', style='Header.TLabel').pack(anchor='w')
    ttk.Label(body, wraplength=430, text='Results are identical whatever you tick: only the files written change. '
              'Control images unticked = faster run.').pack(anchor='w', pady=(4, 10))
    profiles = dict(profiles)
    choice = tk.StringVar()
    line = ttk.Frame(body)
    line.pack(fill='x', pady=(0, 8))
    ttk.Label(line, text='Configuration').pack(side='left')
    box = ttk.Combobox(line, textvariable=choice, state='readonly', width=30)
    box.pack(side='left', padx=8)
    vars_ = {k: tk.BooleanVar(value=k in selected) for k in so.ALL}
    for k in so.ALL:
        ttk.Checkbutton(body, text=so.OUTPUTS[k][0], variable=vars_[k]).pack(anchor='w', pady=1)
    always = ttk.Checkbutton(body, text='Always: ' + so.ALWAYS)
    always.state(['selected', 'disabled'])
    always.pack(anchor='w', pady=(6, 0))

    def all_profiles():
        return {**PRESETS, **profiles}

    def refresh_names():
        box['values'] = list(all_profiles())
        now = tuple(k for k in so.ALL if vars_[k].get())
        choice.set(next((n for n, v in all_profiles().items() if tuple(v) == now), ''))

    def pick(_=None):
        keys = all_profiles().get(choice.get())
        if keys is not None:
            for k in so.ALL:
                vars_[k].set(k in keys)
    box.bind('<<ComboboxSelected>>', pick)
    for v in vars_.values():
        v.trace_add('write', lambda *_: refresh_names())
    refresh_names()

    def save_as():
        name = simpledialog.askstring('Save configuration', 'Name of this configuration:', parent=win)
        name = ' '.join((name or '').split())
        if not name:
            return
        if name in PRESETS:
            messagebox.showerror('Save configuration', 'This name is a built-in configuration.', parent=win)
            return
        profiles[name] = [k for k in so.ALL if vars_[k].get()]
        refresh_names()

    def delete():
        if choice.get() in profiles:
            del profiles[choice.get()]
            refresh_names()

    def apply():
        keys = tuple(k for k in so.ALL if vars_[k].get())
        on_apply(keys, profiles)
        win.destroy()
    bar = ttk.Frame(body)
    bar.pack(fill='x', pady=(12, 0))
    ttk.Button(bar, text='Save as…', command=save_as).pack(side='left')
    ttk.Button(bar, text='Delete', command=delete).pack(side='left', padx=6)
    ttk.Button(bar, text='Apply', style='Accent.TButton', command=apply).pack(side='right')
    ttk.Button(bar, text='Cancel', command=win.destroy).pack(side='right', padx=6)
    win.update_idletasks()
    win.minsize(win.winfo_reqwidth(), win.winfo_reqheight())
    return win
