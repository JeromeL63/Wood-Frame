import importlib.util
import math
import pathlib
import types
import unittest

import FreeCAD
import Draft
import DraftGeomUtils
import DraftVecUtils
import Part
import Spreadsheet
from FreeCAD import Rotation, Vector
from PySide import QtCore, QtGui


spec = importlib.util.spec_from_file_location(
    "wflist_tested", pathlib.Path(__file__).resolve().parents[1] / "WFList.py")
listing = importlib.util.module_from_spec(spec)
listing.FreeCADGui = types.SimpleNamespace(addCommand=lambda *args: None)
spec.loader.exec_module(listing)
listing.__dict__.update(Draft=Draft, DraftGeomUtils=DraftGeomUtils,
                        DraftVecUtils=DraftVecUtils, Vector=Vector, Rotation=Rotation, math=math,
                        QtCore=QtCore, QtGui=QtGui)


class ListingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtGui.QApplication.instance() or QtGui.QApplication([])

    def setUp(self):
        self.doc = FreeCAD.newDocument("ListingTest")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def test_task_panel_buttons_are_compatible_with_qt(self):
        panel = listing._ListingTaskPanel()
        buttons = QtGui.QDialogButtonBox(panel.getStandardButtons())
        self.assertIsNotNone(buttons.button(QtGui.QDialogButtonBox.Ok))
        self.assertIsNotNone(buttons.button(QtGui.QDialogButtonBox.Cancel))

    def part(self, name="Beam", label="Poteau", dimensions=(45, 145, 2500),
             tag="Wood-Frame", designation="Poteau", part_type="Bar", wood_class="C18"):
        obj = self.doc.addObject("Part::Feature", name)
        obj.Label = label
        obj.Shape = Part.makeBox(*dimensions)
        for key, value in (("Tag", tag), ("WFName", designation),
                           ("Type", part_type), ("WoodClass", wood_class)):
            obj.addProperty("App::PropertyString", key)
            setattr(obj, key, value)
        return obj

    def test_grouping_keeps_metadata_dimensions_and_object_identity(self):
        first = self.part()
        second = self.part()
        second.Placement.Rotation = Rotation(Vector(0, 0, 1), 30)
        parts = [first, second]
        for change in ({"wood_class": "C24"}, {"designation": "Chevron"},
                       {"part_type": "Panel"}, {"tag": "Other"},
                       {"dimensions": (45, 145, 3000)}):
            parts.append(self.part(**change))
        result = listing.Listing(parts, [])
        rows = result.makeTimberList()
        self.assertEqual(len(rows), 6)
        self.assertEqual(sum(row.quantity for row in rows), 7)
        self.assertEqual(rows[0].quantity, 2)
        self.assertEqual((rows[0].width, rows[0].height, rows[0].length), (45, 145, 2500))
        self.assertEqual(rows[0].objects, ["%s (%s)" % (first.Label, first.Name),
                                          "%s (%s)" % (second.Label, second.Name)])
        self.assertEqual(rows[1].wood_class, "C24")

    def test_spreadsheet_exports_metadata_names_quantities_and_totals(self):
        first = self.part(label="=1+1", designation="=1+1")
        second = self.part(label="=1+1", designation="=1+1")
        third = self.part(wood_class="C24")
        fourth = self.part(tag="Other", dimensions=(100, 100, 1000))
        result = listing.Listing([first, second, third, fourth], [])
        result.makeTimberList()
        result.makeSpreadsheet()
        sheet = self.doc.getObject("TimberSpreadsheet")
        self.assertEqual(sheet.get("G4"), "=1+1")
        self.assertEqual(sheet.get("H4"), "Bar")
        self.assertEqual(sheet.get("I4"), "C18")
        self.assertEqual(sheet.get("I5"), "C24")
        self.assertEqual(sheet.get("J4"), "%s (%s); %s (%s)" %
                         (first.Label, first.Name, second.Label, second.Name))
        self.assertEqual(sheet.get("E4"), 2)
        self.assertEqual(sheet.get("E5"), 1)
        self.assertAlmostEqual(float(sheet.get("F4")), 45 * 145 * 2500 * 2 / 1e9)
        self.assertAlmostEqual(float(sheet.get("F6")), 45 * 145 * 2500 * 3 / 1e9)
        self.assertEqual(sheet.get("A6"), "Sous-total Wood-Frame")
        self.assertEqual(sheet.get("A8"), "Sous-total Other")
        self.assertAlmostEqual(float(sheet.get("F8")), 0.01)
        self.assertEqual(sheet.get("A9"), "Total")
        self.assertAlmostEqual(float(sheet.get("F9")), float(sheet.get("F6")) + 0.01)
        self.assertNotIn("Invalid", sheet.State)

    def test_compound_missing_attributes_and_repeated_runs_preserve_source(self):
        compound = self.doc.addObject("Part::Feature", "Array")
        compound.Label = "Array"
        compound.Shape = Part.makeCompound([
            Part.makeBox(45, 145, 2500),
            Part.makeBox(45, 145, 2500, Vector(1000, 0, 0))])
        existing = self.doc.addObject("Part::Feature", "Aligned_Array")
        existing.Shape = Part.makeBox(1, 2, 3)
        names = {obj.Name for obj in self.doc.Objects}
        result = listing.Listing([compound], [])
        for _ in range(2):
            rows = result.makeTimberList()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].quantity, 2)
            self.assertEqual(rows[0].tag, "NoTag")
            self.assertEqual((rows[0].designation, rows[0].part_type, rows[0].wood_class),
                             ("", "", ""))
            self.assertEqual(rows[0].objects, ["Array (Array)"])
            self.assertEqual({obj.Name for obj in self.doc.Objects}, names)
            self.assertEqual(existing.Shape.Volume, 6)

    def test_aligned_shape_export_is_preserved(self):
        obj = self.part()
        result = listing.Listing([obj], ["Shape"])
        rows = result.makeTimberList()
        self.assertEqual(rows[0].quantity, 1)
        aligned = self.doc.getObject("Aligned_" + obj.Name)
        self.assertIsNotNone(aligned)
        self.assertAlmostEqual(aligned.Shape.Volume, obj.Shape.Volume)


if __name__ == "__main__":
    unittest.main()
