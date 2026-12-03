"""Arch walls with Wood Frame working planes and two-point positioning."""

import Arch
import FreeCAD
import FreeCADGui
import Part
from FreeCAD import Base
from PySide import QtCore, QtGui

import WFDialogs
import WFDrawing
import WFUtils


def wallBaseline(start, end, u, v, normal, mode, width, height, position):
    """Return the shifted baseline and extrusion direction for a wall."""
    delta = end - start
    delta = delta - normal * delta.dot(normal)
    if delta.Length < 1e-7:
        raise ValueError("Choose two distinct points in the working plane.")
    tangent = delta / delta.Length
    if mode == "top":
        up = normal
    else:
        up = normal.cross(tangent)
        if up.dot(v) < -1e-9 or (abs(up.dot(v)) <= 1e-9 and up.dot(u) < 0):
            up = -up
    side = up.cross(tangent)
    offset = WFUtils.offset(height, width, orientation=2, position=position)
    shift = -side * offset.x - up * (offset.y + height / 2)
    return start + shift, start + delta + shift, up


class WF_Wall:
    def GetResources(self):
        return {"Pixmap": "Arch_Wall",
                "MenuText": "Add wall",
                "ToolTip": "Create an Arch wall with Wood Frame planes and positioning"}

    def IsActive(self):
        return FreeCADGui.ActiveDocument is not None

    def Activated(self):
        modes = ("Top view (baseline and height)", "Elevation (baseline and height)")
        choice, accepted = QtGui.QInputDialog.getItem(
            FreeCADGui.getMainWindow(), "Add wall", "Drawing mode", modes, 0, False)
        if not accepted:
            return
        mode = "top" if choice == modes[0] else "elevation"
        if not WFDrawing.prepare("z" if mode == "top" else "y"):
            return
        FreeCADGui.Control.showDialog(WallTaskPanel(mode))


