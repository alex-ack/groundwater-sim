import csv
from typing import Any, Dict
import numpy as np

from qgis.core import (
    QgsProcessingAlgorithm,
    QgsProcessingParameterRasterLayer, QgsProcessingParameterVectorLayer,
    QgsProcessingParameterField, QgsProcessingParameterNumber,
    QgsProcessingParameterEnum, QgsProcessingParameterPoint,
    QgsProcessingParameterFileDestination,
    QgsCoordinateTransform, QgsProject,
)
from qgis.PyQt.QtCore import QCoreApplication

from ..core import SimParams, Well, simulate, GridSpec, read_raster_to_grid


class SensitivityAlgorithm(QgsProcessingAlgorithm):
    P_DEM = "DEM"
    P_WELLS = "WELLS"
    P_RATE_FIELD = "RATE_FIELD"
    P_NX = "NX"; P_NY = "NY"; P_DAYS = "DAYS"
    P_RECHARGE = "RECHARGE"; P_PUMP_MULT = "PUMP_MULT"
    P_K = "K"; P_SY = "SY"
    P_PARAM = "PARAM"; P_LO = "LO"; P_HI = "HI"; P_N_STEPS = "N_STEPS"
    P_SAMPLE_POINT = "SAMPLE_POINT"
    P_OUT = "OUTPUT"

    PARAM_CHOICES = ["recharge_mm_yr", "pumping_multiplier",
                     "K_uniform_m_d", "specific_yield"]

    def name(self):           return "sensitivity"
    def displayName(self):    return self.tr("Parameter sensitivity sweep")
    def group(self):          return self.tr("Analysis")
    def groupId(self):        return "analysis"
    def createInstance(self): return SensitivityAlgorithm()
    def tr(self, s):          return QCoreApplication.translate("GwSim", s)

    def shortHelpString(self):
        return self.tr(
            "Varies one of {recharge, pumping multiplier, uniform K, Sy} from LO to HI "
            "in N_STEPS steps, holding the others fixed. For each value, runs the sim "
            "and records basin-mean head, max drawdown, and head at the sample point."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer(self.P_DEM, self.tr("DEM")))
        self.addParameter(QgsProcessingParameterVectorLayer(
            self.P_WELLS, self.tr("Pumping wells"), optional=True))
        self.addParameter(QgsProcessingParameterField(
            self.P_RATE_FIELD, self.tr("Well rate field (m³/d)"),
            parentLayerParameterName=self.P_WELLS,
            type=QgsProcessingParameterField.Numeric, optional=True))

        self.addParameter(QgsProcessingParameterNumber(
            self.P_NX, self.tr("Grid columns"),
            type=QgsProcessingParameterNumber.Integer, defaultValue=60))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_NY, self.tr("Grid rows"),
            type=QgsProcessingParameterNumber.Integer, defaultValue=60))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_DAYS, self.tr("Days"),
            type=QgsProcessingParameterNumber.Double, defaultValue=365.0))

        self.addParameter(QgsProcessingParameterNumber(
            self.P_RECHARGE, self.tr("Fixed recharge (mm/yr)"),
            type=QgsProcessingParameterNumber.Double, defaultValue=200.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_PUMP_MULT, self.tr("Fixed pumping multiplier"),
            type=QgsProcessingParameterNumber.Double, defaultValue=1.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_K, self.tr("Fixed uniform K (m/d)"),
            type=QgsProcessingParameterNumber.Double, defaultValue=15.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_SY, self.tr("Fixed Sy"),
            type=QgsProcessingParameterNumber.Double, defaultValue=0.15))

        self.addParameter(QgsProcessingParameterEnum(
            self.P_PARAM, self.tr("Parameter to vary"),
            options=self.PARAM_CHOICES, defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_LO, self.tr("Lower bound"),
            type=QgsProcessingParameterNumber.Double, defaultValue=50.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_HI, self.tr("Upper bound"),
            type=QgsProcessingParameterNumber.Double, defaultValue=600.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_N_STEPS, self.tr("Sweep steps"),
            type=QgsProcessingParameterNumber.Integer, defaultValue=9, minValue=2, maxValue=50))

        self.addParameter(QgsProcessingParameterPoint(
            self.P_SAMPLE_POINT, self.tr("Sample point (DEM CRS)"), optional=True))

        self.addParameter(QgsProcessingParameterFileDestination(
            self.P_OUT, self.tr("Output CSV"), fileFilter="CSV (*.csv)"))

    def processAlgorithm(self, parameters, context, feedback) -> Dict[str, Any]:
        dem_layer = self.parameterAsRasterLayer(parameters, self.P_DEM, context)
        wells_layer = self.parameterAsVectorLayer(parameters, self.P_WELLS, context)
        rate_field = self.parameterAsString(parameters, self.P_RATE_FIELD, context)
        nx = self.parameterAsInt(parameters, self.P_NX, context)
        ny = self.parameterAsInt(parameters, self.P_NY, context)
        days = self.parameterAsDouble(parameters, self.P_DAYS, context)
        fixed_r = self.parameterAsDouble(parameters, self.P_RECHARGE, context)
        fixed_pm = self.parameterAsDouble(parameters, self.P_PUMP_MULT, context)
        fixed_k = self.parameterAsDouble(parameters, self.P_K, context)
        fixed_sy = self.parameterAsDouble(parameters, self.P_SY, context)
        param_idx = self.parameterAsEnum(parameters, self.P_PARAM, context)
        lo = self.parameterAsDouble(parameters, self.P_LO, context)
        hi = self.parameterAsDouble(parameters, self.P_HI, context)
        n_steps = self.parameterAsInt(parameters, self.P_N_STEPS, context)
        out_path = self.parameterAsFileOutput(parameters, self.P_OUT, context)

        param_name = self.PARAM_CHOICES[param_idx]
        extent = dem_layer.extent()
        crs = dem_layer.crs()
        dx = min(extent.width() / nx, extent.height() / ny)
        grid = GridSpec(nx=nx, ny=ny, dx=dx, x_min=extent.xMinimum(),
                        y_max=extent.yMaximum(),
                        crs_wkt=crs.toWkt() if crs.isValid() else "")
        h0 = read_raster_to_grid(dem_layer.source(), grid, resample="bilinear")
        feedback.pushInfo(f"DEM resampled to {nx}x{ny}, dx={dx:.2f} m")

        wells_base = []
        if wells_layer is not None and rate_field:
            xform = None
            if wells_layer.crs() != crs:
                xform = QgsCoordinateTransform(wells_layer.crs(), crs, QgsProject.instance())
            for feat in wells_layer.getFeatures():
                geom = feat.geometry()
                if geom is None or geom.isEmpty():
                    continue
                pt = geom.asPoint()
                if xform:
                    pt = xform.transform(pt)
                col = int((pt.x() - grid.x_min) / grid.dx)
                row = int((grid.y_max - pt.y()) / grid.dx)
                if 0 <= col < nx and 0 <= row < ny:
                    rate = feat.attribute(rate_field)
                    if rate is None:
                        continue
                    wells_base.append((col, row, float(rate)))
        feedback.pushInfo(f"{len(wells_base)} wells loaded")

        sample_pt = None
        try:
            sp = self.parameterAsPoint(parameters, self.P_SAMPLE_POINT, context, crs)
            col = int((sp.x() - grid.x_min) / grid.dx)
            row = int((grid.y_max - sp.y()) / grid.dx)
            if 0 <= col < nx and 0 <= row < ny:
                sample_pt = (row, col)
        except Exception:
            sample_pt = None

        values = list(np.linspace(lo, hi, n_steps))
        rows_out = []

        for i, val in enumerate(values):
            r, pm, k, sy = fixed_r, fixed_pm, fixed_k, fixed_sy
            if param_name == "recharge_mm_yr":     r = val
            elif param_name == "pumping_multiplier": pm = val
            elif param_name == "K_uniform_m_d":    k = val
            elif param_name == "specific_yield":   sy = val

            wells = [Well(col=c, row=ro, rate_m3_d=-rate * pm)
                     for (c, ro, rate) in wells_base]

            params = SimParams(
                nx=nx, ny=ny, dx=dx,
                h_initial=h0, K=k, Sy=sy,
                recharge_mm_yr=r, wells=wells, days=days, snapshot_count=1,
            )
            result = simulate(params)
            head = result.head
            mean_h = float(head.mean())
            max_dd = float((h0 - head).max())
            sample_h = float(head[sample_pt]) if sample_pt else None

            rows_out.append({
                "value": val,
                "recharge_mm_yr": r,
                "pumping_multiplier": pm,
                "K_m_d": k,
                "Sy": sy,
                "mean_head_m": mean_h,
                "max_drawdown_m": max_dd,
                "sample_head_m": sample_h if sample_h is not None else "",
                "n_steps": result.n_steps,
                "elapsed_s": round(result.elapsed_s, 2),
            })
            feedback.pushInfo(
                f"[{i+1}/{n_steps}] {param_name}={val:.3f} -> mean_h={mean_h:.2f}, "
                f"max_dd={max_dd:.2f}"
            )
            feedback.setProgress(int(100 * (i + 1) / n_steps))

        with open(out_path, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows_out[0].keys()))
            w.writeheader()
            w.writerows(rows_out)

        return {self.P_OUT: out_path}
