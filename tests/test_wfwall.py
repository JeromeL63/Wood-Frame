import importlib.util
import pathlib
import sys
import types
import unittest
from unittest import mock

import FreeCAD
import Arch
from FreeCAD import Base
from PySide import QtGui
from pivy import coin


root = pathlib.Path(__file__).resolve().parents[1]
gui = types.ModuleType("FreeCADGui")
gui.addCommand = lambda *args: None


def load(name, filename, modules):
    spec = importlib.util.spec_from_file_location(name, root / filename)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


with mock.patch.object(FreeCAD, "GuiUp", 1):
    utils = load("wfutils_wall_tested", "WFUtils.py", {
        "FreeCADGui": gui, "Draft": types.ModuleType("Draft"),
        "DraftVecUtils": types.ModuleType("DraftVecUtils")})
dialogs = load("wfdialogs_wall_tested", "WFDialogs.py", {
    "FreeCADGui": gui, "WFUtils": utils, "WFAttributes": types.ModuleType("WFAttributes")})
drawing = load("wfdrawing_wall_tested", "WFDrawing.py", {"FreeCADGui": gui, "WFUtils": utils})
wall = load("wfwall_tested", "WFWall.py", {
    "FreeCADGui": gui, "WFUtils": utils, "WFDialogs": dialogs, "WFDrawing": drawing})


class GuiObject:
    """Keep actual document geometry, substituting only the absent view provider."""
    def __init__(self, obj):
        object.__setattr__(self, "native", obj)
        object.__setattr__(self, "ViewObject", mock.Mock())

    def __getattr__(self, name):
        return getattr(self.native, name)

    def __setattr__(self, name, value):
        setattr(self.native, name, value)


class GuiDocument:
    def __init__(self, doc):
        self.native = doc

    def __getattr__(self, name):
        return getattr(self.native, name)

    def addObject(self, *args):
        return GuiObject(self.native.addObject(*args))


class WallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtGui.QApplication.instance() or QtGui.QApplication([])
        coin.SoDB.init()

    def setUp(self):
        self.doc = FreeCAD.newDocument("WallTest")
        self.doc.UndoMode = 1

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def createWall(self, start, end, frame, mode="top", position=2):
        a, b, up = wall.wallBaseline(start, end, *frame, mode, 140, 2500, position)
        import Part
        base = self.doc.addObject("Part::Feature", "Baseline")
        base.Shape = Part.makeLine(a, b)
        result = Arch.makeWall(base, width=140, height=2500, align="Center")
        result.Offset = 0
        result.Normal = up
        self.doc.recompute()
        self.assertEqual(len(result.Shape.Solids), 1)
        self.assertTrue(result.Shape.isValid())
        self.assertAlmostEqual(result.Shape.Volume, (b - a).Length * 140 * 2500, delta=0.1)
        return result

    def test_native_wall_top_and_elevation_have_same_expected_bounds(self):
        start, end = Base.Vector(100, 200, 300), Base.Vector(4100, 200, 300)
        top = (Base.Vector(1, 0, 0), Base.Vector(0, 1, 0), Base.Vector(0, 0, 1))
        elevation = (Base.Vector(1, 0, 0), Base.Vector(0, 0, 1), Base.Vector(0, -1, 0))
        for mode, frame in (("top", top), ("elevation", elevation)):
            for a, b in ((start, end), (end, start)):
                obj = self.createWall(a, b, frame, mode)
                bounds = obj.Shape.BoundBox
                self.assertAlmostEqual(bounds.XMin, 100)
                self.assertAlmostEqual(bounds.XMax, 4100)
                self.assertAlmostEqual(bounds.YMin, 130)
                self.assertAlmostEqual(bounds.YMax, 270)
                self.assertAlmostEqual(bounds.ZMin, 300)
                self.assertAlmostEqual(bounds.ZMax, 2800)

    def test_rotated_plane_and_cross_section_insertion(self):
        rotation = Base.Rotation(Base.Vector(1, 2, 3), 37)
        frame = tuple(rotation.multVec(axis) for axis in (
            Base.Vector(1, 0, 0), Base.Vector(0, 1, 0), Base.Vector(0, 0, 1)))
        start = Base.Vector(123, 456, 789)
        end = start + frame[0] * 4000
        for position in (1, 2, 5, 8, 9):
            obj = self.createWall(start, end, frame, position=position)
            inverse = Base.Placement(start, rotation).inverse()
            local = obj.Shape.copy()
            local.Placement = inverse * local.Placement
            bounds = local.BoundBox
            column, row = (position - 1) % 3, (position - 1) // 3
            self.assertAlmostEqual(bounds.YMin, -column * 70, places=5)
            self.assertAlmostEqual(bounds.ZMin, -row * 1250, places=5)
            self.assertAlmostEqual(bounds.XLength, 4000, places=5)

    def test_invalid_baseline_is_rejected(self):
        frame = (Base.Vector(1, 0, 0), Base.Vector(0, 1, 0), Base.Vector(0, 0, 1))
        with self.assertRaisesRegex(ValueError, "distinct"):
            wall.wallBaseline(Base.Vector(), Base.Vector(0, 0, 10), *frame, "top", 140, 2500, 2)

    def test_mode_selection_defaults_and_cancellation(self):
        gui.Control = mock.Mock()
        gui.getMainWindow = lambda: None
        command = wall.WF_Wall()
        for text, mode, default in (
                ("Top view (baseline and height)", "top", "z"),
                ("Elevation (baseline and height)", "elevation", "y")):
            with mock.patch.object(QtGui.QInputDialog, "getItem", return_value=(text, True)), \
                 mock.patch.object(drawing, "prepare", return_value=True) as prepare, \
                 mock.patch.object(wall, "WallTaskPanel") as panel:
                command.Activated()
                prepare.assert_called_once_with(default)
                panel.assert_called_once_with(mode)
        with mock.patch.object(QtGui.QInputDialog, "getItem", return_value=("", False)), \
             mock.patch.object(drawing, "prepare") as prepare:
            command.Activated()
            prepare.assert_not_called()
        with mock.patch.object(QtGui.QInputDialog, "getItem", return_value=(text, True)), \
             mock.patch.object(drawing, "prepare", return_value=False), \
             mock.patch.object(wall, "WallTaskPanel") as panel:
            command.Activated()
            panel.assert_not_called()

    def makePanel(self):
        view = mock.Mock()
        gui.activeDocument = lambda: types.SimpleNamespace(activeView=lambda: view)
        gui.UiLoader = lambda: types.SimpleNamespace(createWidget=lambda name: QtGui.QLineEdit())
        gui.Snapper = mock.Mock()
        gui.Control = mock.Mock()
        plane = types.SimpleNamespace(
            u=Base.Vector(1, 0, 0), v=Base.Vector(0, 1, 0), axis=Base.Vector(0, 0, 1))
        with mock.patch.object(FreeCAD, "DraftWorkingPlane", plane, create=True), \
             mock.patch.object(utils.ViewLock, "start"), \
             mock.patch.object(utils, "EdgePicker"):
            panel = wall.WallTaskPanel("top")
        panel.doc = GuiDocument(self.doc)
        return panel

    def test_panel_preview_edit_chain_cancel_and_undo(self):
        panel = self.makePanel()
        arch = types.SimpleNamespace(
            makeWall=lambda base, **kwargs: GuiObject(Arch.makeWall(base.native, **kwargs)))
        with mock.patch.object(wall, "Arch", arch):
            panel.points = [Base.Vector(), Base.Vector(4000, 0, 0)]
            panel.redraw()
            self.assertEqual(len(self.doc.Objects), 2)
            self.assertAlmostEqual(panel.wall.Shape.Volume, 1.4e9, delta=0.1)
            panel.editOrigin(0, 100)
            self.assertEqual(panel.vecInLocalCoords.x, 3900)
            panel.editEnd(0, 4000)
            self.assertEqual(panel.points[1], Base.Vector(4100, 0, 0))
            panel.width.setValue(200)
            panel.height.setValue(3000)
            self.assertEqual(len(self.doc.Objects), 2)
            self.assertAlmostEqual(panel.wall.Shape.Volume, 2.4e9, delta=0.1)
            panel.inspoint.rb_8.setChecked(True)
            panel.offset()
            self.assertAlmostEqual(panel.wall.Shape.BoundBox.ZMax, 0)
            name = panel.wall.Name
            panel.next()
            self.assertEqual(panel.points, [])
            self.assertIsNotNone(self.doc.getObject(name))
            self.assertEqual(panel.width.value(), 200)
            self.assertTrue(panel.inspoint.rb_8.isChecked())
            panel.points = [Base.Vector(0, 1000, 0), Base.Vector(4000, 1000, 0)]
            panel.redraw()
            self.assertEqual(len(self.doc.Objects), 4)
            panel.reject()
            self.assertEqual(len(self.doc.Objects), 2)
            self.assertIsNotNone(self.doc.getObject(name))
            self.doc.undo()
            self.assertEqual(len(self.doc.Objects), 0)

    def test_cancel_removes_preview_when_document_undo_is_disabled(self):
        self.doc.UndoMode = 0
        panel = self.makePanel()
        arch = types.SimpleNamespace(
            makeWall=lambda base, **kwargs: GuiObject(Arch.makeWall(base.native, **kwargs)))
        with mock.patch.object(wall, "Arch", arch):
            self.assertFalse(panel.accept())
            self.assertTrue(panel.error.text())
            panel.points = [Base.Vector(), Base.Vector(4000, 0, 0)]
            panel.redraw()
            self.assertEqual(len(self.doc.Objects), 2)
            panel.reject()
            self.assertEqual(len(self.doc.Objects), 0)


if __name__ == "__main__":
    unittest.main()
