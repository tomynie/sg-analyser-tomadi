SG Analyser Tomadi V10 | XULAB
To install on another PC: read COMMENT_INSTALLER.txt (French, 5 steps; one double-click on INSTALLER.bat).
Read V10_QUICK_START.txt first. The V6.1 reference below describes the unchanged imaging workflow; its older statistical/export details are superseded by the V10 guide.

SG ANALYSER TOMADI V6 | XULAB | USER GUIDE
==================================
Experimental research software. This release is not a validated biological assay.

WINDOWS QUICK START
1. Extract the ZIP. Copy the contents to your existing V5 folder (keep .venv),
   or use a new folder and run INSTALL.bat. No extra Python dependencies over V5. Keep the existing Fiji connection and correction files.
2. Double-click START.bat (LANCER.bat is an equivalent launcher).
3. Open a dataset folder or the included EXAMPLE (four Alanine fields).
   Only load trusted Cellpose NPY files: they use Python pickle.
4. Review the file report. G3BP1_MAX is preferred to MERGED_MAX; Cellpose NPY
   masks are preferred to label PNG/TIFF. Date suffixes after MAX are preserved
   in matching. Ambiguous pairs are not processed. Z-stacks/DAPI are ignored.
   Files must be 8-bit 2D YX or CYX TIFF and correctly aligned cell masks.

DETECT TAB
Fiji native: click Connect Fiji installation and select the Fiji.app directory
(not the executable). The program finds the installed ImageJ ij.jar and Java,
then calls MaximumFinder.getMaxima via a bundled Java helper. A synthetic spot
smoke test runs on connection. No silent Python fallback. Fiji is not bundled.
Choose prominence 30, raw intensity 0, local contrast 0, strict off, edge maxima
off, and shape rejection off for a comparison to Fiji's Find Maxima on the same
unmodified 8-bit grayscale image, with no ROI or threshold. Cell masks and any
additional filters restrict the output in this program. Check matching options.
Click Fiji reference settings to restore prominence 30 and disable additional
count filters. Once connected, the saved Fiji installation is selected at the
next launch. Match Fiji strict/edge/threshold/ROI options when comparing raw
maxima. Native calls may briefly block the preview while Java starts. Results are cached.
If the connection fails, check Fiji's jars directory and its bundled Java folder
(or Java on PATH). Native code requires the four-argument MaximumFinder API.

Local multiscale: optional engine, initial prominence 3 (DoG response intensity units, NOT Fiji
units), raw intensity 0, local contrast 0. These are exploratory starting values.
Increase prominence and/or contrast if diffuse signal is detected as spots.
Legacy Python: original h-maxima style, for comparing to V3, not Fiji equivalent.
Min. raw intensity filters peaks using original intensity. Min. local contrast
filters using the background-corrected intensity. Strict is Fiji-only.

LOCAL TAB
Background radius: disk grayscale opening estimates the local background.
This is a morphological background subtraction, not exact Fiji Rolling Ball.
Radius 0 disables it. Sigma range (pixels): small/mid/large Gaussian scales;
DoG response = maximum of positive Gaussian differences (scale ratio 1.8).
The local engine uses h-maxima on this response. Tune the spot scale using
positive and negative controls. Spot sigma is not a measured granule radius.

AREA TAB
Area threshold defines connected regions on the original image by default.
Measure on corrected signal uses background-subtracted intensity instead;
its threshold is not equivalent to a raw threshold. Raw measurements are
preferred for direct protocol comparisons unless a corrected method is validated.
Minimum/maximum area (pixels) and minimum circularity filter size estimates.
Max area 0 and circularity 0 disable these filters. Circularity is estimated
with Crofton perimeter; tiny pixels have uncertain shape. Shape-count option
also rejects isolated, above-threshold regions failing maximum area/circularity;
it does not reject unresolved clusters or below-threshold peaks. Cell border
exclusion removes cropped cells. Leave calibration blank to read TIFF metadata.
Conservative: count distinct peaks but exclude unresolved multi-peak regions
from size. Watershed: marker-based intensity partition within threshold region,
only within one cell and away from image edges. Split areas are estimates.
Export estimated split areas is OFF by default; comparison always available.
Progressive split: for each connected threshold component containing multiple
maxima, increase the threshold in one-unit steps until all maxima belong to
separate connected regions and all are still present. These independently
resolved cores seed intensity-guided growth inside the original threshold
component. The final areas can differ; this is not an equal split. If no such
threshold exists before a peak disappears, keep the cluster unmeasured. Core
area, isolation threshold, grown area and unresolved reason are recorded in
Technical_data. Select Progressive split on either display panel to inspect it;
choose that optional separation method and tick Export estimated split areas to
use grown estimates in the final statistics. No separation mode changes counts.
Neither watershed nor progressive growth establishes exact physical granule
boundaries. Verify on original images and use a consistent validated method.

FIJI REFERENCE AND AUDIT
The GUI starts in Fiji native (connect Fiji if necessary). Raw maxima is the
unmodified full-image output from ImageJ MaximumFinder. Maxima shows the counted
points in accepted cells after enabled filters and corrections. Maxima audit
lists disjoint exclusions, and exports the exact 8-bit signal TIFF and pixel
coordinates. To compare, open that TIFF in Fiji, reset threshold and ROI, match
strict/edge/prominence settings, choose Process > Find Maxima > List, save the
Results table as CSV, then use Compare Fiji List in the audit window. It reports
coordinate equality and saves differences if requested. This distinguishes
full-image matching from the cell-assignment step. Any mismatch in raw maxima
requires checking settings, image and ImageJ version; do not assume all count
differences are outside cells. The 1830 vs 1811 example has not been audited yet.

