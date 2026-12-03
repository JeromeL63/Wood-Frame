#***************************************************************************
#*                                                                         *
#*   Copyright (c) 2019                                                    *
#*   Jerome LAVERROUX <jerome.laverroux@free.fr                            *
#*                                                                         *
#*   This program is free software; you can redistribute it and/or modify  *
#*   it under the terms of the GNU Lesser General Public License (LGPL)    *
#*   as published by the Free Software Foundation; either version 2 of     *
#*   the License, or (at your option) any later version.                   *
#*   for detail see the LICENCE text file.                                 *
#*                                                                         *
#*   This program is distributed in the hope that it will be useful,       *
#*   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
#*   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
#*   GNU Library General Public License for more details.                  *
#*                                                                         *
#*   You should have received a copy of the GNU Library General Public     *
#*   License along with this program; if not, write to the Free Software   *
#*   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
#*   USA                                                                   *
#*                                                                         *
#***************************************************************************


from dataclasses import dataclass, field

import FreeCAD
if FreeCAD.GuiUp:
    import FreeCADGui
    import Arch, Draft, Part
    from PySide import QtCore, QtGui
    from DraftTools import translate
    from FreeCAD import Base, Console, Vector, Rotation
    import math, DraftGeomUtils, DraftVecUtils

else:
    def translate(ctxt,txt):
        return txt
# waiting for WFrame_rc and eventual FreeCAD integration
import os
__dir__ = os.path.dirname(__file__)

__title__="FreeCAD WoodFrame List"
# Original Python Script author : Jonathan Wiedemann
__author__ = "Jerome Laverroux"
__url__ = "https://freecad.org"


class WFrameList():
    """WFrameList"""

    def GetResources(self):
        return {'Pixmap'  :  __dir__ + '/Resources/icons/WFrame_Listing.svg',
                'Accel' : "W,L",
                'MenuText': "Create beams listing",
                'ToolTip' : "Create wood beams listing"}

    def Activated(self):

        """Do something here"""
        panel = _ListingTaskPanel()
        FreeCADGui.Control.showDialog(panel)

        return

    def IsActive(self):
        """Here you can define if the command must be active or not (greyed) if certain conditions
        are met or not. This function is optional."""
        if FreeCADGui.ActiveDocument:
            return True
        else:
            return False
FreeCADGui.addCommand('WF_List',WFrameList())



def makeTimberListing(objs, export):
    tb = Listing(objs, export)
    tb.makeTimberList()
    #if display:
    tb.printTimberList()
    #return tb.getTimberList()



def getTagList():
    taglist = []
    for obj in FreeCAD.ActiveDocument.Objects :
        try :
            if obj.Tag:
                if taglist.count(str(obj.Tag)) == 0:
                    taglist.append(str(obj.Tag))
        except AttributeError:
            pass
    return taglist

def listingfilter(items):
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
                    #a = obj.Name
                    #print("Object : " + str(a))
                    #b = obj.Label
                    if hasattr(obj,"Proxy"):
                        #print(" - hasattr Proxy : ok")
                        if hasattr(obj.Proxy,"Type"):
                            #print(" - hasattr Type : ok")
                            if FreeCADGui.ActiveDocument.getObject(obj.Name).Visibility :
                                #print(" - Visibility : True")
                                try:
                                    if obj.Tag == item :
                                        objlist.append(obj)
                                except AttributeError:

                                    pass
                                #Listing()
                                #objectAnalyse(obj)
                            else:
                                #print(" - Visibility : False")
                                pass
                        else:
                            #print(" - hasattr Type : no")
                            pass
                    else:
                        #print(" - hasattr Proxy : no")
                        pass
    s = []
    for i in objlist:
        if i not in s:
            s.append(i)
    return s

class _CommandListing:
        "the Timber Listing command definition"
        def GetResources(self):
           return {'Pixmap'  : __dir__ + '/icons/Timber_Listing.svg',
                    'MenuText': QtCore.QT_TRANSLATE_NOOP("Timber_Listing","Make listing"),
                    'ToolTip': QtCore.QT_TRANSLATE_NOOP("Timber_Listing","List objects")}

        def IsActive(self):
            return True

        def Activated(self):
            pass

