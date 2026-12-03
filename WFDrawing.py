'''Shared two-point drawing behaviour of the Beam and Panel tools: working plane on the selected face,
pseudo 2D view lock, edge/node picking, X/Y length input and chaining with Enter.'''

import math
import FreeCAD
import FreeCADGui
from FreeCAD import Base
from pivy import coin
from PySide import QtCore, QtGui
import WFUtils


def prepare(defaultPlane="z"):
    '''Common start of a drawing command'''
    if not any(o.isDerivedFrom("Part::Feature") for o in FreeCAD.ActiveDocument.Objects):
        WFUtils.setTimberView()
    FreeCADGui.Snapper.show()
    import WFPlane
    ok = WFPlane.alignToSelectedFace(defaultPlane)
    WFUtils.hideGrid()
    return ok


class PointPicker:
    '''Pick one point with the same node/edge snapping as the drawing tools, but without the 2D view lock.
    Escape cancels (onPoint is not called, onCancel is).'''

    escapeKey = 65307  # SoKeyboardEvent::ESCAPE

    def __init__(self, onPoint, onMove=None, onCancel=None, last=None):
        self.onPoint = onPoint
        self.onMove = onMove
        self.onCancel = onCancel
        self.last = last
        self.pt = None
        self.callbacks = []

    def start(self):
        self.view = FreeCADGui.ActiveDocument.ActiveView
        self.edgePicker = WFUtils.EdgePicker()
        self.edgePicker.build()
        self.edgePicker.attach(self.view)
        FreeCADGui.Snapper.show()
        for event, function in ((coin.SoMouseButtonEvent, self.click), (coin.SoLocation2Event, self.move),
                                (coin.SoKeyboardEvent, self.key)):
            self.callbacks.append((event.getClassTypeId(),
                                   self.view.addEventCallbackPivy(event.getClassTypeId(), function)))

    def stop(self):
        for eventType, callback in self.callbacks:
            self.view.removeEventCallbackPivy(eventType, callback)
        self.callbacks = []
        self.edgePicker.clear()
        self.edgePicker.detach()
        FreeCADGui.Snapper.off()

    def move(self, event_cb):
        event = event_cb.getEvent()
        mousepos = event.getPosition()
        self.pt = FreeCADGui.Snapper.snap(mousepos, lastpoint=self.last, active=event.wasCtrlDown(),
                                          constrain=event.wasShiftDown())
        edgePt = self.edgePicker.pick(self.view, mousepos.getValue())
        if edgePt is not None:
            self.pt = edgePt
        if self.onMove:
            self.onMove(self.pt)

    def click(self, event_cb):
        event = event_cb.getEvent()
        if event.getButton() == 1 and event.getState() == coin.SoMouseButtonEvent.DOWN and self.pt is not None:
            self.stop()
            self.onPoint(self.pt)

    def key(self, event_cb):
        event = event_cb.getEvent()
        if event.getState() == coin.SoKeyboardEvent.DOWN and event.getKey() == self.escapeKey:
            self.stop()
            if self.onCancel:
                self.onCancel()


