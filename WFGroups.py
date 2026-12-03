#***************************************************************************
#*   Wood Frame - quick selection of a part of the project by Group and    *
#*   SubGroup attributes                                                   *
#***************************************************************************

import FreeCAD
import FreeCADGui
from PySide import QtGui, QtCore

__title__ = "FreeCAD WoodFrame Groups"

noGroupLabel = "(no group)"
_dialog = None


def collect(doc=None):
    '''Return {group: {subgroup: [objects]}} for all objects having Wood Frame attributes'''
    doc = doc or FreeCAD.ActiveDocument
    result = {}
    for obj in doc.Objects:
        if "WFGroup" not in obj.PropertiesList:
            continue
        group = obj.WFGroup or noGroupLabel
        sub = obj.SubGroup if "SubGroup" in obj.PropertiesList else ""
        result.setdefault(group, {}).setdefault(sub, []).append(obj)
    return result


def setVisibility(objs, state):
    for obj in objs:
        if obj.ViewObject:
            obj.ViewObject.Visibility = state


class GroupsDialog(QtGui.QDialog):
    '''Tree of Groups/SubGroups with Select, Isolate, Show and Hide buttons'''

    def __init__(self):
        QtGui.QDialog.__init__(self, FreeCADGui.getMainWindow())
        self.setWindowTitle("Wood Frame - Groups")
        self.setWindowFlags(self.windowFlags() | QtCore.Qt.Tool)
        layout = QtGui.QVBoxLayout(self)

        self.tree = QtGui.QTreeWidget()
        self.tree.setHeaderLabels(["Group / Sub group", "Objects"])
        self.tree.setSelectionMode(QtGui.QAbstractItemView.ExtendedSelection)
        self.tree.itemDoubleClicked.connect(self.select)
        layout.addWidget(self.tree)

        row = QtGui.QHBoxLayout()
        for text, slot, tip in (("Select", self.select, "Select the objects in 3D view"),
                                ("Isolate", self.isolate, "Show only these objects"),
                                ("Show", self.show_, "Show these objects"),
                                ("Hide", self.hide_, "Hide these objects"),
                                ("Show all", self.showAll, "Show every Wood Frame object"),
                                ("Refresh", self.refresh, "Reload the list")):
            b = QtGui.QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            row.addWidget(b)
        layout.addLayout(row)
        self.refresh()

    def refresh(self):
        self.tree.clear()
        if not FreeCAD.ActiveDocument:
            return
        for group, subs in sorted(collect().items()):
            top = QtGui.QTreeWidgetItem([group, str(sum(len(o) for o in subs.values()))])
            top.setData(0, QtCore.Qt.UserRole, [o.Name for objs in subs.values() for o in objs])
            for sub, objs in sorted(subs.items()):
                if sub:
                    child = QtGui.QTreeWidgetItem([sub, str(len(objs))])
                    child.setData(0, QtCore.Qt.UserRole, [o.Name for o in objs])
                    top.addChild(child)
            self.tree.addTopLevelItem(top)
            top.setExpanded(True)

    def selectedObjects(self):
        names = []
        for item in self.tree.selectedItems():
            names += item.data(0, QtCore.Qt.UserRole) or []
        doc = FreeCAD.ActiveDocument
        return [doc.getObject(n) for n in dict.fromkeys(names) if doc.getObject(n)]

    def select(self, *args):
        FreeCADGui.Selection.clearSelection()
        for obj in self.selectedObjects():
            FreeCADGui.Selection.addSelection(obj)

    def allObjects(self):
        return [o for subs in collect().values() for objs in subs.values() for o in objs]

    def isolate(self):
        chosen = self.selectedObjects()
        if not chosen:
            return
        setVisibility(self.allObjects(), False)
        setVisibility(chosen, True)

    def show_(self):
        setVisibility(self.selectedObjects(), True)

    def hide_(self):
        setVisibility(self.selectedObjects(), False)

    def showAll(self):
        setVisibility(self.allObjects(), True)


class WFGroups:
    def GetResources(self):
        return {'Pixmap': 'Std_Group',
                'MenuText': "Groups",
                'ToolTip': "Select, isolate, show or hide a Group / SubGroup of the project"}

    def Activated(self):
        global _dialog
        if _dialog is None:
            _dialog = GroupsDialog()
        else:
            _dialog.refresh()
        _dialog.show()
        _dialog.raise_()

    def IsActive(self):
        return FreeCADGui.ActiveDocument is not None


FreeCADGui.addCommand('WF_Groups', WFGroups())
