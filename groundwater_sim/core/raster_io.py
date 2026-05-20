"""GDAL raster I/O. Read DEM/recharge/K rasters onto sim grid; write head as GeoTIFF."""
from dataclasses import dataclass
from typing import Optional, Tuple
import numpy as np

try:
    from osgeo import gdal, osr
    HAS_GDAL = True
    gdal.UseExceptions()
except ImportError:
    HAS_GDAL = False


@dataclass
class GridSpec:
    nx: int
    ny: int
    dx: float
    x_min: float
    y_max: float
    crs_wkt: str = ""

    @property
    def geotransform(self):
        return [self.x_min, self.dx, 0.0, self.y_max, 0.0, -self.dx]

    @property
    def bounds(self) -> Tuple[float, float, float, float]:
        return (self.x_min, self.y_max - self.ny * self.dx,
                self.x_min + self.nx * self.dx, self.y_max)


def read_raster_to_grid(path, grid, resample="bilinear", nodata_fill=None) -> np.ndarray:
    if not HAS_GDAL:
        raise RuntimeError("GDAL required")
    src = gdal.Open(path)
    if src is None:
        raise FileNotFoundError(path)

    alg = {
        "nearest": gdal.GRA_NearestNeighbour,
        "bilinear": gdal.GRA_Bilinear,
        "cubic": gdal.GRA_Cubic,
        "average": gdal.GRA_Average,
    }.get(resample, gdal.GRA_Bilinear)

    warp_opts = gdal.WarpOptions(
        format="MEM",
        width=grid.nx,
        height=grid.ny,
        outputBounds=grid.bounds,
        dstSRS=grid.crs_wkt or None,
        resampleAlg=alg,
        outputType=gdal.GDT_Float32,
    )
    out = gdal.Warp("", src, options=warp_opts)
    arr = out.GetRasterBand(1).ReadAsArray()
    nodata = out.GetRasterBand(1).GetNoDataValue()
    out = None
    src = None

    arr = arr.astype(np.float64)
    if nodata is not None:
        mask = (arr == nodata)
        if nodata_fill is not None:
            arr[mask] = nodata_fill
        else:
            valid = arr[~mask]
            if valid.size:
                arr[mask] = valid.mean()
    return arr


def write_head_geotiff(head, grid, path) -> str:
    if not HAS_GDAL:
        raise RuntimeError("GDAL required")
    if head.shape != (grid.ny, grid.nx):
        raise ValueError(f"head shape {head.shape} != {(grid.ny, grid.nx)}")
    driver = gdal.GetDriverByName("GTiff")
    ds = driver.Create(path, grid.nx, grid.ny, 1, gdal.GDT_Float32,
                       options=["COMPRESS=DEFLATE", "TILED=YES", "PREDICTOR=3"])
    ds.SetGeoTransform(grid.geotransform)
    if grid.crs_wkt:
        ds.SetProjection(grid.crs_wkt)
    band = ds.GetRasterBand(1)
    band.WriteArray(head.astype(np.float32))
    band.SetNoDataValue(-9999.0)
    band.FlushCache()
    ds = None
    return path


def write_snapshot_stack(snapshots, grid, path) -> str:
    if not HAS_GDAL:
        raise RuntimeError("GDAL required")
    if not snapshots:
        raise ValueError("no snapshots")
    driver = gdal.GetDriverByName("GTiff")
    ds = driver.Create(path, grid.nx, grid.ny, len(snapshots), gdal.GDT_Float32,
                       options=["COMPRESS=DEFLATE", "TILED=YES"])
    ds.SetGeoTransform(grid.geotransform)
    if grid.crs_wkt:
        ds.SetProjection(grid.crs_wkt)
    for i, (t_days, head) in enumerate(snapshots, start=1):
        band = ds.GetRasterBand(i)
        band.SetDescription(f"t={t_days:.2f}d")
        band.WriteArray(head.astype(np.float32))
        band.SetNoDataValue(-9999.0)
    ds.FlushCache()
    ds = None
    return path


def grid_from_layer_extent(layer, nx, ny) -> GridSpec:
    extent = layer.extent()
    dx = min(extent.width() / nx, extent.height() / ny)
    crs_wkt = layer.crs().toWkt() if layer.crs().isValid() else ""
    return GridSpec(
        nx=nx, ny=ny, dx=dx,
        x_min=extent.xMinimum(),
        y_max=extent.yMaximum(),
        crs_wkt=crs_wkt,
    )
