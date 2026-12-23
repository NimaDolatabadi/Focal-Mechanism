"""QGIS plugin entry point."""
import os

from qgis.core import QgsApplication, QgsProject, QgsVectorLayer
from qgis.PyQt.QtGui import QIcon

from .compat import MSG_CRITICAL, QAction
from .dialog import FocalDialog
from .style import apply_axes_style, apply_style
from .task import AXES_LAYER, FocalTask, log

MAX_NUMBERED = 1000
ICON = os.path.join(os.path.dirname(__file__), "icon.svg")


class FocalMechanismsPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None
        self.tasks = []   # keep references so running tasks are not garbage-collected

    def initGui(self):  # noqa: N802
        self.action = QAction(QIcon(ICON), "Plot Focal Mechanisms…", self.iface.mainWindow())
        self.action.triggered.connect(self.show)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToVectorMenu("Focal Mechanisms", self.action)

    def unload(self):
        self.iface.removePluginVectorMenu("Focal Mechanisms", self.action)
        self.iface.removeToolBarIcon(self.action)
        if self.dialog:
            self.dialog.deleteLater()
            self.dialog = None

    def show(self):
        if self.dialog is None:
            self.dialog = FocalDialog(self.iface, self.start_task)
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def start_task(self, params, style):
        task = FocalTask(params, lambda t, ok: self.finished(t, ok, style))
        self.tasks.append(task)
        QgsApplication.taskManager().addTask(task)
        self.iface.messageBar().pushInfo("Focal Mechanisms", "Collecting events… (see the task manager)")

    def finished(self, task, ok, style):
        if task in self.tasks:
            self.tasks.remove(task)
        bar = self.iface.messageBar()
        if not ok:
            if task.error:
                log(task.error, MSG_CRITICAL)
                bar.pushCritical("Focal Mechanisms", task.error.splitlines()[0] + " (details in the log)")
            else:
                bar.pushWarning("Focal Mechanisms", "Cancelled.")
            return
        if task.count == 0:
            bar.pushWarning("Focal Mechanisms", "No focal mechanisms match the area, time range and filters.")
            return
        layer = QgsVectorLayer(task.gpkg_path + "|layername=focal_mechanisms", task.p["layer_name"], "ogr")
        if not layer.isValid():
            bar.pushCritical("Focal Mechanisms", "Could not open %s" % task.gpkg_path)
            return
        if style.get("numbered") and task.count > MAX_NUMBERED:
            style = dict(style, numbered=False)
            bar.pushWarning("Focal Mechanisms", "%d events is too many for a per-event legend (limit %d); "
                            "narrow the area, time or magnitude range to get the numbered legend."
                            % (task.count, MAX_NUMBERED))
        style = dict(style, callout=bool(task.p.get("callout")))
        apply_style(layer, style)
        QgsProject.instance().addMapLayer(layer)
        if task.axes_written:     # added after the beachballs, so the axis points are drawn on top
            axes = QgsVectorLayer(task.gpkg_path + "|layername=" + AXES_LAYER,
                                  task.p["layer_name"] + " – principal axes", "ogr")
            if axes.isValid():
                apply_axes_style(axes, dict(style, axes=task.p["axes"]))
                QgsProject.instance().addMapLayer(axes)
            else:
                bar.pushWarning("Focal Mechanisms", "Could not open the principal axes layer.")
        es = task.stats.get("earthscope_in_time_range", 0)
        msg = "Plotted %d focal mechanisms" % task.count
        if es:
            msg += " (%d in the time range came from EarthScope)" % es
        if task.callout_distance is not None:
            msg += (". Beachballs are placed outside the outline for the current map scale; move one with "
                    "the Move Feature tool and its leader line follows (principal-axis points stay where "
                    "they were drawn)")
        bar.pushSuccess("Focal Mechanisms", msg + ".")