class _ListingTaskPanel:
    def __init__(self):
        self.form = QtGui.QWidget()
        self.form.setObjectName("TaskPanel")
        self.grid = QtGui.QGridLayout(self.form)
        self.grid.setObjectName("grid")
        self.title = QtGui.QLabel(self.form)
        self.grid.addWidget(self.title, 1, 0)
        self.textobjlist = QtGui.QLabel(self.form)
        self.grid.addWidget(self.textobjlist, 1, 1)

        self.taglistwidget = QtGui.QListWidget(self.form)
        self.taglistwidget.setSelectionMode(QtGui.QAbstractItemView.ExtendedSelection)
        #QtGui.QAbstractItemView([parent=self.taglistwidget])
        self.grid.addWidget(self.taglistwidget, 2, 0)
        self.taglistwidget.addItem("Selection")
        for tag in getTagList():
            self.taglistwidget.addItem(tag)
        self.filteredlistwidget = QtGui.QListWidget(self.form)
        self.grid.addWidget(self.filteredlistwidget, 2, 1)
        self.infoText =  QtGui.QLabel(self.form)
        self.grid.addWidget(self.infoText, 3, 0)
        self.checkSpreadsheet = QtGui.QCheckBox(self.form)
        self.checkShape = QtGui.QCheckBox(self.form)
        self.grid.addWidget(self.checkSpreadsheet, 4, 0)
        self.grid.addWidget(self.checkShape, 4, 1)

        QtCore.QObject.connect(self.taglistwidget,QtCore.SIGNAL("itemSelectionChanged()"),self.makeFiltered)

        self.retranslateUi(self.form)

    def makeFiltered(self):
        items = []
        for item in self.taglistwidget.selectedItems():
            items.append(item.text())
        #print items
        objlist = listingfilter(items)
        self.filteredlistwidget.clear()
        for obj in objlist:
            self.filteredlistwidget.addItem(obj.Label)

    def accept(self):
        items = []
        export = []
        for item in self.taglistwidget.selectedItems():
            items.append(item.text())
        print(items)
        objlist = listingfilter(items)
        if self.checkSpreadsheet.isChecked() :
            export.append("Spreadsheet")
        if self.checkShape.isChecked() :
            export.append("Shape")
        makeTimberListing(objlist,export)
        return True

    def reject(self):
        FreeCAD.Console.PrintMessage("Cancel Timber Listing\n")
        return True

    def getStandardButtons(self):
        return QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel

    def retranslateUi(self, TaskPanel):
        TaskPanel.setWindowTitle("Timber Listing")
        self.title.setText("Press Ctrl to multiple selection")
        self.textobjlist.setText("Objects to be listed")
        self.infoText.setText("Export")
        self.checkSpreadsheet.setText("Make Spreadsheet")
        self.checkShape.setText("Make aligned shapes")

@dataclass
class TimberItem:
    tag: str
    designation: str
    part_type: str
    wood_class: str
    width: int
    height: int
    length: int
    quantity: int = 0
    objects: list[str] = field(default_factory=list)


