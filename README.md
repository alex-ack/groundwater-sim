# Groundwater Simulator (QGIS Plugin)

A 2D unconfined-aquifer groundwater flow simulator for QGIS 3.22+. Heavily abbreviated rebuild of a project that studied groundwater variable development in LA County.

## Details

- Solves the 2D Boussinesq equation by explicit finite differences on a grid built from a user-supplied DEM
- Accepts spatially-variable recharge and hydraulic conductivity as rasters, or uniform scalars
- Reads pumping wells from a vector point layer
- Looks up USGS groundwater monitoring sites in a bounding box (via the OGC API)
- Compares simulated heads to observed heads at well points (RMSE, bias, Nash-Sutcliffe)
- Runs parameter sensitivity sweeps and writes results to CSV

Everything is exposed as Processing algorithms (toolbox, model builder, Python console). There is also a dock widget with shortcut buttons.

## Note on USGS time-series data

The "Fetch USGS daily groundwater levels" algorithm targets the modernized USGS Water Data API at `api.waterdata.usgs.gov/ogcapi/v0`. The legacy `/gwlevels` endpoint was decommissioned, and migration of historical groundwater time-series data to the new endpoints is still in progress. As a result, many groundwater sites currently return zero records, and there isn't currently a reliable way to fix it. Site lookup (`fetch_usgs_sites`) works reliably; time-series fetch will improve as USGS completes the migration.

## Scope

Single-layer 2D unconfined. Appropriate for basin-scale screening and sensitivity analysis. For confined aquifers, multi-layer, or unsaturated zone, can be used with dedicated modeling packages.
