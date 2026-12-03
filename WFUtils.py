# -*- coding: utf-8 -*-
# FreeCAD init script of the Wood Frame module
# (c) 2019 Jerome Laverroux

# ***************************************************************************
# *   (c) Jerome Laverroux (jerome.laverroux@free.fr) 2019                  *
# *                                                                         *
# *   This file is part of the FreeCAD CAx development system.              *
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful,            *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Lesser General Public License for more details.                   *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with FreeCAD; if not, write to the Free Software        *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# *   Jerome Laverroux 2019                                                 *
# ***************************************************************************/

__title__ = "FreeCAD Wood Frame API"
__author__ = "Jerome Laverroux"
__url__ = "http://www.freecadweb.org"

import FreeCAD
import Draft
from FreeCAD import Base
import os
from math import *


if FreeCAD.GuiUp:
    import FreeCADGui,DraftVecUtils
    from PySide import QtCore, QtGui
    ##import Draft.draftguitools.gui_trackers as Trackers


__dir__ = os.path.dirname(__file__)

def QT_TRANSLATE_NOOP(ctx,txt): return txt # dummy function for the QT translator

def currentPlane():
    '''Real Draft working plane of the active 3D view; it also refreshes the legacy FreeCAD.DraftWorkingPlane
    that the Snapper and the module still read'''
    import WorkingPlane
    return WorkingPlane.get_working_plane(update=False)

def alignWorkingPlaneToSelectedFace():
    '''If a planar face is selected, align the working plane and the view on it.
    Return True when the working plane has been moved'''
    import Part
    for sel in FreeCADGui.Selection.getSelectionEx():
        for sub in sel.SubObjects:
            if isinstance(sub, Part.Face) and sub.Surface.isPlanar():
                # the Snapper uses the real working plane, not the legacy copy
                wp = currentPlane()
                wp.align_to_face(sub)
                wp._update_old_plane()
                alignView()
                FreeCADGui.Snapper.setGrid()
                FreeCADGui.Selection.clearSelection()
                return True
    return False

def hideGrid():
    '''Hide the Draft grid while drawing'''
    try:
        FreeCADGui.Snapper.setGrid()
        FreeCADGui.Snapper.grid.off()
    except Exception:
        pass

def alignView():
    #function to align view to the current WorkingPlane
    c = FreeCADGui.ActiveDocument.ActiveView.getCameraNode()
    currentPlane()
    r = FreeCAD.DraftWorkingPlane.getRotation().Rotation.Q
    c.orientation.setValue(r)

class ViewLock(QtCore.QObject if FreeCAD.GuiUp else object):
    '''Pseudo 2D mode: orthographic camera facing the working plane, 3D rotation is cancelled
    while the lock is active. Pan and zoom still work.'''

    def __init__(self):
        super().__init__()
        self.view = None
        self.previousCamera = None
        self.active = False
        self.keys = {}
        self.locked = True
        self.keyEnabled = lambda key: True
    def start(self):
        if self.active or not FreeCADGui.ActiveDocument:
            return
        self.view = FreeCADGui.ActiveDocument.ActiveView
        self.previousCamera = self.view.getCameraType()
        if self.previousCamera != "Orthographic":
            self.view.setCameraType("Orthographic")
        alignView()
        hideGrid()
        self.orientation = tuple(FreeCAD.DraftWorkingPlane.getRotation().Rotation.Q)
        self.active = True
        QtGui.QApplication.instance().installEventFilter(self)

    def stop(self):
        if not self.active:
            return
        self.active = False
        QtGui.QApplication.instance().removeEventFilter(self)
        try:
            if self.previousCamera and self.previousCamera != "Orthographic":
                self.view.setCameraType(self.previousCamera)
        except Exception:
            pass

    def eventFilter(self, obj, event):
        if not self.active:
            return False
        kind = event.type()
        if kind in (QtCore.QEvent.MouseMove, QtCore.QEvent.MouseButtonRelease):
            # let the navigation run, then put the camera back
            QtCore.QTimer.singleShot(0, self.restore)
        elif kind in (QtCore.QEvent.ShortcutOverride, QtCore.QEvent.KeyPress) and self.keys:
            # a modal dialog (e.g. the length input) keeps its own keys
            if QtGui.QApplication.activeModalWidget() is not None:
                return False
            text = event.text().lower()
            action = self.keys.get(text) if event.modifiers() == QtCore.Qt.NoModifier else None
            if action and self.keyEnabled(text):
                # claim the key before any FreeCAD/Draft shortcut or focused field gets it
                if kind == QtCore.QEvent.ShortcutOverride:
                    event.accept()
                elif not event.isAutoRepeat():
                    QtCore.QTimer.singleShot(0, action)
                    return True
                else:
                    return True
        return False

    def restore(self):
        if not self.active or not self.locked:
            return
        cam = self.view.getCameraNode()
        current = cam.orientation.getValue().getValue()
        if abs(sum(a * b for a, b in zip(current, self.orientation))) < 0.999999:
            cam.orientation.setValue(self.orientation)


