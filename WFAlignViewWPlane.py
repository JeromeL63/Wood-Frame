# ***************************************************************************
# *                                                                         *
# *   Copyright (c) 2019                                                    *
# *   Jerome LAVERROUX <jerome.laverroux@free.fr                            *
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   This program is distributed in the hope that it will be useful,       *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Library General Public License for more details.                  *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with this program; if not, write to the Free Software   *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************


import FreeCAD
import FreeCADGui
import WFPlane

__title__ = "FreeCAD WoodFrame working plane"
__author__ = "Jerome Laverroux"
__url__ = "https://freecad.org"


class WFrameSetWorkingPlane:
    def __init__(self):
        self.running = False

    def GetResources(self):
        return {'Pixmap': 'Draft_SelectPlane',
                'Accel': "W,A",
                'MenuText': "Set working plane",
                'ToolTip': "Define the working plane for Wood Frame and Draft tools"}

    def Activated(self):
        if not self.IsActive():
            FreeCAD.Console.PrintWarning(
                "Wood Frame: activate a 3D view and finish the current task before setting the working plane.\n")
            return False
        self.running = True
        try:
            return WFPlane.alignToSelectedFace("current")
        finally:
            self.running = False

    def IsActive(self):
        if self.running or FreeCADGui.Control.activeDialog():
            return False
        doc = FreeCADGui.activeDocument()
        return doc is not None and hasattr(doc.activeView(), "getSceneGraph")





# Preserve the command ID for existing toolbars and shortcuts.
FreeCADGui.addCommand('WF_AlignViewWPlane', WFrameSetWorkingPlane())
