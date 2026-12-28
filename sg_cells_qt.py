"""V10.2, PySide6: cell segmentation page (Cellpose) and the mask editor with the tools and shortcuts of the Cellpose GUI.

Nothing is calculated here: segmentation is sg_cellpose (same settings as Cellpose_Auto_V4), the correction rules are
sg_maskedit. Masks are written next to the image they come from, in its own folder, whatever the number of folders.

Cellpose GUI controls reproduced (cellpose/gui/guihelpwindowtext.html, Cellpose 4):
  Pan = left-click + drag        Zoom = wheel, + / -          Full view = double-click or Space
  Select = left-click on a cell  Delete = Ctrl + left-click   Merge = Alt + left-click on two cells
  Draw = right-click to start, right-click again or come back to the start circle to close; Esc cancels
  Ctrl+Z undo   Ctrl+Y restore deleted cell   Ctrl+0 clear all   Ctrl+S save
  A / D or Left / Right previous / next image   W / S or Up / Down colour (RGB, gray, red, green, blue)
  R / G / B red, green or blue only   X masks on/off   Z outlines on/off   , / . brush size
Like the Cellpose GUI, a drawn cell is saved at once (here: also deletions and merges); the first save of an image keeps
a copy of its previous mask in Tomadi_mask_history/.
"""
import queue
import threading
import traceback
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt

import sg_cellpose
import sg_maskedit
import sg_v4

COLOURS = ('RGB', 'Gray', 'Red', 'Green', 'Blue')
BRUSHES = (1, 3, 5, 7, 9)
HELP = ('Tools: 1 Select · 2 Outline · 3 Brush · 4 Eraser · 5 Cut  ·  Brush size: [ / ]  ·  Move the image: drag, '
        'middle button, or left-drag while drawing an outline  ·  Zoom: wheel or + / −  ·  Full view: Space  ·  '
        'Outline: click (or right-click) to start, click again, Enter or the start circle to close, Esc cancels  ·  '
        'Delete: Ctrl+click  ·  Merge: Alt+click two cells  ·  Undo: Ctrl+Z  ·  Restore deleted: Ctrl+Y  ·  '
        'Images: A / D  ·  Colour: W / S, R / G / B  ·  Masks (and their outlines): X  ·  Outlines: Z  ·  '
        'Saved automatically after each change')


def palette(n):
    """Fixed random colours per label (same image, same colours)."""
    rng = np.random.default_rng(7)
    c = rng.integers(60, 256, size=(n + 1, 3)).astype(np.uint8)
    c[0] = 0
    return c


def display(image):
    """sg_cellpose.read_image result (0-255, 3 channels) -> uint8 RGB with 1-99 % contrast per channel."""
    a = np.asarray(image, np.float32)
    out = np.zeros(a.shape, np.uint8)
    for c in range(a.shape[-1]):
        ch = a[..., c]
        if not ch.any():
            continue
        lo, hi = np.percentile(ch, (1, 99.5))
        out[..., c] = np.clip((ch - lo) * 255 / max(hi - lo, 1e-6), 0, 255).astype(np.uint8)
    return out


TOOLS = ('Select', 'Outline', 'Brush', 'Eraser', 'Cut')
TOOL_ICONS = {'Select': '✥', 'Outline': '✎', 'Brush': '●', 'Eraser': '◌', 'Cut': '✂'}
TOOL_TIPS = {'Select': 'Select (1): click a cell to select it, drag to move the image, Ctrl+click deletes, Alt+click two cells merges.',
             'Outline': 'Outline (2): click (or right-click) to start, move around the cell, click again or come back to the '
                        'start circle to close. While drawing you can still drag the image with the left button or zoom.',
             'Brush': 'Brush (3): paint to add pixels to the cell under the start of the stroke (a new cell on background). '
                      'Never takes pixels from another cell.',
             'Eraser': 'Eraser (4): paint to remove pixels from the cells.',
             'Cut': 'Cut (5): drag a line across a cell to split it in two.'}
LINE_COLOURS = ('Cell colours', 'White', 'Yellow', 'Cyan')
GLOW = QtGui.QColor(0, 229, 255)


EDITOR_DEFAULTS = {'source': 'Merged', 'bright': 100, 'radius': 4, 'fill': 45, 'line_width': 1, 'line_colour': 'Cell colours',
                   'min_area': 50}


def editor_prefs():
    """Mask-editor display preferences, kept in the user config between sessions."""
    import sg_qt
    saved = sg_qt.load_cfg().get('mask_editor') or {}
    out = dict(EDITOR_DEFAULTS)
    for k, v in saved.items():
        if k in out and isinstance(v, type(out[k])):
            out[k] = v
    if out['source'] not in ('Merged', 'G3BP1 only'):
        out['source'] = 'Merged'
    if out['line_colour'] not in LINE_COLOURS:
        out['line_colour'] = 'Cell colours'
    return out


def save_editor_prefs(**kw):
    import sg_qt
    sg_qt.save_cfg(mask_editor={**editor_prefs(), **kw})