class EdgePicker:
    '''Edges have priority over faces while drawing: the edge close to the cursor
    (in pixels) is highlighted and the point snaps on it, with priority to its
    endpoints and midpoint.'''

    tolerance = 12  # pixels
    maxPoints = 20000
    planeTolerance = 5  # mm, depth tolerance around the working plane

    def __init__(self):
        self.edges = []
        self.highlighted = None
        self.marker = None
        self.markerGraph = None

    def build(self):
        self.edges = []
        self.clear()
        doc = FreeCAD.ActiveDocument
        if not doc:
            return
        total = 0
        for obj in doc.Objects:
            if not hasattr(obj, "Shape") or obj.Shape.isNull() or not obj.Visibility:
                continue
            if obj.isDerivedFrom("App::Line") or obj.isDerivedFrom("App::Plane"):
                continue
            for i, edge in enumerate(obj.Shape.Edges):
                try:
                    pts = edge.discretize(Number=24) if edge.Length > 1e-6 else []
                except Exception:
                    continue
                if len(pts) < 2:
                    continue
                total += len(pts)
                if total > self.maxPoints:
                    return
                # global placement is already included in obj.Shape
                special = [edge.Vertexes[0].Point, edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2),
                           edge.Vertexes[-1].Point]
                self.edges.append((obj, "Edge" + str(i + 1), pts, special))

    def clear(self):
        self.hideMarker()
        if self.highlighted:
            self.highlighted = None
            FreeCADGui.Selection.clearPreselection()

    def attach(self, view):
        '''Add the marker once to the scene graph (never from inside an event callback:
        changing the graph structure during event handling crashes Coin)'''
        from pivy import coin
        self.markerCoord = coin.SoCoordinate3()
        color = coin.SoBaseColor()
        color.rgb = (1, 0, 0)
        style = coin.SoDrawStyle()
        style.pointSize = 9
        light = coin.SoLightModel()
        light.model = coin.SoLightModel.BASE_COLOR
        annotation = coin.SoAnnotation()
        for node in (light, color, style, self.markerCoord, coin.SoPointSet()):
            annotation.addChild(node)
        self.marker = coin.SoSwitch()
        self.marker.whichChild = coin.SO_SWITCH_NONE
        self.marker.addChild(annotation)
        self.markerGraph = view.getSceneGraph()
        self.markerGraph.addChild(self.marker)

    def detach(self):
        '''Remove the marker from the scene graph, outside of any Coin event handling'''
        marker, graph = self.marker, self.markerGraph
        self.marker = None
        self.markerGraph = None
        if marker is not None:
            def remove():
                try:
                    graph.removeChild(marker)
                except Exception:
                    pass
            QtCore.QTimer.singleShot(0, remove)

    def showMarker(self, view, point):
        '''Small red square drawn over the scene on the snapped node'''
        from pivy import coin
        if self.marker is not None:
            self.markerCoord.point.setValue(point.x, point.y, point.z)
            self.marker.whichChild = coin.SO_SWITCH_ALL

    def hideMarker(self):
        from pivy import coin
        if self.marker is not None:
            self.marker.whichChild = coin.SO_SWITCH_NONE

    def pick(self, view, mousepos):
        '''Return a 3D point on the closest edge, or None'''
        mx, my = mousepos
        best = None
        bestd = self.tolerance * self.tolerance
        wp = getattr(FreeCAD, "DraftWorkingPlane", None)
        for obj, sub, pts, special in self.edges:
            # specials first: they have priority over the rest of the edge
            for kind, group in ((0, special), (1, pts)):
                for p in group:
                    x, y = view.getPointOnViewport(p)
                    d = (x - mx) ** 2 + (y - my) ** 2
                    if kind == 0:
                        d *= 0.25
                    if wp:
                        # prefer nodes lying on (or very near) the working plane in depth
                        depth = abs(wp.getLocalCoords(p).z)
                        d *= 0.5 if depth <= self.planeTolerance else 1 + min(depth, 2000) / 50.0
                    if d < bestd:
                        bestd = d
                        best = (obj, sub, p, kind == 0)
        if not best:
            self.clear()
            return None
        obj, sub, p, isNode = best
        if self.highlighted != (obj.Name, sub):
            self.highlighted = (obj.Name, sub)
            FreeCADGui.Selection.clearPreselection()
            FreeCADGui.Selection.setPreselection(obj, sub)
        if isNode:
            self.showMarker(view, p)
        else:
            self.hideMarker()
        return p