class WallTaskPanel(WFDrawing.TwoPointDrawing):
    def __init__(self, mode):
        self.mode = mode
        self.doc = FreeCAD.ActiveDocument
        plane = FreeCAD.DraftWorkingPlane
        self.u, self.v, self.normal = (Base.Vector(axis) for axis in (plane.u, plane.v, plane.axis))
        self.wall = None
        self.base = None
        self.transaction = False
        self.form = QtGui.QWidget()
        self.form.setWindowTitle("Add wall")
        layout = QtGui.QVBoxLayout(self.form)
        layout.addWidget(QtGui.QLabel(
            "Top view: height perpendicular to the plane." if mode == "top" else
            "Elevation: height in the plane, perpendicular to the baseline."))
        self.coords = WFDialogs.CoordinatesWidget()
        layout.addWidget(self.coords)
        for index, field in enumerate((self.coords.oX, self.coords.oY, self.coords.oZ)):
            QtCore.QObject.connect(field, QtCore.SIGNAL("valueChanged(double)"),
                                   lambda value, i=index: self.editOrigin(i, value))
        for index, field in enumerate((self.coords.eX, self.coords.eY)):
            QtCore.QObject.connect(field, QtCore.SIGNAL("valueChanged(double)"),
                                   lambda value, i=index: self.editEnd(i, value))
        self.coords.retry.clicked.connect(self.retry)
        dimensions = QtGui.QFormLayout()
        self.width = QtGui.QDoubleSpinBox()
        self.height = QtGui.QDoubleSpinBox()
        for field, value in ((self.width, 140), (self.height, 2500)):
            field.setRange(0.01, 1e9)
            field.setDecimals(2)
            field.setSuffix(" mm")
            field.setValue(value)
            field.valueChanged.connect(self.redraw)
        dimensions.addRow("Thickness", self.width)
        dimensions.addRow("Height", self.height)
        layout.addLayout(dimensions)
        self.inspoint = WFDialogs.InsertionPointWidget()
        self.inspoint.rb_2.setChecked(True)
        self.inspoint.setToolTip(
            "Cross-section: columns position the thickness; rows position the height. "
            "2 = bottom centre, 5 = centre, 8 = top centre.")
        for index in range(1, 10):
            getattr(self.inspoint, "rb_" + str(index)).clicked.connect(self.offset)
        layout.addWidget(self.inspoint)
        self.error = QtGui.QLabel()
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        layout.addWidget(QtGui.QLabel("Click two baseline points. Enter: next wall. Esc: cancel preview."))
        self.startDrawing()

    def editOrigin(self, index, value):
        if self.points and self.points[0][index] != value:
            self.points[0][index] = value
            self.redraw()

    def editEnd(self, index, value):
        if len(self.points) == 2 and self.vecInLocalCoords[index] != value:
            self.vecInLocalCoords[index] = value
            self.points[1] = self.points[0] + self.u * self.vecInLocalCoords.x + self.v * self.vecInLocalCoords.y
            self.redraw()

    def endPoint(self):
        delta = self.pt - self.points[0]
        if (delta - self.normal * delta.dot(self.normal)).Length < 1e-7:
            self.error.setText("Choose two distinct points in the working plane.")
            return
        super().endPoint()

    def offset(self):
        self.redraw()

    def redraw(self, *args):
        if len(self.points) != 2:
            return
        delta = self.points[1] - self.points[0]
        self.vecInLocalCoords = Base.Vector(delta.dot(self.u), delta.dot(self.v), 0)
        for field, value in ((self.coords.eX, self.vecInLocalCoords.x),
                             (self.coords.eY, self.vecInLocalCoords.y)):
            blocked = field.blockSignals(True)
            field.setText(str(round(value, 2)))
            field.blockSignals(blocked)
        position = next(i for i in range(1, 10) if getattr(self.inspoint, "rb_" + str(i)).isChecked())
        try:
            start, end, up = wallBaseline(
                self.points[0], self.points[1], self.u, self.v, self.normal, self.mode,
                self.width.value(), self.height.value(), position)
        except ValueError as error:
            self.error.setText(str(error))
            return
        try:
            if not self.transaction:
                self.doc.openTransaction("Create Wood Frame wall")
                self.transaction = True
            if self.base is None:
                self.base = self.doc.addObject("Part::Feature", "WallBaseline")
                self.base.Label = "Wall baseline"
            self.base.Shape = Part.makeLine(start, end)
            if self.wall is None:
                self.wall = Arch.makeWall(
                    self.base, width=self.width.value(), height=self.height.value(), align="Center")
            self.wall.Width = self.width.value()
            self.wall.Height = self.height.value()
            self.wall.Offset = 0
            self.wall.Normal = up
            self.doc.recompute()
            if self.wall.Shape.isNull() or not self.wall.Shape.Solids:
                raise RuntimeError("Arch could not generate a solid wall.")
            self.base.ViewObject.hide()
            self.wall.ViewObject.Transparency = 70
        except (RuntimeError, ValueError) as error:
            self.discard()
            self.error.setText(str(error))
            FreeCAD.Console.PrintError("Wood Frame wall: %s\n" % error)
            return
        self.error.clear()

    def commit(self):
        if self.wall is None or self.error.text():
            self.error.setText("Define a valid wall before confirming.")
            return False
        self.wall.ViewObject.Transparency = 0
        self.doc.recompute()
        self.doc.commitTransaction()
        self.transaction = False
        self.wall = None
        self.base = None
        return True

    def discard(self):
        for obj in (self.wall, self.base):
            if obj is not None and self.doc.getObject(obj.Name) is not None:
                self.doc.removeObject(obj.Name)
        if self.transaction:
            self.doc.abortTransaction()
            self.transaction = False
        self.wall = None
        self.base = None
        self.doc.recompute()

    def retry(self):
        self.discard()
        self.error.clear()
        self.restartDrawing()

    def next(self):
        if self.commit():
            self.restartDrawing()

    def accept(self):
        if not self.commit():
            return False
        self.stopDrawing()
        FreeCADGui.Control.closeDialog()
        return True

    def reject(self):
        self.discard()
        self.stopDrawing()
        FreeCADGui.Control.closeDialog()
        return True


FreeCADGui.addCommand("WF_Wall", WF_Wall())
