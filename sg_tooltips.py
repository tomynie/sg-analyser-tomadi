"""Hover help (V10): keep the pointer on a control, a small loading ring fills up, then the explanation appears.

Display only: nothing here reads or changes analysis settings. The delay is chosen in Help > Hover help
(3 s by default, as asked; 1.5 s or off) and saved in the user config.
"""
import tkinter as tk

RING_AFTER_MS = 400          # the ring appears shortly after the pointer stops on a control
STEP_MS = 40

# Explanations, by control text (buttons, check boxes) or by the label of the setting.
TIPS = {
    'Open dataset…': 'Choose the folder with the TIFF images and their Cellpose masks (_seg.npy or _cp_masks.tif). Sub-folders are scanned.',
    'Detect cells (Cellpose)…': 'Draws the cell masks with Cellpose for the images of a folder that have none (about 2 min per image without a graphics card). Existing masks are never replaced. Check the contours before the run.',
    'Several folders…': 'Open several folders at once (Ctrl or Shift in the picker), e.g. one per amino acid. They are analysed together, nothing is copied or merged: make sure they belong to the same experiment.',
    '◀': 'Previous image.',
    '▶': 'Next image.',
    'File report': 'Show how every file was paired (image + mask) and which files were ignored or ambiguous.',
    'Maxima audit': 'Export, for the current image, every candidate maximum and why it was counted or rejected (Excel).',
    'Detection engine': 'Fiji native = the ImageJ MaximumFinder itself (reference, validated 48/48). The other engines are not validated against Fiji.',
    'Connect Fiji installation…': 'Select your Fiji.app folder once. A smoke test checks that the native MaximumFinder runs before it is used.',
    'Fiji reference settings': 'Restore the reference counting settings (Fiji native, prominence 30, optional filters off).',
    'Prominence': 'How much a peak must stand out from its surroundings to be counted (Fiji "prominence"). Higher = fewer, brighter granules.',
    'Min. raw intensity': 'Peaks dimmer than this raw intensity (0-255) are not counted.',
    'Min. local contrast': 'Peaks with less contrast than this against the local background are not counted (0 = off).',
    'Strict maxima (Fiji only)': 'Fiji "strict" mode: a maximum must also exceed the prominence above the image minimum.',
    'Exclude edge maxima': 'Ignore maxima touching the image border (Fiji "exclude edge maxima").',
    'Channel if MERGED': 'Which channel holds the granule signal when the TIFF has several channels (2 = G3BP1 in MERGED_MAX).',
    'Background radius (px)': 'Radius used to estimate the background for the "Background corrected" view and corrected measurements.',
    'Min. spot sigma (px)': 'Smallest spot size looked for by the multiscale engine (not used by Fiji native).',
    'Max. spot sigma (px)': 'Largest spot size looked for by the multiscale engine (not used by Fiji native).',
    'Area threshold': 'Pixels at or above this intensity belong to a granule area. Changes areas, not the count.',
    'Min. area (pixels)': 'Granule areas smaller than this are not measured (the granule can still be counted).',
    'Max. area (0 = off)': 'Areas larger than this are treated as clumps and not measured (0 = no limit).',
    'Min. circularity (0 = off)': 'Areas less round than this are not measured (0 = off).',
    'Measure on corrected signal': 'Measure areas on the background-corrected image instead of the raw signal.',
    'Reject isolated shape failures\nfrom count too': 'A single-peak region that fails the shape filter is also removed from the count, not only from the area.',
    'µm/pixel (blank = TIFF)': 'Pixel size. Leave blank to use the calibration stored in the TIFF.',
    'Exclude border cells': 'Cells touching the image border are left out of all results.',
    'Optional separation method': 'Size method used in every result: Conservative (no split) is the reference; Watershed, Progressive split and Half-max estimate the areas. The number of granules is the same with every method, only their area changes.',
    'Export estimated split areas': 'Also export the areas of split granules (marked as estimated).',
    'Half-max area (EXPERIMENTAL,\nextra workbook, Watershed only)': 'Experimental half-maximum area, written to a separate workbook. Not validated.',
    '⚙ Display…': 'Choose what is shown under the images (counts, areas, calibration, legend, mouse hints) and which views the image panels offer. Display only.',
    'Linked zoom': 'Zoom of both image panels (display only).',
    'Brightness (%)': 'Display brightness only. Never changes measurements.',
    'Cellpose outlines': 'Show the cell contours from Cellpose.',
    'Granule centers': 'Show the detection markers (rings) on counted granules.',
    'Edit mode': 'Navigate, add a granule or remove one by clicking the image. Edits are saved per image and per settings.',
    'Undo': 'Undo the last manual edit on this image.',
    'Clear image': 'Remove all manual edits on this image.',
    'Reapply valid points…': 'Carry manual edits made with other settings over to the current settings (points that no longer make sense are dropped).',
    'Save corrections': 'Save manual edits next to the dataset so they are reused by the batch.',
    'Reset settings': 'Back to the default settings.',
    'View': 'What this panel shows. Display only: the exported results follow the settings, not the view.',
    'Condition :': 'Condition (amino acid) of the current image. Usually read from the file name.',
    'Experiment override:': 'Experiment ID for this image only, when it differs from the Experiment Manager.',
    'Conditions…': 'Table of the condition read for each folder or file name. Orange = to choose (unknown, ambiguous like Glu, or folder and file name disagree): the batch waits until it is done. Yellow = typo corrected, to check.',
    'Save metadata': 'Save conditions and overrides to conditions.csv in the dataset folder.',
    'Independent experiments confirmed': 'Tick only if the experiments are biologically independent. Without it, no p-values are produced.',
    'Excel into each condition folder': 'After the run, put a copy of each condition workbook into the folder of its images (for example the Glycine folder made from the .lif). The results folder stays complete; a folder with several conditions gets nothing; an existing file is never replaced.',
    'Outputs': 'Choose which files the batch writes (Excel, Prism, figures, control images) and save the choice under a name. Results are the same; technical data and the manifest are always written.',
    'Run batch analysis': 'Analyse every image with the current settings and write all result files to a new dated folder.',
    'Stress induction (optional):': 'Stress technique. It is written in the results and in every file name. "Other…" adds your own name.',
    'QC images:': 'Essential = the control images needed for checking; All views = every view for every image (slower, bigger).',
    'Experiment…': 'Experiment ID, passage, date and statistical design (Experiment Manager).',
}


