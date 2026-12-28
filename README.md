# SG Analyser Tomadi

Desktop application to count and measure **stress granules** (G3BP1 immunofluorescence) in microscopy images, cell
by cell, and to export the results for Excel and GraphPad Prism.

It was developed during a Master's (M2) internship. It is a **research prototype**: results are labelled
provisional and should be checked by the user before they are used.

## What it does

1. **Microscope files (optional)**: reads Leica `.lif` files and writes, for each image, 2D maximum projections
   (merged and G3BP1 channel) plus the original Z-stack, one folder per condition.
2. **Cells**: segments the cells with [Cellpose](https://github.com/MouseLand/cellpose) (optional dependency), or
   uses existing Cellpose masks (`_seg.npy`, `_cp_masks.tif`). Masks can be corrected in a built-in editor
   (outline, brush, eraser, cut a cell in two, automatic clean-up, undo).
3. **Granules**: detects granules inside each cell and measures their area.
   - Detection engines: **Fiji native** (calls the ImageJ `MaximumFinder` of the user's own Fiji installation
     through a small Java helper, `NativeMaxima.java`), or two Python engines (*Local multiscale*, *Legacy Python*)
     that are not validated against Fiji.
   - Area: pixels above a fixed intensity threshold. Touching granules can be left unmeasured (*Conservative*) or
     split by *Watershed*, *Progressive split*, *Progressive split V2* or *Half-max*. Split areas are estimates and
     are marked as such. The number of granules is the same with every area method.
   - Manual corrections of the detected points (add / remove), stored with checks so that they are only re-applied
     to the same image, mask and settings.
4. **Results**: one Excel workbook per condition and a global workbook (per-cell and per-image tables, quality
   control, run details), figures (PNG, PDF, SVG), a Prism `.pzfx` file with the data tables, and a
   `manifest.json` with checksums of the inputs and outputs. Statistical tests are provided with warnings when the
   design does not support them (for example when cells, not independent experiments, are the replicates).

A command-line interface (`sg_cli.py`) runs the same analysis as the interface from a saved preset.

## Installation (Windows)

Requirements: Windows, Python 3.10–3.12. Fiji is needed only for the *Fiji native* engine.

1. Download or clone this repository.
2. Double-click `INSTALLER.bat`. It creates a `.venv` folder next to the code and installs the analysis, the
   PySide6 interface and, if you accept, Cellpose (large download). It can be run again: it only adds what is
   missing.
3. Start the application with the desktop icon created by the installer, or `Tomadi.pyw`.

Manual installation:

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-qt.txt
.venv\Scripts\python.exe -m pip install -r requirements-cellpose.txt   # optional, for cell segmentation
.venv\Scripts\pythonw.exe Tomadi.pyw
```

For the *Fiji native* engine, install [Fiji](https://fiji.sc/) and select its folder once in the application
(*Connect Fiji installation…*). A smoke test checks that the native `MaximumFinder` runs.

The installer messages and some user guides (`COMMENT_INSTALLER.txt`, `docs/`) are in French.

## Usage

1. *Microscope (.lif)* page (optional): convert a `.lif` file into one folder per condition.
2. *Cells* page: add the image folders, segment the cells, check and correct the masks.
3. *Granules* page: open (or drop) the folders, check the detected conditions, adjust the detection settings on
   the preview, then *Run batch analysis*.
4. *Full automatic* page: runs the steps above in one go with the settings chosen at the start.

Expected input: 8-bit TIFF images (2D, `YX`, or multi-channel `CYX` maximum projections) with a spatial calibration
in µm, or a calibration entered by hand. Conditions are recognised from folder and file names (for example
`Control`, `Ctrl`, amino-acid names or codes); unrecognised names block the run until they are assigned.

Command line: see `docs/CLI.md` (in French) and `.venv\Scripts\python.exe sg_cli.py run --help`.

## Tests

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -m "not slow"
```

The lab dataset used during development (example images, masks, reference exports and a lab Prism file) is
**not distributed**. The tests that need it are not collected when it is absent; the remaining tests use synthetic
images. Tests that need Fiji are skipped unless a Fiji installation is found (`TOMADI_FIJI` environment variable).

## Known limitations

- Research prototype; results are marked provisional. Prism compatibility of the `.pzfx` export has only been
  checked for the data tables: Prism analyses and graphs are not written by Tomadi.
- Granule area at a fixed threshold depends on granule brightness and on the threshold chosen. Split areas
  (Watershed, Progressive split, Half-max, Progressive split V2) are estimates. Half-max and Progressive split V2
  are experimental and have been evaluated on synthetic images, not against hand-traced contours.
- The detection misses part of the small or dim granules that touch a brighter neighbour (seen on synthetic
  images with known truth, `tools/split_benchmark.py`). No area method corrects missed detections.
- Only 8-bit images are accepted; no automatic intensity conversion.
- The Python detection engines are not validated against Fiji; use *Fiji native* as the reference.
- Installers, desktop shortcut and the multi-folder picker are Windows-only. Other systems are untested.
- Statistics: per-cell tests treat cells as independent, which they are not (cells of one experiment are not
  biological replicates). The application warns about this; experiment-level tests need several independent
  experiments.

## Third-party software

Tomadi does not include code or binaries from Cellpose, Fiji or ImageJ. It calls them when the user has installed
them: Cellpose through its Python API, ImageJ's `MaximumFinder` through Java reflection on the user's own Fiji
`ij.jar`. See `requirements*.txt` for the Python packages used.

## License

See `LICENSE`.
