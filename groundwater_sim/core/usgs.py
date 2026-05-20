"""USGS Water Data OGC API client (api.waterdata.usgs.gov/ogcapi/v0).

The legacy /gwlevels endpoint was decommissioned Feb 2026.
"""
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Tuple
import json
import urllib.parse
import urllib.request
import urllib.error


BASE_URL = "https://api.waterdata.usgs.gov/ogcapi/v0"

PCODE_DEPTH_TO_WATER = "72019"   # ft below land surface
PCODE_GW_ELEVATION   = "62610"   # ft above NAVD88


@dataclass
class MonitoringLocation:
    monitoring_location_id: str
    name: str
    lat: float
    lon: float
    site_type_code: str
    altitude_m: Optional[float] = None
    altitude_datum: Optional[str] = None
    state: Optional[str] = None
    county: Optional[str] = None
    properties: Dict = field(default_factory=dict)


@dataclass
class GwReading:
    monitoring_location_id: str
    time: str
    value: float
    unit: str
    parameter_code: str
    approval_status: Optional[str] = None


class UsgsError(Exception):
    pass


def _request_json(url, api_key=None, timeout=30.0):
    headers = {"User-Agent": "qgis-groundwater-sim/2.1", "Accept": "application/geo+json"}
    if api_key:
        headers["X-Api-Key"] = api_key
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise UsgsError("Rate limited (429). Get a key at https://api.waterdata.usgs.gov/signup/") from e
        body = e.read().decode("utf-8", errors="replace")[:300]
        raise UsgsError(f"HTTP {e.code}: {body}") from e
    except urllib.error.URLError as e:
        raise UsgsError(f"Network error: {e.reason}") from e


def _paginate(base, params, api_key, max_pages=20, page_size=1000) -> Iterator[dict]:
    params = dict(params)
    params.setdefault("limit", page_size)
    params.setdefault("f", "json")
    url = base + "?" + urllib.parse.urlencode(params, doseq=True)
    pages = 0
    while url and pages < max_pages:
        data = _request_json(url, api_key=api_key)
        for feat in data.get("features", []):
            yield feat
        next_url = None
        for link in data.get("links", []):
            if link.get("rel") == "next":
                next_url = link.get("href")
                break
        url = next_url
        pages += 1


def fetch_groundwater_sites(bbox: Tuple[float, float, float, float],
                            api_key: Optional[str] = None,
                            max_sites: int = 500) -> List[MonitoringLocation]:
    """Groundwater monitoring locations within a WGS84 bbox (W, S, E, N)."""
    west, south, east, north = bbox
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise UsgsError(f"invalid bbox: {bbox}")

    params = {
        "bbox": f"{west},{south},{east},{north}",
        "site_type_code": "GW",
        "limit": min(max_sites, 1000),
    }
    sites: List[MonitoringLocation] = []
    for feat in _paginate(f"{BASE_URL}/collections/monitoring-locations/items",
                          params, api_key=api_key):
        props = feat.get("properties", {})
        coords = (feat.get("geometry") or {}).get("coordinates") or [None, None]
        lon, lat = coords[0], coords[1]
        mlid = props.get("monitoring_location_id") or feat.get("id")
        if mlid is None or lat is None or lon is None:
            continue

        alt_ft = props.get("altitude")
        alt_m = float(alt_ft) * 0.3048 if alt_ft not in (None, "") else None
        sites.append(MonitoringLocation(
            monitoring_location_id=str(mlid),
            name=str(props.get("monitoring_location_name") or props.get("station_name") or ""),
            lat=float(lat),
            lon=float(lon),
            site_type_code=str(props.get("site_type_code") or "GW"),
            altitude_m=alt_m,
            altitude_datum=props.get("altitude_datum_code"),
            state=props.get("state_name"),
            county=props.get("county_name"),
            properties=props,
        ))
        if len(sites) >= max_sites:
            break
    return sites


def fetch_gw_daily(monitoring_location_id: str,
                   start_date: Optional[str] = None,
                   end_date: Optional[str] = None,
                   parameter_code: str = PCODE_DEPTH_TO_WATER,
                   api_key: Optional[str] = None,
                   max_records: int = 20000,
                   fallback_field_measurements: bool = True) -> List[GwReading]:
    """Daily groundwater values for a site.

    Falls back to /field-measurements if /daily is empty.
    The OGC API uses 'datetime' (not 'time') for the temporal filter.
    """
    sid = monitoring_location_id
    if not sid.startswith("USGS-"):
        sid = f"USGS-{sid}"

    params = {
        "monitoring_location_id": sid,
        "parameter_code": parameter_code,
        "limit": min(max_records, 10000),
    }
    if start_date or end_date:
        params["datetime"] = f"{start_date or '..'}/{end_date or '..'}"

    readings: List[GwReading] = []
    for feat in _paginate(f"{BASE_URL}/collections/daily/items",
                          params, api_key=api_key, page_size=10000):
        props = feat.get("properties", {})
        try:
            val = float(props.get("value"))
        except (TypeError, ValueError):
            continue
        appr = props.get("approval_status") or props.get("approvals_status")
        if isinstance(appr, list):
            appr = ",".join(str(x) for x in appr) if appr else None
        readings.append(GwReading(
            monitoring_location_id=str(props.get("monitoring_location_id") or sid),
            time=str(props.get("time", "")),
            value=val,
            unit=str(props.get("unit_of_measure", "ft")),
            parameter_code=str(props.get("parameter_code", parameter_code)),
            approval_status=appr,
        ))
        if len(readings) >= max_records:
            break

    if not readings and fallback_field_measurements:
        fm_params = {
            "monitoring_location_id": sid,
            "parameter_code": parameter_code,
            "limit": min(max_records, 10000),
        }
        if start_date or end_date:
            fm_params["datetime"] = f"{start_date or '..'}/{end_date or '..'}"
        try:
            for feat in _paginate(f"{BASE_URL}/collections/field-measurements/items",
                                  fm_params, api_key=api_key, page_size=10000):
                props = feat.get("properties", {})
                try:
                    val = float(props.get("value"))
                except (TypeError, ValueError):
                    continue
                appr = props.get("approval_status") or props.get("approvals_status")
                if isinstance(appr, list):
                    appr = ",".join(str(x) for x in appr) if appr else None
                readings.append(GwReading(
                    monitoring_location_id=str(props.get("monitoring_location_id") or sid),
                    time=str(props.get("time", "")),
                    value=val,
                    unit=str(props.get("unit_of_measure", "ft")),
                    parameter_code=str(props.get("parameter_code", parameter_code)),
                    approval_status=appr,
                ))
                if len(readings) >= max_records:
                    break
        except UsgsError:
            pass

    return readings
