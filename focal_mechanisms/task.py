"""Background task: collect focal mechanisms, write SVG beachballs and a GeoPackage."""
import datetime as dt
import os
import re

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransformContext, QgsFeature,
                       QgsFeedback, QgsField, QgsFields, QgsGeometry, QgsMessageLog, QgsPoint, QgsPointXY,
                       QgsTask,
                       QgsVectorFileWriter)
from qgis.PyQt.QtCore import QDateTime, QTimeZone, QVariant

from . import catalog
from .beachball import beachball_svg, mechanism_type, principal_axes, trend_plunge
from .compat import MSG_INFO, TASK_CAN_CANCEL, WKB_POINT, WRITER_NO_ERROR

LOG_TAG = "Focal Mechanisms"
SOURCE_LOCAL_PLUS = 0     # local CSV, fetch dates it does not cover from EarthScope
SOURCE_LOCAL = 1          # local CSV only
SOURCE_EARTHSCOPE = 2     # EarthScope only


def log(msg, level=MSG_INFO):
    QgsMessageLog.logMessage(msg, LOG_TAG, level)


def _field(name, kind, length=0):
    try:   # QGIS >= 3.38 prefers QMetaType
        from qgis.PyQt.QtCore import QMetaType
        t = {"str": QMetaType.Type.QString, "float": QMetaType.Type.Double,
             "datetime": QMetaType.Type.QDateTime, "int": QMetaType.Type.Int}[kind]
        return QgsField(name, t, len=length)
    except (TypeError, AttributeError):
        t = {"str": QVariant.String, "float": QVariant.Double, "datetime": QVariant.DateTime, "int": QVariant.Int}[kind]
        return QgsField(name, t, len=length)


FIELDS = [("idx", "int", 0), ("event_id", "str", 20), ("time_utc", "datetime", 0), ("date", "str", 10), ("lat", "float", 0),
          ("lon", "float", 0), ("depth_km", "float", 0), ("mag", "float", 0), ("mag_type", "str", 4),
          ("mb", "float", 0), ("ms", "float", 0), ("strike1", "float", 0), ("dip1", "float", 0),
          ("rake1", "float", 0), ("strike2", "float", 0), ("dip2", "float", 0), ("rake2", "float", 0),
          ("mech_type", "str", 12), ("p_trend", "float", 0), ("p_plunge", "float", 0), ("t_trend", "float", 0),
          ("t_plunge", "float", 0), ("b_trend", "float", 0), ("b_plunge", "float", 0),
          ("region", "str", 64), ("source", "str", 12), ("svg_path", "str", 254)]


class _Feedback(QgsFeedback):
    def __init__(self, task):
        super().__init__()
        self.task = task

    def isCanceled(self):
        return self.task.isCanceled()