class TwoPointDrawing:
    '''Mixin for the task panels. The host class must provide: coords (CoordinatesWidget),
    inspoint (InsertionPointWidget), offset(), redraw(), next(), and may define onEndPoint().'''

    enterkeyCode = 65293  # no access to the C++ enum SoKeyboardEvent::Key::ENTER
    returnKeyCode = 65421  # same for RETURN

    def startDrawing(self):
        self.points = []
        self.vecInLocalCoords = Base.Vector(0, 0, 0)
        self.pt = None
        self.rawPoint = None
        self.lastpoint = None
        self.axis = None
        self.axisPreviousFocus = None
        self.coords.axisLength.returnPressed.connect(self.enterAxisLength)
        self.curview = FreeCADGui.activeDocument().activeView()
        self.callbackKeys = None
        self.callbackClick = self.curview.addEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(),
                                                               self.mouseClick)
        self.callbackMove = self.curview.addEventCallbackPivy(coin.SoLocation2Event.getClassTypeId(), self.mouseMove)
        # pseudo 2D mode; X / Y constrain the local axis once the first point is set,
        # Escape stops the drawing loop at any time
        self.viewLock = WFUtils.ViewLock()
        self.viewLock.keys = {"x": lambda: self.selectAxis("x"), "y": lambda: self.selectAxis("y"),
                              "\x1b": self.reject}
        self.viewLock.keyEnabled = lambda key: key == "\x1b" or len(self.points) == 1
        self.viewLock.start()
        self.edgePicker = WFUtils.EdgePicker()
        self.edgePicker.build()
        self.edgePicker.attach(self.curview)

    def restartDrawing(self):
        '''Back to the first point, keeping the same settings (Enter key)'''
        self.points = []
        self.vecInLocalCoords = Base.Vector(0, 0, 0)
        self.pt = None
        self.rawPoint = None
        self.lastpoint = None
        self.resetAxis()
        self.closeEvents()
        FreeCADGui.Snapper.unconstrain()
        self.callbackKeys = None
        self.edgePicker.build()
        self.viewLock.locked = True
        self.callbackClick = self.curview.addEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(),
                                                               self.mouseClick)
        self.callbackMove = self.curview.addEventCallbackPivy(coin.SoLocation2Event.getClassTypeId(), self.mouseMove)
        FreeCADGui.Snapper.show()

    def stopDrawing(self):
        self.resetAxis()
        self.closeEvents()
        self.viewLock.stop()
        self.edgePicker.clear()
        self.edgePicker.detach()
        FreeCADGui.Snapper.unconstrain()
        WFUtils.hideGrid()
        QtCore.QTimer.singleShot(0, WFUtils.hideGrid)

    def closeEvents(self):
        if self.callbackClick:
            self.curview.removeEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(), self.callbackClick)
        if self.callbackMove:
            self.curview.removeEventCallbackPivy(coin.SoLocation2Event.getClassTypeId(), self.callbackMove)
        if self.callbackKeys:
            self.curview.removeEventCallbackPivy(coin.SoKeyboardEvent.getClassTypeId(), self.callbackKeys)
        self.callbackClick = None
        self.callbackMove = None

    def resetAxis(self):
        restoreFocus = QtGui.QApplication.focusWidget() is self.coords.axisLength
        previousFocus = self.axisPreviousFocus
        self.axis = None
        self.axisPreviousFocus = None
        self.coords.axisLength.clear()
        self.coords.axisLength.hide()
        self.coords.axisLabel.hide()
        if restoreFocus and previousFocus is not None:
            previousFocus.setFocus()

    def selectAxis(self, key):
        if len(self.points) != 1:
            return
        if self.axis is None:
            self.axisPreviousFocus = QtGui.QApplication.focusWidget()
        self.axis = key
        self.coords.axisLabel.setText("Local axis %s" % key.upper())
        self.coords.axisLabel.show()
        self.coords.axisLength.clear()
        self.coords.axisLength.show()
        self.coords.axisLength.setFocus()
        if self.rawPoint is not None:
            self.pt = self.axisPoint(self.rawPoint)
            self.displayPoint()

    def axisPoint(self, point):
        plane = FreeCAD.DraftWorkingPlane
        direction = plane.u if self.axis == "x" else plane.v
        origin = self.points[0]
        return origin + direction * (point - origin).dot(direction)

    def enterAxisLength(self):
        if self.axis is None or len(self.points) != 1:
            return
        text = self.coords.axisLength.text().strip()
        try:
            length = float(text.replace(",", "."))
        except ValueError:
            self.coords.axisLabel.setText("Axis %s: enter a signed distance in mm" % self.axis.upper())
            self.coords.axisLength.setFocus()
            return
        if not math.isfinite(length) or length == 0:
            self.coords.axisLabel.setText("Axis %s: distance must be finite and non-zero" % self.axis.upper())
            self.coords.axisLength.setFocus()
            return
        plane = FreeCAD.DraftWorkingPlane
        direction = plane.u if self.axis == "x" else plane.v
        self.pt = self.points[0] + direction * length
        self.endPoint()

    def keys(self, event_cb):
        event = event_cb.getEvent()
        if event.getState() != coin.SoKeyboardEvent.DOWN:
            return
        if event.getKey() in (self.returnKeyCode, self.enterkeyCode):
            self.next()
            return
        char = event.getPrintableCharacter()
        if char in "123456789" and char:
            getattr(self.inspoint, "rb_" + char).setChecked(True)
        self.offset()

    def mouseClick(self, event_cb):
        event = event_cb.getEvent()
        if event.getButton() == 1 and event.getState() == coin.SoMouseButtonEvent.DOWN and self.pt is not None:
            if len(self.points) == 0:
                self.points.append(self.pt)
                self.coords.oX.setText(str(round(self.pt[0], 2)))
                self.coords.oY.setText(str(round(self.pt[1], 2)))
                self.coords.oZ.setText(str(round(self.pt[2], 2)))
                self.lastpoint = self.pt
            elif len(self.points) == 1:
                if self.axis and self.coords.axisLength.text().strip():
                    self.enterAxisLength()
                    return
                if self.axis and (self.pt - self.points[0]).Length == 0:
                    self.coords.axisLabel.setText("Axis %s: distance must be non-zero" % self.axis.upper())
                    self.coords.axisLength.setFocus()
                    return
                self.endPoint()

    def endPoint(self):
        '''Second point: self.pt'''
        plane = FreeCAD.DraftWorkingPlane
        origInLocalCoords = plane.getLocalCoords(self.points[0])
        self.vecInLocalCoords = plane.getLocalCoords(self.pt) - origInLocalCoords
        self.coords.eX.setText(str(round(self.vecInLocalCoords[0], 2)))
        self.coords.eY.setText(str(round(self.vecInLocalCoords[1], 2)))

        self.resetAxis()
        self.closeEvents()
        self.points.append(self.pt)
        FreeCADGui.Snapper.off()
        self.edgePicker.hideMarker()
        # the vector is defined: 3D rotation is free again until the next element
        self.viewLock.locked = False
        self.callbackKeys = self.curview.addEventCallbackPivy(coin.SoKeyboardEvent.getClassTypeId(), self.keys)
        if hasattr(self, "onEndPoint"):
            self.onEndPoint()
        self.redraw()

    def mouseMove(self, event_cb):
        '''Snap on edges first (highlighted), then on the Draft snap points'''
        event = event_cb.getEvent()
        mousepos = event.getPosition()
        self.rawPoint = FreeCADGui.Snapper.snap(mousepos, lastpoint=self.lastpoint, active=event.wasCtrlDown(),
                                                constrain=event.wasShiftDown())
        edgePt = self.edgePicker.pick(self.curview, mousepos.getValue())
        if edgePt is not None:
            self.rawPoint = edgePt
        self.pt = self.axisPoint(self.rawPoint) if self.axis and self.rawPoint is not None else self.rawPoint
        self.displayPoint()

    def displayPoint(self):
        FreeCADGui.draftToolBar.displayPoint(self.pt, None, plane=FreeCAD.DraftWorkingPlane,
                                             mask=FreeCADGui.Snapper.affinity)