def _text(w):
    try:
        return w.cget('text')
    except tk.TclError:
        return ''


def key_for(w):
    """The TIPS key of a control: its own text, else the label it belongs to."""
    t = _text(w)
    if isinstance(t, str) and t in TIPS:
        return t
    labels = [s for s in w.master.winfo_children() if s.winfo_class() == 'TLabel' and _text(s) in TIPS]
    if w.winfo_class() == 'Scale':                     # slider: the label of the row just above it
        sibs = w.master.winfo_children()
        i = sibs.index(w)
        if i and sibs[i - 1].winfo_class() == 'TFrame':
            labels = [s for s in sibs[i - 1].winfo_children() if s.winfo_class() == 'TLabel' and _text(s) in TIPS] or labels
    if not labels:
        return None
    if len(labels) == 1:
        return _text(labels[0])
    # several labels in one bar: the closest label placed before the control
    sibs = w.master.winfo_children()
    before = [s for s in sibs[:sibs.index(w)] if s in labels]
    return _text(before[-1]) if before else None


INTERACTIVE = ('TButton', 'TCheckbutton', 'TCombobox', 'TSpinbox', 'TEntry', 'Scale', 'TRadiobutton')


class Hover:
    def __init__(self, root, theme, delay_ms):
        self.root, self.theme, self.delay = root, theme, delay_ms
        self.win = self.job = None

    def attach(self, w, text):
        w.bind('<Enter>', lambda e: self.start(w, text), add='+')
        for ev in ('<Leave>', '<ButtonPress>', '<KeyPress>', '<MouseWheel>'):
            w.bind(ev, lambda e: self.hide(), add='+')

    def start(self, w, text):
        self.hide()
        if self.delay() > 0:
            self.job = self.root.after(RING_AFTER_MS, lambda: self.ring(w, text, 0))

    def _popup(self, w):
        win = tk.Toplevel(self.root)
        win.wm_overrideredirect(True)
        win.attributes('-topmost', True)
        x, y = w.winfo_pointerx() + 16, w.winfo_pointery() + 18
        win.geometry(f'+{x}+{y}')
        return win

    def ring(self, w, text, elapsed):
        if not w.winfo_exists():
            return self.hide()
        total = max(self.delay() - RING_AFTER_MS, STEP_MS)
        if self.win is None:
            self.win = self._popup(w)
            self.canvas = tk.Canvas(self.win, width=22, height=22, bg=self.theme.PANEL, highlightthickness=0)
            self.canvas.pack()
        c = self.canvas
        c.delete('all')
        c.create_oval(3, 3, 19, 19, outline='#2a3a4a', width=3)
        c.create_arc(3, 3, 19, 19, start=90, extent=-359.9 * min(elapsed / total, 1), style='arc',
                     outline=self.theme.ACCENT, width=3)
        if elapsed >= total:
            return self.show(w, text)
        self.job = self.root.after(STEP_MS, lambda: self.ring(w, text, elapsed + STEP_MS))

    def show(self, w, text):
        self.hide()
        self.win = self._popup(w)
        frame = tk.Frame(self.win, bg=self.theme.ACCENT, padx=1, pady=1)
        frame.pack()
        tk.Label(frame, text=text, justify='left', wraplength=340, bg=self.theme.PANEL, fg=self.theme.FG,
                 padx=10, pady=7, font=('Segoe UI', 9)).pack()
        self.win.update_idletasks()                  # keep the whole bubble on screen (controls near the edges)
        px, py = w.winfo_pointerx(), w.winfo_pointery()
        bw, bh = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        x = max(4, min(px + 16, sw - bw - 4))
        y = py + 18 if py + 18 + bh < sh - 40 else max(4, py - bh - 10)
        self.win.geometry(f'+{x}+{y}')

    def hide(self):
        if self.job:
            self.root.after_cancel(self.job)
            self.job = None
        if self.win is not None:
            self.win.destroy()
            self.win = None


def install(root, theme, delay_ms, extra=None):
    """Attach hover help to every interactive control under root that has an explanation.
    extra: {widget: text} for controls without a text or label (e.g. the two view selectors).
    Returns the list of controls left without help (for the test)."""
    hover = Hover(root, theme, delay_ms)
    missing = []

    def walk(w):
        yield w
        for c in w.winfo_children():
            yield from walk(c)
    extra = extra or {}
    for w in walk(root):
        if w in extra:
            hover.attach(w, extra[w])
        elif w.winfo_class() in INTERACTIVE:
            k = key_for(w)
            if k:
                hover.attach(w, TIPS[k])
            else:
                missing.append(w)
    return hover, missing
