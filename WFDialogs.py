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


import re, json
from PySide import QtGui,QtCore
import FreeCAD, FreeCADGui
import WFAttributes,WFUtils

'''WFrameDialogs is a collection of Widgets used in WFrame'''

PARAMS = "User parameter:BaseApp/Preferences/Mod/WoodFrame"

'''Default library, completed and saved in user parameters'''
defaultLibrary = {
    "sections": ["45x95", "45x120", "45x145", "45x195", "45x220", "60x120", "60x200",
                 "80x160", "100x100", "100x200", "140x240"],
    "thicknesses": ["9", "12", "15", "18", "22"],
    "colors": {"OSB3": [0.80, 0.65, 0.40], "CTBH": [0.85, 0.72, 0.50], "CTBX": [0.85, 0.72, 0.50],
               "BA13": [0.90, 0.90, 0.90], "GL24H": [0.90, 0.75, 0.50], "Kerto S": [0.95, 0.85, 0.60],
               "Kerto Q": [0.95, 0.85, 0.60]},
    "last": {},
}
defaultColor = (229 / 255, 181 / 255, 122 / 255)


def loadLibrary():
    '''Library of sections/colors and last used settings, saved between sessions'''
    lib = json.loads(json.dumps(defaultLibrary))
    try:
        saved = json.loads(FreeCAD.ParamGet(PARAMS).GetString("Library", "{}"))
    except ValueError:
        saved = {}
    for key in ("sections", "thicknesses"):
        lib[key] = saved.get(key, lib[key])
    lib["colors"].update(saved.get("colors", {}))
    lib["last"] = saved.get("last", {})
    return lib


def saveLibrary(lib):
    FreeCAD.ParamGet(PARAMS).SetString("Library", json.dumps(lib))


def lastSettings(kind):
    return loadLibrary()["last"].get(kind, {})


def rememberSettings(kind, **values):
    '''Store the last settings used for kind ("beam" or "panel")'''
    lib = loadLibrary()
    lib["last"].setdefault(kind, {}).update(values)
    saveLibrary(lib)


def parseSection(text):
    '''return (width, height) from a text like 45x145, or None'''
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*[xX\u00d7]\s*(\d+(?:[.,]\d+)?)\s*(?:mm)?\s*$", text)
    if not m:
        return None
    return float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))


def parseThickness(text):
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*(?:mm)?\s*$", text)
    return float(m.group(1).replace(",", ".")) if m else None