class Listing():
    def __init__(self, objs, export):
        self.objlist=objs
        self.export = export
        self.timberlist=[]

    def makeTimberList(self):
        groups = {}
        for obj in self.objlist:
            metadata = (str(getattr(obj, "Tag", "") or "NoTag"),
                        str(getattr(obj, "WFName", "")),
                        str(getattr(obj, "Type", "")),
                        str(getattr(obj, "WoodClass", "")))
            for solid in obj.Shape.Solids:
                dimensions = tuple(sorted(int(round(value)) for value in
                                          self.shapeAnalyse("Aligned_" + obj.Name, solid)))
                key = metadata + dimensions
                if key not in groups:
                    groups[key] = TimberItem(
                        tag=metadata[0], designation=metadata[1], part_type=metadata[2],
                        wood_class=metadata[3], width=dimensions[0],
                        height=dimensions[1], length=dimensions[2])
                item = groups[key]
                item.quantity += 1
                source = "%s (%s)" % (obj.Label, obj.Name)
                if source not in item.objects:
                    item.objects.append(source)
        self.timberlist = list(groups.values())
        return self.timberlist

    def getTimberList(self):
        return self.timberlist

    def printTimberList(self):
        for item in self.timberlist:
            print("Tag: %s | Designation: %s | Type: %s | Classe de bois: %s" %
                  (item.tag, item.designation, item.part_type, item.wood_class))
            print("Section: %sx%s | Longueur: %s | Quantite: %s" %
                  (item.width, item.height, item.length, item.quantity))
            print("Objets: " + "; ".join(item.objects))
        if "Spreadsheet" in self.export:
            self.makeSpreadsheet()

    def makeSpreadsheet(self):
        mySheet = FreeCAD.ActiveDocument.addObject('Spreadsheet::Sheet','TimberSpreadsheet')
        mySheet.set('A1', 'Liste')
        mySheet.set('A2', 'Date')
        mySheet.set('B2', 'Projet')
        headers = ("Tag", "largeur", "Hauteur", "Longueur", "Quantite", "Volume",
                   "Designation", "Type", "Classe de bois", "Objets")
        for column, header in zip("ABCDEFGHIJ", headers):
            mySheet.set(column + "3", header)
        bytag = {}
        for item in self.timberlist:
            bytag.setdefault(item.tag, []).append(item)
        row = 4
        total = 0
        for tag, items in bytag.items():
            subtotal = 0
            for item in items:
                volume = item.width * item.height * item.length * item.quantity / 1e9
                numbers = (item.width, item.height, item.length, item.quantity, volume)
                for column, value in zip("BCDEF", numbers):
                    mySheet.set(column + str(row), str(value))
                texts = (item.tag, item.designation, item.part_type,
                         item.wood_class, "; ".join(item.objects))
                for column, value in zip("AGHIJ", texts):
                    mySheet.set(column + str(row), "'" + value if value else "")
                subtotal += volume
                row += 1
            mySheet.set("A" + str(row), "'Sous-total " + tag)
            mySheet.set("F" + str(row), str(subtotal))
            total += subtotal
            row += 1
        mySheet.set("A" + str(row), "Total")
        mySheet.set("F" + str(row), str(total))
        for column in "GHI":
            mySheet.setColumnWidth(column, 150)
        mySheet.setColumnWidth("J", 350)
        FreeCAD.ActiveDocument.recompute()

    def getArea(self, face):
        return face.Area

    def getFacesMax(self, faces):
        faces = sorted(faces,key=self.getArea, reverse = True)
        facesMax = faces[0:4]
        return facesMax

    def getCoupleFacesEquerre(self, faces):
        listeCouple = []
        lenfaces = len(faces)
        faces.append(faces[0])
        for n in range(lenfaces):
            norm2 = faces[n+1].normalAt(0,0)
            norm1 = faces[n].normalAt(0,0)
            norm0 = faces[n-1].normalAt(0,0)
            if abs(round(math.degrees(DraftVecUtils.angle(norm1,norm0)))) == 90.:
                listeCouple.append([faces[n],faces[n-1]])
            if abs(round(math.degrees(DraftVecUtils.angle(norm1,norm2)))) == 90.:
                listeCouple.append([faces[n],faces[n+1]])
        return listeCouple

    def shapeAnalyse(self, name, shape):
        ## Create a new object with the shape of the current arch object
        ## His placment is set to 0,0,0
        obj = FreeCAD.ActiveDocument.addObject('Part::Feature',name)
        obj.Shape=shape
        obj.Placement.Base = FreeCAD.Vector(0.0,0.0,0.0)
        obj.Placement.Rotation = FreeCAD.Rotation(FreeCAD.Vector(0.0,0.0,1.0),0.0)
        FreeCAD.ActiveDocument.recompute()
        ## Get the face to align with XY plane
        faces = obj.Shape.Faces
        facesMax = self.getFacesMax(faces)
        coupleEquerre = self.getCoupleFacesEquerre(facesMax)
        ## Get the normal of this face
        nv1 = coupleEquerre[0][0].normalAt(0,0)
        ## Get the goal normal vector
        zv = Vector(0,0,1)
        ## Find and apply a rotation to the object to align face
        pla = obj.Placement
        rot = pla.Rotation
        rot1 = Rotation(nv1, zv)
        newrot = rot.multiply(rot1)
        pla.Rotation = newrot
        ## Get the face to align with XY plane
        faces = obj.Shape.Faces
        facesMax = self.getFacesMax(faces)
        coupleEquerre = self.getCoupleFacesEquerre(facesMax)
        ## Get the longest edge from aligned face
        maxLength = 0.
        for e in coupleEquerre[0][0].Edges:
            if e.Length > maxLength:
                maxLength = e.Length
                edgeMax = e
        ## Get the angle between edge and X axis and rotate object
        vec = DraftGeomUtils.vec(edgeMax)
        vecZ = FreeCAD.Vector(vec[0],vec[1],0.0)
        pos2 = obj.Placement.Base
        rotZ = math.degrees(DraftVecUtils.angle(vecZ,FreeCAD.Vector(1.0,0.0,0.0),zv))
        Draft.rotate([obj],rotZ,pos2,axis=zv,copy=False)
        bb = obj.Shape.BoundBox
        movex = bb.XMin*-1
        movey = bb.YMin*-1
        movez = bb.ZMin*-1
        Draft.move([obj], FreeCAD.Vector(movex, movey, movez))
        FreeCAD.ActiveDocument.recompute()
        ## Get the boundbox
        analyse = [obj.Shape.BoundBox.YLength, obj.Shape.BoundBox.ZLength, obj.Shape.BoundBox.XLength]
        if not "Shape" in self.export :
            FreeCAD.ActiveDocument.removeObject(obj.Name)
        return analyse
