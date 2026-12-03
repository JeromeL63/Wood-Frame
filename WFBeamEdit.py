"""Edit rectangular Wood Frame beams without replacing their Arch objects."""

import math
import os
from dataclasses import dataclass
from typing import Optional

import ArchStructure
import Draft
import FreeCAD
import FreeCADGui
from FreeCAD import Vector
from PySide import QtCore, QtGui
from pivy import coin

import WFAttributes


CORE_ATTRIBUTES = ("WFName", "Type", "WoodClass", "WFGroup", "SubGroup")
LIST_ATTRIBUTES = ("ProdNumber", "OrderNumber", "AssemblyNumber")
USER_ATTRIBUTES = tuple("User%d" % i for i in range(1, 11))
ATTRIBUTES = CORE_ATTRIBUTES + LIST_ATTRIBUTES + USER_ATTRIBUTES


def isBeam(obj):
    return (getattr(obj, "Tag", None) == "Wood-Frame"
            and getattr(obj, "IfcType", None) == "Beam"
            and getattr(obj, "Base", None) is not None)


def sectionBounds(obj):
    base = obj.Base
    if not hasattr(base, "Points") or not getattr(base, "Closed", False):
        raise ValueError("%s: only closed rectangular wire profiles are supported." % obj.Label)
    points = list(base.Points)
    if len(points) == 5 and points[0].isEqual(points[-1], 1e-7):
        points.pop()
    if len(points) != 4 or any(abs(p.z - points[0].z) > 1e-7 for p in points):
        raise ValueError("%s: the profile must be a rectangle in its local XY plane." % obj.Label)
    xmin, xmax = min(p.x for p in points), max(p.x for p in points)
    ymin, ymax = min(p.y for p in points), max(p.y for p in points)
    corners = {(round(p.x, 7), round(p.y, 7)) for p in points}
    expected = {(round(x, 7), round(y, 7)) for x in (xmin, xmax) for y in (ymin, ymax)}
    diagonal = any(abs((b - a).x) > 1e-7 and abs((b - a).y) > 1e-7
                   for a, b in zip(points, points[1:] + points[:1]))
    if xmax - xmin < 1e-7 or ymax - ymin < 1e-7 or corners != expected or diagonal:
        raise ValueError("%s: the profile must be an axis-aligned local rectangle." % obj.Label)
    if getattr(base, "FilletRadius", 0) or getattr(base, "ChamferSize", 0):
        raise ValueError("%s: rounded or chamfered profiles are not supported." % obj.Label)
    return xmin, xmax, ymin, ymax


@dataclass
class BeamState:
    obj: FreeCAD.DocumentObject
    base: FreeCAD.DocumentObject
    points: list[Vector]
    base_placement: FreeCAD.Placement
    base_label: str
    bounds: tuple[float, float, float, float]
    length: float
    height: float
    nodes: list[Vector]
    label: str
    attributes: dict[str, Optional[str]]
    material: Optional[FreeCAD.DocumentObject]
    view_style: Optional[tuple]

    @classmethod
    def capture(cls, obj):
        if not isBeam(obj) or getattr(obj, "CloneOf", None) or getattr(obj, "Tool", None):
            raise ValueError("%s: select an original, straight Wood Frame beam." % obj.Label)
        bounds = sectionBounds(obj)
        if not all(hasattr(obj, name) for name in CORE_ATTRIBUTES):
            raise ValueError("%s: Wood Frame attributes are incomplete." % obj.Label)
        view = obj.ViewObject if FreeCAD.GuiUp else None
        return cls(obj, obj.Base, [Vector(p) for p in obj.Base.Points],
                   FreeCAD.Placement(obj.Base.Placement),
                   obj.Base.Label, bounds, obj.Length.Value, obj.Height.Value,
                   [Vector(p) for p in obj.Nodes], obj.Label,
                   {name: getattr(obj, name, None) for name in ATTRIBUTES}, obj.Material,
                   (view.ShapeColor, list(view.DiffuseColor), view.Transparency) if view else None)


