"""Main dialog."""
import os

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsProject, QgsRectangle,
                       QgsRenderContext, QgsSettings)
from qgis.gui import QgsColorButton, QgsExtentWidget, QgsFileWidget, QgsMapLayerComboBox
from qgis.PyQt.QtCore import QDate, Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
                                 QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                                 QLineEdit, QRadioButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from . import catalog
from .compat import EXTENT_EXPANDED_STYLE, FILE_WIDGET_DIRECTORY, POLYGON_LAYER_FILTER
from .style import DEFAULT_AXIS_COLORS, DEFAULT_LEGEND_TEMPLATE, EPICENTRE_SIZE, TEMPLATE_FIELDS, UNITS, _unit, check_template
from .task import SOURCE_EARTHSCOPE, SOURCE_LOCAL, SOURCE_LOCAL_PLUS

KEY = "focal_mechanisms/"
WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")


def _spin(lo, hi, val, dec=1, step=0.1, suffix=""):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    if suffix:
        s.setSuffix(suffix)
    return s


class FocalDialog(QDialog):
    def __init__(self, iface, run_callback, parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface = iface
        self.run_callback = run_callback
        self.setWindowTitle("Plot Focal Mechanisms")
        self.setMinimumWidth(560)
        self._build()
        self._load_settings()

    # ------------------------------------------------------------ UI
    def _build(self):
        body = QWidget()
        lay = QVBoxLayout(body)

        # --- data source
        g = QGroupBox("Focal mechanism database")
        f = QFormLayout(g)
        f.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.db_mode = QComboBox()
        self.db_mode.addItem("Online database from GitHub (downloaded once, then cached)", "github")
        self.db_mode.addItem("Local CSV file", "local")
        self.db_mode.currentIndexChanged.connect(self._db_mode_changed)
        f.addRow("Database", self.db_mode)
        self.csv = QgsFileWidget()
        self.csv.setFilter("CSV (*.csv);;All files (*)")
        self.csv.fileChanged.connect(self._update_coverage)
        f.addRow("Local CSV", self.csv)
        db_link = QLabel('<a href="https://github.com/%s">github.com/%s</a>' % ((catalog.GITHUB_REPO,) * 2))
        db_link.setOpenExternalLinks(True)
        f.addRow("", db_link)
        self.coverage = QLabel("")
        self.coverage.setWordWrap(True)
        self.coverage.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        f.addRow(self.coverage)
        self.source = QComboBox()
        self.source.addItem("Database; fetch dates it does not cover from EarthScope", SOURCE_LOCAL_PLUS)
        self.source.addItem("Database only", SOURCE_LOCAL)
        self.source.addItem("EarthScope only (online)", SOURCE_EARTHSCOPE)
        self.source.currentIndexChanged.connect(self._db_mode_changed)
        f.addRow("Source", self.source)
        link = QLabel('<a href="%s">EarthScope moment-tensor portal</a>' % catalog.EARTHSCOPE_PORTAL)
        link.setOpenExternalLinks(True)
        f.addRow("", link)
        lay.addWidget(g)

        # --- time range
        g = QGroupBox("Time range (UTC, inclusive; the catalogue starts in %d)" % catalog.FIRST_YEAR)
        h = QHBoxLayout(g)
        self.start = QDateEdit()
        self.end = QDateEdit()
        for w in (self.start, self.end):
            w.setDisplayFormat("yyyy-MM-dd")
            w.setCalendarPopup(True)
            w.setMinimumDate(QDate(catalog.FIRST_YEAR, 1, 1))     # earlier dates are ignored
            w.setMaximumDate(QDate.currentDate())
        h.addWidget(QLabel("From"))
        h.addWidget(self.start)
        h.addWidget(QLabel("to"))
        h.addWidget(self.end)
        h.addStretch()
        lay.addWidget(g)

        # --- area
        g = QGroupBox("Area")
        v = QVBoxLayout(g)
        self.extent = QgsExtentWidget(g, EXTENT_EXPANDED_STYLE)
        canvas = self.iface.mapCanvas()
        self.extent.setOriginalExtent(QgsRectangle(-180, -90, 180, 90), WGS84)
        self.extent.setCurrentExtent(canvas.extent(), canvas.mapSettings().destinationCrs())
        self.extent.setOutputCrs(WGS84)
        self.extent.setMapCanvas(canvas)
        if hasattr(self.extent, "toggleDialogVisibility"):    # "Draw on Canvas" hides the dialog
            self.extent.toggleDialogVisibility.connect(self._toggle_visible)
        hint = QLabel("Bounding box in degrees (EPSG:4326). Type it, or take it from the map canvas, "
                      "a layer, or draw it on the map.")
        hint.setWordWrap(True)
        v.addWidget(hint)
        v.addWidget(self.extent)
        hp = QHBoxLayout()
        self.use_poly = QCheckBox("Use polygon layer instead")
        self.poly = QgsMapLayerComboBox()
        self.poly.setFilters(POLYGON_LAYER_FILTER)
        self.poly_sel = QCheckBox("Selected features only")
        hp.addWidget(self.use_poly)
        hp.addWidget(self.poly, 1)
        v.addLayout(hp)
        v.addWidget(self.poly_sel)
        self.use_poly.toggled.connect(self._toggle_area)
        lay.addWidget(g)

        # --- filters
        g = QGroupBox("Filters")
        gl = QGridLayout(g)
        self.mag_min, self.mag_max = _spin(0, 10, 0), _spin(0, 10, 10)
        self.dep_min = _spin(0, 1000, 0, 0, 10, " km")
        self.dep_max = _spin(0, 1000, 800, 0, 10, " km")
        gl.addWidget(QLabel("Magnitude (Mw)"), 0, 0)
        gl.addWidget(self.mag_min, 0, 1)
        gl.addWidget(QLabel("to"), 0, 2)
        gl.addWidget(self.mag_max, 0, 3)
        gl.addWidget(QLabel("Depth"), 1, 0)
        gl.addWidget(self.dep_min, 1, 1)
        gl.addWidget(QLabel("to"), 1, 2)
        gl.addWidget(self.dep_max, 1, 3)
        lay.addWidget(g)

        # --- symbol size
        g = QGroupBox("Beachball size")
        gl = QGridLayout(g)
        self.size_fixed = QRadioButton("Custom (same size for all)")
        self.size_mag = QRadioButton("Scaled by magnitude")
        bg = QButtonGroup(self)
        bg.addButton(self.size_fixed)
        bg.addButton(self.size_mag)
        self.size = _spin(0.1, 1000, 6, 2, 0.5)
        self.mag_lo, self.mag_hi = _spin(0, 10, 5.0), _spin(0, 10, 8.0)
        self.size_lo, self.size_hi = _spin(0.1, 1000, 3, 2, 0.5), _spin(0.1, 1000, 12, 2, 0.5)
        self.unit = QComboBox()
        for lab, _, _ in UNITS:
            self.unit.addItem(lab)
        gl.addWidget(self.size_fixed, 0, 0)
        gl.addWidget(QLabel("Size"), 0, 1)
        gl.addWidget(self.size, 0, 2)
        gl.addWidget(self.size_mag, 1, 0)
        gl.addWidget(QLabel("Mw"), 1, 1)
        gl.addWidget(self.mag_lo, 1, 2)
        gl.addWidget(QLabel("→ size"), 1, 3)
        gl.addWidget(self.size_lo, 1, 4)
        gl.addWidget(QLabel("Mw"), 2, 1)
        gl.addWidget(self.mag_hi, 2, 2)
        gl.addWidget(QLabel("→ size"), 2, 3)
        gl.addWidget(self.size_hi, 2, 4)
        gl.addWidget(QLabel("Units"), 3, 0)
        gl.addWidget(self.unit, 3, 1, 1, 2)
        note = QLabel("Sizes between the two magnitudes are interpolated linearly and clamped outside them. "
                      "The expression stays editable in Layer Properties → Symbology.")
        note.setWordWrap(True)
        gl.addWidget(note, 4, 0, 1, 5)
        self.size_fixed.toggled.connect(self._toggle_size)
        lay.addWidget(g)

        # --- colour
        g = QGroupBox("Colour of compressional quadrants")
        h = QHBoxLayout(g)
        self.color_mode = QComboBox()
        self.color_mode.addItem("Single colour", "single")
        self.color_mode.addItem("By faulting type (thrust / normal / strike-slip / oblique)", "mechanism")
        self.color = QgsColorButton()
        self.color.setColor(QColor("#000000"))
        self.color_mode.currentIndexChanged.connect(
            lambda: self.color.setEnabled(self.color_mode.currentData() == "single"))
        h.addWidget(self.color_mode, 1)
        h.addWidget(self.color)
        lay.addWidget(g)

        # --- principal axes
        self.axes_box = QGroupBox("Principal axes as a point layer (P, T, B)")
        self.axes_box.setCheckable(True)
        gl = QGridLayout(self.axes_box)
        self.axis_check, self.axis_color = {}, {}
        for row, (k, text) in enumerate([("P", "P axis (pressure)"), ("T", "T axis (tension)"),
                                         ("B", "B axis (null)")]):
            self.axis_check[k] = QCheckBox(text)
            self.axis_color[k] = QgsColorButton()
            self.axis_color[k].setColor(QColor(DEFAULT_AXIS_COLORS[k]))
            self.axis_check[k].toggled.connect(self.axis_color[k].setEnabled)
            gl.addWidget(self.axis_check[k], row, 0)
            gl.addWidget(self.axis_color[k], row, 1)
        self.axes_size = _spin(0.2, 20, 1.5, 1, 0.1, " mm")
        gl.addWidget(QLabel("Point size"), 3, 0)
        gl.addWidget(self.axes_size, 3, 1)
        note = QLabel("Each axis is a coloured point where it meets the lower hemisphere of its beachball, in a "
                      "separate layer drawn on top. Its legend reads P axis / T axis / B axis. Trend and plunge "
                      "are stored in both layers.")
        note.setWordWrap(True)
        note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        gl.addWidget(note, 4, 0, 1, 3)
        gl.setColumnStretch(2, 1)
        lay.addWidget(self.axes_box)

        # --- leader lines
        self.callout_box = QGroupBox("Beachballs outside an outline polygon, with leader lines")
        self.callout_box.setCheckable(True)
        gl = QGridLayout(self.callout_box)
        expl = QLabel("Each beachball is drawn just outside the outline (e.g. a country or study-area shapefile), "
                      "joined to its epicentre by a line, so that nearby events do not hide each other. "
                      "Positions are computed for the current map scale and CRS: zoom the map to the area "
                      "first. Move a ball afterwards with the Move Feature tool; its line follows "
                      "(principal-axis points do not).")
        expl.setWordWrap(True)
        expl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        gl.addWidget(expl, 0, 0, 1, 4)
        self.outline = QgsMapLayerComboBox()
        self.outline.setFilters(POLYGON_LAYER_FILTER)
        self.outline_sel = QCheckBox("Selected features only")
        gl.addWidget(QLabel("Outline layer"), 1, 0)
        gl.addWidget(self.outline, 1, 1, 1, 2)
        gl.addWidget(self.outline_sel, 1, 3)
        self.callout_gap = _spin(0, 100, 2, 1, 0.5, " mm")
        self.callout_spacing = _spin(0, 50, 1, 1, 0.5, " mm")
        gl.addWidget(QLabel("Distance from outline"), 2, 0)
        gl.addWidget(self.callout_gap, 2, 1)
        gl.addWidget(QLabel("Space between balls"), 2, 2)
        gl.addWidget(self.callout_spacing, 2, 3)
        self.leader_color = QgsColorButton()
        self.leader_color.setColor(QColor("#404040"))
        self.leader_width = _spin(0.05, 5, 0.25, 2, 0.05, " mm")
        gl.addWidget(QLabel("Line colour"), 3, 0)
        gl.addWidget(self.leader_color, 3, 1)
        gl.addWidget(QLabel("Line width"), 3, 2)
        gl.addWidget(self.leader_width, 3, 3)
        self.epicentre_size = _spin(0, 20, EPICENTRE_SIZE, 1, 0.5, " mm")
        self.epicentre_size.setSpecialValueText("none")
        gl.addWidget(QLabel("Epicentre star (black)"), 4, 0)
        gl.addWidget(self.epicentre_size, 4, 1)
        gl.setColumnStretch(1, 1)
        lay.addWidget(self.callout_box)

        # --- numbering / legend
        self.numbered = QGroupBox("Number events for the legend (print layouts / JPG export)")
        self.numbered.setCheckable(True)
        f = QFormLayout(self.numbered)
        f.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        expl = QLabel("Each beachball gets an index; the layer's legend lists one entry per event. Add a "
                      "Legend item to your own print layout and these entries appear there. Entries, "
                      "fonts and columns stay editable in the layout and in Layer Properties.")
        expl.setWordWrap(True)
        expl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        f.addRow(expl)
        self.index_order = QComboBox()
        self.index_order.addItem("By time (oldest = 1)", "time")
        self.index_order.addItem("By magnitude (largest = 1)", "magnitude")
        f.addRow("Index order", self.index_order)
        self.legend_template = QLineEdit()
        self.legend_template.setPlaceholderText(DEFAULT_LEGEND_TEMPLATE)
        self.legend_template.setToolTip("Python format text. Fields: " + TEMPLATE_FIELDS +
                                        "\nExamples: {idx}  {date}  Mw {mag:.1f}\n"
                                        "{idx}. {date} {time}  M{mag:.1f}  {depth:.0f} km  {region}")
        f.addRow("Legend text", self.legend_template)
        fields = QLabel("Fields: " + TEMPLATE_FIELDS)
        fields.setWordWrap(True)
        fields.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        f.addRow(fields)
        hl = QHBoxLayout()
        self.show_labels = QCheckBox("Show index labels on the map, size")
        self.label_size = _spin(3, 48, 8, 1, 0.5, " pt")
        hl.addWidget(self.show_labels)
        hl.addWidget(self.label_size)
        hl.addStretch()
        f.addRow(hl)
        self.show_labels.toggled.connect(self.label_size.setEnabled)
        lay.addWidget(self.numbered)

        # --- output
        g = QGroupBox("Output")
        f = QFormLayout(g)
        self.out_dir = QgsFileWidget()
        self.out_dir.setStorageMode(FILE_WIDGET_DIRECTORY)
        f.addRow("Folder", self.out_dir)
        f.addRow("", QLabel("A GeoPackage and an svg/ folder of beachballs are written here."))
        self.layer_name = QLineEdit()
        self.layer_name.setPlaceholderText("automatic")
        f.addRow("Layer name", self.layer_name)
        lay.addWidget(g)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for combo in body.findChildren(QComboBox):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
        scroll.setWidget(body)
        outer = QVBoxLayout(self)
        outer.addWidget(scroll)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Plot")
        bb.accepted.connect(self._run)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)
        self.resize(720, 880)

    def _toggle_visible(self, visible):
        self.setVisible(visible)
        if visible:
            self.raise_()
            self.activateWindow()

    def _toggle_area(self, on):
        self.extent.setEnabled(not on)
        self.poly.setEnabled(on)
        self.poly_sel.setEnabled(on)

    def _toggle_size(self):
        fixed = self.size_fixed.isChecked()
        self.size.setEnabled(fixed)
        for w in (self.mag_lo, self.mag_hi, self.size_lo, self.size_hi):
            w.setEnabled(not fixed)

    def _db_mode_changed(self, *_):
        es_only = self.source.currentData() == SOURCE_EARTHSCOPE
        self.db_mode.setEnabled(not es_only)
        self.csv.setEnabled(not es_only and self.db_mode.currentData() == "local")
        self._update_coverage()

    def _csv_path(self):
        """CSV to read, or None for the GitHub database."""
        return self.csv.filePath() if self.db_mode.currentData() == "local" else None

    def _update_coverage(self, *_):
        if self.source.currentData() == SOURCE_EARTHSCOPE:
            self.coverage.setText("All events will be downloaded from EarthScope.")
            return
        path = self._csv_path()
        if path is None:
            path = catalog.online_database_path()
            if not os.path.isfile(path):
                self.coverage.setText("The database (~25 MB) is downloaded from GitHub on the first run "
                                      "and cached; it is checked for updates once a day.")
                return
        if not path or not os.path.isfile(path):
            self.coverage.setText("<i>Choose the local CSV file.</i>")
            return
        try:
            a, b = catalog.local_coverage(path)
        except Exception as ex:   # noqa: BLE001
            self.coverage.setText("<span style='color:#b00'>Cannot read file: %s</span>" % ex)
            return
        txt = "Database coverage: <b>%s</b> → <b>%s</b>." % (a.strftime("%Y-%m-%d %H:%M"), b.strftime("%Y-%m-%d %H:%M"))
        if self.source.currentData() == SOURCE_LOCAL_PLUS:
            txt += " Requested dates outside this window are fetched from EarthScope."
        if not os.path.exists(catalog.exponents_path_for(path)):
            txt += ("<br><span style='color:#b60'>No %s next to it: magnitudes fall back to max(mb, Ms).</span>"
                    % os.path.basename(catalog.exponents_path_for(path)))
        self.coverage.setText(txt)

    # ------------------------------------------------------------ settings
    def _load_settings(self):
        s = QgsSettings()
        self.csv.setFilePath(s.value(KEY + "csv", ""))
        self.db_mode.setCurrentIndex(max(0, self.db_mode.findData(s.value(KEY + "db_mode", "github"))))
        self.source.setCurrentIndex(max(0, self.source.findData(int(s.value(KEY + "source", SOURCE_LOCAL_PLUS)))))
        today = QDate.currentDate()
        self.start.setDate(QDate.fromString(s.value(KEY + "start", today.addYears(-1).toString("yyyy-MM-dd")),
                                            "yyyy-MM-dd"))
        self.end.setDate(QDate.fromString(s.value(KEY + "end", today.toString("yyyy-MM-dd")), "yyyy-MM-dd"))
        for name in ("mag_min", "mag_max", "dep_min", "dep_max", "size", "mag_lo", "mag_hi", "size_lo", "size_hi"):
            w = getattr(self, name)
            w.setValue(float(s.value(KEY + name, w.value())))
        (self.size_mag if s.value(KEY + "size_mode", "magnitude") == "magnitude" else self.size_fixed).setChecked(True)
        self.unit.setCurrentText(s.value(KEY + "unit", "Millimeters"))
        self.color_mode.setCurrentIndex(max(0, self.color_mode.findData(s.value(KEY + "color_mode", "single"))))
        self.color.setColor(QColor(s.value(KEY + "color", "#000000")))
        self.color.setEnabled(self.color_mode.currentData() == "single")
        self.axes_box.setChecked(s.value(KEY + "axes_on", False, type=bool))
        for k in "PTB":
            self.axis_check[k].setChecked(s.value(KEY + "axis_" + k, k in "PT", type=bool))
            self.axis_color[k].setColor(QColor(s.value(KEY + "axis_color_" + k, DEFAULT_AXIS_COLORS[k])))
            self.axis_color[k].setEnabled(self.axis_check[k].isChecked())
        self.axes_size.setValue(float(s.value(KEY + "axes_size", 1.5)))
        self.callout_box.setChecked(s.value(KEY + "callout_on", False, type=bool))
        for name, default in (("callout_gap", 2.0), ("callout_spacing", 1.0), ("leader_width", 0.25)):
            getattr(self, name).setValue(float(s.value(KEY + name, default)))
        # stored under its own key: sizes saved for 0.5.0's smaller marker must not shrink the star
        self.epicentre_size.setValue(float(s.value(KEY + "epicentre_star_size", EPICENTRE_SIZE)))
        self.leader_color.setColor(QColor(s.value(KEY + "leader_color", "#404040")))
        self.numbered.setChecked(s.value(KEY + "numbered", True, type=bool))
        self.index_order.setCurrentIndex(max(0, self.index_order.findData(s.value(KEY + "index_order", "time"))))
        self.legend_template.setText(s.value(KEY + "legend_template", DEFAULT_LEGEND_TEMPLATE))
        self.show_labels.setChecked(s.value(KEY + "show_labels", True, type=bool))
        self.label_size.setValue(float(s.value(KEY + "label_size", 8.0)))
        default_out = os.path.join(QgsProject.instance().homePath() or os.path.expanduser("~"), "focal_mechanisms")
        self.out_dir.setFilePath(s.value(KEY + "out_dir", default_out))
        self._toggle_area(False)
        self._toggle_size()
        self._db_mode_changed()

    def _save_settings(self, o):
        s = QgsSettings()
        s.setValue(KEY + "csv", self.csv.filePath())
        s.setValue(KEY + "db_mode", self.db_mode.currentData())
        s.setValue(KEY + "source", self.source.currentData())
        s.setValue(KEY + "start", self.start.date().toString("yyyy-MM-dd"))
        s.setValue(KEY + "end", self.end.date().toString("yyyy-MM-dd"))
        for name in ("mag_min", "mag_max", "dep_min", "dep_max", "size", "mag_lo", "mag_hi", "size_lo", "size_hi"):
            s.setValue(KEY + name, getattr(self, name).value())
        s.setValue(KEY + "size_mode", o["size_mode"])
        s.setValue(KEY + "unit", o["unit"])
        s.setValue(KEY + "color_mode", o["color_mode"])
        s.setValue(KEY + "color", o["color"])
        s.setValue(KEY + "axes_on", self.axes_box.isChecked())
        for k in "PTB":
            s.setValue(KEY + "axis_" + k, self.axis_check[k].isChecked())
            s.setValue(KEY + "axis_color_" + k, o["axes_colors"][k])
        s.setValue(KEY + "axes_size", o["axes_size"])
        s.setValue(KEY + "callout_on", self.callout_box.isChecked())
        for name in ("callout_gap", "callout_spacing", "leader_width"):
            s.setValue(KEY + name, getattr(self, name).value())
        s.setValue(KEY + "epicentre_star_size", self.epicentre_size.value())
        s.setValue(KEY + "leader_color", o["leader_color"])
        s.setValue(KEY + "numbered", o["numbered"])
        s.setValue(KEY + "index_order", self.index_order.currentData())
        s.setValue(KEY + "legend_template", o["legend_template"])
        s.setValue(KEY + "show_labels", o["show_labels"])
        s.setValue(KEY + "label_size", o["label_size"])
        s.setValue(KEY + "out_dir", self.out_dir.filePath())

    # ------------------------------------------------------------ run
    def _error(self, msg):
        self.iface.messageBar().pushWarning("Focal Mechanisms", msg)

    @staticmethod
    def _union(lyr, selected, crs, what="polygon"):
        """Union of a polygon layer's (selected) features in crs."""
        if lyr is None:
            raise ValueError("Choose the %s layer." % what)
        feats = lyr.selectedFeatures() if selected else lyr.getFeatures()
        geoms = [f.geometry() for f in feats if f.hasGeometry()]
        if not geoms:
            raise ValueError("The %s layer has no (selected) features." % what)
        g = QgsGeometry.unaryUnion(geoms)
        if lyr.crs() != crs:
            g.transform(QgsCoordinateTransform(lyr.crs(), crs, QgsProject.instance()))
        return g

    def _polygon_wkt(self):
        return self._union(self.poly.currentLayer(), self.poly_sel.isChecked(), WGS84).asWkt()

    def _callout_params(self, style):
        """Placement of the beachballs outside the outline, in the map canvas's CRS and at its scale."""
        ms = self.iface.mapCanvas().mapSettings()
        crs = ms.destinationCrs()
        outline = self._union(self.outline.currentLayer(), self.outline_sel.isChecked(), crs, "outline")
        ctx = QgsRenderContext.fromMapSettings(ms)
        per_size = ctx.convertToMapUnits(1.0, _unit(style["unit"]))
        per_mm = ctx.convertToMapUnits(1.0, _unit("Millimeters"))
        if not per_size > 0 or not per_mm > 0:
            raise ValueError("Cannot read the map scale; show the map canvas first.")
        keys = ("size_mode", "size", "mag_lo", "mag_hi", "size_lo", "size_hi")
        return dict({k: style[k] for k in keys}, outline_wkt=outline.asWkt(), crs_wkt=crs.toWkt(),
                    transform_context=QgsProject.instance().transformContext(), units_per_size=per_size,
                    units_per_mm=per_mm, gap_mm=self.callout_gap.value(),
                    spacing_mm=self.callout_spacing.value())

    def _run(self):
        src = self.source.currentData()
        csv_path = self._csv_path()
        start = self.start.date().toPyDate()
        end = self.end.date().toPyDate()
        try:
            if src != SOURCE_EARTHSCOPE and csv_path is not None and not os.path.isfile(csv_path):
                raise ValueError("The local CSV file does not exist.")
            if end.year < catalog.FIRST_YEAR:
                raise ValueError("The catalogue starts in %d; choose a later time range." % catalog.FIRST_YEAR)
            if start > end:
                raise ValueError("The start date is after the end date.")
            if self.mag_min.value() > self.mag_max.value() or self.dep_min.value() > self.dep_max.value():
                raise ValueError("A minimum filter value is larger than its maximum.")
            template = self.legend_template.text().strip() or DEFAULT_LEGEND_TEMPLATE
            if self.numbered.isChecked():
                problem = check_template(template)
                if problem:
                    raise ValueError(problem)
            if self.size_mag.isChecked() and self.mag_lo.value() >= self.mag_hi.value():
                raise ValueError("For magnitude scaling the first Mw must be smaller than the second.")
            if self.axes_box.isChecked() and not any(c.isChecked() for c in self.axis_check.values()):
                raise ValueError("Tick at least one principal axis (P, T or B), or untick the axes section.")
            out_dir = self.out_dir.filePath()
            if not out_dir:
                raise ValueError("Choose an output folder.")
            os.makedirs(out_dir, exist_ok=True)
            polygon_wkt, ext = None, None
            if self.use_poly.isChecked():
                polygon_wkt = self._polygon_wkt()
            else:
                r = self.extent.outputExtent()
                if r.isEmpty():
                    raise ValueError("The area is empty.")
                ext = (r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum())
        except (ValueError, OSError) as ex:
            self._error(str(ex))
            return

        style = dict(size_mode="fixed" if self.size_fixed.isChecked() else "magnitude", size=self.size.value(),
                     mag_lo=self.mag_lo.value(), mag_hi=self.mag_hi.value(), size_lo=self.size_lo.value(),
                     size_hi=self.size_hi.value(), unit=self.unit.currentText(),
                     color_mode=self.color_mode.currentData(), color=self.color.color().name(),
                     numbered=self.numbered.isChecked(), legend_template=template,
                     show_labels=self.show_labels.isChecked(), label_size=self.label_size.value(),
                     axes_colors={k: self.axis_color[k].color().name() for k in "PTB"},
                     axes_size=self.axes_size.value(), leader_color=self.leader_color.color().name(),
                     leader_width=self.leader_width.value(), epicentre_size=self.epicentre_size.value())
        try:
            callout = self._callout_params(style) if self.callout_box.isChecked() else None
        except ValueError as ex:
            self._error(str(ex))
            return
        axes = "".join(k for k in "PTB" if self.axis_check[k].isChecked()) if self.axes_box.isChecked() else ""
        name = self.layer_name.text().strip() or "Focal mechanisms %s to %s" % (start, end)
        params = dict(csv_path=csv_path, source=src, start=start, end=end, extent=ext, polygon_wkt=polygon_wkt,
                      mag_min=self.mag_min.value(), mag_max=self.mag_max.value(),
                      depth_min=self.dep_min.value(), depth_max=self.dep_max.value(),
                      out_dir=out_dir, layer_name=name, index_order=self.index_order.currentData(),
                      axes=axes, callout=callout)
        self._save_settings(style)
        self.run_callback(params, style)
        self.hide()
