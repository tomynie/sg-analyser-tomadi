"""Conditions table of the interface (V10): what was read for each group of images, rows to check glowing.

One row per (folder or word read, condition, status). Conflict, ambiguous and unknown rows glow orange and
block the batch until a condition is chosen and applied; typo rows are shown in yellow for checking.
"Remember" saves the spelling in the user config (condition_aliases), so the next dataset is recognised.
"""
import tkinter as tk
from tkinter import ttk

import sg_conditions as sc

ORANGE, ORANGE_DIM, YELLOW, GREEN, GREY = '#ff9d3c', '#7a4a1c', '#ffd75e', '#4fd69c', '#9aafc7'
LABELS = {'exact': ('Recognised', GREEN), 'csv': ('conditions.csv', GREEN), 'manual': ('Chosen', GREEN),
          'typo': ('Typo corrected: check', YELLOW), 'conflict': ('Conflict: choose', ORANGE),
          'ambiguous': ('Ambiguous: choose', ORANGE), 'unknown': ('Unknown: choose', ORANGE)}


def known_names(custom=None):
    return sorted(set(sc.vocabulary(custom).values()), key=lambda n: (n != 'Control', n))


class Glow:
    """Pulses the border of the given frames between two oranges while they exist."""
    def __init__(self, root, frames):
        self.root, self.frames, self.k = root, frames, 0
        self.tick()

    def tick(self):
        alive = [f for f in self.frames if f.winfo_exists()]
        if not alive:
            return
        color = ORANGE if self.k % 2 == 0 else ORANGE_DIM
        for f in alive:
            f.configure(highlightbackground=color, highlightcolor=color)
        self.k += 1
        self.root.after(550, self.tick)


def dialog(root, theme, detections, meta, on_apply, custom=None, remember=None):
    """detections: {image key: Detection}; meta: {image key: (condition, experiment override)}.
    on_apply(changes): changes = {image key: condition}; remember(spelling, condition) saves an alias."""
    win = tk.Toplevel(root)
    win.title('Conditions | XULAB')
    win.configure(bg=theme.BG)
    win.transient(root)
    win.grab_set()
    body = ttk.Frame(win, padding=16)
    body.pack(fill='both', expand=True)
    ttk.Label(body, text='Conditions', style='Header.TLabel').pack(anchor='w')
    ttk.Label(body, wraplength=760, text='Read from the folder name, else from the first word of the file name. Orange rows '
              'block the batch until you choose their condition. Typos are corrected automatically: check the yellow rows. '
              '"Remember" keeps the spelling for the next datasets (e.g. Glu = Glutamine in this lab).').pack(anchor='w', pady=(4, 10))
    table = ttk.Frame(body)
    table.pack(fill='both', expand=True)
    for j, h in enumerate(('Read from', 'Images', 'Status', 'Condition', 'Remember')):
        ttk.Label(table, text=h, style='Subtle.TLabel').grid(row=0, column=j, sticky='w', padx=6, pady=(0, 4))
    names = known_names(custom)
    rows, glowing = [], []
    for i, ((source, cond, status, note), keys) in enumerate(sc.groups(detections), 1):
        current = {meta.get(k, (cond,))[0] for k in keys}
        value = current.pop() if len(current) == 1 else cond
        blocking = status in sc.BLOCKING
        frame = tk.Frame(table, bg=theme.PANEL, highlightthickness=2 if blocking else 0)
        frame.grid(row=i, column=0, columnspan=5, sticky='nsew', pady=2)
        frame.lower()
        if blocking:
            glowing.append(frame)
        label, color = LABELS[status]
        ttk.Label(table, text=source).grid(row=i, column=0, sticky='w', padx=10, pady=6)
        ttk.Label(table, text=str(len(keys))).grid(row=i, column=1, sticky='w', padx=6)
        st = tk.Label(table, text=label, fg=color, bg=theme.PANEL, font=('Segoe UI', 9, 'bold'))
        st.grid(row=i, column=2, sticky='w', padx=6)
        var = tk.StringVar(value='' if status in ('ambiguous', 'unknown') else value)
        box = ttk.Combobox(table, textvariable=var, values=names, width=22)
        box.grid(row=i, column=3, sticky='w', padx=6)
        keep = tk.BooleanVar(value=status in ('ambiguous', 'typo'))
        chk = ttk.Checkbutton(table, variable=keep)
        if status in ('ambiguous', 'typo', 'unknown') and sc.rememberable(source):
            chk.grid(row=i, column=4, padx=6)
        if note:
            ttk.Label(table, text=note, style='Subtle.TLabel').grid(row=i, column=5, sticky='w', padx=6)
        rows.append((keys, status, source, var, keep, value))
    Glow(win, glowing)
    msg = tk.StringVar()
    ttk.Label(body, textvariable=msg, foreground=ORANGE).pack(anchor='w', pady=(8, 0))

    def apply():
        changes, missing = {}, []
        for keys, status, source, var, keep, value in rows:
            v = ' '.join(var.get().split())
            if not v:
                missing.append(source)
                continue
            if v != value or status in sc.BLOCKING:
                changes.update({k: v for k in keys})
            if keep.get() and remember and status in ('ambiguous', 'typo', 'unknown') and sc.rememberable(source):
                remember(source, v)
        if missing:
            msg.set('Choose a condition for: ' + ', '.join(missing))
            return
        on_apply(changes)
        win.destroy()
    bar = ttk.Frame(body)
    bar.pack(fill='x', pady=(10, 0))
    ttk.Button(bar, text='Apply', style='Accent.TButton', command=apply).pack(side='right')
    ttk.Button(bar, text='Cancel', command=win.destroy).pack(side='right', padx=8)
    win.update_idletasks()
    win.minsize(win.winfo_reqwidth(), win.winfo_reqheight())
    return win