class EditSession:
    def __init__(self, objects):
        if not objects or len({obj.Document.Name for obj in objects}) != 1:
            raise ValueError("Select Wood Frame beams from one document.")
        self.states = [BeamState.capture(obj) for obj in dict.fromkeys(objects)]
        self.doc = self.states[0].obj.Document
        self.copies = []
        self.transaction = False
        self.closed = False

    def restore(self):
        for state in self.states:
            obj = state.obj
            obj.Base = state.base
            state.base.Points = state.points
            state.base.Placement = state.base_placement
            state.base.Label = state.base_label
            obj.Length = state.length
            obj.Height = state.height
        for copy in self.copies:
            self.doc.removeObject(copy.Name)
        self.copies = []
        self.doc.recompute()
        for state in self.states:
            state.obj.Nodes = state.nodes

    def preview(self, changes, sides):
        if self.closed:
            raise RuntimeError("The beam editor is already closed.")
        try:
            self.applyGeometry(changes, sides)
        except (ValueError, RuntimeError):
            if self.transaction:
                self.restore()
            raise

    def validate(self, changes, sides):
        for key in ("width", "height", "length"):
            if key in changes and (not math.isfinite(changes[key]) or changes[key] <= 0):
                raise ValueError("Dimensions must be finite and greater than zero.")
        for key in ("width", "height"):
            if key in changes and sides.get(key, 0) not in (-1, 0, 1):
                raise ValueError("Invalid moved %s side." % key)
        if "Material" in changes and changes["Material"] is not None:
            material = changes["Material"]
            if material.Document != self.doc or not (
                    material.isDerivedFrom("App::MaterialObject") or Draft.getType(material) == "MultiMaterial"):
                raise ValueError("Choose an Arch material from this document.")

    def applyGeometry(self, changes, sides):
        self.validate(changes, sides)
        if not self.transaction:
            self.doc.openTransaction("Edit Wood Frame beams")
            self.transaction = True
        if not any(key in changes for key in ("width", "height", "length")):
            return
        self.restore()
        if "width" in changes or "height" in changes:
            selected = {state.obj for state in self.states}
            used = set()
            for state in self.states:
                shared = any(parent not in selected for parent in state.base.InList)
                if shared or state.base in used:
                    copy = self.doc.copyObject(state.base, False)
                    self.copies.append(copy)
                    state.obj.Base = copy
                    if FreeCAD.GuiUp:
                        copy.ViewObject.hide()
                used.add(state.base)
        for state in self.states:
            obj = state.obj
            xmin, xmax, ymin, ymax = state.bounds
            if "width" in changes:
                if sides.get("width", 0) > 0:
                    xmax = xmin + changes["width"]
                elif sides.get("width", 0) < 0:
                    xmin = xmax - changes["width"]
                else:
                    center = (xmin + xmax) / 2
                    xmin, xmax = center - changes["width"] / 2, center + changes["width"] / 2
            if "height" in changes:
                if sides.get("height", 0) > 0:
                    ymax = ymin + changes["height"]
                elif sides.get("height", 0) < 0:
                    ymin = ymax - changes["height"]
                else:
                    center = (ymin + ymax) / 2
                    ymin, ymax = center - changes["height"] / 2, center + changes["height"] / 2
            if "width" in changes or "height" in changes:
                oxmin, oxmax, oymin, oymax = state.bounds
                obj.Base.Points = [
                    Vector(xmin if abs(p.x - oxmin) < abs(p.x - oxmax) else xmax,
                           ymin if abs(p.y - oymin) < abs(p.y - oymax) else ymax, p.z)
                    for p in state.points]
                obj.Base.Label = "%sx%s" % (round(xmax - xmin, 2), round(ymax - ymin, 2))
            if "length" in changes:
                obj.Length = changes["length"]
                # Arch can use Height instead of Length when Length becomes shorter.
                obj.Height = changes["length"]
        self.doc.recompute()
        for state in self.states:
            obj = state.obj
            if obj.Shape.isNull() or not obj.Shape.isValid() or not obj.Shape.Solids:
                raise ValueError("%s: Arch could not recompute the edited beam." % obj.Label)
            nodes = state.nodes
            if "length" in changes and len(nodes) == 2:
                direction = nodes[1] - nodes[0]
                if direction.Length > 1e-7:
                    nodes = [nodes[0], nodes[0] + direction / direction.Length * changes["length"]]
            obj.Nodes = nodes

    def commit(self, changes, sides):
        self.preview(changes, sides)
        old_objects = {obj.Name for obj in self.doc.Objects}
        groups = [(obj, list(obj.Group)) for obj in self.doc.Objects if hasattr(obj, "Group")]
        try:
            self.applyAttributes(changes)
            self.doc.recompute()
        except (ValueError, RuntimeError):
            for state in self.states:
                state.obj.Label = state.label
                state.obj.Material = state.material
                for name, value in state.attributes.items():
                    if value is not None:
                        setattr(state.obj, name, value)
                    elif name in state.obj.PropertiesList:
                        state.obj.removeProperty(name)
            for group, members in groups:
                group.Group = members
            for obj in reversed(self.doc.Objects):
                if obj.Name not in old_objects:
                    self.doc.removeObject(obj.Name)
            self.restore()
            for state in self.states:
                if state.view_style is not None:
                    view = state.obj.ViewObject
                    view.ShapeColor, view.DiffuseColor, view.Transparency = state.view_style
            raise
        self.doc.commitTransaction()
        self.transaction = False
        self.copies = []
        self.closed = True

    def applyAttributes(self, changes):
        for state in self.states:
            obj = state.obj
            for name in ATTRIBUTES:
                if name in ("WFGroup", "SubGroup"):
                    continue
                if name in changes:
                    if name not in obj.PropertiesList:
                        obj.addProperty("App::PropertyString", name, "WFrame", "", 1)
                    setattr(obj, name, changes[name])
            if "Material" in changes:
                obj.Material = changes["Material"]
            if "WFName" in changes:
                obj.Label = changes["WFName"]
            if "WFGroup" in changes or "SubGroup" in changes:
                group = changes.get("WFGroup", state.attributes["WFGroup"])
                subgroup = changes.get("SubGroup", state.attributes["SubGroup"])
                for parent in list(obj.InList):
                    if Draft.getType(parent) == "Layer":
                        parent.Group = [child for child in parent.Group if child != obj]
                WFAttributes.assignLayer(obj, group, subgroup)
    def cancel(self):
        if self.closed:
            return
        if self.transaction:
            self.restore()
            self.doc.abortTransaction()
            self.transaction = False
            self.doc.recompute()
        self.closed = True


