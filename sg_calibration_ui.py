"""Calibration assistant window (V10), see sg_calibration and docs/CALIBRATION.md.

1. Setup: number of zones, continue an earlier session or draw new zones.
2. Marking: one zone at a time, enlarged, condition hidden. Every candidate maximum is shown as the same grey ring;
   left click on a ring = it is a granule (green), left click elsewhere = add a granule the detection missed (cyan),
   right click = remove a mark. Marks are saved after every zone (tomadi_calibration.json), so nothing is lost.
3. Compute: the real detection is run for every setting pair on the whole images, then the proposal and its checks
   are shown. Nothing is changed until "Apply proposal".
"""
import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import numpy as np
from PIL import Image, ImageTk

import sg_calibration as cal
import sg_detection as det

VIEW = 560                 # canvas side, screen pixels
CONTEXT = cal.CONTEXT
GREY, GREEN, CYAN, ORANGE = '#9aafc7', '#4fd69c', '#60e2ef', '#ff9d3c'


class Assistant:
    def __init__(self, root, theme, folder, pp, meta, settings, apply, load):
        """pp: dataset images; meta: {key: (condition, ...)}; settings(): current Settings;
        apply(prominence, count_min): put the proposal in the interface; load(p, s) -> (a, m, ...) as sg_v4.load."""
        self.root, self.theme, self.folder, self.settings, self.apply, self.loader = root, theme, folder, settings, apply, load
        self.paths = {p.signal.relative_to(folder).as_posix(): p for p in pp}
        self.meta = meta
        self.images = {}            # key -> (a, m, display range)
        self.zones, self.seed, self.k = [], None, 0
        self.base = settings()
        self.w = tk.Toplevel(root)
        self.w.title('Calibration assistant')
        self.w.configure(bg=theme.BG)
        self.w.transient(root)
        self.body = None
        self.setup()

    # ---------- common ----------
    def page(self):
        if self.body is not None:
            self.body.destroy()
        self.body = ttk.Frame(self.w, padding=14)
        self.body.pack(fill='both', expand=True)
        return self.body

    def label(self, parent, text, color=None, wrap=620, **kw):
        lab = ttk.Label(parent, text=text, wraplength=wrap, justify='left', **kw)
        if color:
            lab.configure(foreground=color)
        return lab

    def get(self, key):
        if key not in self.images:
            a, m, *_ = self.loader(self.paths[key], self.base)
            self.images[key] = (a, m, cal.display_range(a, m))
        return self.images[key]

    def run(self, work, done, text):
        """work(progress) in a thread, done(result) back in the interface; errors are shown, never hidden."""
        b = self.page()
        self.label(b, text).pack(anchor='w')
        bar = ttk.Progressbar(b, length=420, mode='determinate')
        bar.pack(anchor='w', pady=10)
        q = queue.Queue()

        def worker():
            try:
                q.put(('ok', work(lambda i, n: q.put(('step', (i, n))))))
            except Exception as e:  # shown to the person
                q.put(('error', e))

        def poll():
            try:
                while True:
                    kind, val = q.get_nowait()
                    if kind == 'step':
                        bar.configure(maximum=max(val[1], 1), value=val[0])
                    elif kind == 'error':
                        messagebox.showerror('Calibration', f'{type(val).__name__}: {val}', parent=self.w)
                        self.setup()
                        return
                    else:
                        done(val)
                        return
            except queue.Empty:
                pass
            self.w.after(100, poll)

        threading.Thread(target=worker, daemon=True).start()
        poll()

    # ---------- 1. setup ----------
    def setup(self):
        b = self.page()
        s = self.base
        ttk.Label(b, text='Calibration assistant', style='Metric.TLabel').pack(anchor='w')
        self.label(b, 'You mark the real granules in small zones taken at random from control and treated images '
                      '(the condition is hidden). The assistant then tests every prominence and minimum raw intensity '
                      'with the real detection and proposes the pair that agrees best with your marks, the same for '
                      'every condition. Nothing changes until you apply it.').pack(anchor='w', pady=(6, 4))
        self.label(b, f'Detection engine: {s.engine} | channel {s.channel} | other settings kept as they are now. '
                      f'Current: prominence {s.prominence}, min. raw intensity {s.count_min}.',
                   color=GREY).pack(anchor='w', pady=(0, 8))
        groups = {cal.group_of(c) for c, *_ in self.meta.values()}
        if groups != {'Control', 'Treated'}:
            self.label(b, 'This dataset has ' + (' and '.join(sorted(groups)) or 'no') + ' images only: the balance '
                          'between control and treated cannot be checked. Load a dataset with both if you can.',
                       color=ORANGE).pack(anchor='w', pady=(0, 8))
        row = ttk.Frame(b)
        row.pack(anchor='w', pady=4)
        ttk.Label(row, text='Zones to mark (64 × 64 px):').pack(side='left')
        self.n = tk.IntVar(value=16)
        ttk.Spinbox(row, from_=6, to=60, textvariable=self.n, width=5).pack(side='left', padx=6)
        self.label(row, '16 zones usually give 150+ granules; mark more if few granules are found.', color=GREY,
                   wrap=380).pack(side='left', padx=6)
        btns = ttk.Frame(b)
        btns.pack(anchor='w', pady=(12, 0))
        saved = cal.load_saved(self.folder)
        if saved and all(z.image in self.paths for z in saved[0]):
            zones, seed = saved
            done = sum(z.done for z in zones)
            ttk.Button(btns, text=f'Continue earlier marks ({done}/{len(zones)} zones done)',
                       command=lambda: self.prepare(zones, seed)).pack(side='left', padx=(0, 8))
        ttk.Button(btns, text='Draw new zones', command=self.new_zones).pack(side='left')
        ttk.Button(btns, text='Close', command=self.w.destroy).pack(side='left', padx=8)

    def new_zones(self):
        try:
            n = int(self.n.get())
        except (tk.TclError, ValueError):
            n = 16
        n = max(6, min(60, n))
        if cal.load_saved(self.folder) and not messagebox.askyesno(
                'Calibration', 'Earlier marks exist for this dataset. Draw new zones? (the earlier file is replaced '
                'when the first new zone is saved)', parent=self.w):
            return

        def work(progress):
            keys = sorted(self.paths)
            src = []
            for i, key in enumerate(keys):
                src.append((key, self.meta.get(key, ('Unknown',))[0], self.get(key)[1]))
                progress(i + 1, len(keys))
            return cal.pick_zones(src, n=n)

        self.run(work, lambda r: self.prepare(*r), 'Reading the images and drawing the zones…')

    def prepare(self, zones, seed):
        def work(progress):
            by = {}
            for z in zones:
                by.setdefault(z.image, []).append(z)
            for i, (key, zs) in enumerate(sorted(by.items())):
                a, m, _ = self.get(key)
                corrected, response = det.signals(a, self.base)
                for z in zs:
                    z.candidates = cal.candidates(a, m, self.base, z, corrected, response)
                progress(i + 1, len(by))
            return zones, seed

        def done(r):
            self.zones, self.seed = r
            self.k = next((j for j, z in enumerate(self.zones) if not z.done), 0)
            self.marking()

        self.run(work, done, 'Finding every candidate maximum in the zones…')

    # ---------- 2. marking ----------
    def marking(self):
        b = self.page()
        left = ttk.Frame(b)
        left.pack(side='left')
        self.canvas = tk.Canvas(left, width=VIEW, height=VIEW, bg=self.theme.VIEW, highlightthickness=0, cursor='tcross')
        self.canvas.pack()
        self.canvas.bind('<Button-1>', self.click)
        self.canvas.bind('<Button-3>', lambda e: self.click(e, remove=True))
        side = ttk.Frame(b, padding=(14, 0))
        side.pack(side='left', fill='y')
        self.title = tk.StringVar()
        ttk.Label(side, textvariable=self.title, style='Metric.TLabel').pack(anchor='w')
        self.info = tk.StringVar()
        ttk.Label(side, textvariable=self.info, wraplength=300, justify='left').pack(anchor='w', pady=(2, 10))
        self.label(side, 'Grey ring: a maximum the detection can find.\n'
                         'Left click on a ring: it is a granule (green).\n'
                         'Left click elsewhere: add a missed granule (cyan).\n'
                         'Right click: remove a mark.\n'
                         'Judge only the bright square; the dim border is context.\n'
                         'A zone without granules is valid: just press Next.', wrap=300).pack(anchor='w')
        self.bright = tk.DoubleVar(value=1.)
        ttk.Label(side, text='Brightness').pack(anchor='w', pady=(12, 0))
        tk.Scale(side, from_=.4, to=3., resolution=.1, orient='horizontal', variable=self.bright, showvalue=False,
                 length=220, bg=self.theme.PANEL, highlightthickness=0, troughcolor='#213a50',
                 command=lambda e: self.draw()).pack(anchor='w')
        self.show = tk.BooleanVar(value=True)
        ttk.Checkbutton(side, text='Show rings (H)', variable=self.show, command=self.draw).pack(anchor='w', pady=4)
        nav = ttk.Frame(side)
        nav.pack(anchor='w', pady=(10, 4))
        ttk.Button(nav, text='◀ Previous', command=lambda: self.go(-1)).pack(side='left')
        ttk.Button(nav, text='Next ▶', command=lambda: self.go(1)).pack(side='left', padx=6)
        ttk.Button(side, text='Clear this zone', command=self.clear).pack(anchor='w', pady=2)
        self.finish = ttk.Button(side, text='Finish and compute', command=self.compute)
        self.finish.pack(anchor='w', pady=(14, 2))
        ttk.Button(side, text='Save and close', command=self.close).pack(anchor='w')
        for key, f in (('<Right>', lambda e: self.go(1)), ('<space>', lambda e: self.go(1)),
                       ('<Left>', lambda e: self.go(-1)), ('<h>', lambda e: (self.show.set(not self.show.get()), self.draw()))):
            self.w.bind(key, f)
        self.w.protocol('WM_DELETE_WINDOW', self.close)
        self.draw()

    def scale(self):
        return VIEW / (cal.ZONE + 2 * CONTEXT)

    def origin(self, z):
        return z.y - CONTEXT, z.x - CONTEXT

    def draw(self):
        z = self.zones[self.k]
        a, _, rng = self.get(z.image)
        oy, ox = self.origin(z)
        img = Image.fromarray(cal.zone_view(a, z, rng, self.bright.get())).resize((VIEW, VIEW), Image.NEAREST)
        self.photo = ImageTk.PhotoImage(img)
        c, f = self.canvas, self.scale()
        c.delete('all')
        c.create_image(0, 0, anchor='nw', image=self.photo)
        e = CONTEXT * f
        c.create_rectangle(e, e, VIEW - e, VIEW - e, outline='#3d5a75')
        truth = {tuple(p) for p in z.truth}
        cand = {tuple(p) for p in z.candidates}
        if self.show.get():
            for (y, x) in cand | truth:
                cx, cy = (x - ox + .5) * f, (y - oy + .5) * f
                r = f * 1.6
                if (y, x) in truth:
                    color = GREEN if (y, x) in cand else CYAN
                    c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=color, width=2.5)
                    c.create_oval(cx - 2, cy - 2, cx + 2, cy + 2, fill=color, outline='')
                else:
                    c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=GREY, width=1, dash=(3, 2))
        done = sum(x.done for x in self.zones)
        self.title.set(f'Zone {self.k + 1} / {len(self.zones)}')
        self.info.set(f'{len(z.truth)} granule(s) marked here ({sum(p in cand for p in truth)} '
                      f'on rings, {sum(p not in cand for p in truth)} added).\n'
                      f'{done} zone(s) done, {sum(len(x.truth) for x in self.zones if x.done)} granules in total.')

    def click(self, e, remove=False):
        z = self.zones[self.k]
        f = self.scale()
        oy, ox = self.origin(z)
        if cal.mark(z, e.y / f + oy - .5, e.x / f + ox - .5, remove):   # only the zone itself is marked
            self.draw()

    def clear(self):
        self.zones[self.k].truth = []
        self.draw()

    def autosave(self):
        cal.save(self.folder, self.zones, self.seed, self.base, None, {'status': 'marking'})

    def go(self, step):
        if step > 0:
            self.zones[self.k].done = True
        try:
            self.autosave()
        except OSError as e:
            messagebox.showwarning('Calibration', f'Marks could not be saved next to the dataset: {e}', parent=self.w)
        if 0 <= self.k + step < len(self.zones):
            self.k += step
            self.draw()
        elif step > 0:
            self.draw()
            if messagebox.askyesno('Calibration', 'All zones are marked. Compute the proposal now?', parent=self.w):
                self.compute()

    def close(self):
        if self.zones:
            try:
                self.autosave()
            except OSError:
                pass
        self.w.destroy()

    # ---------- 3. compute and results ----------
    def compute(self):
        self.zones[self.k].done = True
        done = [z for z in self.zones if z.done]
        if len(done) < 4:
            messagebox.showinfo('Calibration', 'Mark at least 4 zones first.', parent=self.w)
            return
        current = (self.base.prominence, self.base.count_min)

        def work(progress):
            table = cal.evaluate(self.zones, lambda key: self.get(key)[:2], self.base, include=current, progress=progress)
            result = cal.calibrate(self.zones, table, current)
            path = cal.save(self.folder, self.zones, self.seed, self.base, result, {'status': 'computed'})
            return result, path

        self.run(work, lambda r: self.results(*r), 'Testing every setting with the real detection on the whole images…')

    def results(self, res, path):
        b = self.page()
        ch, cu, cv = res['chosen'], res['current'], res['cross_validated']
        ttk.Label(b, text='Proposal', style='Metric.TLabel').pack(anchor='w')
        t = ttk.Frame(b)
        t.pack(anchor='w', pady=8)
        head = ('', 'Prominence', 'Min. raw intensity', 'F1', 'Precision', 'Recall', 'Detected / marked')
        rows = [('Proposal', ch), ('Current', cu)] if cu else [('Proposal', ch)]
        for j, h in enumerate(head):
            ttk.Label(t, text=h, foreground=GREY).grid(row=0, column=j, padx=8, sticky='w')
        for i, (name, r) in enumerate(rows, 1):
            vals = (name, r['prominence'], r['count_min'], f"{r['f1']:.3f}", f"{r['precision']:.3f}",
                    f"{r['recall']:.3f}", f"{r['count_ratio']:.2f}")
            for j, v in enumerate(vals):
                ttk.Label(t, text=v).grid(row=i, column=j, padx=8, sticky='w')
        if cv:
            self.label(b, f'Honest estimate (settings chosen without each image, scored on it): F1 {cv["f1"]:.3f}, '
                          f'recall {cv["recall"]:.3f}, precision {cv["precision"]:.3f}.').pack(anchor='w')
        pl = res['plateau']
        ps, is_ = sorted({p for p, _ in pl}), sorted({i for _, i in pl})
        self.label(b, f'{len(pl)} setting(s) score within {cal.NEAR_BEST} F1 of the best: prominence {ps[0]}–{ps[-1]}, '
                      f'min. raw intensity {is_[0]}–{is_[-1]}.', color=GREY).pack(anchor='w', pady=(4, 8))
        ttk.Label(b, text='Control vs treated (proposal)', style='Metric.TLabel').pack(anchor='w')
        g = ttk.Frame(b)
        g.pack(anchor='w', pady=6)
        for j, h in enumerate(('Group', 'Zones', 'Granules marked', 'Recall', 'Precision', 'Detected / marked', 'False detections')):
            ttk.Label(g, text=h, foreground=GREY).grid(row=0, column=j, padx=8, sticky='w')
        for i, (name, r) in enumerate(sorted(res['groups'].items()), 1):
            s = r['chosen']
            ratio = '–' if s['count_ratio'] != s['count_ratio'] else f"{s['count_ratio']:.2f}"
            for j, v in enumerate((name, r['zones'], r['granules marked'], f"{s['recall']:.3f}", f"{s['precision']:.3f}",
                                   ratio, s['fp'])):
                ttk.Label(g, text=v).grid(row=i, column=j, padx=8, sticky='w')
        if res['warnings']:
            for w in res['warnings']:
                self.label(b, '⚠ ' + w, color=ORANGE).pack(anchor='w', pady=2)
        else:
            self.label(b, '✓ No warning: agreement is high, stable, and the same for control and treated images.',
                       color=GREEN).pack(anchor='w', pady=2)
        self.label(b, f'Report: {path}', color=GREY).pack(anchor='w', pady=(8, 0))
        btns = ttk.Frame(b)
        btns.pack(anchor='w', pady=(12, 0))

        def apply():
            if res['warnings'] and not messagebox.askyesno(
                    'Calibration', f'{len(res["warnings"])} warning(s) above. Apply these settings anyway?', parent=self.w):
                return
            self.apply(ch['prominence'], ch['count_min'])
            self.w.destroy()

        ttk.Button(btns, text=f'Apply proposal (prominence {ch["prominence"]}, min. raw intensity {ch["count_min"]})',
                   command=apply).pack(side='left')
        ttk.Button(btns, text='Back to marking', command=self.marking).pack(side='left', padx=8)
        if hasattr(os, 'startfile'):
            ttk.Button(btns, text='Open report', command=lambda: os.startfile(str(path))).pack(side='left')
        ttk.Button(btns, text='Close without applying', command=self.w.destroy).pack(side='left', padx=8)


def open_assistant(root, theme, folder, pp, meta, settings, apply, load):
    if not pp:
        messagebox.showinfo('Calibration', 'Open a dataset first.')
        return None
    return Assistant(root, theme, folder, pp, meta, settings, apply, load)
