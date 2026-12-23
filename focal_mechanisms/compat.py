"""Enum names that differ between QGIS 3.16 … 3.44 (Qt5) and QGIS 4 (Qt6).

QGIS 4 / PyQt6 only accept fully scoped enum names (e.g. ``QgsTask.Flag.CanCancel``),
and several QGIS enums moved to the ``Qgis`` namespace. Each constant below tries
the newest spelling first and falls back to older ones.
"""
from qgis.core import (Qgis, QgsBlockingNetworkRequest, QgsMapLayerProxyModel, QgsPalLayerSettings,
                       QgsSimpleMarkerSymbolLayerBase, QgsTask, QgsVectorFileWriter, QgsWkbTypes)
from qgis.gui import QgsExtentWidget, QgsFileWidget
from qgis.PyQt.QtNetwork import QNetworkRequest

try:                                    # Qt6: QAction lives in QtGui
    from qgis.PyQt.QtGui import QAction  # noqa: F401
except ImportError:                     # Qt5
    from qgis.PyQt.QtWidgets import QAction  # noqa: F401


def _first(*paths):
    for owner, path in paths:
        obj = owner
        try:
            for part in path.split("."):
                obj = getattr(obj, part)
            return obj
        except AttributeError:
            continue
    raise AttributeError("none of %s found" % [p for _, p in paths])


POLYGON_LAYER_FILTER = _first((Qgis, "LayerFilter.PolygonLayer"),
                              (QgsMapLayerProxyModel, "Filter.PolygonLayer"),
                              (QgsMapLayerProxyModel, "PolygonLayer"))
WKB_POINT = _first((Qgis, "WkbType.Point"), (QgsWkbTypes, "Type.Point"), (QgsWkbTypes, "Point"))
GEOMETRY_POLYGON = _first((Qgis, "GeometryType.Polygon"), (QgsWkbTypes, "GeometryType.PolygonGeometry"),
                          (QgsWkbTypes, "PolygonGeometry"))
WRITER_ADD_LAYER = _first((QgsVectorFileWriter, "ActionOnExistingFile.CreateOrOverwriteLayer"),
                          (QgsVectorFileWriter, "CreateOrOverwriteLayer"))
WRITER_NO_ERROR = _first((QgsVectorFileWriter, "WriterError.NoError"), (QgsVectorFileWriter, "NoError"))
TASK_CAN_CANCEL = _first((QgsTask, "Flag.CanCancel"), (QgsTask, "CanCancel"))
NETWORK_NO_ERROR = _first((QgsBlockingNetworkRequest, "ErrorCode.NoError"), (QgsBlockingNetworkRequest, "NoError"))
HTTP_STATUS_ATTRIBUTE = _first((QNetworkRequest, "Attribute.HttpStatusCodeAttribute"),
                               (QNetworkRequest, "HttpStatusCodeAttribute"))
FILE_WIDGET_DIRECTORY = _first((QgsFileWidget, "StorageMode.GetDirectory"), (QgsFileWidget, "GetDirectory"))
EXTENT_EXPANDED_STYLE = _first((QgsExtentWidget, "WidgetStyle.ExpandedStyle"), (QgsExtentWidget, "ExpandedStyle"))
MSG_INFO = _first((Qgis, "MessageLevel.Info"), (Qgis, "Info"))
MSG_CRITICAL = _first((Qgis, "MessageLevel.Critical"), (Qgis, "Critical"))
# four-pointed star (QGIS 3.28+); older versions fall back to the five-pointed star
MARKER_FOUR_POINTED_STAR = _first((Qgis, "MarkerShape.DiamondStar"),
                                  (QgsSimpleMarkerSymbolLayerBase, "Shape.DiamondStar"),
                                  (QgsSimpleMarkerSymbolLayerBase, "DiamondStar"),
                                  (Qgis, "MarkerShape.Star"), (QgsSimpleMarkerSymbolLayerBase, "Star"))
LABEL_AROUND_POINT = _first((Qgis, "LabelPlacement.OrderedPositionsAroundPoint"),
                            (QgsPalLayerSettings, "Placement.OrderedPositionsAroundPoint"),
                            (QgsPalLayerSettings, "OrderedPositionsAroundPoint"))