def faceSide(obj, face, dimension):
    direction = face.normalAt(*face.Surface.parameter(face.CenterOfMass))
    rotation = obj.Placement.Rotation.multiply(obj.Base.Placement.Rotation)
    local = rotation.inverted().multVec(direction)
    component = local.x if dimension == "width" else local.y
    if abs(component) < 0.999:
        raise ValueError("Click a %s side, not an end face or the other section side." % dimension)
    return 1 if component > 0 else -1


class SidePicker:
    def __init__(self, objects, dimension, onPick, onMessage):
        self.objects = {obj.Name: obj for obj in objects}
        self.dimension = dimension
        self.onPick = onPick
        self.onMessage = onMessage
        self.view = FreeCADGui.activeDocument().activeView()
        self.callbacks = []
        self.marker = None
        self.hoverPosition = None
        self.hoverPending = False

    def start(self):
        for event, callback in ((coin.SoMouseButtonEvent, self.click),
                                (coin.SoLocation2Event, self.move),
                                (coin.SoKeyboardEvent, self.key)):
            event_type = event.getClassTypeId()
            self.callbacks.append((event_type, self.view.addEventCallbackPivy(event_type, callback)))

    def stop(self):
        for event_type, callback in self.callbacks:
            self.view.removeEventCallbackPivy(event_type, callback)
        self.callbacks = []
        self.clearMarker()

    def clearMarker(self):
        if self.marker is not None:
            self.view.getSceneGraph().removeChild(self.marker)
            self.marker = None

    def hit(self, position):
        info = self.view.getObjectInfo(tuple(position))
        if not info or info.get("Object") not in self.objects:
            raise ValueError("Click a side face of one of the selected beams.")
        obj = self.objects[info["Object"]]
        component = info.get("Component", "")
        if not component.startswith("Face") or not component[4:].isdigit():
            raise ValueError("Click a side face of one of the selected beams.")
        index = int(component[4:]) - 1
        if not 0 <= index < len(obj.Shape.Faces):
            raise ValueError("The picked face is no longer available. Pick the side again.")
        face = obj.Shape.Faces[index]
        return obj, face, faceSide(obj, face, self.dimension)

    def move(self, event_cb):
        if not self.callbacks:
            return
        self.hoverPosition = tuple(event_cb.getEvent().getPosition().getValue())
        if not self.hoverPending:
            self.hoverPending = True
            # Do not change the scene graph during Coin event traversal.
            QtCore.QTimer.singleShot(0, self.updateMarker)

    def updateMarker(self):
        self.hoverPending = False
        if not self.callbacks:
            return
        self.clearMarker()
        try:
            obj, face, _ = self.hit(self.hoverPosition)
        except ValueError:
            return
        points, triangles = face.tessellate(0.5)
        transform = obj.getGlobalPlacement().multiply(obj.Placement.inverse())
        coordinates = coin.SoCoordinate3()
        coordinates.point.setValues(0, len(points),
                                    [tuple(transform.multVec(point)) for point in points])
        indices = coin.SoIndexedFaceSet()
        indices.coordIndex.setValues(0, len(triangles) * 4,
                                     [value for triangle in triangles for value in (*triangle, -1)])
        material = coin.SoMaterial()
        material.diffuseColor = (1, 0.55, 0)
        material.transparency = 0.35
        pick_style = coin.SoPickStyle()
        pick_style.style = coin.SoPickStyle.UNPICKABLE
        self.marker = coin.SoAnnotation()
        for node in (pick_style, material, coordinates, indices):
            self.marker.addChild(node)
        self.view.getSceneGraph().addChild(self.marker)

    def click(self, event_cb):
        if not self.callbacks:
            return
        event = event_cb.getEvent()
        if event.getButton() != 1 or event.getState() != coin.SoMouseButtonEvent.DOWN:
            return
        try:
            _, _, side = self.hit(event.getPosition().getValue())
        except ValueError as error:
            self.onMessage(str(error))
            return
        event_cb.setHandled()
        QtCore.QTimer.singleShot(0, lambda: self.finish(side))

    def finish(self, side):
        if not self.callbacks:
            return
        self.stop()
        self.onPick(side)

    def key(self, event_cb):
        event = event_cb.getEvent()
        if event.getState() == coin.SoKeyboardEvent.DOWN and event.getKey() == 65307:
            event_cb.setHandled()
            QtCore.QTimer.singleShot(0, self.stop)


