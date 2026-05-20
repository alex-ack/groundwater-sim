import csv
from typing import Any, Dict
from qgis.core import (
    QgsProcessingAlgorithm,
    QgsProcessingParameterExtent,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterString,
    QgsProcessingParameterNumber,
    QgsProcessingParameterFileDestination,
    QgsProcessingParameterCrs,
    QgsCoordinateTransform, QgsCoordinateReferenceSystem, QgsProject,
    QgsFields, QgsField, QgsFeature, QgsGeometry, QgsPointXY,
    QgsWkbTypes, QgsProcessing, QgsProcessingException,
)
from qgis.PyQt.QtCore import QCoreApplication, QVariant

from ..core.usgs import fetch_groundwater_sites, fetch_gw_daily, UsgsError


class FetchUsgsSitesAlgorithm(QgsProcessingAlgorithm):
    P_EXTENT = "EXTENT"
    P_EXTENT_CRS = "EXTENT_CRS"
    P_API_KEY = "API_KEY"
    P_MAX = "MAX_SITES"
    P_OUT = "OUTPUT"

    def name(self):           return "fetch_usgs_sites"
    def displayName(self):    return self.tr("Fetch USGS groundwater monitoring sites")
    def group(self):          return self.tr("USGS data")
    def groupId(self):        return "usgs"
    def createInstance(self): return FetchUsgsSitesAlgorithm()
    def tr(self, s):          return QCoreApplication.translate("GwSim", s)

    def shortHelpString(self):
        return self.tr(
            "Queries api.waterdata.usgs.gov for groundwater sites in the extent. "
            "Output is a WGS84 point layer with site metadata. Anonymous use works "
            "for small queries; for heavier use get a free key at "
            "https://api.waterdata.usgs.gov/signup/."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterExtent(
            self.P_EXTENT, self.tr("Bounding box (reprojected to WGS84)")))
        self.addParameter(QgsProcessingParameterCrs(
            self.P_EXTENT_CRS, self.tr("Extent CRS"), defaultValue="EPSG:4326"))
        self.addParameter(QgsProcessingParameterString(
            self.P_API_KEY, self.tr("API key"), defaultValue="", optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_MAX, self.tr("Max sites"),
            type=QgsProcessingParameterNumber.Integer,
            defaultValue=500, minValue=1, maxValue=5000))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.P_OUT, self.tr("USGS groundwater sites"),
            type=QgsProcessing.TypeVectorPoint))

    def processAlgorithm(self, parameters, context, feedback) -> Dict[str, Any]:
        extent = self.parameterAsExtent(parameters, self.P_EXTENT, context)
        ext_crs = self.parameterAsCrs(parameters, self.P_EXTENT_CRS, context)
        api_key = self.parameterAsString(parameters, self.P_API_KEY, context) or None
        max_sites = self.parameterAsInt(parameters, self.P_MAX, context)

        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        if ext_crs.isValid() and ext_crs != wgs84:
            xform = QgsCoordinateTransform(ext_crs, wgs84, QgsProject.instance())
            sw = xform.transform(QgsPointXY(extent.xMinimum(), extent.yMinimum()))
            ne = xform.transform(QgsPointXY(extent.xMaximum(), extent.yMaximum()))
            bbox = (sw.x(), sw.y(), ne.x(), ne.y())
        else:
            bbox = (extent.xMinimum(), extent.yMinimum(),
                    extent.xMaximum(), extent.yMaximum())

        feedback.pushInfo(f"Querying USGS for groundwater sites in {bbox}")
        try:
            sites = fetch_groundwater_sites(bbox, api_key=api_key, max_sites=max_sites)
        except UsgsError as e:
            raise QgsProcessingException(str(e))

        feedback.pushInfo(f"Got {len(sites)} sites.")

        fields = QgsFields()
        fields.append(QgsField("site_id", QVariant.String))
        fields.append(QgsField("name", QVariant.String))
        fields.append(QgsField("alt_m", QVariant.Double))
        fields.append(QgsField("alt_datum", QVariant.String))
        fields.append(QgsField("state", QVariant.String))
        fields.append(QgsField("county", QVariant.String))

        sink, dest_id = self.parameterAsSink(
            parameters, self.P_OUT, context, fields, QgsWkbTypes.Point, wgs84)
        if sink is None:
            raise QgsProcessingException("could not create sink")

        for s in sites:
            f = QgsFeature(fields)
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(s.lon, s.lat)))
            f.setAttributes([s.monitoring_location_id, s.name,
                             s.altitude_m if s.altitude_m is not None else None,
                             s.altitude_datum or "",
                             s.state or "", s.county or ""])
            sink.addFeature(f)

        return {self.P_OUT: dest_id}


