'''Working plane placement with a live red preview of the plane and its local axes.'''

import FreeCAD
import FreeCADGui
from FreeCAD import Base
from PySide import QtGui, QtCore
from pivy import coin

import WFUtils

PARAMS = "User parameter:BaseApp/Preferences/Mod/WoodFrame"
OPTIONS = (
    # key, label, default
    ("follow", "Suivre la rotation de la face (axe X le long de son arête la plus longue)", False),
    ("corner", "Origine au coin bas-gauche de la face (sinon au centre)", False),
    ("view", "Aligner la vue sur le plan", True),
)


def selectedFace():
    import Part
    for sel in FreeCADGui.Selection.getSelectionEx():
        for sub in sel.SubObjects:
            if isinstance(sub, Part.Face) and sub.Surface.isPlanar():
                return sub
    return None


def faceFrame(face, follow=False, corner=False):
    '''Return (origin, u, v, normal, extents) of the plane against the face.
    Without follow, v is the projection of the global Z axis: the plane keeps its "up" even if the face is tilted.'''
    import Part
    center = face.CenterOfMass
    n = face.normalAt(*face.Surface.parameter(center))
    n.normalize()
    u = None
    if follow:
        lines = [e for e in face.Edges if isinstance(e.Curve, Part.Line)]
        if lines:
            e = max(lines, key=lambda x: x.Length)
            u = e.Vertexes[-1].Point - e.Vertexes[0].Point
            u = u - n * u.dot(n)
            u.normalize()
            v = n.cross(u)
    if u is None:
        v = Base.Vector(0, 0, 1)
        if abs(n.dot(v)) > 0.999:
            v = Base.Vector(0, 1, 0)
        v = v - n * v.dot(n)
        v.normalize()
        u = v.cross(n)
    # Y' should point towards global Z (X' left to right); u x v = n is kept by flipping both
    key = v.z if abs(v.z) > 1e-6 else (u.x if abs(u.x) > 1e-6 else u.y)
    if key < 0:
        u, v = u * -1, v * -1
    rel = [p.Point - center for p in face.Vertexes]
    umin, umax = min(r.dot(u) for r in rel), max(r.dot(u) for r in rel)
    vmin, vmax = min(r.dot(v) for r in rel), max(r.dot(v) for r in rel)
    origin = center + u * umin + v * vmin if corner else center
    return origin, u, v, n, (center, umin, umax, vmin, vmax)


def referenceFrame(plane):
    '''Frame for a global plane through the origin, or the current working plane.'''
    if plane == "current":
        wp = WFUtils.currentPlane()
        origin, u, v, n = wp.position, wp.u, wp.v, wp.axis
    else:
        axes = {
            "z": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
            "y": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
            "x": ((0, 1, 0), (0, 0, 1), (1, 0, 0)),
        }
        origin = Base.Vector(0, 0, 0)
        u, v, n = (Base.Vector(*axis) for axis in axes[plane])
    return origin, u, v, n, (origin, -1000.0, 1000.0, -1000.0, 1000.0)


def applyPlane(origin, u, v, n, alignView):
    wp = WFUtils.currentPlane()
    wp.align_to_placement(Base.Placement(origin, Base.Rotation(u, v, n, "XYZ")))
    wp._update_old_plane()
    if alignView:
        WFUtils.alignView()
    FreeCADGui.Snapper.setGrid()
    WFUtils.hideGrid()