class BeamEditPanel:
    def __init__(self, objects):
        self.session = EditSession(objects)
        self.sides = {}
        self.picker = None
        self.form = QtGui.QWidget()
        self.form.setWindowTitle("Edit Wood Frame beams")
        layout = QtGui.QVBoxLayout(self.form)
        intro = QtGui.QLabel(
            "%s beam(s). Only edited values are applied, with OK.\n"
            "Without a chosen face, section changes are symmetric about the current axis.\n"
            "Side choices follow local axes. Length keeps the start fixed." % len(objects))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.fields = {}
        self.initialValues = {}
        self.mixed = set()
        self.edited = set()
        self.sideButtons = {}
        self.stack = QtGui.QStackedWidget()
        layout.addWidget(self.stack)
        self.menuPage = QtGui.QWidget()
        menuLayout = QtGui.QVBoxLayout(self.menuPage)
        menuLayout.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(self.menuPage)
        self.pages = {}
        self.geometryRows = {}
        forms = {}
        for key, title in (("Geometry", "Dimensions"), ("WFName", "Name"),
                           ("Material", "Material"), ("WFGroup", "Group"),
                           ("SubGroup", "Subgroup"), ("Attributes", "Attributes")):
            page = QtGui.QWidget()
            pageLayout = QtGui.QVBoxLayout(page)
            pageLayout.setContentsMargins(0, 0, 0, 0)
            pageLayout.addWidget(QtGui.QLabel(title))
            if key == "Attributes":
                tabs = QtGui.QTabWidget()
                pageLayout.addWidget(tabs)
                for section in ("General", "Lists", "User fields"):
                    tab = QtGui.QWidget()
                    forms[section] = QtGui.QFormLayout(tab)
                    tabs.addTab(tab, section)
            else:
                forms[key] = QtGui.QFormLayout()
                pageLayout.addLayout(forms[key])
            pageLayout.addStretch()
            self.pages[key] = page
            self.stack.addWidget(page)
        self.actionButtons = {}
        for key, title in (("WFName", "Name"), ("Material", "Material"),
                           ("WFGroup", "Group"), ("SubGroup", "Subgroup"),
                           ("Attributes", "Attributes..."), ("width", "Width"),
                           ("height", "Height"), ("length", "Length"), ("section", "Section")):
            button = QtGui.QPushButton(title)
            button.setStyleSheet("text-align: left; padding: 6px;")
            button.clicked.connect(lambda checked=False, action=key: self.showAction(action))
            menuLayout.addWidget(button)
            self.actionButtons[key] = button
        menuLayout.addStretch()
        dimensions = {
            "width": [state.bounds[1] - state.bounds[0] for state in self.session.states],
            "height": [state.bounds[3] - state.bounds[2] for state in self.session.states],
            "length": [state.length for state in self.session.states],
        }
        labels = (("width", "Width"), ("height", "Height"), ("length", "Length"),
                  ("WFName", "Name"), ("Type", "Type"), ("Material", "Material"),
                  ("WoodClass", "Wood class"), ("WFGroup", "Group"), ("SubGroup", "Subgroup"),
                  ("ProdNumber", "Production list no."), ("OrderNumber", "Order list no."),
                  ("AssemblyNumber", "Assembly list no."))
        labels += tuple((name, name) for name in USER_ATTRIBUTES)
        for key, label in labels:
            if key in dimensions:
                values = dimensions[key]
                field = QtGui.QDoubleSpinBox()
                field.setRange(0.01, 1e9)
                field.setDecimals(2)
                field.setSuffix(" mm")
                field.setValue(values[0])
                field.valueChanged.connect(lambda value, name=key: self.fieldEdited(name))
                field.lineEdit().textEdited.connect(lambda text, name=key: self.fieldEdited(name))
                section = "Geometry"
            elif key == "Material":
                values = [state.material.Name if state.material else ""
                          for state in self.session.states]
                field = QtGui.QComboBox()
                if not all(value == values[0] for value in values):
                    field.addItem("(mixed)", None)
                field.addItem("None", "")
                for material in self.session.doc.Objects:
                    if (material.isDerivedFrom("App::MaterialObject")
                            or Draft.getType(material) == "MultiMaterial"):
                        field.addItem("%s (%s)" % (material.Label, material.Name), material.Name)
                if all(value == values[0] for value in values):
                    field.setCurrentIndex(field.findData(values[0]))
                field.setToolTip("Arch materials defined in this document; wood class is separate.")
                field.currentIndexChanged.connect(lambda index, name=key: self.fieldEdited(name))
                section = "Material"
            else:
                values = [state.attributes[key] or "" for state in self.session.states]
                field = QtGui.QLineEdit(values[0] if all(v == values[0] for v in values) else "")
                field.textEdited.connect(lambda text, name=key: self.fieldEdited(name))
                section = ("Lists" if key in LIST_ATTRIBUTES else
                           "User fields" if key in USER_ATTRIBUTES else
                           key if key in ("WFName", "WFGroup", "SubGroup") else "General")
            if not all(value == values[0] for value in values):
                self.mixed.add(key)
                label += " (mixed)"
                if isinstance(field, QtGui.QLineEdit):
                    field.setPlaceholderText("(mixed)")
            self.fields[key] = field
            self.initialValues[key] = self.fieldValue(field)
            cell = field
            if key in ("width", "height"):
                cell = QtGui.QWidget()
                row = QtGui.QHBoxLayout(cell)
                row.setContentsMargins(0, 0, 0, 0)
                row.addWidget(field)
                button = QtGui.QToolButton()
                button.setText("Both sides")
                button.setPopupMode(QtGui.QToolButton.InstantPopup)
                menu = QtGui.QMenu(button)
                symmetric = menu.addAction("Both sides about the axis")
                symmetric.triggered.connect(lambda checked=False, axis=key: self.sidePicked(axis, 0))
                choose = menu.addAction("Choose moved side in 3D")
                choose.triggered.connect(lambda checked=False, axis=key: self.pickSide(axis))
                button.setMenu(menu)
                self.sideButtons[key] = button
                row.addWidget(button)
            caption = QtGui.QLabel(label)
            forms[section].addRow(caption, cell)
            if key in dimensions:
                self.geometryRows[key] = (caption, cell)
        self.backButton = QtGui.QPushButton("Back")
        self.backButton.clicked.connect(self.showMenu)
        self.backButton.hide()
        layout.addWidget(self.backButton)
        self.message = QtGui.QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

    def showAction(self, action):
        self.stopPicker()
        if action in ("width", "height", "length", "section"):
            visible = ("width", "height") if action == "section" else (action,)
            for key, widgets in self.geometryRows.items():
                for widget in widgets:
                    widget.setVisible(key in visible)
            page = "Geometry"
            focus = self.fields[visible[0]]
        else:
            page = action
            focus = self.fields.get(action)
        self.stack.setCurrentWidget(self.pages[page])
        self.backButton.show()
        if focus is not None:
            focus.setFocus()

    def showMenu(self):
        self.stopPicker()
        self.stack.setCurrentWidget(self.menuPage)
        self.backButton.hide()

    @staticmethod
    def fieldValue(field):
        if isinstance(field, QtGui.QComboBox):
            return field.currentData()
        return field.value() if isinstance(field, QtGui.QDoubleSpinBox) else field.text()

    def fieldEdited(self, key):
        self.edited.add(key)
        self.validate()

    def changes(self):
        changes = {}
        for key, field in self.fields.items():
            value = self.fieldValue(field)
            if value == self.initialValues[key] and not (key in self.mixed and key in self.edited):
                continue
            if key == "Material":
                if value is None:
                    continue
                material = self.session.doc.getObject(value) if value else None
                if value and material is None:
                    raise ValueError("The chosen material no longer exists in this document.")
                value = material
            changes[key] = value
        return changes

    def validate(self, *args):
        try:
            self.session.validate(self.changes(), self.sides)
        except (ValueError, RuntimeError) as error:
            self.message.setText(str(error))
            return False
        self.message.clear()
        return True

    def pickSide(self, dimension):
        self.stopPicker()
        self.message.setText("Click the moved %s side on a selected beam. Rotate the view if needed." %
                             dimension)
        self.picker = SidePicker([state.obj for state in self.session.states], dimension,
                                 lambda side: self.sidePicked(dimension, side), self.message.setText)
        self.picker.start()

    def sidePicked(self, dimension, side):
        self.stopPicker()
        self.sides[dimension] = side
        text = ("Moved: %s%s" % ("+" if side > 0 else "-", "X" if dimension == "width" else "Y")
                if side else "Both sides")
        self.sideButtons[dimension].setText(text)
        self.validate()

    def stopPicker(self):
        if self.picker is not None:
            self.picker.stop()
            self.picker = None

    def close(self):
        self.stopPicker()
        FreeCADGui.Control.closeDialog()

    def accept(self):
        self.stopPicker()
        try:
            changes = self.changes()
            if changes:
                self.session.commit(changes, self.sides)
            else:
                self.session.cancel()
        except (ValueError, RuntimeError) as error:
            self.message.setText(str(error))
            FreeCAD.Console.PrintError("Wood Frame beam edit: %s\n" % error)
            return False
        self.close()
        return True

    def reject(self):
        self.stopPicker()
        self.session.cancel()
        self.close()
        return True