class FetchUsgsLevelsAlgorithm(QgsProcessingAlgorithm):
    P_SITES = "SITES"
    P_START = "START"
    P_END = "END"
    P_API_KEY = "API_KEY"
    P_OUT = "OUTPUT"

    def name(self):           return "fetch_usgs_levels"
    def displayName(self):    return self.tr("Fetch USGS daily groundwater levels (CSV)")
    def group(self):          return self.tr("USGS data")
    def groupId(self):        return "usgs"
    def createInstance(self): return FetchUsgsLevelsAlgorithm()
    def tr(self, s):          return QCoreApplication.translate("GwSim", s)

    def shortHelpString(self):
        return self.tr(
            "Fetches daily depth-to-water (pcode 72019) from api.waterdata.usgs.gov "
            "/daily for one or more sites. Falls back to /field-measurements if "
            "/daily returns nothing. Site IDs accept 'USGS-' prefix or bare. "
            "Note: many GW sites do not yet have time-series data populated in the "
            "modernized API (migration ongoing)."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterString(
            self.P_SITES,
            self.tr("Site IDs (comma-separated, e.g. USGS-340512117284401,USGS-340718117231101)")))
        self.addParameter(QgsProcessingParameterString(
            self.P_START, self.tr("Start date (YYYY-MM-DD)"),
            defaultValue="", optional=True))
        self.addParameter(QgsProcessingParameterString(
            self.P_END, self.tr("End date (YYYY-MM-DD)"),
            defaultValue="", optional=True))
        self.addParameter(QgsProcessingParameterString(
            self.P_API_KEY, self.tr("API key"),
            defaultValue="", optional=True))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.P_OUT, self.tr("Output CSV"), fileFilter="CSV (*.csv)"))

    def processAlgorithm(self, parameters, context, feedback) -> Dict[str, Any]:
        sites_str = self.parameterAsString(parameters, self.P_SITES, context).strip()
        start = self.parameterAsString(parameters, self.P_START, context).strip() or None
        end   = self.parameterAsString(parameters, self.P_END, context).strip() or None
        api_key = self.parameterAsString(parameters, self.P_API_KEY, context) or None
        out_path = self.parameterAsFileOutput(parameters, self.P_OUT, context)

        site_ids = [s.strip() for s in sites_str.split(",") if s.strip()]
        if not site_ids:
            raise QgsProcessingException("no site IDs provided")

        all_rows = []
        for i, sid in enumerate(site_ids, start=1):
            feedback.pushInfo(f"[{i}/{len(site_ids)}] Fetching {sid}")
            try:
                readings = fetch_gw_daily(sid, start_date=start, end_date=end,
                                          api_key=api_key)
            except UsgsError as e:
                feedback.reportError(f"  {sid}: {e}")
                continue
            feedback.pushInfo(f"  {len(readings)} records")
            for r in readings:
                value_m = r.value * 0.3048 if r.unit.lower() in ("ft", "feet") else r.value
                all_rows.append({
                    "site_id": r.monitoring_location_id,
                    "date": r.time,
                    "depth_to_water_m": value_m,
                    "original_value": r.value,
                    "unit": r.unit,
                    "parameter_code": r.parameter_code,
                    "approval": r.approval_status or "",
                })
            feedback.setProgress(int(100 * i / len(site_ids)))

        with open(out_path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=[
                "site_id", "date", "depth_to_water_m",
                "original_value", "unit", "parameter_code", "approval"])
            w.writeheader()
            w.writerows(all_rows)

        feedback.pushInfo(f"Wrote {len(all_rows)} rows to {out_path}")
        return {self.P_OUT: out_path}
