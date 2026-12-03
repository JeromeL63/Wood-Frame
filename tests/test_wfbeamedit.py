import importlib.util
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

import FreeCAD
import Arch
import ArchStructure
import Draft
from FreeCAD import Placement, Rotation, Vector
from PySide import QtGui
from pivy import coin


root = pathlib.Path(__file__).resolve().parents[1]
gui = types.ModuleType("FreeCADGui")
gui.addCommand = mock.Mock()
gui.Control = mock.Mock()
gui.Selection = mock.Mock()


def load(name, filename, modules):
    spec = importlib.util.spec_from_file_location(name, root / filename)
    module = importlib.util.module_from_spec(spec)
    module.FreeCADGui = gui
    with mock.patch.dict(sys.modules, modules):
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


attributes = load("wfattributes_edit_tested", "WFAttributes.py",
                  {"WFUtils": types.ModuleType("WFUtils")})
edit = load("wfbeamedit_tested", "WFBeamEdit.py",
            {"FreeCADGui": gui, "WFAttributes": attributes})
FreeCAD.removeDocumentObserver(edit.observer)


class BeamEditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtGui.QApplication.instance() or QtGui.QApplication([])
        coin.SoDB.init()

    def setUp(self):
        self.doc = FreeCAD.newDocument("BeamEditTest")
        self.doc.UndoMode = 1
        gui.Control.reset_mock()
        gui.Control.activeDialog.return_value = False
        gui.Selection.reset_mock()

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def beam(self, width=45, height=145, length=2500, rotation=None, profile=None):
        if profile is None:
            profile = Draft.makeWire([
                Vector(-width / 2, -height / 2, 0), Vector(width / 2, -height / 2, 0),
                Vector(width / 2, height / 2, 0), Vector(-width / 2, height / 2, 0)], closed=True)
            profile.Placement = Placement(Vector(100, 200, 300), rotation or Rotation())
        obj = Arch.makeStructure(profile, length)
        obj.IfcType = "Beam"
        obj.Tag = "Wood-Frame"
        obj.MoveBase = True
        attributes.insertAttr(obj)
        obj.WFName = "Poteau"
        obj.Type = "Bar"
        obj.WoodClass = "C18"
        self.doc.recompute()
        transform = obj.Placement.multiply(profile.Placement)
        obj.Nodes = [transform.multVec(Vector()), transform.multVec(Vector(0, 0, length))]
        return obj

    def test_section_sides_length_and_metadata_preserve_fixed_corner_and_identity(self):
        obj = self.beam(rotation=Rotation(Vector(1, 2, 3), 37))
        old_base = obj.Base
        old_placement = Placement(obj.Placement)
        fixed = obj.Placement.multiply(obj.Base.Placement).multVec(Vector(-22.5, 72.5, 0))
        start = Vector(obj.Nodes[0])
        session = edit.EditSession([obj])
        changes = {"width": 60, "height": 120, "length": 500,
                   "WFName": "Chevron", "WoodClass": "C24"}
        session.preview(changes, {"width": 1, "height": -1})
        self.assertEqual(edit.sectionBounds(obj), (-22.5, 37.5, -47.5, 72.5))
        self.assertLess(min((vertex.Point - fixed).Length for vertex in obj.Shape.Vertexes), 1e-6)
        self.assertEqual(obj.Base, old_base)
        self.assertEqual(obj.Placement, old_placement)
        self.assertAlmostEqual(obj.Shape.Volume, 60 * 120 * 500, delta=0.01)
        self.assertEqual(obj.Nodes[0], start)
        self.assertAlmostEqual((obj.Nodes[1] - obj.Nodes[0]).Length, 500)
        session.commit(changes, {"width": 1, "height": -1})
        self.assertEqual(obj.WFName, "Chevron")
        self.assertEqual(obj.WoodClass, "C24")
        self.doc.undo()
        self.assertEqual(edit.sectionBounds(obj), (-22.5, 22.5, -72.5, 72.5))
        self.assertEqual(obj.WFName, "Poteau")
        self.assertAlmostEqual(obj.Shape.Volume, 45 * 145 * 2500, delta=0.01)

    def test_multiple_rotations_use_local_sides_and_keep_unmodified_values(self):
        first = self.beam(rotation=Rotation(Vector(0, 1, 0), 90))
        second = self.beam(width=60, height=195, length=3000,
                           rotation=Rotation(Vector(1, 1, 1), -67))
        session = edit.EditSession([first, second])
        session.preview({"width": 100}, {"width": -1})
        self.assertEqual(edit.sectionBounds(first), (-77.5, 22.5, -72.5, 72.5))
        self.assertEqual(edit.sectionBounds(second), (-70, 30, -97.5, 97.5))
        self.assertAlmostEqual(first.Shape.Volume, 100 * 145 * 2500, delta=0.01)
        self.assertAlmostEqual(second.Shape.Volume, 100 * 195 * 3000, delta=0.01)
        session.preview({"width": 80}, {"width": 1})
        self.assertEqual(edit.sectionBounds(first), (-22.5, 57.5, -72.5, 72.5))
        session.cancel()
        self.assertEqual(edit.sectionBounds(first), (-22.5, 22.5, -72.5, 72.5))
        self.assertEqual(edit.sectionBounds(second), (-30, 30, -97.5, 97.5))

    def test_shared_profiles_are_isolated_and_cancel_works_without_undo(self):
        self.doc.UndoMode = 0
        first = self.beam()
        second = self.beam(profile=first.Base)
        original = first.Base
        names = {obj.Name for obj in self.doc.Objects}
        session = edit.EditSession([first])
        session.preview({"width": 90}, {"width": 1})
        self.assertNotEqual(first.Base, original)
        self.assertEqual(second.Base, original)
        self.assertEqual(edit.sectionBounds(second), (-22.5, 22.5, -72.5, 72.5))
        session.cancel()
        self.assertEqual(first.Base, original)
        self.assertEqual({obj.Name for obj in self.doc.Objects}, names)
        session = edit.EditSession([first, second])
        session.commit({"height": 200}, {"height": -1})
        self.assertNotEqual(first.Base, second.Base)
        for obj in (first, second):
            self.assertEqual(edit.sectionBounds(obj), (-22.5, 22.5, -127.5, 72.5))

    def test_invalid_dimensions_sides_and_selection_leave_geometry_unchanged(self):
        obj = self.beam()
        session = edit.EditSession([obj])
        for changes, sides in (({"width": 60}, {"width": 2}), ({"height": 0}, {"height": 1}),
                               ({"length": float("inf")}, {})):
            with self.assertRaises(ValueError):
                session.preview(changes, sides)
        self.assertFalse(session.transaction)
        self.assertEqual(edit.sectionBounds(obj), (-22.5, 22.5, -72.5, 72.5))
        obj.Base.Closed = False
        with self.assertRaisesRegex(ValueError, "rectangular"):
            edit.EditSession([obj])
        obj.Base.Closed = True
        session.cancel()

    def test_no_face_resizes_symmetrically_about_each_current_section_center(self):
        first = self.beam(rotation=Rotation(Vector(1, 2, 3), 37))
        second = self.beam(width=60, height=195)
        second.Base.Points = [p + Vector(12, -8, 0) for p in second.Base.Points]
        self.doc.recompute()
        session = edit.EditSession([first, second])
        session.commit({"width": 80, "height": 120}, {})
        self.assertEqual(edit.sectionBounds(first), (-40, 40, -60, 60))
        self.assertEqual(edit.sectionBounds(second), (-28, 52, -68, 52))
        self.assertAlmostEqual(first.Shape.Volume, 80 * 120 * 2500, delta=0.01)
        self.assertAlmostEqual(second.Shape.Volume, 80 * 120 * 2500, delta=0.01)

    def test_face_classification_on_rotated_beam_and_wrong_face_rejection(self):
        obj = self.beam(rotation=Rotation(Vector(1, 2, 3), 47))
        signs = set()
        for face in obj.Shape.Faces:
            for dimension in ("width", "height"):
                try:
                    signs.add((dimension, edit.faceSide(obj, face, dimension)))
                except ValueError:
                    pass
        self.assertEqual(signs, {("width", -1), ("width", 1), ("height", -1), ("height", 1)})

    def test_panel_defers_section_changes_and_cancel_leaves_batch_untouched(self):
        first, second = self.beam(), self.beam(width=60, height=195)
        panel = edit.BeamEditPanel([first, second])
        self.assertEqual(panel.changes(), {})
        self.assertFalse(panel.form.findChildren(QtGui.QCheckBox))
        self.assertTrue(all(field.isEnabled() for field in panel.fields.values()))
        panel.actionButtons["section"].click()
        self.assertEqual(panel.stack.currentWidget(), panel.pages["Geometry"])
        self.assertFalse(panel.geometryRows["width"][1].isHidden())
        self.assertFalse(panel.geometryRows["height"][1].isHidden())
        self.assertTrue(panel.geometryRows["length"][1].isHidden())
        panel.backButton.click()
        self.assertEqual(panel.stack.currentWidget(), panel.menuPage)
        panel.fields["width"].setValue(80)
        panel.sidePicked("width", 1)
        self.assertEqual(edit.sectionBounds(first), (-22.5, 22.5, -72.5, 72.5))
        panel.fields["height"].setValue(160)
        panel.sidePicked("height", -1)
        self.assertEqual(edit.sectionBounds(first), (-22.5, 22.5, -72.5, 72.5))
        self.assertEqual(edit.sectionBounds(second), (-30, 30, -97.5, 97.5))
        self.assertFalse(panel.session.transaction)
        with mock.patch.object(panel.session, "restore", wraps=panel.session.restore) as restore:
            panel.reject()
            restore.assert_not_called()
        self.assertEqual(edit.sectionBounds(second), (-30, 30, -97.5, 97.5))

    def test_panel_applies_both_section_dimensions_only_on_ok_after_stopping_picker(self):
        first, second = self.beam(), self.beam(width=60, height=195, length=3000)
        panel = edit.BeamEditPanel([first, second])
        panel.fields["width"].setValue(80)
        panel.sidePicked("width", 1)
        panel.fields["height"].setValue(160)
        panel.sidePicked("height", -1)
        panel.picker = mock.Mock()
        picker = panel.picker
        original_commit = panel.session.commit

        def commit_after_stopping_picker(changes, sides):
            picker.stop.assert_called_once_with()
            self.assertEqual(edit.sectionBounds(first), (-22.5, 22.5, -72.5, 72.5))
            self.assertEqual(edit.sectionBounds(second), (-30, 30, -97.5, 97.5))
            original_commit(changes, sides)

        with mock.patch.object(panel.session, "commit", side_effect=commit_after_stopping_picker):
            self.assertTrue(panel.accept())
        self.assertEqual(edit.sectionBounds(first), (-22.5, 57.5, -87.5, 72.5))
        self.assertEqual(edit.sectionBounds(second), (-30, 50, -62.5, 97.5))
        self.assertAlmostEqual(first.Shape.Volume, 80 * 160 * 2500, delta=0.01)
        self.assertAlmostEqual(second.Shape.Volume, 80 * 160 * 3000, delta=0.01)

    def test_panel_diff_preserves_mixed_values_and_ignores_reverted_edits(self):
        first, second = self.beam(), self.beam(width=60)
        second.WFName = "Chevron"
        panel = edit.BeamEditPanel([first, second])
        self.assertEqual(panel.changes(), {})
        panel.fields["WoodClass"].setText("C24")
        self.assertEqual(panel.changes(), {"WoodClass": "C24"})
        panel.fields["WoodClass"].setText("C18")
        self.assertEqual(panel.changes(), {})
        with mock.patch.object(panel.session, "commit") as commit:
            self.assertTrue(panel.accept())
            commit.assert_not_called()
        self.assertEqual(second.WFName, "Chevron")
        self.assertEqual(edit.sectionBounds(second), (-30, 30, -72.5, 72.5))

        panel = edit.BeamEditPanel([first, second])
        panel.fields["width"].lineEdit().textEdited.emit("45")
        panel.fields["WFName"].textEdited.emit("")
        self.assertEqual(panel.changes(), {"width": 45, "WFName": ""})
        panel.sidePicked("width", -1)
        panel.sidePicked("width", 0)
        self.assertTrue(panel.accept())
        self.assertEqual(edit.sectionBounds(second), (-22.5, 22.5, -72.5, 72.5))
        self.assertEqual(first.WFName, "")
        self.assertEqual(second.WFName, "")

    def test_material_list_numbers_and_user_fields_apply_only_on_ok(self):
        first, second = self.beam(), self.beam()
        material = Arch.makeMaterial("Timber")
        second.Material = material
        panel = edit.BeamEditPanel([first, second])
        self.assertNotIn("Material", panel.changes())
        panel.fields["Material"].setCurrentIndex(panel.fields["Material"].findData(material.Name))
        values = {"ProdNumber": "040", "OrderNumber": "20", "AssemblyNumber": "A2-40",
                  "User1": "Shop", "User10": "Roof"}
        for key, value in values.items():
            panel.fields[key].setText(value)
        self.assertIsNone(first.Material)
        self.assertNotEqual(getattr(first, "User10", ""), "Roof")
        self.assertTrue(panel.accept())
        for obj in (first, second):
            self.assertEqual(obj.Material, material)
            for key, value in values.items():
                self.assertEqual(getattr(obj, key), value)
        self.doc.undo()
        self.assertIsNone(first.Material)
        self.assertEqual(second.Material, material)
        self.assertNotEqual(getattr(first, "User10", ""), "Roof")

    def test_double_click_routes_current_multi_selection_and_command_is_active(self):
        first, second = self.beam(), self.beam()
        gui.Selection.getSelection.return_value = [first, second]
        self.assertTrue(edit.EditBeamsCommand().IsActive())
        view = types.SimpleNamespace(Object=first)
        provider = edit.ViewProviderBeam.__new__(edit.ViewProviderBeam)
        with mock.patch.object(edit, "BeamEditPanel") as panel:
            self.assertTrue(provider.doubleClicked(view))
            panel.assert_called_once_with([first, second])
            gui.Control.showDialog.assert_called_once_with(panel.return_value)

    def test_side_picker_highlights_and_selects_a_local_side(self):
        obj = self.beam(rotation=Rotation(Vector(1, 2, 3), 37))
        face_index = next(i for i, face in enumerate(obj.Shape.Faces, 1)
                          if abs(face.normalAt(0, 0).dot(
                              obj.Base.Placement.Rotation.multVec(Vector(1, 0, 0)))) > 0.999)
        side = edit.faceSide(obj, obj.Shape.Faces[face_index - 1], "width")
        graph = coin.SoSeparator()
        view = mock.Mock()
        view.getSceneGraph.return_value = graph
        info = {"Object": obj.Name, "Component": "Face%s" % face_index}
        def object_info(position):
            self.assertIsInstance(position, tuple)
            self.assertEqual(position, (10, 20))
            return info
        view.getObjectInfo.side_effect = object_info
        gui.activeDocument = lambda: types.SimpleNamespace(activeView=lambda: view)
        selected, message = mock.Mock(), mock.Mock()
        picker = edit.SidePicker([obj], "width", selected, message)
        picker.start()
        event = coin.SoLocation2Event()
        event.setPosition(coin.SbVec2s(10, 20))
        callback = mock.Mock(getEvent=lambda: event)
        picker.move(callback)
        self.assertEqual(graph.getNumChildren(), 0)
        self.app.processEvents()
        self.assertEqual(graph.getNumChildren(), 1)
        self.assertEqual(picker.marker.getChild(0).style.getValue(), coin.SoPickStyle.UNPICKABLE)
        info = {"Object": "NotSelected", "Component": "Face1"}
        picker.move(callback)
        self.assertEqual(graph.getNumChildren(), 1)
        self.app.processEvents()
        self.assertEqual(graph.getNumChildren(), 0)
        selected.assert_not_called()
        info = {"Object": obj.Name, "Component": "Face%s" % face_index}
        picker.move(callback)
        picker.stop()
        self.app.processEvents()
        self.assertEqual(graph.getNumChildren(), 0)
        picker.start()
        event = coin.SoMouseButtonEvent()
        event.setPosition(coin.SbVec2s(10, 20))
        event.setButton(coin.SoMouseButtonEvent.BUTTON1)
        event.setState(coin.SoMouseButtonEvent.DOWN)
        picker.click(callback)
        self.app.processEvents()
        selected.assert_called_once_with(side)
        self.assertEqual(graph.getNumChildren(), 0)
        self.assertEqual(picker.callbacks, [])
        selected.reset_mock()
        picker.start()
        picker.click(callback)
        picker.stop()
        self.app.processEvents()
        selected.assert_not_called()

    def test_failed_attribute_commit_restores_geometry_layers_and_attributes(self):
        obj = self.beam()
        material = Arch.makeMaterial("Timber")
        layer = attributes.assignLayer(obj, "Original", "")
        if "User10" in obj.PropertiesList:
            obj.removeProperty("User10")
        self.assertNotIn("User10", obj.PropertiesList)
        self.assertEqual(attributes.getLayer("Original"), layer)
        names = {item.Name for item in self.doc.Objects}
        session = edit.EditSession([obj])
        original_assign = attributes.assignLayer

        def fail_after_assign(*args):
            original_assign(*args)
            raise RuntimeError("Simulated layer failure")

        with mock.patch.object(attributes, "assignLayer", side_effect=fail_after_assign):
            with self.assertRaisesRegex(RuntimeError, "layer failure"):
                session.commit({"width": 60, "WFName": "Changed", "WFGroup": "New",
                                "User10": "New data", "Material": material},
                               {"width": 1})
        self.assertEqual(obj.WFName, "Poteau")
        self.assertEqual(obj.WFGroup, "Original")
        self.assertNotIn("User10", obj.PropertiesList)
        self.assertIsNone(obj.Material)
        self.assertIn(obj, layer.Group)
        self.assertEqual({item.Name for item in self.doc.Objects}, names)
        self.assertEqual(edit.sectionBounds(obj), (-22.5, 22.5, -72.5, 72.5))
        session.cancel()

    def test_edits_persist_after_saving_and_reopening(self):
        obj = self.beam()
        name = obj.Name
        session = edit.EditSession([obj])
        material = Arch.makeMaterial("Timber")
        session.commit({"width": 80, "length": 1200, "WoodClass": "C24",
                        "Material": material, "User10": "Saved", "OrderNumber": "020"},
                       {"width": -1})
        with tempfile.TemporaryDirectory() as directory:
            path = str(pathlib.Path(directory) / "edited.FCStd")
            self.doc.saveAs(path)
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.openDocument(path)
            restored = self.doc.getObject(name)
            self.assertEqual(edit.sectionBounds(restored), (-57.5, 22.5, -72.5, 72.5))
            self.assertEqual(restored.WoodClass, "C24")
            self.assertEqual(restored.Material.Label, "Timber")
            self.assertEqual(restored.User10, "Saved")
            self.assertEqual(restored.OrderNumber, "020")
            self.assertAlmostEqual(restored.Shape.Volume, 80 * 145 * 1200, delta=0.01)
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument("BeamEditTest")


if __name__ == "__main__":
    unittest.main()