def askAxisPoint(origin, key, towards=None):
    '''Ask a signed length along the local "x" or "y" axis of the working plane and return
    the point at that distance from origin (None if cancelled). The default sign follows the cursor.'''
    from PySide import QtWidgets
    plane = FreeCAD.DraftWorkingPlane
    axis = plane.u if key == "x" else plane.v
    sign = 1
    if towards is not None and (towards - origin).dot(axis) < 0:
        sign = -1
    value, ok = QtWidgets.QInputDialog.getDouble(
        FreeCADGui.getMainWindow(), "Wood Frame", "Longueur suivant %s (mm, négatif = sens opposé)" % key.upper(),
        sign * 1000.0, -1e9, 1e9, 2)
    if not ok:
        return None
    return origin + axis * value


def setTimberView(span=10000):
    #Frame a span x span mm area (timber scale) and set the Draft grid to match:
    #100 mm spacing, 100 lines per side, so the grid covers ~10 m
    prefs = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")
    prefs.SetString("gridSpacing", "100 mm")
    prefs.SetInt("gridEvery", 10)
    prefs.SetInt("gridSize", 100)
    if hasattr(FreeCADGui, "Snapper"):
        FreeCADGui.Snapper.setGrid()

    view = FreeCADGui.ActiveDocument.ActiveView
    cam = view.getCameraNode()
    rot = FreeCAD.Rotation(*cam.orientation.getValue().getValue())
    direction = rot.multVec(FreeCAD.Vector(0, 0, -1))
    focal = FreeCAD.Vector(*cam.position.getValue().getValue()) + direction * cam.focalDistance.getValue()
    if hasattr(cam, "heightAngle"):
        #perspective: move the camera back so the focal plane spans `span`
        distance = (span / 2.0) / tan(cam.heightAngle.getValue() / 2.0)
        cam.focalDistance.setValue(distance)
        cam.position.setValue(tuple(focal - direction * distance))
    else:
        #orthographic: the camera height is the visible extent
        cam.height.setValue(span)

def getTagList():
    #function to retrieve tags in document
    taglist = []
    for obj in FreeCAD.ActiveDocument.Objects :
        if hasattr(obj,"Tag"):
            if not obj.Tag in taglist:
                taglist.append(str(obj.Tag))

    return taglist


def listFilter(items):
    #Function to list selection by tag
    doc = FreeCAD.ActiveDocument
    objs = doc.Objects
    objlist = []
    for item in items :
        if item == "Selection":
            for obj in FreeCADGui.Selection.getSelection() :
                objlist.append(obj)
        taglist = getTagList()
        for tag in taglist :
            if item == tag :
                for obj in objs:
                    if FreeCADGui.ActiveDocument.getObject(obj.Name).Visibility:
                        if hasattr(obj,"Proxy"):
                            if hasattr(obj.Proxy,"Type"):
                                if hasattr(obj,"Tag"):
                                    if obj.Tag == item :
                                        objlist.append(obj)

    s = []
    for i in objlist:
        if i not in s:
            s.append(i)
    return s





class WFCopy():
    """WFrameAttributes"""

    def GetResources(self):
        return {'Pixmap': __dir__ + '/Resources/icons/WFCopy.svg',
                'Accel': "6",
                'MenuText': "Copy Object",
                'ToolTip': "Copy Object"}

    def Activated(self):
        import WFDrawing
        self.objList = FreeCADGui.Selection.getSelection()
        self.tracker = None
        self.picker = WFDrawing.PointPicker(self.getBasePoint, onCancel=self.finish)
        self.picker.start()

    def getBasePoint(self, point):
        self.basePoint = point
        # the scene graph must not change while Coin dispatches the click, so go on afterwards
        QtCore.QTimer.singleShot(0, self.askVector)

    def askVector(self):
        import WFDrawing
        from draftguitools import gui_trackers
        self.tracker = gui_trackers.lineTracker()
        self.tracker.p1(self.basePoint)
        self.tracker.on()
        self.picker = WFDrawing.PointPicker(self.getPoint, onMove=self.update, onCancel=self.finish,
                                            last=self.basePoint)
        self.picker.start()

    def getPoint(self, point):
        # document changes are made after the Coin event dispatch
        QtCore.QTimer.singleShot(0, lambda: self.copy(point))

    def copy(self, point):
        copySelection(base=self.basePoint, end=point, objlist=self.objList)
        self.finish()

    def update(self, point):
        self.tracker.p2(point)

    def finish(self):
        if self.tracker:
            tracker, self.tracker = self.tracker, None
            QtCore.QTimer.singleShot(0, tracker.finalize)


    def IsActive(self):
        """Here you can define if the command must be active or not (greyed) if certain conditions
        are met or not. This function is optional."""
        if FreeCADGui.ActiveDocument:
            return len(FreeCADGui.Selection.getSelection()) > 0
        else:
            return False