VIEW TAB
Linked zoom, brightness, overlays are display-only. Mouse wheel zooms; hold
left mouse button and drag in Navigate mode to pan both views, or click to
recenter. Right mouse drag pans in every mode without editing points.
Custom Windows cursors distinguish navigation, addition and removal; standard
cursors are used if the custom cursor is unsupported. Each panel can show Original, Maxima,
Threshold, Conservative, Watershed, Progressive split, Raw maxima, Background corrected, Spot response (4x).
The spot-response panel scales DoG by 4 for visibility only.

EDIT TAB
After fixing shared analysis settings, choose Add granule or Remove granule.
Click inside an included cell to add a center; removal chooses the nearest
counted peak within 4 original pixels. Zoom first. Added points show cyan.
Undo and Clear image are available. Save corrections writes a JSON file in the
input dataset; originals and Cellpose masks are never changed. Edits are tied
to the exact settings and relative filename; changing settings makes those edits
inactive, and the batch warns about inactive edits. Do not replace images/masks
with different data under the same name while reusing corrections. A manual
point may be counted but not measurable if its region is below threshold or
ambiguous. Return to Navigate mode to recenter. Apply identical review criteria
across conditions and ideally review blinded to treatment.

OUTPUT | INDIVIDUAL WORKBOOKS + GLOBAL COMPARISON
Choose the parent folder of all conditions for the SAME stress method:
  Heat Shock/Control/..., Heat Shock/Alanine/..., Heat Shock/Proline/...
Stress induction (optional): Not specified, Heat Shock, Sodium arsenite (As).
The selected method labels file names, plots, spreadsheets and run metadata.
Do not combine distinct stresses in one run. Analyze the As folder separately.
Filename checks warn about obvious mixed methods but cannot infer every design.
Check inferred condition names and replicate identifiers in the interface.
Known amino-acid abbreviations are normalized. Set condition and biological
replicate for every field. Save metadata to conditions.csv. Only confirm
independent replicates if the experimental units are truly independent, not
cells or fields from the same well. Paired designs are not tested here.

One run produces:
  Heat_Shock_Control_<run ID>.xlsx, Heat_Shock_Alanine_<run ID>.xlsx, etc.
  Global_Comparison_<run ID>.xlsx (at least two conditions)
  Graphs/                    Dated PNG, PDF, SVG publication-style plots
  Prism/                     Dated .pzfx and Excel import workbook
  Control_images/            Essential = original + selected analysis per field;
                             All views = original, conservative, watershed,
                             progressive and raw maxima per field
  Technical_data/            Dated Analysis_details.xlsx (settings, QC, input
                             report, corrections, raw coordinates, split audit)
                             Dated Manual_edits.json (machine-readable audit)
Each run ID includes local timestamp with microseconds and random suffix; each
run uses a new directory and will not overwrite an existing output directory.
The run date is the analysis date, not the sample acquisition date.
Source metadata and saved correction files intentionally remain reusable.

Individual workbooks contain Overview, SG Analysis (original lab layout with
29 live formulas), Granules and Run details. Single-group runs also embed their
figures. The Global Comparison workbook contains descriptive summaries, figures, all
pairwise comparisons, statistical tests and replicate-level summaries. Global
summaries are export snapshots, not linked to edits in other workbooks.
Plots adapt to available AAs. With more than four AAs, the reference panels are
Control/Glutamine/Glycine/Proline and Control/Alanine/Asparagine/Threonine/Valine,
with missing groups omitted and other AAs in additional panels. Panels share the
same y-axis scale; control is repeated visually, not duplicated in the tests.
Significance bars compare against control; all pairs remain in the workbook.

Summary formulas are linked to the cell table; plots and inferential statistics
are snapshots of the run and must be regenerated if data change. Mean area uses
only cells with measurable SGs, never zero-filled. Per-cell SD/SEM is descriptive.
Kruskal-Wallis + Dunn-Holm is performed only with at least three eligible
independent biological replicates per group, no shared replicate IDs across
conditions, and no failed or unresolved input pairs. Without this, descriptive
comparisons and plots remain available, but no significance stars are invented.
Review positive AND negative controls from the same acquisition protocol before
batch analysis. Compare counts to manual annotations, and check split contours.
No fixed conversion exists between Fiji and DoG prominence.

GRAPH PAD PRISM
The .pzfx contains editable Column data tables, one column per condition.
Cell-level size/count and image percentages are descriptive. Separate biological
replicate means are provided when identifiers exist. In Prism, open the .pzfx,
then create a Column scatter plot and adjust its axes, colors and mean/SEM.
For valid independent replicates, use a suitable analysis and control contrasts.
The Excel import workbook is a fallback and contains adjusted p-values already
calculated by Tomadi. Prism-native preformatted graph and analysis objects are
not generated; opening the PZFX in the user's Prism installation is not tested.
Do not treat individual cells as independent experimental replicates. The
preformatted PNG/PDF/SVG graphs retain the control significance bars when valid.
File > Open last Prism data project opens the PZFX using Windows file association.

DEVELOPMENT TESTS
Python local engine and batch tested on 4 example images (123 cells); GUI opened
on Linux virtual display. Native Java helper compiled; native integration needs
verification using your installed Fiji. Windows launcher not run here.

The Fiji MaximumFinder Java bridge and its input pixels are unchanged from V5.
See TEST_NOTES.txt for verification and limitations.


V6.1 AURORA INTERFACE
Rounded controls, subtle static gradients, adaptive installed system font, scrollable settings panels and rounded image frames. No new dependencies. Native OS title bars and dialogs remain controlled by the operating system. All scientific functions and export formats are unchanged from V6.
