import importlib.util
import pathlib
import sys
import types
import unittest
from unittest import mock

import FreeCAD
import Part
from FreeCAD import Base
from PySide import QtGui
from pivy import coin


gui = types.ModuleType("FreeCADGui")
gui.getMainWindow = lambda: None
utils = types.ModuleType("WFUtils")
spec = importlib.util.spec_from_file_location(
    "wfplane_tested", pathlib.Path(__file__).resolve().parents[1] / "WFPlane.py"
)
plane = importlib.util.module_from_spec(spec)
with mock.patch.dict(sys.modules, {"FreeCADGui": gui, "WFUtils": utils}):
    spec.loader.exec_module(plane)


class PlaneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtGui.QApplication.instance() or QtGui.QApplication([])
        coin.SoDB.init()

    def test_reference_frames_and_current_plane(self):
        expected = {
            "z": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
            "y": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
            "x": ((0, 1, 0), (0, 0, 1), (1, 0, 0)),
        }
        for key, axes in expected.items():
            origin, u, v, normal, _ = plane.referenceFrame(key)
            self.assertEqual(origin, Base.Vector(0, 0, 0))
            self.assertEqual((u, v, normal), tuple(Base.Vector(*axis) for axis in axes))
            self.assertEqual(u.cross(v), normal)

        current = types.SimpleNamespace(position=Base.Vector(12, 34, 56),
                                        u=Base.Vector(1, 0, 0),
                                        v=Base.Vector(0, 1, 0),
                                        axis=Base.Vector(0, 0, 1))
        with mock.patch.object(utils, "currentPlane", return_value=current, create=True):
            origin, u, v, normal, _ = plane.referenceFrame("current")
        self.assertEqual((origin, u, v, normal),
                         (current.position, current.u, current.v, current.axis))

    def test_dialog_preview_updates_and_is_removed_on_cancel(self):
        graph = coin.SoSeparator()
        view = types.SimpleNamespace(getSceneGraph=lambda: graph)
        params = types.SimpleNamespace(GetBool=lambda key, default: default)
        with mock.patch.object(FreeCAD, "ParamGet", return_value=params):
            dialog = plane.PlaneDialog(None, view)
            self.assertEqual(graph.getNumChildren(), 1)
            for index, key in enumerate(("z", "y", "x")):
                dialog.plane.setCurrentIndex(index)
                origin, u, v, normal, _ = plane.referenceFrame(key)
                self.assertEqual(dialog.frame()[:4], (origin, u, v, normal))
                marker = dialog.preview.originCoords.point[0]
                self.assertEqual(tuple(marker.getValue()),
                                 tuple((origin + normal * 1.5)))
                endpoint = dialog.preview.axes[1][0].point[1]
                expected = origin + normal + v * 500
                self.assertEqual(tuple(endpoint.getValue()), tuple(expected))
            dialog.reject()
            self.assertEqual(graph.getNumChildren(), 0)

    def test_selected_reference_frame_is_applied(self):
        working_plane = mock.Mock()
        snapper = mock.Mock()
        with mock.patch.object(utils, "currentPlane", return_value=working_plane, create=True), \
             mock.patch.object(utils, "hideGrid", create=True), \
             mock.patch.object(gui, "Snapper", snapper, create=True):
            for key in ("z", "y", "x"):
                origin, u, v, normal, _ = plane.referenceFrame(key)
                plane.applyPlane(origin, u, v, normal, False)
                placement = working_plane.align_to_placement.call_args.args[0]
                self.assertEqual(placement.Base, origin)
                self.assertTrue(placement.Rotation.multVec(Base.Vector(1, 0, 0)).isEqual(u, 1e-9))
                self.assertTrue(placement.Rotation.multVec(Base.Vector(0, 1, 0)).isEqual(v, 1e-9))
                self.assertTrue(placement.Rotation.multVec(Base.Vector(0, 0, 1)).isEqual(normal, 1e-9))

    def test_selected_face_keeps_face_options(self):
        face = Part.makePlane(200, 100).Faces[0]
        graph = coin.SoSeparator()
        view = types.SimpleNamespace(getSceneGraph=lambda: graph)
        params = types.SimpleNamespace(GetBool=lambda key, default: default)
        with mock.patch.object(FreeCAD, "ParamGet", return_value=params):
            dialog = plane.PlaneDialog(face, view)
            self.assertEqual(set(dialog.options()), {"follow", "corner", "view"})
            self.assertEqual(dialog.frame()[:4], plane.faceFrame(face)[:4])
            dialog.reject()
            self.assertEqual(graph.getNumChildren(), 0)

    def test_no_face_accept_and_cancel(self):
        frame = plane.referenceFrame("y")
        dialog = mock.Mock()
        dialog.options.return_value = {"view": True}
        dialog.frame.return_value = frame
        loop = mock.Mock()
        selection = mock.Mock()
        view = object()
        with mock.patch.object(plane, "selectedFace", return_value=None), \
             mock.patch.object(plane, "PlaneDialog", return_value=dialog) as dialog_class, \
             mock.patch.object(plane.QtCore, "QEventLoop", return_value=loop), \
             mock.patch.object(plane, "applyPlane") as apply, \
             mock.patch.object(gui, "ActiveDocument", types.SimpleNamespace(ActiveView=view), create=True), \
             mock.patch.object(gui, "Selection", selection, create=True):
            dialog.result.return_value = QtGui.QDialog.Rejected
            self.assertFalse(plane.alignToSelectedFace())
            apply.assert_not_called()
            selection.clearSelection.assert_not_called()

            dialog.result.return_value = QtGui.QDialog.Accepted
            self.assertTrue(plane.alignToSelectedFace())
            dialog_class.assert_called_with(None, view)
            apply.assert_called_once_with(*frame[:4], True)
            selection.clearSelection.assert_not_called()

            dialog.plane.findData.return_value = 1
            plane.alignToSelectedFace("y")
            dialog.plane.findData.assert_called_once_with("y")
            dialog.plane.setCurrentIndex.assert_called_once_with(1)


if __name__ == "__main__":
    unittest.main()