def copySelection(base=FreeCAD.Vector(0, 0, 0), end=FreeCAD.Vector(0, 0, 0), objlist=None, number=1):
    '''
    Function to copy objects

    :param base: base point of displacement vector
    :param end:  end point of displacement vector
    :param objlist: List of objects
    :param number: Number of copies
    '''
    vec = Base.Vector(0, 0, 0)
    vec.x = end.x - base.x
    vec.y = end.y - base.y
    vec.z = end.z - base.z

    if objlist:
        print ("launch copies")
        for i in range(0, number):
           objlist = Draft.move(objlist, vec, copy=True)
        FreeCAD.ActiveDocument.recompute()


FreeCADGui.addCommand('WF_Copy', WFCopy())




def offset(height,width,orientation=0,position=5):
    '''
    This function return an offset point calculated with height width and orientation
    :param height: part's height
    :param width: part's width
    :param orientation: orientation between 0 to 2
    :param position: from 1 to 9 equal numpad positions
    :return: Base.Vector of the offset
    '''
    out=Base.Vector(0,0,0)

    #TODO dashed and dashdot line style doesn't work properly

    if position == 1:
        if orientation == 2:
            out=Base.Vector(-width / 2, -height / 2, 0)
        else:
            out=Base.Vector(0, -height / 2, -width / 2)
        #self.beam.setSolid()

    elif position == 2:
        if orientation == 2:
            out=Base.Vector(0, -height / 2, 0)
            #self.beam.setSolid()
        else:
            out=Base.Vector(0, -height / 2, 0)
            #self.beam.setDashDot()

    elif position == 3:
        if orientation == 2:
            out=Base.Vector(width / 2, -height / 2, 0)
            #self.beam.setSolid()
        else:
            out=Base.Vector(0, -height / 2, width / 2)
            #self.beam.setDashed()

    elif position == 4:
        if orientation == 2:
            out=Base.Vector(-width / 2, 0, 0)
            #self.beam.setSolid()
        else:
            out=Base.Vector(0, 0, -width / 2)
            #self.beam.setSolid()

    elif position == 5:
        if orientation == 2:
            out=Base.Vector(0, 0, 0)
            #self.beam.setSolid()
        else:
            out=Base.Vector(0, 0, 0)
            #self.beam.setDashDot()

    elif position == 6:
        if orientation == 2:
            out=Base.Vector(width / 2, 0, 0)
            #self.beam.setSolid()
        else:
            out=Base.Vector(0, 0, width / 2)
            #self.beam.setDashed()

    elif position == 7:
        if orientation == 2:
            out=Base.Vector(-width / 2, height / 2, 0)
            #self.beam.setSolid()
        else:
            out=Base.Vector(0, height / 2, -width / 2)
            #self.beam.setSolid()

    elif position == 8:
        if orientation == 2:
            out=Base.Vector(0, height / 2, 0)
            #self.beam.setSolid()
        else:
            out=Base.Vector(0, height / 2, 0)
            #self.beam.setDashDot()

    elif position == 9:
        if orientation == 2:
            out=Base.Vector(width / 2, height / 2, 0)
        else:
            out=Base.Vector(0, height / 2, width / 2)
            #self.beam.setDashed()
    return out




def setRotations(structure=None,points=[Base.Vector(0,0,0),Base.Vector(0,0,0)],wplan=None):
    '''Rotate structure by the given two points on the current workingplane wplan'''
    import DraftVecUtils,Draft

    vecAngle = FreeCAD.Vector(0, 0, 0)
    vecAngle[0] = points[1][0] - points[0][0]
    vecAngle[1] = points[1][1] - points[0][1]
    vecAngle[2] = points[1][2] - points[0][2]

    # along workingplane normal
    angle = DraftVecUtils.angle(wplan.u, vecAngle, wplan.axis)
    angle = degrees(angle)

    # rotate in the current working plane
    Draft.rotate(structure, angle, center=points[0], axis=wplan.getNormal(), copy=False)

    return structure

def toNormalizedVector(vec,lg):
    return FreeCAD.Vector(vec[0] / lg,vec[1] /lg,vec[2]/lg)

def normalizedToVector(vec,lg):
    return FreeCAD.Vector(vec[0] * lg, vec[1] * lg, vec[2] * lg)




