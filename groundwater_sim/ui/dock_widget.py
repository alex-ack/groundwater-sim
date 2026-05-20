import processing

from qgis.PyQt.QtCore import Qt, QVariant
from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QLabel, QGroupBox, QMessageBox, QLineEdit, QSpinBox,
)
from qgis.core import (
    QgsCoordinateTransform, QgsCoordinateReferenceSystem, QgsProject,
    QgsPointXY, QgsFeature, QgsGeometry, QgsField, QgsVectorLayer,
)

from ..core.usgs import fetch_groundwater_sites, UsgsError


class GroundwaterDockWidget(QDockWidget):
    def __init__(self, iface):
        super().__init__("Groundwater Simulator", iface.mainWindow())
        self.iface = iface
        self.setObjectName("GroundwaterSimDock")
        self._build_ui()

    def _build_ui(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 8, 8, 8)

        v.addWidget(QLabel("<b>Groundwater Simulator</b>"))
        v.addWidget(QLabel(
            "<small>Full functionality in Processing Toolbox &rarr; Groundwater Simulator</small>"))

        alg_box = QGroupBox("Open algorithm dialog")
        ah = QVBoxLayout(alg_box)
        for alg_id, label in [
            ("groundwater_sim:simulate", "Run simulation"),
            ("groundwater_sim:fetch_usgs_sites", "Fetch USGS sites"),
            ("groundwater_sim:fetch_usgs_levels", "Fetch USGS daily levels"),
            ("groundwater_sim:compare_at_wells", "Compare sim vs obs"),
            ("groundwater_sim:sensitivity", "Sensitivity sweep"),
        ]:
            b = QPushButton(label)
            b.clicked.connect(lambda _, a=alg_id: processing.execAlgorithmDialog(a))
            ah.addWidget(b)
        v.addWidget(alg_box)

        usgs_box = QGroupBox("Quick: USGS sites in canvas extent")
        uh = QVBoxLayout(usgs_box)
        h_key = QHBoxLayout()
        h_key.addWidget(QLabel("API key:"))
        self.ed_key = QLineEdit(); self.ed_key.setPlaceholderText("(optional)")
        h_key.addWidget(self.ed_key)
        uh.addLayout(h_key)
        h_max = QHBoxLayout()
        h_max.addWidget(QLabel("Max sites:"))
        self.sp_max = QSpinBox(); self.sp_max.setRange(1, 5000); self.sp_max.setValue(200)
        h_max.addWidget(self.sp_max)
        uh.addLayout(h_max)
        btn_usgs = QPushButton("Fetch from USGS")
        btn_usgs.clicked.connect(self.fetch_usgs_quick)
        uh.addWidget(btn_usgs)
        v.addWidget(usgs_box)

        self.status = QLabel("ready")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#666;font-size:11px;")
        v.addWidget(self.status)

        v.addStretch()
        self.setWidget(w)

    def fetch_usgs_quick(self):
        canvas = self.iface.mapCanvas()
        extent = canvas.extent()
        crs = canvas.mapSettings().destinationCrs()
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")

        if crs != wgs84:
            xform = QgsCoordinateTransform(crs, wgs84, QgsProject.instance())
            sw = xform.transform(QgsPointXY(extent.xMinimum(), extent.yMinimum()))
            ne = xform.transform(QgsPointXY(extent.xMaximum(), extent.yMaximum()))
            bbox = (sw.x(), sw.y(), ne.x(), ne.y())
        else:
            bbox = (extent.xMinimum(), extent.yMinimum(),
                    extent.xMaximum(), extent.yMaximum())

        if (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]) > 100:
            ans = QMessageBox.question(self, "Large extent",
                "The canvas extent spans a large area. Continue?")
            if ans != QMessageBox.Yes:
                return

        self.status.setText("Fetching...")
        api_key = self.ed_key.text().strip() or None
        try:
            sites = fetch_groundwater_sites(bbox, api_key=api_key,
                                            max_sites=self.sp_max.value())
        except UsgsError as e:
            self.status.setText(f"error: {e}")
            return

        if not sites:
            self.status.setText("no GW sites in extent")
            return

        layer = QgsVectorLayer("Point?crs=EPSG:4326", "USGS GW sites", "memory")
        prov = layer.dataProvider()
        prov.addAttributes([
            QgsField("site_id", QVariant.String),
            QgsField("name", QVariant.String),
            QgsField("alt_m", QVariant.Double),
            QgsField("alt_datum", QVariant.String),
            QgsField("state", QVariant.String),
            QgsField("county", QVariant.String),
        ])
        layer.updateFields()
        for s in sites:
            feat = QgsFeature()
            feat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(s.lon, s.lat)))
            feat.setAttributes([s.monitoring_location_id, s.name,
                                s.altitude_m, s.altitude_datum or "",
                                s.state or "", s.county or ""])
            prov.addFeature(feat)
        layer.updateExtents()
        QgsProject.instance().addMapLayer(layer)
        self.status.setText(f"loaded {len(sites)} sites")
