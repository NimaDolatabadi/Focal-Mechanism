"""Packaging, plugin start-up and the dialog."""
import configparser
import datetime as dt
import os
import re

import pytest
from conftest import PLUGIN_DIR
from qgis.core import QgsRectangle
from qgis.gui import QgsMapCanvas, QgsMessageBar

import focal_mechanisms
from focal_mechanisms import compat
from focal_mechanisms.dialog import FocalDialog
from focal_mechanisms.task import SOURCE_LOCAL


def metadata():
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(os.path.join(PLUGIN_DIR, "metadata.txt"), encoding="utf-8")
    return cp["general"]


def test_metadata_has_what_plugins_qgis_org_requires():
    md = metadata()
    for key in ("name", "qgisMinimumVersion", "description", "about", "version", "author", "email",
                "repository", "tracker"):
        assert md.get(key), key
    assert re.fullmatch(r"\d+\.\d+\.\d+", md["version"])
    assert md["changelog"].strip().startswith(md["version"])
    assert md.getboolean("supportsQt6")
    assert os.path.isfile(os.path.join(PLUGIN_DIR, md["icon"]))


def test_licence_is_inside_the_plugin_folder():
    assert os.path.isfile(os.path.join(PLUGIN_DIR, "LICENSE"))


def test_compat_constants_resolve():
    names = [n for n in dir(compat) if n.isupper()]
    assert len(names) > 10
    for n in names:
        assert getattr(compat, n) is not None


class FakeIface:
    """The parts of QgisInterface the plugin uses."""

    def __init__(self):
        self.canvas = QgsMapCanvas()
        self.bar = QgsMessageBar()
        self.toolbar, self.menus = [], []

    def mainWindow(self):  # noqa: N802
        return None

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def messageBar(self):  # noqa: N802
        return self.bar

    def addToolBarIcon(self, action):  # noqa: N802
        self.toolbar.append(action)

    def removeToolBarIcon(self, action):  # noqa: N802
        self.toolbar.remove(action)

    def addPluginToVectorMenu(self, name, action):  # noqa: N802
        self.menus.append((name, action))

    def removePluginVectorMenu(self, name, action):  # noqa: N802
        self.menus.remove((name, action))


def test_plugin_loads_and_unloads():
    iface = FakeIface()
    plugin = focal_mechanisms.classFactory(iface)
    plugin.initGui()
    assert len(iface.toolbar) == 1 and iface.menus[0][0] == "Focal Mechanisms"
    plugin.show()
    assert plugin.dialog is not None
    plugin.unload()
    assert iface.toolbar == [] and iface.menus == []


@pytest.fixture
def dialog():
    runs = []
    dlg = FocalDialog(FakeIface(), lambda params, style: runs.append((params, style)))
    dlg.runs = runs
    yield dlg
    dlg.deleteLater()


def test_dialog_builds_parameters(dialog, catalogue, tmp_path):
    dialog.db_mode.setCurrentIndex(dialog.db_mode.findData("local"))
    dialog.csv.setFilePath(catalogue)
    dialog.source.setCurrentIndex(dialog.source.findData(SOURCE_LOCAL))
    dialog.start.setDate(dt.date(2000, 1, 1))
    dialog.end.setDate(dt.date(2002, 12, 31))
    dialog.extent.setOutputExtentFromUser(QgsRectangle(170, -25, 190, -10), dialog.extent.outputCrs())
    dialog.out_dir.setFilePath(str(tmp_path / "out"))
    dialog.layer_name.setText("From dialog")
    dialog._run()
    assert len(dialog.runs) == 1
    params, style = dialog.runs[0]
    assert params["csv_path"] == catalogue
    assert params["source"] == SOURCE_LOCAL
    assert (params["start"], params["end"]) == (dt.date(2000, 1, 1), dt.date(2002, 12, 31))
    assert params["extent"] == pytest.approx((170, -25, 190, -10))
    assert params["layer_name"] == "From dialog"
    assert "legend_template" in style and "unit" in style


@pytest.mark.parametrize("change, message", [
    (lambda d: (d.start.setDate(dt.date(2002, 1, 1)), d.end.setDate(dt.date(2001, 1, 1))), "start date is after"),
    (lambda d: (d.mag_min.setValue(8), d.mag_max.setValue(6)), "minimum filter value"),
    (lambda d: (d.numbered.setChecked(True), d.legend_template.setText("{idx} {nope}")), "Unknown field"),
])
def test_dialog_rejects_bad_input(dialog, catalogue, tmp_path, change, message):
    dialog.db_mode.setCurrentIndex(dialog.db_mode.findData("local"))
    dialog.csv.setFilePath(catalogue)
    dialog.extent.setOutputExtentFromUser(QgsRectangle(0, 0, 10, 10), dialog.extent.outputCrs())
    dialog.out_dir.setFilePath(str(tmp_path))
    change(dialog)
    warnings = []
    dialog._error = warnings.append
    dialog._run()
    assert dialog.runs == []
    assert len(warnings) == 1 and message in warnings[0]
