from typing import Any, Dict

from qgis.core import (
    QgsProcessing, QgsProcessingAlgorithm,
    QgsProcessingParameterRasterLayer, QgsProcessingParameterVectorLayer,
    QgsProcessingParameterField, QgsProcessingParameterNumber,
    QgsProcessingParameterRasterDestination, QgsProcessingParameterBoolean,
    QgsCoordinateTransform, QgsProject,
)
from qgis.PyQt.QtCore import QCoreApplication

from ..core import (
    SimParams, Well, simulate,
    GridSpec, read_raster_to_grid, write_head_geotiff, write_snapshot_stack,
)


class SimulateAlgorithm(QgsProcessingAlgorithm):
    P_DEM = "DEM"
    P_RECHARGE = "RECHARGE"
    P_RECHARGE_SCALAR = "RECHARGE_SCALAR"
    P_K = "K"
    P_K_SCALAR = "K_SCALAR"
    P_SY = "SY"
    P_WELLS = "WELLS"
    P_WELL_RATE_FIELD = "WELL_RATE_FIELD"
    P_NX = "NX"
    P_NY = "NY"
    P_DAYS = "DAYS"
    P_SNAPSHOTS = "SNAPSHOTS"
    P_OUT_HEAD = "OUT_HEAD"
    P_OUT_STACK = "OUT_STACK"
    P_WRITE_STACK = "WRITE_STACK"

    def name(self):           return "simulate"
    def displayName(self):    return self.tr("Run 2D groundwater simulation")
    def group(self):          return self.tr("Simulation")
    def groupId(self):        return "simulation"
    def createInstance(self): return SimulateAlgorithm()
    def tr(self, s):          return QCoreApplication.translate("GwSim", s)

    def shortHelpString(self):
        return self.tr(
            "Solves the 2D Boussinesq equation for unconfined groundwater flow on a grid "
            "built from the DEM extent. DEM values seed the initial water-table elevation. "
            "Recharge and K can be supplied as rasters or uniform scalars. Pumping wells "
            "are read from a vector point layer with a numeric rate field (m³/day, positive = pumping)."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterRasterLayer(
            self.P_DEM, self.tr("DEM (sets initial head, grid extent, CRS)")))

        self.addParameter(QgsProcessingParameterRasterLayer(
            self.P_RECHARGE, self.tr("Recharge raster (mm/yr)"), optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_RECHARGE_SCALAR, self.tr("Uniform recharge (mm/yr)"),
            type=QgsProcessingParameterNumber.Double, defaultValue=200.0, minValue=0.0))

        self.addParameter(QgsProcessingParameterRasterLayer(
            self.P_K, self.tr("Hydraulic conductivity raster (m/d)"), optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_K_SCALAR, self.tr("Uniform conductivity (m/d)"),
            type=QgsProcessingParameterNumber.Double, defaultValue=15.0, minValue=0.001))

        self.addParameter(QgsProcessingParameterNumber(
            self.P_SY, self.tr("Specific yield"),
            type=QgsProcessingParameterNumber.Double, defaultValue=0.15,
            minValue=0.01, maxValue=0.5))

        self.addParameter(QgsProcessingParameterVectorLayer(
            self.P_WELLS, self.tr("Pumping wells"),
            types=[QgsProcessing.TypeVectorPoint], optional=True))
        self.addParameter(QgsProcessingParameterField(
            self.P_WELL_RATE_FIELD, self.tr("Well rate field (m³/d, positive = pump)"),
            parentLayerParameterName=self.P_WELLS,
            type=QgsProcessingParameterField.Numeric, optional=True))

        self.addParameter(QgsProcessingParameterNumber(
            self.P_NX, self.tr("Grid columns"),
            type=QgsProcessingParameterNumber.Integer, defaultValue=80, minValue=10, maxValue=500))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_NY, self.tr("Grid rows"),
            type=QgsProcessingParameterNumber.Integer, defaultValue=80, minValue=10, maxValue=500))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_DAYS, self.tr("Simulation days"),
            type=QgsProcessingParameterNumber.Double, defaultValue=365.0, minValue=1.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.P_SNAPSHOTS, self.tr("Snapshots"),
            type=QgsProcessingParameterNumber.Integer, defaultValue=12, minValue=1, maxValue=200))

        self.addParameter(QgsProcessingParameterBoolean(
            self.P_WRITE_STACK, self.tr("Write multi-band snapshot raster"), defaultValue=False))

        self.addParameter(QgsProcessingParameterRasterDestination(
            self.P_OUT_HEAD, self.tr("Output head raster")))
        self.addParameter(QgsProcessingParameterRasterDestination(
            self.P_OUT_STACK, self.tr("Snapshot stack"),
            optional=True, createByDefault=False))

    def processAlgorithm(self, parameters, context, feedback) -> Dict[str, Any]:
        dem_layer = self.parameterAsRasterLayer(parameters, self.P_DEM, context)
        rech_layer = self.parameterAsRasterLayer(parameters, self.P_RECHARGE, context)
        rech_scalar = self.parameterAsDouble(parameters, self.P_RECHARGE_SCALAR, context)
        k_layer = self.parameterAsRasterLayer(parameters, self.P_K, context)
        k_scalar = self.parameterAsDouble(parameters, self.P_K_SCALAR, context)
        sy = self.parameterAsDouble(parameters, self.P_SY, context)
        wells_layer = self.parameterAsVectorLayer(parameters, self.P_WELLS, context)
        rate_field = self.parameterAsString(parameters, self.P_WELL_RATE_FIELD, context)
        nx = self.parameterAsInt(parameters, self.P_NX, context)
        ny = self.parameterAsInt(parameters, self.P_NY, context)
        days = self.parameterAsDouble(parameters, self.P_DAYS, context)
        n_snap = self.parameterAsInt(parameters, self.P_SNAPSHOTS, context)
        write_stack = self.parameterAsBool(parameters, self.P_WRITE_STACK, context)
        out_head_path = self.parameterAsOutputLayer(parameters, self.P_OUT_HEAD, context)
        out_stack_path = self.parameterAsOutputLayer(parameters, self.P_OUT_STACK, context)

        extent = dem_layer.extent()
        crs = dem_layer.crs()
        dx = min(extent.width() / nx, extent.height() / ny)
        grid = GridSpec(
            nx=nx, ny=ny, dx=dx,
            x_min=extent.xMinimum(),
            y_max=extent.yMaximum(),
            crs_wkt=crs.toWkt() if crs.isValid() else "",
        )

        feedback.pushInfo(f"Resampling DEM onto {nx}x{ny}, dx={dx:.2f} m")
        h0 = read_raster_to_grid(dem_layer.source(), grid, resample="bilinear")
        feedback.pushInfo(f"DEM range: [{h0.min():.2f}, {h0.max():.2f}] m")

        if rech_layer is not None:
            R = read_raster_to_grid(rech_layer.source(), grid, resample="bilinear")
        else:
            R = rech_scalar
            feedback.pushInfo(f"Uniform recharge: {rech_scalar} mm/yr")

        if k_layer is not None:
            K = read_raster_to_grid(k_layer.source(), grid, resample="bilinear")
        else:
            K = k_scalar
            feedback.pushInfo(f"Uniform K: {k_scalar} m/d")

        wells_list = []
        if wells_layer is not None and rate_field:
            xform = None
            if wells_layer.crs() != crs:
                xform = QgsCoordinateTransform(wells_layer.crs(), crs, QgsProject.instance())
            for feat in wells_layer.getFeatures():
                geom = feat.geometry()
                if geom is None or geom.isEmpty():
                    continue
                pt = geom.asPoint()
                if xform is not None:
                    pt = xform.transform(pt)
                col = int((pt.x() - grid.x_min) / grid.dx)
                row = int((grid.y_max - pt.y()) / grid.dx)
                if 0 <= col < nx and 0 <= row < ny:
                    rate = feat.attribute(rate_field)
                    if rate is None:
                        continue
                    wells_list.append(Well(col=col, row=row, rate_m3_d=-float(rate),
                                           name=str(feat.id())))
            feedback.pushInfo(f"Loaded {len(wells_list)} wells.")

        params = SimParams(
            nx=nx, ny=ny, dx=dx,
            h_initial=h0, K=K, Sy=sy,
            recharge_mm_yr=R,
            wells=wells_list,
            days=days,
            snapshot_count=n_snap,
        )

        feedback.pushInfo(f"Running: {days} d, Sy={sy}, {n_snap} snapshots")
        feedback.setProgress(5)
        result = simulate(params)
        feedback.setProgress(85)
        feedback.pushInfo(
            f"{result.n_steps} steps, dt={result.dt:.3f} d, {result.elapsed_s:.1f}s. "
            f"Head: [{result.head.min():.2f}, {result.head.max():.2f}] m"
        )

        write_head_geotiff(result.head, grid, out_head_path)
        feedback.setProgress(92)

        outputs = {self.P_OUT_HEAD: out_head_path}
        if write_stack and out_stack_path and result.snapshots:
            write_snapshot_stack(result.snapshots, grid, out_stack_path)
            outputs[self.P_OUT_STACK] = out_stack_path

        feedback.setProgress(100)
        return outputs
