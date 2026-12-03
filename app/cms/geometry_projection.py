"""Convert supported Arc 1960 geometries for map display without changing stored data."""

import math
from functools import lru_cache
from typing import Any

from pyproj import CRS
from pyproj.exceptions import ProjError
from pyproj.transformer import Transformer, TransformerGroup

ARC1960_GEOGRAPHIC_EPSG = 4210
ARC1960_PROJECTED_EPSGS = (21036, 21037, 21096, 21097)
ARC1960_EPSGS = (ARC1960_GEOGRAPHIC_EPSG, *ARC1960_PROJECTED_EPSGS)
MAP_EPSGS = (4326, *ARC1960_EPSGS)
AREA_BOUNDARY_MARGIN = 0.01
# Area of use of EPSG:1122 (Arc 1960 to WGS 84, "Kenya; Tanzania"). The UTM
# zones are used across it, e.g. southern-zone northings continue past the
# equator, so each code is checked against this region rather than its zone.
ARC1960_REGION_BOUNDS = (29.34, -11.75, 41.91, 4.63)


class GeometryProjectionError(ValueError):
    """The geometry cannot safely be displayed with the supported transformation."""


class GeometryPositionError(GeometryProjectionError):
    """A position cannot be displayed within the supported area."""


@lru_cache(maxsize=len(ARC1960_PROJECTED_EPSGS))
def _projected_area(epsg: int) -> tuple[
    Transformer, tuple[float, float, float, float],
    tuple[float, float, float, float], tuple[float, float, float, float],
]:
    try:
        crs = CRS.from_epsg(epsg)
        geographic = CRS.from_epsg(ARC1960_GEOGRAPHIC_EPSG)
        inverse = Transformer.from_crs(crs, geographic, always_xy=True)
        forward = Transformer.from_crs(geographic, crs, always_xy=True)
        bounds = ARC1960_REGION_BOUNDS
        projected = forward.transform_bounds(*bounds, densify_pts=101, errcheck=True)
        west, south, east, north = bounds
        expanded = forward.transform_bounds(
            west - AREA_BOUNDARY_MARGIN, south - AREA_BOUNDARY_MARGIN,
            east + AREA_BOUNDARY_MARGIN, north + AREA_BOUNDARY_MARGIN,
            densify_pts=101, errcheck=True,
        )
        return inverse, bounds, projected, expanded
    except ProjError as exc:
        raise GeometryProjectionError("The coordinate system area is unavailable.") from exc


def projected_area_bounds(epsg: int) -> tuple[float, float, float, float]:
    """Return approximate projected bounds for a supported Arc 1960 UTM CRS."""
    return _projected_area(epsg)[2]


def position_in_projected_area(easting: float, northing: float, epsg: int) -> bool:
    """Check a position against the CRS's approximate geographic area of use."""
    if not math.isfinite(easting) or not math.isfinite(northing):
        return False
    inverse, (west, south, east, north), _, projected = _projected_area(epsg)
    min_easting, min_northing, max_easting, max_northing = projected
    if not (
        min_easting - 100 <= easting <= max_easting + 100
        and min_northing - 100 <= northing <= max_northing + 100
    ):
        return False
    try:
        longitude, latitude = inverse.transform(easting, northing, errcheck=False)
    except (ProjError, OverflowError) as exc:
        raise GeometryProjectionError("The coordinate system transformation failed.") from exc
    if not math.isfinite(longitude) or not math.isfinite(latitude):
        return False
    # EPSG area bounds are rounded WGS 84 values; the inverse uses Arc 1960.
    margin = AREA_BOUNDARY_MARGIN
    return west - margin <= longitude <= east + margin and south - margin <= latitude <= north + margin


def possible_projected_epsgs(easting: float, northing: float) -> list[int]:
    """Find supported zones whose approximate EPSG areas contain the position."""
    matches = []
    for epsg in ARC1960_PROJECTED_EPSGS:
        if position_in_projected_area(easting, northing, epsg):
            matches.append(epsg)
    return matches