def openEditor(reference=None):
    if FreeCADGui.Control.activeDialog():
        FreeCAD.Console.PrintWarning("Close the current task before editing Wood Frame beams.\n")
        return False
    objects = FreeCADGui.Selection.getSelection()
    if reference is not None and reference not in objects:
        objects = [reference]
    try:
        panel = BeamEditPanel(objects)
    except (ValueError, RuntimeError) as error:
        FreeCAD.Console.PrintError("Wood Frame beam edit: %s\n" % error)
        return False
    FreeCADGui.Control.showDialog(panel)
    return True


class ViewProviderBeam(ArchStructure._ViewProviderStructure):
    def doubleClicked(self, vobj):
        openEditor(vobj.Object)
        return True


def install(obj):
    if not isBeam(obj) or not obj.ViewObject:
        return
    view = obj.ViewObject
    if type(view.Proxy) is not ArchStructure._ViewProviderStructure:
        return
    color, diffuse = view.ShapeColor, view.DiffuseColor
    ViewProviderBeam(view)
    view.ShapeColor = color
    view.DiffuseColor = diffuse


def installDocument(doc):
    for obj in doc.Objects:
        install(obj)


class BeamObserver:
    def __init__(self):
        self.pending = set()

    def slotFinishRestoreDocument(self, doc):
        installDocument(doc)

    def slotChangedObject(self, obj, prop):
        if prop not in ("Tag", "WFName", "Base", "IfcType") or obj.Document.Restoring:
            return
        key = (obj.Document.Name, obj.Name)
        if key not in self.pending and isBeam(obj):
            self.pending.add(key)
            QtCore.QTimer.singleShot(0, lambda: self.flush(key))

    def flush(self, key):
        self.pending.discard(key)
        doc = FreeCAD.listDocuments().get(key[0])
        obj = doc.getObject(key[1]) if doc else None
        if obj is not None:
            install(obj)


class EditBeamsCommand:
    def GetResources(self):
        return {"Pixmap": os.path.join(os.path.dirname(__file__), "Resources", "icons", "WF_Beam.svg"),
                "MenuText": "Edit beams",
                "ToolTip": "Edit the section and properties of selected Wood Frame beams"}

    def IsActive(self):
        objects = FreeCADGui.Selection.getSelection()
        return bool(objects) and all(isBeam(obj) for obj in objects)

    def Activated(self):
        openEditor()


observer = BeamObserver()
FreeCAD.addDocumentObserver(observer)
FreeCADGui.addCommand("WF_EditBeam", EditBeamsCommand())
