import csv
import math
from typing import Any, Dict

from qgis.core import (
    QgsProcessingAlgorithm, QgsProcessing, QgsProcessingException,
    QgsProcessingParameterRasterLayer, QgsProcessingParameterVectorLayer,
    QgsProcessingParameterField, QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFileDestination,
    QgsFields, QgsField, QgsFeature,
    QgsWkbTypes, QgsCoordinateTransform, QgsProject,
)
from qgis.PyQt.QtCore import QCoreApplication, QVariant


class CompareHeadsAtWellsAlgorithm(QgsProcessingAlgorithm):
    P_RASTER = "HEAD_RASTER"
    P_POINTS = "POINTS"
    P_OBSERVED_FIELD = "OBSERVED_FIELD"
    P_OUT_LAYER = "OUT_LAYER"
    P_OUT_CSV = "OUT_CSV"

    def name(self):           return "compare_at_wells"
    def displayName(self):    return self.tr("Compare simulated vs observed at wells")
    def group(self):          return self.tr("Analysis")
    def groupId(self):        return "analysis"
    def createInstance(self): return CompareHeadsAtWellsAlgorithm()
    def tr(self, s):          return QCoreApplication.translate("GwSim", s)

    def shortHelpString(self):
        return self.tr(
            "Samples the simulated head raster at well points and computes per-well "
            "residuals (sim - obs). Outputs a vector layer with residuals plus a "
            "summary CSV (RMSE, bias, Nash-Sutcliffe)."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer(
            self.P_RASTER, self.tr("Simulated head raster")))
        self.addParameter(QgsProcessingParameterVectorLayer(
            self.P_POINTS, self.tr("Observation wells"),
            types=[QgsProcessing.TypeVectorPoint]))
        self.addParameter(QgsProcessingParameterField(
            self.P_OBSERVED_FIELD, self.tr("Observed head field (m)"),
            parentLayerParameterName=self.P_POINTS,
            type=QgsProcessingParameterField.Numeric))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.P_OUT_LAYER, self.tr("Wells with residuals"),
            type=QgsProcessing.TypeVectorPoint))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.P_OUT_CSV, self.tr("Summary CSV"), fileFilter="CSV (*.csv)",
            optional=True, createByDefault=False))

    def processAlgorithm(self, parameters, context, feedback) -> Dict[str, Any]:
        raster = self.parameterAsRasterLayer(parameters, self.P_RASTER, context)
        points = self.parameterAsVectorLayer(parameters, self.P_POINTS, context)
        obs_field = self.parameterAsString(parameters, self.P_OBSERVED_FIELD, context)
        out_csv = self.parameterAsFileOutput(parameters, self.P_OUT_CSV, context)

        prov = raster.dataProvider()
        raster_crs = raster.crs()
        xform = None
        if points.crs() != raster_crs:
            xform = QgsCoordinateTransform(points.crs(), raster_crs, QgsProject.instance())

        fields = QgsFields()
        for f in points.fields():
            fields.append(f)
        fields.append(QgsField("simulated_m", QVariant.Double))
        fields.append(QgsField("observed_m", QVariant.Double))
        fields.append(QgsField("residual_m", QVariant.Double))

        sink, dest_id = self.parameterAsSink(
            parameters, self.P_OUT_LAYER, context, fields, QgsWkbTypes.Point, points.crs())
        if sink is None:
            raise QgsProcessingException("could not create sink")

        sims, obss = [], []
        n_total = 0
        for feat in points.getFeatures():
            n_total += 1
            geom = feat.geometry()
            if geom is None or geom.isEmpty():
                continue
            pt = geom.asPoint()
            sample_pt = xform.transform(pt) if xform else pt
            ident = prov.identify(sample_pt, 1)
            if not ident.isValid():
                continue
            results = ident.results()
            if 1 not in results or results[1] is None:
                continue
            sim = float(results[1])
            obs_raw = feat.attribute(obs_field)
            if obs_raw is None:
                continue
            try:
                obs = float(obs_raw)
            except (TypeError, ValueError):
                continue

            out_feat = QgsFeature(fields)
            out_feat.setGeometry(geom)
            attrs = list(feat.attributes()) + [sim, obs, sim - obs]
            out_feat.setAttributes(attrs)
            sink.addFeature(out_feat)
            sims.append(sim)
            obss.append(obs)

        n = len(sims)
        if n == 0:
            feedback.reportError("no valid sample/obs pairs")
            return {self.P_OUT_LAYER: dest_id}

        mean_obs = sum(obss) / n
        mean_sim = sum(sims) / n
        bias = mean_sim - mean_obs
        rmse = math.sqrt(sum((s - o) ** 2 for s, o in zip(sims, obss)) / n)
        ss_res = sum((o - s) ** 2 for s, o in zip(sims, obss))
        ss_tot = sum((o - mean_obs) ** 2 for o in obss)
        nse = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")

        feedback.pushInfo(f"N={n} (of {n_total})")
        feedback.pushInfo(f"mean obs:  {mean_obs:.3f} m")
        feedback.pushInfo(f"mean sim:  {mean_sim:.3f} m")
        feedback.pushInfo(f"bias:      {bias:+.3f} m")
        feedback.pushInfo(f"rmse:      {rmse:.3f} m")
        feedback.pushInfo(f"nse:       {nse:.4f}")

        outputs = {self.P_OUT_LAYER: dest_id}
        if out_csv:
            with open(out_csv, "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["metric", "value"])
                w.writerow(["n_points", n])
                w.writerow(["mean_observed_m", f"{mean_obs:.4f}"])
                w.writerow(["mean_simulated_m", f"{mean_sim:.4f}"])
                w.writerow(["bias_m", f"{bias:.4f}"])
                w.writerow(["rmse_m", f"{rmse:.4f}"])
                w.writerow(["nash_sutcliffe", f"{nse:.4f}"])
            outputs[self.P_OUT_CSV] = out_csv

        return outputs