class BarPropertiesDialog(QtGui.QDialog):
    '''
    Questions asked before drawing a beam or a panel: name, section/thickness, material and color.
    Last settings are proposed again, new sections and colors are saved in the library.
    '''

    def __init__(self, kind="beam", title="Bar properties", defaultSection="45x145", defaultMaterial=None):
        QtGui.QDialog.__init__(self, FreeCADGui.getMainWindow())
        self.kind = kind
        self.library = loadLibrary()
        last = self.library["last"].get(kind, {})
        self.setWindowTitle(title)
        form = QtGui.QFormLayout(self)

        self.cb_Name = QtGui.QComboBox()
        self.cb_Name.setEditable(True)
        self.cb_Name.addItems(WFAttributes.getNames())
        if last.get("name"):
            self.cb_Name.setCurrentText(last["name"])
        form.addRow("Name", self.cb_Name)

        self.cb_Section = QtGui.QComboBox()
        self.cb_Section.setEditable(True)
        if kind == "panel":
            self.cb_Section.addItems(self.library["thicknesses"])
            self.cb_Section.setToolTip("Thickness in mm, for example 12")
            form.addRow("Thickness (mm)", self.cb_Section)
            default = "12"
        else:
            self.cb_Section.addItems(self.library["sections"])
            self.cb_Section.setToolTip("Width x Height in mm, for example 45x145")
            form.addRow("Section (mm)", self.cb_Section)
            default = defaultSection
        self.cb_Section.setCurrentText(last.get("section", default))

        self.cb_Material = QtGui.QComboBox()
        self.cb_Material.addItems(WFAttributes.getWoodClasses())
        material = last.get("material", defaultMaterial)
        if material:
            self.cb_Material.setCurrentText(material)
        form.addRow("Material", self.cb_Material)

        self.bt_Color = QtGui.QPushButton()
        self.bt_Color.clicked.connect(self.pickColor)
        form.addRow("Color", self.bt_Color)
        self.cb_Material.currentIndexChanged.connect(self.materialChanged)
        self.materialChanged()

        buttons = QtGui.QDialogButtonBox(QtGui.QDialogButtonBox.Ok | QtGui.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def materialChanged(self):
        rgb = self.library["colors"].get(self.cb_Material.currentText(), defaultColor)
        self.setColor(rgb)

    def setColor(self, rgb):
        self.color = tuple(rgb)
        c = QtGui.QColor.fromRgbF(*self.color)
        self.bt_Color.setStyleSheet("background-color: %s;" % c.name())
        self.bt_Color.setText(c.name())

    def pickColor(self):
        c = QtGui.QColorDialog.getColor(QtGui.QColor.fromRgbF(*self.color), self, "Color")
        if c.isValid():
            self.setColor((c.redF(), c.greenF(), c.blueF()))

    def validate(self):
        if not self.cb_Name.currentText().strip():
            QtGui.QMessageBox.warning(self, "Wood Frame", "Please enter a name.")
            return
        if self.kind == "panel":
            if parseThickness(self.cb_Section.currentText()) is None:
                QtGui.QMessageBox.warning(self, "Wood Frame", "Thickness must be a number (mm).")
                return
        elif parseSection(self.cb_Section.currentText()) is None:
            QtGui.QMessageBox.warning(self, "Wood Frame", "Section must look like 45x145 (width x height, in mm).")
            return
        self.save()
        self.accept()

    def save(self):
        '''Remember these settings, add a new section and the chosen color to the library'''
        lib = loadLibrary()
        text = self.cb_Section.currentText().strip()
        key = "thicknesses" if self.kind == "panel" else "sections"
        if text not in lib[key]:
            lib[key].append(text)
        lib["colors"][self.cb_Material.currentText()] = list(self.color)
        lib["last"].setdefault(self.kind, {}).update(
            {"name": self.cb_Name.currentText().strip(), "section": text,
             "material": self.cb_Material.currentText()})
        saveLibrary(lib)

    def values(self):
        v = {"name": self.cb_Name.currentText().strip(),
             "material": self.cb_Material.currentText(), "color": self.color}
        if self.kind == "panel":
            v["thickness"] = parseThickness(self.cb_Section.currentText())
        else:
            v["width"], v["height"] = parseSection(self.cb_Section.currentText())
        return v


class CoordinatesWidget(QtGui.QWidget):
    def __init__(self):
        QtGui.QWidget.__init__(self)
        gridCoords = QtGui.QGridLayout(self)
        loader = FreeCADGui.UiLoader()

        lbl01 = QtGui.QLabel("Global coords")
        lbl02 = QtGui.QLabel("Local Vector")

        lbl1 = QtGui.QLabel("Origin X")
        self.oX = loader.createWidget("Gui::InputField")
        lbl2 = QtGui.QLabel("Origin Y")
        self.oY = loader.createWidget("Gui::InputField")
        lbl3 = QtGui.QLabel("Origin Z")
        self.oZ = loader.createWidget("Gui::InputField")
        lbl4 = QtGui.QLabel("End X")
        self.eX = loader.createWidget("Gui::InputField")
        lbl5 = QtGui.QLabel("End Y")
        self.eY = loader.createWidget("Gui::InputField")
        self.retry=QtGui.QPushButton("redo")
        self.axisLabel = QtGui.QLabel()
        self.axisLength = QtGui.QLineEdit()
        self.axisLength.setPlaceholderText("Click a point or enter a signed distance (mm)")
        self.axisLabel.hide()
        self.axisLength.hide()

        gridCoords.addWidget(lbl01, 0, 0, 1, 1)
        gridCoords.addWidget(lbl02, 0, 2, 1, 1)
        gridCoords.addWidget(lbl1, 1, 0, 1, 1)
        gridCoords.addWidget(self.oX, 1, 1, 1, 1)
        gridCoords.addWidget(lbl2, 2, 0, 1, 1)
        gridCoords.addWidget(self.oY, 2, 1, 1, 1)
        gridCoords.addWidget(lbl3, 3, 0, 1, 1)
        gridCoords.addWidget(self.oZ, 3, 1, 1, 1)
        gridCoords.addWidget(lbl4, 1, 2, 1, 1)
        gridCoords.addWidget(self.eX, 1, 3, 1, 1)
        gridCoords.addWidget(lbl5, 2, 2, 1, 1)
        gridCoords.addWidget(self.eY, 2, 3, 1, 1)
        gridCoords.addWidget(self.retry,1,4,1,1)
        gridCoords.addWidget(self.axisLabel, 4, 0, 1, 2)
        gridCoords.addWidget(self.axisLength, 4, 2, 1, 3)




class DimensionsWidget(QtGui.QWidget):
    '''
    This is the dimension widget
    used to get height width and length
    of a beam or a panel
    '''

    def __init__(self,panelMode=False):
        QtGui.QWidget.__init__(self)
        gridDim=QtGui.QGridLayout(self)
        loader = FreeCADGui.UiLoader()
        order=2
        if not panelMode :
            b="Width"
            h="Height"
            l="Length"

        else:
            order=4
            b="Width"

            h="Thickness"
            l="Length"

        lbl1=QtGui.QLabel(b)
        self.width=loader.createWidget("Gui::InputField")
        gridDim.addWidget(lbl1, 0, 0, 1, 1)
        gridDim.addWidget(self.width, 0, 1, 1, 1)

        if panelMode :
            lblmax=QtGui.QLabel("MaxWidth")
            self.maxWidth=loader.createWidget("Gui::InputField")
            gridDim.addWidget(lblmax, 1, 0, 1, 1)
            gridDim.addWidget(self.maxWidth, 1, 1, 1, 1)

        #height or thickness
        lbl2 = QtGui.QLabel(h)
        self.height = loader.createWidget("Gui::InputField")
        gridDim.addWidget(lbl2, order, 0, 1, 1)
        gridDim.addWidget(self.height, order, 1, 1, 1)

        self.lbl_length = QtGui.QLabel(l)
        self.length = loader.createWidget("Gui::InputField")
        gridDim.addWidget(self.lbl_length, 3, 0, 1, 1)
        gridDim.addWidget(self.length, 3, 1, 1, 1)



### DESCRIPTION CONTAINER ###
class DescriptionWidget(QtGui.QWidget):
    '''
    This is the description widget
    used to select attributes
    and orientations
    '''

    def __init__(self,orientations=["face","top"],kind="beam"):
        QtGui.QWidget.__init__(self)
        gridDesc=QtGui.QGridLayout(self)

        lbl_Orientation=QtGui.QLabel("Orientation")
        self.cb_Orientation=QtGui.QComboBox()
        self.cb_Orientation.addItems(orientations)

        lbl_Name = QtGui.QLabel("Name")
        self.cb_Name = QtGui.QComboBox()
        self.cb_Name.addItems(WFAttributes.getNames())

        lbl_Group = QtGui.QLabel("Group")
        self.cb_Group = QtGui.QComboBox()
        self.cb_Group.addItems([WFAttributes.noGroup] + list(WFAttributes.getGroups()))
        lbl_SubGroup = QtGui.QLabel("Sub group")
        self.cb_SubGroup = QtGui.QComboBox()
        self.cb_SubGroup.addItems([WFAttributes.noGroup] + list(WFAttributes.getSub_Groups()))
        last = lastSettings(kind)
        self.cb_Group.setCurrentText(last.get("group", WFAttributes.noGroup))
        self.cb_SubGroup.setCurrentText(last.get("subgroup", WFAttributes.noGroup))

        gridDesc.addWidget(lbl_Orientation,0,0,1,1)
        gridDesc.addWidget(self.cb_Orientation,0,1,1,1)
        gridDesc.addWidget(lbl_Name, 1, 0, 1, 1)
        gridDesc.addWidget(self.cb_Name, 1, 1, 1, 1)
        gridDesc.addWidget(lbl_Group, 2, 0, 1, 1)
        gridDesc.addWidget(self.cb_Group, 2, 1, 1, 1)
        gridDesc.addWidget(lbl_SubGroup, 3, 0, 1, 1)
        gridDesc.addWidget(self.cb_SubGroup, 3, 1, 1, 1)


class InsertionPointWidget(QtGui.QGroupBox):
    '''
    This is the insertion point widget used to
    determine an offset on Beam/Panel
    '''
    def __init__(self):
        QtGui.QGroupBox.__init__(self,"Insertion point")
        gridDesc = QtGui.QGridLayout(self)

        self.rb_1 = QtGui.QRadioButton('1')
        self.rb_2 = QtGui.QRadioButton('2')
        self.rb_3 = QtGui.QRadioButton('3')
        self.rb_4 = QtGui.QRadioButton('4')
        self.rb_5 = QtGui.QRadioButton('5 (origin)')
        self.rb_6 = QtGui.QRadioButton('6')
        self.rb_7 = QtGui.QRadioButton('7')
        self.rb_8 = QtGui.QRadioButton('8')
        self.rb_9 = QtGui.QRadioButton('9')

        gridDesc.addWidget(self.rb_1, 2, 0, 1, 1)
        gridDesc.addWidget(self.rb_2, 2, 1, 1, 1)
        gridDesc.addWidget(self.rb_3, 2, 3, 1, 1)
        gridDesc.addWidget(self.rb_4, 1, 0, 1, 1)
        gridDesc.addWidget(self.rb_5, 1, 1, 1, 1)
        gridDesc.addWidget(self.rb_6, 1, 3, 1, 1)
        gridDesc.addWidget(self.rb_7, 0, 0, 1, 1)
        gridDesc.addWidget(self.rb_8, 0, 1, 1, 1)
        gridDesc.addWidget(self.rb_9, 0, 3, 1, 1)

        self.rb_5.setChecked(True)


class ListSelectionWidget(QtGui.QWidget):
    def __init__(self):

        self.selection=[]
        QtGui.QWidget.__init__(self)
        grid = QtGui.QGridLayout(self)

        self.lbl1 = QtGui.QLabel("Tag List")
        self.taglistwidget = QtGui.QListWidget()
        self.taglistwidget.setSelectionMode(QtGui.QAbstractItemView.ExtendedSelection)
        self.taglistwidget.addItem("Selection")
        self.taglistwidget.addItems(WFUtils.getTagList())
        self.taglistwidget.setCurrentRow(0)
        grid.addWidget(self.lbl1, 0, 0, 1, 1)
        grid.addWidget(self.taglistwidget, 1, 0, 1, 1)

        self.lbl2=QtGui.QLabel("Objects to be included")
        self.filtered= QtGui.QListWidget()
        grid.addWidget(self.lbl2,0,1,1,1)
        grid.addWidget(self.filtered,1,1,1,1)
        QtCore.QObject.connect(self.taglistwidget, QtCore.SIGNAL("itemSelectionChanged()"),self.makeFiltered)

        # these functions are used to listen Selection(Observer) !
        FreeCADGui.Selection.addObserver(self)

    def addSelection(self, doc, obj, sub, pnt):
        self.makeFiltered()

    def removeObserver(self):
        FreeCADGui.Selection.removeObserver(self)


    def makeFiltered(self):
        items = []
        for item in self.taglistwidget.selectedItems():
            items.append(item.text())
        # print items
        objlist = WFUtils.listFilter(items)
        self.selection=objlist
        self.filtered.clear()
        for obj in objlist:
            self.filtered.addItem(obj.Label)