class MaskCanvas(QtWidgets.QWidget):
    """Image + cells, with the mouse and keyboard controls of the Cellpose GUI and the V10.3 tools
    (outline, brush, eraser, cut, automatic clean-up), a brush-size cursor, brightness and outline settings."""
    changed = QtCore.Signal()          # mask edited (and saved)
    navigate = QtCore.Signal(int)      # -1 / +1: previous / next image
    message = QtCore.Signal(str)
    tool_changed = QtCore.Signal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(300, 300)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.rgb = None
        self.mask = None
        self.image_path = self.mask_path = self.folder = None
        self.show_masks, self.show_outlines = True, True
        self.colour, self.brush_i = 'RGB', 0
        self.scale, self.off = 1.0, QtCore.QPointF(0, 0)
        self.stroke, self.drag, self.selected, self.alt_first = None, None, 0, 0
        self.composite = None
        self.saved_once = set()
        self.autosave = True
        # V10.3 settings
        self.tool = 'Select'
        self.radius = 4                  # brush / eraser radius in image pixels
        self.bright = 1.0                # display brightness (x), never changes the data
        self.fill = .45                  # opacity of the cell colours
        self.line_width = 1              # outline thickness in image pixels
        self.line_colour = 'Cell colours'
        self.mouse = None                # last mouse position (screen) for the brush cursor
        self.paint_pts, self.paint_label, self.cut_line = None, 0, None
        self.apply_cursor()

    # ----- data
    def load(self, image_path, mask_path, folder):
        self.image_path, self.mask_path, self.folder = Path(image_path), Path(mask_path), Path(folder)
        rgb = display(sg_cellpose.read_image(self.image_path))
        m = sg_maskedit.load(self.mask_path)
        if m.shape != rgb.shape[:2]:
            raise ValueError(f'Mask {m.shape} and image {rgb.shape[:2]} sizes differ.')
        self.rgb, self.mask = rgb, sg_maskedit.Mask(m)
        self.stroke, self.selected, self.alt_first = None, 0, 0
        self.paint_pts, self.cut_line = None, None
        self.rebuild()
        self.fit()

    def cells(self):
        return self.mask.count() if self.mask else 0

    def set_option(self, **kw):
        """Display options from the toolbar: bright, fill, line_width, line_colour, show_masks, radius, tool."""
        for k, v in kw.items():
            setattr(self, k, v)
        if 'tool' in kw:
            self.stroke, self.paint_pts, self.cut_line = None, None, None
            self.apply_cursor()
            self.tool_changed.emit(self.tool)
        self.rebuild()

    def rebuild(self):
        if self.rgb is None:
            self.composite = None
            self.update()
            return
        base = self.rgb
        if self.colour == 'Gray':
            g = base.max(axis=2)
            base = np.stack([g, g, g], -1)
        elif self.colour in ('Red', 'Green', 'Blue'):
            k = ('Red', 'Green', 'Blue').index(self.colour)
            ch = base[..., k]
            base = np.stack([ch, ch, ch], -1)
        img = base.astype(np.float32) * self.bright
        m = self.mask.m
        if self.show_masks and m.any():                  # masks hidden: their outlines are hidden too
            pal = palette(int(m.max()))
            if self.fill > 0:
                col = pal[m].astype(np.float32)
                inside = m > 0
                img[inside] = img[inside] * (1 - self.fill) + col[inside] * self.fill
            if self.show_outlines:
                o = sg_maskedit.outlines(m)
                if self.line_width > 1:
                    from scipy import ndimage as ndi
                    o = ndi.binary_dilation(o, iterations=self.line_width - 1) & (m > 0)
                if self.line_colour == 'Cell colours':
                    img[o] = pal[m][o] * .4 + 150
                else:
                    img[o] = {'White': (255, 255, 255), 'Yellow': (255, 230, 60), 'Cyan': (0, 229, 255)}[self.line_colour]
        if self.selected and (m == self.selected).any():
            o = sg_maskedit.outlines(np.where(m == self.selected, 1, 0))
            img[o] = (255, 230, 60)
        a = np.ascontiguousarray(np.clip(img, 0, 255).astype(np.uint8))
        h, w, _ = a.shape
        self.composite = QtGui.QImage(a.data, w, h, 3 * w, QtGui.QImage.Format.Format_RGB888).copy()
        self.update()

    # ----- view
    def fit(self):
        if self.rgb is None:
            return
        h, w = self.rgb.shape[:2]
        self.scale = min(self.width() / w, self.height() / h) * .98
        self.off = QtCore.QPointF((self.width() - w * self.scale) / 2, (self.height() - h * self.scale) / 2)
        self.update()

    def to_image(self, pos):
        return QtCore.QPointF((pos.x() - self.off.x()) / self.scale, (pos.y() - self.off.y()) / self.scale)

    def to_screen(self, x, y):
        return QtCore.QPointF(self.off.x() + x * self.scale, self.off.y() + y * self.scale)

    def zoom(self, factor, at=None):
        at = at or QtCore.QPointF(self.width() / 2, self.height() / 2)
        p = self.to_image(at)
        self.scale = min(max(self.scale * factor, .05), 40)
        self.off = QtCore.QPointF(at.x() - p.x() * self.scale, at.y() - p.y() * self.scale)
        self.update()

    def resizeEvent(self, e):
        if self.rgb is not None and e.oldSize().width() <= 0:
            self.fit()
        super().resizeEvent(e)

    def apply_cursor(self):
        """The system arrow is hidden where the tool draws its own cursor (brush ring, crosshair)."""
        if self.drag is not None and self.drag[3]:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self.tool in ('Brush', 'Eraser', 'Outline', 'Cut') or self.stroke is not None:
            self.setCursor(Qt.CursorShape.BlankCursor)
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def leaveEvent(self, e):
        self.mouse = None
        self.update()

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QtGui.QColor('#060b14'))
        if self.composite is None:
            p.setPen(QtGui.QColor('#9aafc7'))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, 'Choose an image in the list to see and correct its cells')
            return
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, self.scale < 1)
        h, w = self.rgb.shape[:2]
        p.drawImage(QtCore.QRectF(self.off.x(), self.off.y(), w * self.scale, h * self.scale), self.composite)
        if self.stroke:
            pts = [self.to_screen(x, y) for x, y in self.stroke]
            if self.mouse is not None:
                pts.append(QtCore.QPointF(self.mouse))
            self.glow_line(p, pts, QtGui.QColor('#ff4d6d'))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QtGui.QPen(QtGui.QColor('#ffd166'), 2))
            p.drawEllipse(pts[0], 7, 7)            # start circle: come back here to close the cell
        if self.paint_pts:
            colour = QtGui.QColor(0, 229, 255, 110) if self.tool == 'Brush' else QtGui.QColor(255, 80, 110, 110)
            pen = QtGui.QPen(colour, max(2., 2 * self.radius * self.scale), Qt.PenStyle.SolidLine,
                             Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawPolyline(QtGui.QPolygonF([self.to_screen(x, y) for x, y in self.paint_pts]))
        if self.cut_line:
            (x0, y0), (x1, y1) = self.cut_line
            self.glow_line(p, [self.to_screen(x0, y0), self.to_screen(x1, y1)], QtGui.QColor('#ffd166'), dash=True)
        self.draw_cursor(p)
        p.setPen(QtGui.QColor('#e9f2ff'))
        p.drawText(QtCore.QRectF(8, 6, self.width() - 16, 20), Qt.AlignmentFlag.AlignLeft,
                   f'{self.cells()} cells  ·  tool {self.tool}  ·  colour {self.colour}  ·  brush {self.radius} px  ·  '
                   f'masks {"on" if self.show_masks else "off"}  ·  outlines {"on" if self.show_outlines else "off"}')

    @staticmethod
    def glow_line(p, pts, colour, dash=False):
        if len(pts) < 2:
            return
        halo = QtGui.QColor(colour)
        halo.setAlpha(70)
        p.setPen(QtGui.QPen(halo, 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QtGui.QPolygonF(pts))
        p.setPen(QtGui.QPen(colour, 2, Qt.PenStyle.DashLine if dash else Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QtGui.QPolygonF(pts))

    def draw_cursor(self, p):
        """Futuristic cursor: a glowing ring the size of the brush, or a fine crosshair with a centre dot, so the
        exact pixel drawn is always visible (the system arrow is hidden)."""
        if self.mouse is None or (self.drag is not None and self.drag[3]):
            return
        c = QtCore.QPointF(self.mouse)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.tool in ('Brush', 'Eraser') and self.stroke is None:
            r = max(3., self.radius * self.scale)
            colour = GLOW if self.tool == 'Brush' else QtGui.QColor(255, 80, 110)
            halo = QtGui.QColor(colour)
            halo.setAlpha(60)
            p.setPen(QtGui.QPen(halo, 5))
            p.drawEllipse(c, r, r)
            p.setPen(QtGui.QPen(colour, 1.5))
            p.drawEllipse(c, r, r)
            p.drawPoint(c)
        elif self.tool in ('Outline', 'Cut') or self.stroke is not None:
            halo = QtGui.QColor(GLOW)
            halo.setAlpha(70)
            for pen in (QtGui.QPen(halo, 4), QtGui.QPen(GLOW, 1.2)):
                p.setPen(pen)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    p.drawLine(c + QtCore.QPointF(dx * 5, dy * 5), c + QtCore.QPointF(dx * 14, dy * 14))
                p.drawEllipse(c, 3, 3)
            p.setPen(QtGui.QPen(QtGui.QColor('white'), 1))
            p.drawPoint(c)

    # ----- editing
    def commit(self, what):
        self.rebuild()
        if self.autosave:
            self.save(quiet=True)
        self.message.emit(what)
        self.changed.emit()

    def save(self, quiet=False):
        if self.mask is None:
            return
        first = self.mask_path not in self.saved_once
        old = sg_maskedit.save(self.mask_path, self.mask.m, self.image_path, keep_previous=first)
        self.saved_once.add(self.mask_path)
        sg_maskedit.record(self.folder, self.image_path, self.mask_path, self.mask.count(), old)
        self.mask.changed = False
        if not quiet:
            self.message.emit(f'Saved {self.mask_path.name} ({self.mask.count()} cells).')

    def finish_stroke(self):
        pts, self.stroke = self.stroke, None
        self.apply_cursor()
        if pts and len(pts) >= 3 and self.mask.draw(pts, BRUSHES[self.brush_i]):
            self.commit('Cell drawn and saved.')
        else:
            self.message.emit('Nothing drawn: the outline was empty or inside an existing cell.')
            self.update()

    def clean(self, min_area):
        if self.mask is None:
            return (0, 0, 0)
        res = self.mask.clean(min_area)
        if any(res):
            self.selected = 0
            self.commit(f'Clean-up: {res[0]} hole pixel(s) filled, {res[1]} stray piece(s) and {res[2]} tiny cell(s) '
                        f'removed (Ctrl+Z undoes it).')
        else:
            self.message.emit('Clean-up: nothing to change.')
        return res

    # ----- mouse
    def mousePressEvent(self, e):
        if self.mask is None:
            return
        self.setFocus()
        pt = self.to_image(e.position())
        y, x = int(pt.y()), int(pt.x())
        mods = e.modifiers()
        b = e.button()
        if b == Qt.MouseButton.MiddleButton or (b == Qt.MouseButton.LeftButton and self.stroke is not None):
            self.drag = (e.position(), QtCore.QPointF(self.off), 0, True)      # move the image, even while drawing
            self.apply_cursor()
            return
        if b == Qt.MouseButton.RightButton or (b == Qt.MouseButton.LeftButton and self.tool == 'Outline'):
            if self.stroke is None:
                self.stroke = [(pt.x(), pt.y())]
                self.apply_cursor()
            elif b == Qt.MouseButton.RightButton:
                self.finish_stroke()
            self.update()
            return
        if b != Qt.MouseButton.LeftButton:
            return
        label = self.mask.label_at(y, x)
        if self.tool in ('Brush', 'Eraser'):
            self.paint_pts = [(pt.x(), pt.y())]
            self.paint_label = (label or self.selected) if self.tool == 'Brush' else 0
            self.update()
            return
        if self.tool == 'Cut':
            self.cut_line = [(pt.x(), pt.y()), (pt.x(), pt.y())]
            return
        if mods & Qt.KeyboardModifier.ControlModifier:
            if self.mask.delete(label):
                self.selected = 0
                self.commit(f'Cell {label} deleted (Ctrl+Y restores it).')
            return
        if mods & Qt.KeyboardModifier.AltModifier:
            if not label:
                return
            if self.alt_first and self.alt_first != label:
                a, self.alt_first = self.alt_first, 0
                if self.mask.merge(a, label):
                    self.selected = min(a, label)
                    self.commit('Cells merged.')
            else:
                self.alt_first, self.selected = label, label
                self.rebuild()
                self.message.emit('Alt+click a second cell to merge them.')
            return
        self.drag = (e.position(), QtCore.QPointF(self.off), label, False)

    def mouseMoveEvent(self, e):
        self.mouse = e.position()
        if self.drag:
            start, off, _, moving = self.drag
            if not moving and (e.position() - start).manhattanLength() >= 4:
                self.drag = (start, off, self.drag[2], True)
                self.apply_cursor()
            if self.drag[3]:
                self.off = off + (e.position() - start)
            self.update()
            return
        pt = self.to_image(e.position())
        if self.stroke is not None:
            last = self.stroke[-1]
            if abs(pt.x() - last[0]) + abs(pt.y() - last[1]) >= .7:
                self.stroke.append((pt.x(), pt.y()))
                x0, y0 = self.stroke[0]
                near = ((pt.x() - x0) ** 2 + (pt.y() - y0) ** 2) ** .5 * self.scale < 7
                if near and len(self.stroke) > 12:
                    self.finish_stroke()
        elif self.paint_pts is not None:
            last = self.paint_pts[-1]
            if abs(pt.x() - last[0]) + abs(pt.y() - last[1]) >= .5:
                self.paint_pts.append((pt.x(), pt.y()))
        elif self.cut_line is not None:
            self.cut_line[1] = (pt.x(), pt.y())
        self.update()

    def mouseReleaseEvent(self, e):
        if self.drag and e.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            start, _, label, moving = self.drag
            self.drag = None
            self.apply_cursor()
            if not moving and e.button() == Qt.MouseButton.LeftButton:
                if self.stroke is not None:                # a click while drawing (no drag): close the outline
                    self.finish_stroke()
                elif self.tool == 'Select':                # a click, not a drag: select the cell
                    self.selected = label
                    self.rebuild()
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self.paint_pts is not None:
            pts, self.paint_pts = self.paint_pts, None
            if self.tool == 'Brush':
                lab = self.mask.paint(pts, self.radius, self.paint_label)
                if lab:
                    self.selected = lab
                    self.commit(f'Cell {lab} painted.')
                else:
                    self.message.emit('Nothing painted (only background pixels can be added).')
            else:
                n = self.mask.erase(pts, self.radius)
                self.commit(f'{n} pixel(s) erased.') if n else self.message.emit('Nothing to erase here.')
            self.update()
        elif self.cut_line is not None:
            (p0, p1), self.cut_line = self.cut_line, None
            n = self.mask.cut(p0, p1, max(1, self.line_width))
            self.commit(f'Cell cut: {n} new cell(s).') if n else self.message.emit(
                'Nothing cut: draw the line right across a cell, from outside to outside.')
            self.update()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.stroke is None and self.tool == 'Select':
            self.fit()

    def wheelEvent(self, e):
        self.zoom(1.15 ** (e.angleDelta().y() / 120), e.position())

    # ----- keyboard (Cellpose GUI keys, plus 1-5 tools and [ ] brush size)
    def keyPressEvent(self, e):
        k, mods = e.key(), e.modifiers()
        ctrl = mods & Qt.KeyboardModifier.ControlModifier
        if self.stroke is not None:
            if k == Qt.Key.Key_Escape:
                self.stroke = None
                self.apply_cursor()
                self.update()
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.finish_stroke()
            return
        if ctrl:
            if k == Qt.Key.Key_Z and self.mask and self.mask.undo():
                self.commit('Undone.')
            elif k == Qt.Key.Key_Y and self.mask and self.mask.restore():
                self.commit('Deleted cell restored.')
            elif k == Qt.Key.Key_0 and self.mask and self.mask.m.any():
                if QtWidgets.QMessageBox.question(self, 'Clear all masks', 'Delete every cell of this image? '
                                                  '(Ctrl+Z undoes it.)') == QtWidgets.QMessageBox.StandardButton.Yes:
                    self.mask.clear()
                    self.commit('All cells cleared.')
            elif k == Qt.Key.Key_S:
                self.save()
            return
        tool_keys = {Qt.Key.Key_1: 'Select', Qt.Key.Key_2: 'Outline', Qt.Key.Key_3: 'Brush', Qt.Key.Key_4: 'Eraser',
                     Qt.Key.Key_5: 'Cut'}
        if k in tool_keys:
            self.set_option(tool=tool_keys[k])
        elif k in (Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight):
            self.set_option(radius=max(1, min(40, self.radius + (1 if k == Qt.Key.Key_BracketRight else -1))))
            self.tool_changed.emit(self.tool)
        elif k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom(1.25)
        elif k == Qt.Key.Key_Minus:
            self.zoom(.8)
        elif k == Qt.Key.Key_Space:
            self.fit()
        elif k == Qt.Key.Key_X:
            self.show_masks = not self.show_masks
            self.rebuild()
            self.tool_changed.emit(self.tool)
        elif k == Qt.Key.Key_Z:
            self.show_outlines = not self.show_outlines
            self.rebuild()
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_A):
            self.navigate.emit(-1)
        elif k in (Qt.Key.Key_Right, Qt.Key.Key_D):
            self.navigate.emit(1)
        elif k in (Qt.Key.Key_Up, Qt.Key.Key_W, Qt.Key.Key_Down, Qt.Key.Key_S):
            step = -1 if k in (Qt.Key.Key_Up, Qt.Key.Key_W) else 1
            self.colour = COLOURS[(COLOURS.index(self.colour) + step) % len(COLOURS)]
            self.rebuild()
        elif k in (Qt.Key.Key_R, Qt.Key.Key_G, Qt.Key.Key_B):
            want = {Qt.Key.Key_R: 'Red', Qt.Key.Key_G: 'Green', Qt.Key.Key_B: 'Blue'}[k]
            self.colour = 'RGB' if self.colour == want else want
            self.rebuild()
        elif k == Qt.Key.Key_Comma:
            self.brush_i = max(0, self.brush_i - 1)
            self.update()
        elif k == Qt.Key.Key_Period:
            self.brush_i = min(len(BRUSHES) - 1, self.brush_i + 1)
            self.update()
        else:
            super().keyPressEvent(e)


class SettingsDialog(QtWidgets.QDialog):
    """Advanced Cellpose settings (defaults of Cellpose_Auto_V4)."""
    def __init__(self, parent, cfg):
        super().__init__(parent)
        self.setWindowTitle('Cellpose settings | XULAB')
        form = QtWidgets.QFormLayout(self)
        self.fields = {}
        for k, label in sg_cellpose.LABELS.items():
            v = cfg.get(k, sg_cellpose.DEFAULTS[k])
            e = QtWidgets.QLineEdit('' if v is None else str(v))
            form.addRow(label, e)
            self.fields[k] = e
        self.msg = QtWidgets.QLabel('')
        form.addRow(self.msg)
        bar = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok |
                                         QtWidgets.QDialogButtonBox.StandardButton.RestoreDefaults |
                                         QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bar.accepted.connect(self.check)
        bar.rejected.connect(self.reject)
        bar.button(QtWidgets.QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(
            lambda: [e.setText('' if sg_cellpose.DEFAULTS[k] is None else str(sg_cellpose.DEFAULTS[k]))
                     for k, e in self.fields.items()])
        form.addRow(bar)
        self.values = None

    def check(self):
        try:
            self.values = {k: e.text() for k, e in self.fields.items()}
            sg_cellpose.clean(self.values)
        except (ValueError, TypeError) as e:
            self.msg.setText(str(e) or 'Invalid settings.')
            return
        self.accept()


class Sources(QtWidgets.QWidget):
    """The folders to process (several at once, drag and drop accepted). Results go back into each folder."""
    changed = QtCore.Signal()

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.folders = []
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.list = QtWidgets.QListWidget()
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setMinimumHeight(90)
        self.setAcceptDrops(True)
        lay.addWidget(self.list)
        row = QtWidgets.QHBoxLayout()
        for text, f in (('+ Folders…', self.add_dialog), ('+ .lif…', self.lif_dialog), ('Remove', self.remove),
                        ('Clear', self.clear)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(f)
            row.addWidget(b)
        lay.addLayout(row)
        self.summary = QtWidgets.QLabel('Drop folders (or a Leica .lif file) here, or use + Folders…')
        self.summary.setObjectName('Subtle')
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

    def add_dialog(self):
        import sg_winpick
        try:
            chosen = sg_winpick.pick_folders(int(self.window().winId()), initial=self.folders[-1] if self.folders else None)
        except Exception:
            f = QtWidgets.QFileDialog.getExistingDirectory(self, 'Folder with images')
            chosen = [f] if f else []
        self.add(chosen)

    def add(self, paths):
        for p in paths or []:
            p = Path(p).resolve()
            if p.is_dir() and p not in self.folders:
                self.folders.append(p)
        self.refresh()

    def remove(self):
        rows = sorted({i.row() for i in self.list.selectedIndexes()}, reverse=True)
        for r in rows:
            del self.folders[r]
        self.refresh()

    def clear(self):
        self.folders = []
        self.refresh()

    def refresh(self):
        self.list.clear()
        self.list.addItems([str(f) for f in self.folders])
        self.changed.emit()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        for p in paths:
            if p.suffix.casefold() == '.lif':
                self.add_lif(p)
        self.add(p for p in paths if p.suffix.casefold() != '.lif')

    def lif_dialog(self):
        f, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Leica file', '', 'Leica LIF (*.lif)')
        if f:
            self.add_lif(f)

    def add_lif(self, path):
        """A raw .lif: split it now (next to it, one folder per condition; unclear conditions asked once), then add
        the folders. A few seconds; nothing else is asked after."""
        import sg_lif, sg_lif_qt, sg_v4
        try:
            rows, _ = sg_lif.plan(path, sg_v4.condition_aliases())
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, 'Leica file', f'Cannot read {Path(path).name}:\n{e}')
            return None
        chosen = sg_lif_qt.choose_conditions(self, rows)
        if chosen is None:
            return None
        wait = QtWidgets.QProgressDialog(f'Splitting {Path(path).name}…', None, 0, len(rows), self)
        wait.setWindowTitle('Leica file')
        wait.setMinimumDuration(0)

        def progress(i, n, name):
            wait.setValue(i)
            QtWidgets.QApplication.processEvents()
        try:
            root, folders, _ = sg_lif.split(path, None, chosen, progress=progress, custom=sg_v4.condition_aliases())
        except Exception as e:
            wait.close()
            QtWidgets.QMessageBox.critical(self, 'Leica file', str(e))
            return None
        wait.close()
        self.add(list(folders.values()))
        model = getattr(self.parent_page(), 'model', None)
        if model is not None:
            model.prefer_hadi()
        return root

    def parent_page(self):
        w = self.parentWidget()
        while w is not None and not hasattr(w, 'sources'):
            w = w.parentWidget()
        return w

    def dataset(self):
        """(base, only) for sg_v4.scan / sg_cellpose.missing: one folder = itself; several = their common root."""
        if not self.folders:
            return None, None
        if len(self.folders) == 1:
            return self.folders[0], None
        import sg_winpick
        return Path(sg_winpick.common_root([str(f) for f in self.folders])), list(self.folders)


class ModelChoice(QtWidgets.QWidget):
    """Model (the 4 of Cellpose 4 + Training HADI V1), device, advanced settings."""
    def __init__(self, win, advanced_button=True):
        super().__init__()
        self.win = win
        self.advanced = {}
        form = QtWidgets.QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.model = QtWidgets.QComboBox()
        self.model.addItems(list(sg_cellpose.MODELS))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.model, 1)
        self.locate = QtWidgets.QPushButton('Locate…')
        self.locate.setToolTip('Training HADI V1: choose the weights file once (cp4_20261207_172719, about 1 GB).')
        self.locate.clicked.connect(self.pick_hadi)
        row.addWidget(self.locate)
        form.addRow('Model', row)
        self.device = QtWidgets.QComboBox()
        self.device.addItems(['Auto', 'CPU', 'GPU'])
        form.addRow('Device', self.device)
        if advanced_button:
            b = QtWidgets.QPushButton('Advanced settings…')
            b.clicked.connect(self.edit_advanced)
            form.addRow('', b)
        self.state = QtWidgets.QLabel('')
        self.state.setWordWrap(True)
        self.state.setObjectName('Subtle')
        form.addRow(self.state)
        self.model.currentTextChanged.connect(self.update_state)
        saved = self.cfg().get('cellpose_model')
        if saved in sg_cellpose.MODELS:
            self.model.setCurrentText(saved)
        self.update_state()

    def cfg(self):
        import sg_qt
        return sg_qt.load_cfg()

    def update_state(self):
        if self.model.currentText() == sg_cellpose.HADI:
            p = sg_cellpose.find_hadi(self.cfg().get('hadi_model'))
            self.state.setText(f'Weights: {p}' if p else 'Weights file not found yet: use Locate… once.')
            self.locate.setVisible(True)
        else:
            self.state.setText('Downloaded by Cellpose at first use if needed (Internet once).')
            self.locate.setVisible(False)

    def prefer_hadi(self):
        """After a .lif split: the lab's own model (Training HADI V1) when its weights are on this computer."""
        if sg_cellpose.find_hadi(self.cfg().get('hadi_model')) is not None:
            self.model.setCurrentText(sg_cellpose.HADI)

    def pick_hadi(self):
        f, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Training HADI V1 weights (cp4_20261207_172719)')
        if f:
            if sg_cellpose.find_hadi(f) is None:
                QtWidgets.QMessageBox.warning(self, 'Training HADI V1', 'This file is not model weights (too small or a '
                                              '_train_losses.npy curve). Choose the file without extension, about 1 GB.')
                return
            import sg_qt
            sg_qt.save_cfg(hadi_model=f)
            self.update_state()

    def edit_advanced(self):
        d = SettingsDialog(self, self.advanced)
        if d.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.advanced = d.values

    def settings(self):
        """Validated sg_cellpose settings, or raises (ValueError / FileNotFoundError) with a readable message."""
        import sg_qt
        choice = self.model.currentText()
        sg_qt.save_cfg(cellpose_model=choice)
        model = sg_cellpose.resolve_model(choice, self.cfg().get('hadi_model'))
        cfg = sg_cellpose.clean({**self.advanced, 'device': self.device.currentText(), 'model': model})
        cfg['model_choice'] = choice
        return cfg


def card(title=None):
    c = QtWidgets.QFrame()
    c.setObjectName('Card')
    lay = QtWidgets.QVBoxLayout(c)
    lay.setContentsMargins(14, 10, 14, 12)
    if title:
        t = QtWidgets.QLabel(title)
        t.setObjectName('Section')
        lay.addWidget(t)
    return c, lay


class CellsPage(QtWidgets.QWidget):
    """Mode 1: segment the cells of one or several folders, then check and correct them like in Cellpose."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.q = queue.Queue()
        self.busy = False
        self.pairs, self.made = [], set()
        main = QtWidgets.QHBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        left, ll = card('1 · FOLDERS')
        left.setFixedWidth(360)
        self.sources = Sources(win)
        self.sources.changed.connect(self.rescan)
        ll.addWidget(self.sources)
        t = QtWidgets.QLabel('2 · CELLPOSE')
        t.setObjectName('Section')
        ll.addWidget(t)
        self.model = ModelChoice(win)
        ll.addWidget(self.model)
        self.go = QtWidgets.QPushButton('Segment the images without mask')
        self.go.setObjectName('Accent')
        self.go.clicked.connect(self.start)
        ll.addWidget(self.go)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setVisible(False)
        ll.addWidget(self.progress)
        self.status = QtWidgets.QLabel('Masks are written next to each image, in its own folder.')
        self.status.setWordWrap(True)
        self.status.setObjectName('Subtle')
        ll.addWidget(self.status)
        t = QtWidgets.QLabel('3 · CHECK AND CORRECT')
        t.setObjectName('Section')
        ll.addWidget(t)
        self.images = QtWidgets.QListWidget()
        self.images.currentRowChanged.connect(self.show_image)
        ll.addWidget(self.images, 1)
        self.next = QtWidgets.QPushButton('Continue to granule counting  →')
        self.next.setObjectName('Accent')
        self.next.clicked.connect(self.to_granules)
        ll.addWidget(self.next)
        main.addWidget(left)
        right, rl = card()
        self.canvas = MaskCanvas()
        self.canvas.navigate.connect(self.step)
        self.canvas.message.connect(lambda m: self.status.setText(m))
        self.canvas.changed.connect(self.mark_current)
        rl.addWidget(self.editor_toolbar())
        rl.addWidget(self.canvas, 1)
        h = QtWidgets.QLabel(HELP)
        h.setWordWrap(True)
        h.setObjectName('Subtle')
        rl.addWidget(h)
        main.addWidget(right, 1)
        self.timer = QtCore.QTimer(self, interval=120, timeout=self.poll)

    # ----- dataset
    def rescan(self):
        base, only = self.sources.dataset()
        self.pairs = []
        self.images.blockSignals(True)
        self.images.clear()
        if base is None:
            self.sources.summary.setText('Drop folders here or use + Folders…')
            self.images.blockSignals(False)
            return
        try:
            pairs, _ = sg_v4.scan(base, only)
            todo = sg_cellpose.missing(base, only)
        except Exception as e:
            self.sources.summary.setText(f'Cannot read: {e}')
            self.images.blockSignals(False)
            return
        self.base, self.only, self.todo = base, only, todo
        self.pairs = pairs
        for p in pairs:
            tag = '● new' if p.mask in self.made else ''
            self.images.addItem(f'{p.signal.relative_to(base).as_posix()}  {tag}')
        self.images.blockSignals(False)
        self.sources.summary.setText(f'{len(self.sources.folders)} folder(s) · {len(pairs)} image(s) with a cell mask · '
                                     f'{len(todo)} without mask')
        self.go.setText(f'Segment {len(todo)} image(s) without mask' if todo else 'Every image has a cell mask')
        self.go.setEnabled(bool(todo) and not self.busy)
        if pairs and self.images.currentRow() < 0:
            self.images.setCurrentRow(0)

    # ----- V10.3 editor toolbar: tools, image shown, brightness, outlines
    def editor_toolbar(self):
        prefs = editor_prefs()
        bar = QtWidgets.QWidget()
        bar.setObjectName('EditorBar')
        v = QtWidgets.QVBoxLayout(bar)
        v.setContentsMargins(0, 0, 0, 4)
        v.setSpacing(4)
        row = QtWidgets.QHBoxLayout()
        self.tool_buttons = {}
        group = QtWidgets.QButtonGroup(bar)
        for i, name in enumerate(TOOLS, 1):
            b = QtWidgets.QPushButton(f'{TOOL_ICONS[name]}  {name}')
            b.setObjectName('Tool')
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setToolTip(TOOL_TIPS[name])
            b.clicked.connect(lambda _=False, n=name: self.canvas.set_option(tool=n))
            group.addButton(b)
            row.addWidget(b)
            self.tool_buttons[name] = b
        self.tool_buttons['Select'].setChecked(True)
        self.canvas.tool_changed.connect(self.sync_toolbar)
        row.addSpacing(10)
        self.clean_btn = QtWidgets.QPushButton('✨  Clean up')
        self.clean_btn.setObjectName('Tool')
        self.clean_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clean_btn.setToolTip('Fill holes inside cells, remove stray pieces of a cell and cells smaller than the '
                                  'minimum area. Ctrl+Z undoes it.')
        self.clean_btn.clicked.connect(lambda: self.canvas.clean(self.min_area.value()))
        row.addWidget(self.clean_btn)
        row.addWidget(QtWidgets.QLabel('min.'))
        self.min_area = QtWidgets.QSpinBox()
        self.min_area.setRange(1, 100000)
        self.min_area.setValue(int(prefs['min_area']))
        self.min_area.setSuffix(' px')
        self.min_area.setToolTip('Cells smaller than this are removed by Clean up.')
        self.min_area.valueChanged.connect(lambda x: save_editor_prefs(min_area=x))
        row.addWidget(self.min_area)
        undo = QtWidgets.QPushButton('↶  Undo')
        undo.setObjectName('Tool')
        undo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        undo.setToolTip('Undo the last change (Ctrl+Z).')
        undo.clicked.connect(lambda: self.canvas.mask is not None and self.canvas.mask.undo() and self.canvas.commit('Undone.'))
        row.addWidget(undo)
        row.addStretch()
        v.addLayout(row)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel('Image'))
        self.source = QtWidgets.QComboBox()
        self.source.addItems(['Merged', 'G3BP1 only'])
        self.source.setCurrentText(prefs['source'])
        self.source.setToolTip('Image shown under the cells: the merged image (all channels) or the G3BP1 image only. '
                               'Only the display changes; the mask is the same.')
        self.source.currentTextChanged.connect(lambda s: (save_editor_prefs(source=s), self.show_image(self.images.currentRow())))
        row.addWidget(self.source)

        def slider(label, lo, hi, value, tip, fn, fmt):
            row.addWidget(QtWidgets.QLabel(label))
            s = QtWidgets.QSlider(Qt.Orientation.Horizontal)
            s.setRange(lo, hi)
            s.setValue(value)
            s.setFixedWidth(110)
            s.setToolTip(tip)
            lab = QtWidgets.QLabel(fmt(value))
            lab.setMinimumWidth(38)
            s.valueChanged.connect(lambda x: (lab.setText(fmt(x)), fn(x)))
            row.addWidget(s)
            row.addWidget(lab)
            return s
        self.bright = slider('Brightness', 50, 400, int(prefs['bright']), 'Display brightness (does not change the data).',
                             lambda x: (self.canvas.set_option(bright=x / 100), save_editor_prefs(bright=x)), lambda x: f'{x}%')
        self.brush = slider('Brush', 1, 40, int(prefs['radius']), 'Brush and eraser radius in pixels ([ and ] keys).',
                            lambda x: (self.canvas.set_option(radius=x), save_editor_prefs(radius=x)), lambda x: f'{x} px')
        self.fill = slider('Fill', 0, 100, int(prefs['fill']), 'Opacity of the cell colours (0 = outlines only).',
                           lambda x: (self.canvas.set_option(fill=x / 100), save_editor_prefs(fill=x)), lambda x: f'{x}%')
        row.addWidget(QtWidgets.QLabel('Lines'))
        self.line_width = QtWidgets.QSpinBox()
        self.line_width.setRange(1, 6)
        self.line_width.setValue(int(prefs['line_width']))
        self.line_width.setSuffix(' px')
        self.line_width.setToolTip('Thickness of the cell outlines.')
        self.line_width.valueChanged.connect(lambda x: (self.canvas.set_option(line_width=x), save_editor_prefs(line_width=x)))
        row.addWidget(self.line_width)
        self.line_colour = QtWidgets.QComboBox()
        self.line_colour.addItems(list(LINE_COLOURS))
        self.line_colour.setCurrentText(prefs['line_colour'])
        self.line_colour.setToolTip('Colour of the cell outlines.')
        self.line_colour.currentTextChanged.connect(lambda c: (self.canvas.set_option(line_colour=c), save_editor_prefs(line_colour=c)))
        row.addWidget(self.line_colour)
        self.masks_box = QtWidgets.QCheckBox('Masks')
        self.masks_box.setChecked(True)
        self.masks_box.setToolTip('Show the cells (colours and outlines). Unticked: the image alone (X key).')
        self.masks_box.toggled.connect(lambda on: self.canvas.set_option(show_masks=on))
        row.addWidget(self.masks_box)
        row.addStretch()
        v.addLayout(row)
        self.canvas.set_option(bright=self.bright.value() / 100, radius=self.brush.value(), fill=self.fill.value() / 100,
                               line_width=self.line_width.value(), line_colour=self.line_colour.currentText())
        return bar

    def sync_toolbar(self, tool):
        b = self.tool_buttons.get(tool)
        if b is not None and not b.isChecked():
            b.setChecked(True)
        if self.brush.value() != self.canvas.radius:
            self.brush.setValue(self.canvas.radius)
        if self.masks_box.isChecked() != self.canvas.show_masks:
            self.masks_box.blockSignals(True)
            self.masks_box.setChecked(self.canvas.show_masks)
            self.masks_box.blockSignals(False)

    def view_path(self, p):
        """Image shown while correcting: merged (if there is one) or the G3BP1 signal itself."""
        return Path(p.signal) if self.source.currentText() == 'G3BP1 only' else sg_cellpose.view_image(p.signal)

    def show_image(self, row):
        if row < 0 or row >= len(self.pairs):
            return
        p = self.pairs[row]
        if p.mask.name.casefold().endswith('_seg.npy') and not self.win.trust_npy():
            return
        try:
            self.canvas.load(self.view_path(p), p.mask, self.base)
            self.status.setText(f'{p.signal.name}: {self.canvas.cells()} cells  ·  mask {p.mask.name}')
        except Exception as e:
            self.status.setText(f'Cannot show {p.signal.name}: {e}')

    def step(self, n):
        if self.pairs:
            self.images.setCurrentRow((self.images.currentRow() + n) % len(self.pairs))

    def mark_current(self):
        row = self.images.currentRow()
        if 0 <= row < len(self.pairs):
            it = self.images.item(row)
            if '✎' not in it.text():
                it.setText(it.text().rstrip() + '  ✎ corrected')

    # ----- segmentation
    def start(self, then=None):
        """then: function called with the run record when it is finished (Full automatic chains the counting)."""
        if self.busy or not getattr(self, 'todo', None):
            return False
        ok, why = sg_cellpose.available()
        if not ok:
            QtWidgets.QMessageBox.warning(self, 'Cellpose', why)
            return False
        try:
            cfg = self.model.settings()
        except (ValueError, TypeError, FileNotFoundError) as e:
            QtWidgets.QMessageBox.warning(self, 'Cellpose', str(e))
            return False
        cfg.pop('model_choice', None)
        base, todo = self.base, list(self.todo)
        self.busy, self.then = True, then
        self.go.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, len(todo))
        self.progress.setValue(0)
        self.status.setText('Loading the Cellpose model (first use downloads it, about 1 GB)…')

        def worker():
            try:
                rec = sg_cellpose.run(base, todo, cfg, progress=lambda i, n, msg: self.q.put(('progress', (i, msg))))
                self.q.put(('done', rec))
            except Exception:
                self.q.put(('error', traceback.format_exc()))
        threading.Thread(target=worker, daemon=True).start()
        self.timer.start()
        return True

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == 'progress':
                    self.progress.setValue(val[0])
                    self.status.setText(val[1])
                    continue
                self.timer.stop()
                self.busy = False
                self.progress.setVisible(False)
                then, self.then = self.then, None
                if kind == 'error':
                    self.status.setText('Cellpose failed.')
                    if then:
                        then(None, val)
                    else:
                        QtWidgets.QMessageBox.critical(self, 'Cellpose', val)
                    self.rescan()
                    return
                rec = val
                self.made |= {self.base / e['mask'] for e in rec['images'] if e.get('mask')}
                self.rescan()
                if then:
                    then(rec, None)
                    return
                self.status.setText('Cellpose finished. Check the cells (list below), then continue.')
                QtWidgets.QMessageBox.information(self, 'Cellpose', sg_cellpose.summary(rec))
                if self.pairs and QtWidgets.QMessageBox.question(
                        self, 'Next step', 'Masks are saved next to their images.\n\nGo to granule counting with these folders now? '
                        '(Choose No to check or correct the cells first.)') == QtWidgets.QMessageBox.StandardButton.Yes:
                    self.to_granules()
                return
        except queue.Empty:
            pass

    def to_granules(self):
        base, only = self.sources.dataset()
        if base is None:
            return
        self.win.set_mode(1)
        self.win.open_folder(base, only, quiet=True)


class AutoPage(QtWidgets.QWidget):
    """Mode 3, Full automatic: cells (Cellpose, only images without mask), then granules, then every file.
    Every question is asked here, before the start (folders, model, conditions, output folder); then nothing more."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.q = queue.Queue()
        self.busy = False
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        col = QtWidgets.QVBoxLayout()
        a, al = card('1 · FOLDERS  (results of each image go back into its own folder)')
        self.sources = Sources(win)
        self.sources.changed.connect(self.refresh)
        al.addWidget(self.sources)
        col.addWidget(a, 1)
        b, bl = card('2 · CELLS  (Cellpose, only for images without a cell mask)')
        self.model = ModelChoice(win)
        bl.addWidget(self.model)
        col.addWidget(b)
        lay.addLayout(col, 1)
        col = QtWidgets.QVBoxLayout()
        c, cl = card('3 · GRANULES  (settings of page ③ Granules)')
        self.granules = QtWidgets.QLabel('')
        self.granules.setWordWrap(True)
        cl.addWidget(self.granules)
        change = QtWidgets.QPushButton('Change the granule settings in ③  →')
        change.clicked.connect(lambda: win.set_mode(1))
        cl.addWidget(change)
        col.addWidget(c)
        d, dl = card('4 · RESULTS')
        row = QtWidgets.QHBoxLayout()
        self.out = QtWidgets.QLineEdit()
        self.out.setPlaceholderText('Default: the folder above all the chosen folders')
        row.addWidget(self.out, 1)
        pick = QtWidgets.QPushButton('Browse…')
        pick.clicked.connect(self.pick_out)
        row.addWidget(pick)
        dl.addLayout(row)
        t = QtWidgets.QLabel('You get: the cell masks next to their images; one Excel workbook per amino acid (condition); '
                             'the global comparison workbook and the figures with every condition together; Prism files; '
                             'control images and technical data. The files written follow page ③ Outputs.')
        t.setWordWrap(True)
        t.setObjectName('Subtle')
        dl.addWidget(t)
        col.addWidget(d)
        e, el = card('5 · START')
        self.go = QtWidgets.QPushButton('Start: cells → granules → files')
        self.go.setObjectName('Accent')
        self.go.clicked.connect(self.start)
        el.addWidget(self.go)
        self.step_label = QtWidgets.QLabel('Choose the folders, then Start. You can leave: nothing will be asked after.')
        self.step_label.setWordWrap(True)
        el.addWidget(self.step_label)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setVisible(False)
        el.addWidget(self.progress)
        col.addWidget(e)
        col.addStretch()
        lay.addLayout(col, 1)
        self.timer = QtCore.QTimer(self, interval=120, timeout=self.poll)

    def showEvent(self, e):
        self.refresh()
        super().showEvent(e)

    def refresh(self):
        w = self.win
        try:
            s = w.settings()
            g = (f'Engine {s.engine}  ·  prominence {s.prominence}  ·  min. raw intensity {s.count_min}  ·  '
                 f'area threshold {s.threshold}  ·  ' + ('split: ' + s.split_method if s.split else 'conservative areas'))
        except Exception as ex:
            g = f'Settings to fix in ③: {ex}'
        import sg_outputs
        self.granules.setText(f'{g}\nOutputs: {sg_outputs.describe(w.out_choice)}  ·  QC images: {w.qc.currentText()}\n'
                              f'Experiment: {w.experiment.get("id") or "not set"}  ·  independent experiments confirmed: '
                              f'{"yes" if w.independent.isChecked() else "no"}')
        base, only = self.sources.dataset()
        if base is None:
            self.sources.summary.setText('Drop folders here or use + Folders…')
            return
        self.out.setPlaceholderText(f'Default: {base}')
        try:
            n = len(sg_v4.scan(base, only)[0])
            todo = len(sg_cellpose.missing(base, only))
            self.sources.summary.setText(f'{len(self.sources.folders)} folder(s) · {n} image(s) with a cell mask · '
                                         f'{todo} without mask (segmented first)')
        except Exception as ex:
            self.sources.summary.setText(f'Cannot read: {ex}')

    def pick_out(self):
        f = QtWidgets.QFileDialog.getExistingDirectory(self, 'Where to write the results folder')
        if f:
            self.out.setText(f)

    # ----- the single intervention: everything is checked and asked here
    def start(self):
        if self.busy or self.win.busy:
            return
        w = self.win
        base, only = self.sources.dataset()
        if base is None:
            QtWidgets.QMessageBox.information(self, 'Full automatic', 'Add the folders to analyse first.')
            return
        try:
            pairs, _ = sg_v4.scan(base, only)
            todo = sg_cellpose.missing(base, only)
        except Exception as ex:
            QtWidgets.QMessageBox.critical(self, 'Full automatic', f'Cannot read the folders: {ex}')
            return
        if not pairs and not todo:
            QtWidgets.QMessageBox.warning(self, 'Full automatic', 'No image found in these folders.')
            return
        if any(p.mask.name.casefold().endswith('_seg.npy') for p in pairs) and not w.trust_npy():
            return
        try:
            w.settings()
        except Exception as ex:
            QtWidgets.QMessageBox.critical(self, 'Granule settings', f'Fix the settings in page ③: {ex}')
            return
        cfg = None
        if todo:
            ok, why = sg_cellpose.available()
            if not ok:
                QtWidgets.QMessageBox.warning(self, 'Cellpose', f'{len(todo)} image(s) have no cell mask. {why}')
                return
            try:
                cfg = self.model.settings()
                cfg.pop('model_choice', None)
            except (ValueError, TypeError, FileNotFoundError) as ex:
                QtWidgets.QMessageBox.warning(self, 'Cellpose', str(ex))
                return
        conditions = self.check_conditions(base, [p.signal for p in pairs] + list(todo))
        if conditions is None:
            return
        out = Path(self.out.text().strip() or base)
        if not out.is_dir():
            QtWidgets.QMessageBox.warning(self, 'Results', f'Results folder not found: {out}')
            return
        stress = sg_v4.stress_hints(base, [type('P', (), {'signal': p})() for p in [p.signal for p in pairs] + list(todo)])
        if len(stress) > 1:
            QtWidgets.QMessageBox.warning(self, 'Mixed stress methods', 'Both Heat Shock and arsenite appear in the file '
                                          'paths. Analyse them in separate runs to avoid mixing controls.')
            return
        msg = (f'{len(sg_v4.scan(base, only)[0]) + len(todo)} image(s) in {len(self.sources.folders)} folder(s).\n'
               f'Cells: {len(todo)} image(s) to segment ({self.model.model.currentText()})' if todo else
               f'{len(pairs)} image(s) in {len(self.sources.folders)} folder(s).\nCells: every image already has a mask')
        if not QtWidgets.QMessageBox.question(self, 'Start', msg + f'.\nGranules: settings of page ③.\nResults in: {out}\n\n'
                                              'Nothing more will be asked. Start?') == QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.job = dict(base=base, only=only, conditions=conditions, out=out, todo=todo, rec=None)
        self.busy = True
        self.go.setEnabled(False)
        self.progress.setVisible(True)
        if todo:
            self.progress.setRange(0, len(todo))
            self.progress.setValue(0)
            self.say('Step 1/2 · Cellpose: loading the model…')

            def worker():
                try:
                    self.q.put(('done', sg_cellpose.run(base, todo, cfg, progress=lambda i, n, m: self.q.put(('progress', (i, m))))))
                except Exception:
                    self.q.put(('error', traceback.format_exc()))
            threading.Thread(target=worker, daemon=True).start()
            self.timer.start()
        else:
            self.count()

    def check_conditions(self, base, images):
        """Conditions of every image, from names (as page ③). Unrecognised ones are chosen now, once.
        Returns {(folder, image group): condition} chosen by hand ({} if nothing to choose), or None if cancelled."""
        import sg_conditions
        import sg_qt
        fake = [type('P', (), {'signal': Path(p)})() for p in images]
        dets = sg_v4.detect_conditions(base, fake)
        if not sg_conditions.blocking(dets):
            return {}
        meta = sg_v4.get_meta(base, fake, detections=dets)
        dlg = sg_qt.ConditionsDialog(self, dets, meta, sg_v4.condition_aliases())
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        for spelling, name in dlg.remember:
            aliases = sg_qt.load_cfg().get('condition_aliases', {})
            aliases = aliases if isinstance(aliases, dict) else {}
            aliases[sg_conditions.norm(spelling)] = name
            sg_qt.save_cfg(condition_aliases=aliases)
        return {group(base, k): v for k, v in dlg.changes.items()}

    def say(self, text):
        self.step_label.setText(text)

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == 'progress':
                    self.progress.setValue(val[0])
                    self.say('Step 1/2 · ' + val[1])
                    continue
                self.timer.stop()
                if kind == 'error':
                    self.finish('Cellpose failed:\n' + val)
                    return
                self.job['rec'] = val
                self.count()
                return
        except queue.Empty:
            pass

    def count(self):
        w, j = self.win, self.job
        self.say('Step 2/2 · Granules: opening the images…')
        self.progress.setRange(0, 0)
        QtWidgets.QApplication.processEvents()
        if not w.open_folder(j['base'], j['only'], quiet=True):
            self.finish('No image could be paired with a cell mask. See the file report in page ③.')
            return
        import sg_conditions
        for k in list(w.meta):
            v = j['conditions'].get(group(w.folder, k))
            if v:
                w.detections[k] = sg_conditions.Detection(v, 'manual', w.detections[k].source if k in w.detections else k)
                w.meta[k] = (v, w.meta[k][1])
        if w.current in w.meta:
            w.cond.setText(w.meta[w.current][0])
        w.update_badge()
        self.say('Step 2/2 · Granules: counting…')
        w.start_batch(output_folder=str(j['out']), auto={'progress': lambda m: self.say('Step 2/2 · ' + m),
                                                          'finish': self.finish})

    def finish(self, error, out=None, counts=None):
        self.busy = False
        self.go.setEnabled(True)
        self.progress.setVisible(False)
        j = getattr(self, 'job', {})
        lines = []
        if j.get('rec'):
            lines.append('Cells: ' + sg_cellpose.summary(j['rec']).split('\n')[0])
        if error:
            self.say('Stopped: ' + error.split('\n')[0])
            QtWidgets.QMessageBox.warning(self, 'Full automatic', '\n'.join(lines + [error]))
            return
        n, c, e = counts
        lines.append(f'Granules: {n} cells, {c} maxima, {e} failed image(s).')
        lines.append(f'Results: {out}')
        self.say('Finished. ' + ' '.join(lines))
        if QtWidgets.QMessageBox.question(self, 'Full automatic: finished', '\n'.join(lines) + '\n\nOpen the results folder?') \
                == QtWidgets.QMessageBox.StandardButton.Yes:
            import os
            if os.name == 'nt':
                os.startfile(str(out))


def group(base, rel):
    """(folder, image group) of an image path relative to base: the MERGED, G3BP1 and mask of a field share it."""
    rel = Path(rel)
    return rel.parent.as_posix(), sg_v4.classify(rel.stem)[0]