class PlanePreview:
    '''Transparent red rectangle showing where the working plane will be'''

    def __init__(self, view):
        self.graph = view.getSceneGraph()
        self.coords = coin.SoCoordinate3()
        material = coin.SoMaterial()
        material.diffuseColor = (1, 0, 0)
        material.transparency = 0.6
        light = coin.SoLightModel()
        light.model = coin.SoLightModel.BASE_COLOR
        face = coin.SoFaceSet()
        face.numVertices = 4
        self.root = coin.SoAnnotation()
        for node in (light, material, self.coords, face):
            self.root.addChild(node)
        self.axes = []
        for color, label in (((1, 0.1, 0.1), "X'"), ((0.1, 0.8, 0.1), "Y'")):
            sep = coin.SoSeparator()
            mat = coin.SoMaterial()
            mat.diffuseColor = color
            style = coin.SoDrawStyle()
            style.lineWidth = 3
            coords = coin.SoCoordinate3()
            line = coin.SoLineSet()
            line.numVertices = 2
            font = coin.SoFont()
            font.size = 16
            trans = coin.SoTranslation()
            text = coin.SoText2()
            text.string = label
            for node in (light, mat, style, coords, line, font, trans, text):
                sep.addChild(node)
            self.root.addChild(sep)
            self.axes.append((coords, trans))
        origin = coin.SoSeparator()
        originMaterial = coin.SoMaterial()
        originMaterial.diffuseColor = (1, 1, 1)
        originStyle = coin.SoDrawStyle()
        originStyle.pointSize = 9
        self.originCoords = coin.SoCoordinate3()
        point = coin.SoPointSet()
        point.numPoints = 1
        for node in (light, originMaterial, originStyle, self.originCoords, point):
            origin.addChild(node)
        self.root.addChild(origin)
        self.graph.addChild(self.root)

    def update(self, u, v, n, extents, origin=None):
        if origin is not None:
            p = origin + n * 1.5
            self.originCoords.point.set1Value(0, p.x, p.y, p.z)
            length = max(extents[2] - extents[1], extents[4] - extents[3]) / 4.0
            length = max(length, 100.0)
            for (coords, trans), d in zip(self.axes, (u, v)):
                a = origin + n * 1.0
                b = a + d * length
                coords.point.set1Value(0, a.x, a.y, a.z)
                coords.point.set1Value(1, b.x, b.y, b.z)
                trans.translation = (b.x, b.y, b.z)
        center, umin, umax, vmin, vmax = extents
        # small margin around the face and a tiny lift to avoid z-fighting
        m = 20.0
        pts = [(umin - m, vmin - m), (umax + m, vmin - m), (umax + m, vmax + m), (umin - m, vmax + m)]
        for i, (a, b) in enumerate(pts):
            p = center + u * a + v * b + n * 0.5
            self.coords.point.set1Value(i, p.x, p.y, p.z)

    def remove(self):
        self.graph.removeChild(self.root)


class PlaneDialog(QtGui.QDialog):
    '''Placement options with a live preview of the plane and local axes.'''

    def __init__(self, face, view):
        super().__init__(FreeCADGui.getMainWindow())
        self.setWindowTitle("Plan de travail")
        self.face = face
        self.params = FreeCAD.ParamGet(PARAMS)
        self.preview = PlanePreview(view)
        layout = QtGui.QVBoxLayout(self)
        if face is None:
            layout.addWidget(QtGui.QLabel("Choisir un plan de travail :"))
            self.plane = QtGui.QComboBox()
            for label, key in (("Perpendiculaire à Z (plan XY)", "z"),
                               ("Perpendiculaire à Y (plan XZ)", "y"),
                               ("Perpendiculaire à X (plan YZ)", "x"),
                               ("Conserver le plan de travail actuel", "current")):
                self.plane.addItem(label, key)
            self.plane.currentIndexChanged.connect(self.refresh)
            layout.addWidget(self.plane)
            layout.addWidget(QtGui.QLabel("Les plans XY, XZ et YZ passent par l'origine globale."))
        else:
            layout.addWidget(QtGui.QLabel("Placement du plan de travail sur la face sélectionnée :"))
        self.boxes = {}
        for key, label, default in OPTIONS:
            if face is None and key != "view":
                continue
            box = QtGui.QCheckBox(label)
            box.setChecked(self.params.GetBool("Plane_" + key, default))
            box.toggled.connect(self.refresh)
            layout.addWidget(box)
            self.boxes[key] = box
        buttons = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def options(self):
        return {key: box.isChecked() for key, box in self.boxes.items()}

    def frame(self):
        if self.face is None:
            return referenceFrame(self.plane.itemData(self.plane.currentIndex()))
        options = self.options()
        return faceFrame(self.face, options["follow"], options["corner"])

    def refresh(self, *args):
        origin, u, v, n, extents = self.frame()
        self.preview.update(u, v, n, extents, origin)

    def done(self, result):
        self.preview.remove()
        super().done(result)


def alignToSelectedFace(defaultPlane="z"):
    '''Ask how to place the working plane; return False if the user cancelled.'''
    face = selectedFace()
    view = FreeCADGui.ActiveDocument.ActiveView
    dlg = PlaneDialog(face, view)
    if face is None and defaultPlane != "z":
        dlg.plane.setCurrentIndex(dlg.plane.findData(defaultPlane))
    # keep the 3D view usable behind the dialog
    dlg.setWindowModality(QtCore.Qt.NonModal)
    dlg.show()
    loop = QtCore.QEventLoop()
    dlg.finished.connect(loop.quit)
    loop.exec_()
    if dlg.result() != QtGui.QDialog.Accepted:
        return False
    options = dlg.options()
    for key, value in options.items():
        dlg.params.SetBool("Plane_" + key, value)
    origin, u, v, n, _ = dlg.frame()
    applyPlane(origin, u, v, n, options["view"])
    if face is not None:
        FreeCADGui.Selection.clearSelection()
    return True