class FocalTask(QgsTask):
    """params: csv_path, source, start (date), end (date), extent (xmin,ymin,xmax,ymax in EPSG:4326)
    or None, polygon_wkt (EPSG:4326) or None, mag_min, mag_max, depth_min, depth_max, out_dir, layer_name,
    axes ("" | "pt" | "ptb": principal axes drawn on the beachballs)."""

    def __init__(self, params, on_done):
        super().__init__("Focal mechanisms: %s → %s" % (params["start"], params["end"]), TASK_CAN_CANCEL)
        self.p = params
        self.on_done = on_done
        self.gpkg_path = None
        self.count = 0
        self.stats = {}
        self.error = None

    # -- helpers -------------------------------------------------------
    def _collect(self, fb):
        p = self.p
        if p["end"] < catalog.MIN_DATE:
            log("The time range ends before %d; nothing to plot." % catalog.FIRST_YEAR)
            return []
        start = dt.datetime.combine(max(p["start"], catalog.MIN_DATE), dt.time.min)
        end = dt.datetime.combine(p["end"], dt.time.max)
        events, have = [], set()

        if p["source"] in (SOURCE_LOCAL_PLUS, SOURCE_LOCAL):
            self.setProgress(1)
            csv_path = p.get("csv_path")
            if not csv_path:     # online database hosted on GitHub
                csv_path = catalog.ensure_online_database(
                    fb, log, lambda got, total: self.setProgress(1 + 4 * got / total) if total > 0 else None)
            local = catalog.load_local(csv_path, fb)
            if self.isCanceled():
                return None
            cov = (min(e.time for e in local), max(e.time for e in local)) if local else (None, None)
            for e in local:
                if start <= e.time <= end:
                    events.append(e)
                    have.add(e.event_id)
            self.stats["local_in_time_range"] = len(events)
            log("Local database: %d events in range (coverage %s → %s)" % (len(events), *cov))
        else:
            cov = (None, None)

        if p["source"] in (SOURCE_LOCAL_PLUS, SOURCE_EARTHSCOPE):
            gaps = catalog.missing_intervals(start, end, *cov)
            gaps = [(a, b) for a, b in gaps if b.year >= catalog.FIRST_YEAR and a <= dt.datetime.now()]
            years = sorted({y for a, b in gaps for y in range(max(a.year, catalog.FIRST_YEAR),
                                                              min(b.year, dt.date.today().year) + 1)})
            added = 0
            for i, y in enumerate(years):
                if self.isCanceled():
                    return None
                self.setProgress(5 + 25 * i / max(1, len(years)))
                log("Fetching %d from EarthScope" % y)
                for e in catalog.parse_earthscope(catalog.fetch_earthscope_year(y, fb, log)):
                    if e.event_id in have:
                        continue
                    # the local database has priority: only take events outside its coverage
                    outside = cov[0] is None or e.time < cov[0] or e.time > cov[1]
                    if outside and start <= e.time <= end:
                        events.append(e)
                        have.add(e.event_id)
                        added += 1
            self.stats["earthscope_in_time_range"] = added
            if years:
                log("EarthScope: %d additional events from years %s" % (added, ", ".join(map(str, years))))
        return events

    def _spatial_filter(self, events):
        p = self.p
        engine = None
        if p.get("polygon_wkt"):
            g = QgsGeometry.fromWkt(p["polygon_wkt"])
            engine = QgsGeometry.createGeometryEngine(g.constGet())
            engine.prepareGeometry()
            bb = g.boundingBox()
            ext = (bb.xMinimum(), bb.yMinimum(), bb.xMaximum(), bb.yMaximum())
        else:
            ext = p.get("extent")
        out = []
        for e in events:
            if not (p["mag_min"] <= e.mw <= p["mag_max"] and p["depth_min"] <= e.depth <= p["depth_max"]):
                continue
            lon = e.lon
            if ext:
                xmin, ymin, xmax, ymax = ext
                if not ymin <= e.lat <= ymax:
                    continue
                for cand in (lon, lon + 360, lon - 360):   # extents that cross the antimeridian
                    if xmin <= cand <= xmax:
                        lon = cand
                        break
                else:
                    continue
            if engine is not None:
                if not engine.intersects(QgsPoint(lon, e.lat)):
                    continue
            e.x = lon      # plotting longitude (may be shifted by 360 across the dateline)
            out.append(e)
        return out

    def _output_paths(self):
        out_dir = self.p["out_dir"]
        svg_dir = os.path.join(out_dir, "svg")
        os.makedirs(svg_dir, exist_ok=True)
        base = re.sub(r"[^A-Za-z0-9_.-]+", "_", self.p["layer_name"]).strip("_") or "focal_mechanisms"
        gpkg = os.path.join(out_dir, base + ".gpkg")
        i = 1
        while os.path.exists(gpkg):
            gpkg = os.path.join(out_dir, "%s_%d.gpkg" % (base, i))
            i += 1
        return svg_dir, gpkg

    # -- QgsTask -------------------------------------------------------
    def run(self):
        try:
            fb = _Feedback(self)
            events = self._collect(fb)
            if events is None:
                return False
            events = self._spatial_filter(events)
            if self.p.get("index_order") == "magnitude":
                events.sort(key=lambda e: (-e.mw, e.time))
            else:
                events.sort(key=lambda e: e.time)
            self.count = len(events)
            if not events:
                return True

            svg_dir, gpkg = self._output_paths()
            fields = QgsFields()
            for name, kind, length in FIELDS:
                fields.append(_field(name, kind, length))
            opts = QgsVectorFileWriter.SaveVectorOptions()
            opts.driverName = "GPKG"
            opts.layerName = "focal_mechanisms"
            writer = QgsVectorFileWriter.create(gpkg, fields, WKB_POINT,
                                                QgsCoordinateReferenceSystem("EPSG:4326"),
                                                QgsCoordinateTransformContext(), opts)
            if writer.hasError() != WRITER_NO_ERROR:
                raise RuntimeError(writer.errorMessage())

            for i, e in enumerate(events):
                if self.isCanceled():
                    del writer
                    return False
                self.setProgress(30 + 70 * i / len(events))
                safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", e.event_id) or "ev%d" % i
                axes = self.p.get("axes") or ""
                svg_path = os.path.join(svg_dir, "%s%s.svg" % (safe_id, "_" + axes if axes else ""))
                if not os.path.exists(svg_path):
                    with open(svg_path, "w", encoding="utf-8") as f:
                        f.write(beachball_svg(e.strike1, e.dip1, e.rake1, axes=axes))
                pa, ta, ba = (trend_plunge(v) for v in principal_axes(e.strike1, e.dip1, e.rake1))
                f = QgsFeature(fields)
                f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(e.x if e.x is not None else e.lon, e.lat)))
                t = e.time
                qdt = QDateTime.fromString(t.strftime("%Y-%m-%dT%H:%M:%S"), "yyyy-MM-ddTHH:mm:ss")
                qdt.setTimeZone(QTimeZone(b"UTC"))
                f.setAttributes([i + 1, e.event_id, qdt, t.strftime("%Y-%m-%d"), e.lat, e.lon, e.depth, e.mw,
                                 e.mag_type, e.mb, e.ms, e.strike1, e.dip1, e.rake1, e.strike2, e.dip2,
                                 e.rake2, mechanism_type(e.strike1, e.dip1, e.rake1), *pa, *ta, *ba,
                                 e.region[:64],
                                 e.source, svg_path])
                writer.addFeature(f)
            del writer
            self.gpkg_path = gpkg
            return True
        except Exception as ex:   # noqa: BLE001 - reported to the user in finished()
            import traceback
            self.error = "%s\n%s" % (ex, traceback.format_exc())
            return False

    def finished(self, result):
        self.on_done(self, result)
