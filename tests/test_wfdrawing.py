import importlib.util
import pathlib
import sys
import types
import unittest
from unittest import mock

import FreeCAD
from FreeCAD import Base
from PySide import QtCore, QtGui
from PySide6 import QtTest
from pivy import coin


root = pathlib.Path(__file__).resolve().parents[1]
gui = types.ModuleType("FreeCADGui")
gui.addCommand = lambda *args: None
spec = importlib.util.spec_from_file_location("wfutils_drawing_tested", root / "WFUtils.py")
utils = importlib.util.module_from_spec(spec)
with mock.patch.object(FreeCAD, "GuiUp", 1), mock.patch.dict(
        sys.modules, {"FreeCADGui": gui, "Draft": types.ModuleType("Draft"),
                      "DraftVecUtils": types.ModuleType("DraftVecUtils")}):
    spec.loader.exec_module(utils)
spec = importlib.util.spec_from_file_location("wfdrawing_tested", root / "WFDrawing.py")
drawing = importlib.util.module_from_spec(spec)
with mock.patch.dict(sys.modules, {"FreeCADGui": gui, "WFUtils": utils}):
    spec.loader.exec_module(drawing)


class DrawingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtGui.QApplication.instance() or QtGui.QApplication([])
        coin.SoDB.init()

    def setUp(self):
        self.window = QtGui.QWidget()
        layout = QtGui.QVBoxLayout(self.window)
        self.viewWidget = QtGui.QLineEdit()
        layout.addWidget(self.viewWidget)
        coords = types.SimpleNamespace(
            axisLabel=QtGui.QLabel(), axisLength=QtGui.QLineEdit(),
            oX=QtGui.QLineEdit(), oY=QtGui.QLineEdit(), oZ=QtGui.QLineEdit(),
            eX=QtGui.QLineEdit(), eY=QtGui.QLineEdit())
        layout.addWidget(coords.axisLabel)
        layout.addWidget(coords.axisLength)
        self.window.show()
        self.view = mock.Mock()
        gui.activeDocument = lambda: types.SimpleNamespace(activeView=lambda: self.view)
        gui.Snapper = mock.Mock()
        gui.Snapper.affinity = None
        gui.draftToolBar = mock.Mock()
        self.plane = types.SimpleNamespace(
            u=Base.Vector(0, 0, 1), v=Base.Vector(1, 0, 0),
            getLocalCoords=lambda p: Base.Vector(p.z, p.x, p.y))
        self.planePatch = mock.patch.object(FreeCAD, "DraftWorkingPlane", self.plane, create=True)
        self.planePatch.start()
        self.edge = mock.Mock()
        self.edge.pick.return_value = None
        self.tool = drawing.TwoPointDrawing()
        self.tool.coords = coords
        self.tool.reject = mock.Mock()
        self.tool.redraw = mock.Mock()
        self.tool.next = mock.Mock()
        self.tool.offset = mock.Mock()
        self.tool.inspoint = types.SimpleNamespace(rb_2=mock.Mock())
        with mock.patch.object(utils.ViewLock, "start"), \
             mock.patch.object(utils, "EdgePicker", return_value=self.edge):
            self.tool.startDrawing()
        self.tool.viewLock.active = True
        self.tool.viewLock.restore = mock.Mock()
        self.app.installEventFilter(self.tool.viewLock)
        self.tool.points = [Base.Vector(10, 20, 30)]
        self.tool.lastpoint = self.tool.points[0]
        self.viewWidget.setFocus()
        self.app.processEvents()

    def tearDown(self):
        self.app.removeEventFilter(self.tool.viewLock)
        self.tool.viewLock.active = False
        self.window.close()
        self.planePatch.stop()

    def move(self, point, edge=None):
        gui.Snapper.snap.return_value = point
        self.edge.pick.return_value = edge
        event = mock.Mock()
        event.getPosition.return_value.getValue.return_value = (1, 2)
        event.wasCtrlDown.return_value = False
        event.wasShiftDown.return_value = False
        self.tool.mouseMove(mock.Mock(getEvent=lambda: event))

    def click(self):
        event = mock.Mock()
        event.getButton.return_value = 1
        event.getState.return_value = coin.SoMouseButtonEvent.DOWN
        self.tool.mouseClick(mock.Mock(getEvent=lambda: event))

    def pressAxis(self, key):
        QtTest.QTest.keyClick(self.viewWidget, key)
        self.app.processEvents()

    def test_prepare_reuses_current_plane_without_opening_plane_dialog(self):
        current = types.SimpleNamespace(
            position=Base.Vector(12, 34, 56), u=Base.Vector(0, 1, 0),
            v=Base.Vector(0, 0, 1), axis=Base.Vector(1, 0, 0))
        plane_dialog = mock.Mock()
        with mock.patch.object(FreeCAD, "ActiveDocument", types.SimpleNamespace(Objects=[])), \
             mock.patch.object(utils, "currentPlane", return_value=current) as get_plane, \
             mock.patch.object(utils, "setTimberView"), \
             mock.patch.object(utils, "hideGrid"), \
             mock.patch.dict(sys.modules, {"WFPlane": plane_dialog}):
            self.assertTrue(drawing.prepare())
            get_plane.assert_called_once_with()
            plane_dialog.alignToSelectedFace.assert_not_called()
            self.assertEqual(current.position, Base.Vector(12, 34, 56))
            self.assertEqual(current.axis, Base.Vector(1, 0, 0))

    def test_node_projection_in_rotated_plane_and_switching_axes(self):
        node = Base.Vector(110, 75, -20)
        self.move(Base.Vector(1, 2, 3), edge=node)
        self.pressAxis(QtCore.Qt.Key_X)
        self.assertEqual(self.tool.pt, Base.Vector(10, 20, -20))
        self.assertEqual(self.tool.rawPoint, node)
        self.tool.coords.axisLength.setText("123")
        QtTest.QTest.keyClick(self.tool.coords.axisLength, QtCore.Qt.Key_Y)
        self.app.processEvents()
        self.assertEqual(self.tool.coords.axisLength.text(), "")
        self.assertEqual(self.tool.pt, Base.Vector(110, 20, 30))
        self.click()
        self.assertEqual(self.tool.points[1], Base.Vector(110, 20, 30))
        self.assertEqual(self.tool.vecInLocalCoords, Base.Vector(0, 100, 0))
        self.assertIsNone(self.tool.axis)
        self.edge.hideMarker.assert_called_once()

    def test_typed_signed_distance_and_enter(self):
        self.move(Base.Vector(10, 20, 50))
        self.pressAxis(QtCore.Qt.Key_X)
        QtTest.QTest.keyClicks(self.tool.coords.axisLength, "-12,5")
        QtTest.QTest.keyClick(self.tool.coords.axisLength, QtCore.Qt.Key_Return)
        self.assertEqual(self.tool.points[1], Base.Vector(10, 20, 17.5))
        self.assertEqual(self.tool.vecInLocalCoords, Base.Vector(-12.5, 0, 0))
        self.assertTrue(self.tool.coords.axisLength.isHidden())
        self.assertIs(self.app.focusWidget(), self.viewWidget)
        self.assertFalse(self.tool.viewLock.keyEnabled("x"))
        event = mock.Mock()
        event.getState.return_value = coin.SoKeyboardEvent.DOWN
        event.getPrintableCharacter.return_value = "2"
        event.getKey.return_value = 0
        self.tool.keys(mock.Mock(getEvent=lambda: event))
        self.tool.inspoint.rb_2.setChecked.assert_called_once_with(True)
        event.getKey.return_value = self.tool.enterkeyCode
        self.tool.keys(mock.Mock(getEvent=lambda: event))
        self.tool.next.assert_called_once()

    def test_escape_from_axis_input_cancels(self):
        self.pressAxis(QtCore.Qt.Key_X)
        QtTest.QTest.keyClick(self.tool.coords.axisLength, QtCore.Qt.Key_Escape)
        self.app.processEvents()
        self.tool.reject.assert_called_once()

    def test_invalid_input_and_zero_projection_do_not_finish(self):
        self.move(Base.Vector(110, 20, 30))
        self.pressAxis(QtCore.Qt.Key_X)
        self.click()
        self.assertEqual(len(self.tool.points), 1)
        self.assertIn("non-zero", self.tool.coords.axisLabel.text())
        for value in ("-", "nan", "0"):
            self.tool.coords.axisLength.setText(value)
            self.click()
            self.assertEqual(len(self.tool.points), 1)
        self.tool.coords.axisLength.setText("-2")
        self.click()
        self.assertEqual(self.tool.points[1], Base.Vector(10, 20, 28))

    def test_unconstrained_click_and_restart_clear_state(self):
        target = Base.Vector(42, 20, 55)
        self.move(target)
        self.click()
        self.assertEqual(self.tool.points[1], target)
        self.tool.axis = "x"
        self.tool.coords.axisLength.setText("50")
        self.tool.restartDrawing()
        self.assertEqual(self.tool.points, [])
        self.assertIsNone(self.tool.pt)
        self.assertIsNone(self.tool.axis)
        self.assertEqual(self.tool.coords.axisLength.text(), "")
        self.assertTrue(self.tool.coords.axisLength.isHidden())


if __name__ == "__main__":
    unittest.main()