@lru_cache(maxsize=len(ARC1960_EPSGS))
def _kenya_transformer(epsg: int) -> Transformer:
    try:
        group = TransformerGroup(
            CRS.from_epsg(epsg), CRS.from_epsg(4326),
            always_xy=True, allow_ballpark=False,
        )
        for transformer in group.transformers:
            if any(
                operation.to_json_dict().get("id") == {"authority": "EPSG", "code": 1284}
                for operation in transformer.operations or ()
            ):
                # TransformerGroup results are not thread-safe; reconstruct the
                # selected pipeline using Transformer's thread-local machinery.
                return Transformer.from_pipeline(transformer.definition)
    except ProjError as exc:
        raise GeometryProjectionError("The Arc 1960 transformation is unavailable.") from exc
    raise GeometryProjectionError("The Kenya Arc 1960 transformation is unavailable.")


@lru_cache(maxsize=len(ARC1960_EPSGS))
def _kenya_bounds(epsg: int) -> tuple[float, float, float, float]:
    try:
        CRS.from_epsg(epsg)
    except ProjError as exc:
        raise GeometryProjectionError("The coordinate system is unavailable.") from exc
    # Not limited to each UTM zone's own area, so northings continuing past the
    # equator in the southern zones (e.g. Lodwar) can be displayed.
    west, south, east, north = ARC1960_REGION_BOUNDS
    return (
        max(33.9, west) - 0.01,
        max(-4.72, south) - 0.01,
        min(41.91, east) + 0.01,
        min(4.63, north) + 0.01,
    )


def geometry_for_map(geometry: dict[str, Any], epsg: int | None) -> dict[str, Any]:
    """Return WGS 84 map coordinates, using EPSG:1284 for Kenya-onshore Arc 1960."""
    if epsg == 4326:
        return geometry
    if epsg not in ARC1960_EPSGS:
        raise GeometryProjectionError("The coordinate system is not supported.")
    transformer = _kenya_transformer(epsg)
    west, south, east, north = _kenya_bounds(epsg)

    def convert(coordinates: Any) -> list:
        if not isinstance(coordinates, list) or not coordinates:
            raise GeometryProjectionError("Invalid geometry coordinates.")
        if isinstance(coordinates[0], (int, float)) and not isinstance(coordinates[0], bool):
            try:
                valid_position = len(coordinates) >= 2 and all(
                    isinstance(value, (int, float)) and not isinstance(value, bool)
                    and math.isfinite(value)
                    for value in coordinates[:2]
                )
            except OverflowError as exc:
                raise GeometryPositionError("Invalid geometry position.") from exc
            if not valid_position:
                raise GeometryPositionError("Invalid geometry position.")
            if epsg == ARC1960_GEOGRAPHIC_EPSG and not (
                -180 <= coordinates[0] <= 180 and -90 <= coordinates[1] <= 90
            ):
                raise GeometryProjectionError("Invalid Arc 1960 longitude or latitude.")
            try:
                longitude, latitude = transformer.transform(
                    coordinates[0], coordinates[1], errcheck=True,
                )
            except (ProjError, TypeError, ValueError, OverflowError) as exc:
                raise GeometryPositionError("The coordinate could not be transformed.") from exc
            if not math.isfinite(longitude) or not math.isfinite(latitude):
                raise GeometryPositionError("The transformed coordinate is not finite.")
            if not (west <= longitude <= east and south <= latitude <= north):
                raise GeometryPositionError("The coordinate is outside the supported Kenya area.")
            return [longitude, latitude, *coordinates[2:]]
        return [convert(part) for part in coordinates]

    if not isinstance(geometry, dict) or "type" not in geometry or "coordinates" not in geometry:
        raise GeometryProjectionError("Invalid geometry.")
    return {**geometry, "coordinates": convert(geometry["coordinates"])}
