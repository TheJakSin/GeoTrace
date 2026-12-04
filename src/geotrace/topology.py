"""Remove floating-point cracks, preserving real interior regions and outer edges."""
import math

from shapely.geometry import Polygon


def clean_numeric_interiors(geometry, affine):
    if geometry.geom_type != 'Polygon' or not geometry.interiors:
        return geometry
    # Measure in working pixels. No resampling or snapping of the exterior:
    # reprojection and overlay may leave rings only a few ulps wide.
    from .editing import transform_geometry
    inverse = ~affine
    keep = []
    for ring in geometry.interiors:
        pixel = transform_geometry(Polygon(ring), inverse)
        if pixel.length and 2 * pixel.area / pixel.length <= 1e-7:
            continue
        keep.append(ring.coords)
    if len(keep) == len(geometry.interiors):
        return geometry
    repaired = Polygon(geometry.exterior.coords, keep)
    return repaired if repaired.is_valid else geometry


def clean_result_interiors(result):
    if result is None:
        return None
    features = []
    changed = False
    for feature in result.features:
        before = feature['geometry']
        after = clean_numeric_interiors(before, result.raster.transform)
        changed |= after is not before
        features.append(dict(geometry=after, properties=dict(feature['properties'])))
    # Old merges could also leave automatic, machine-width objects occupying a
    # collapsed hole. Remove them only when another real object covers them.
    from .automatic import protected_feature
    from .editing import transform_geometry
    from shapely import union_all
    from shapely.strtree import STRtree
    transform = result.raster.transform
    inverse=~transform
    scale=math.hypot(inverse.a,inverse.b,inverse.d,inverse.e)
    area_scale=abs(inverse.determinant)
    numeric = set()
    for i, feature in enumerate(features):
        geometry=feature['geometry']
        if 2*geometry.area*area_scale>1e-7*scale*geometry.length:
            continue
        pixel = transform_geometry(geometry,inverse)
        if pixel.length and 2 * pixel.area / pixel.length <= 1e-7:
            numeric.add(i)
    if not numeric and not changed:
        return result
    tree = STRtree([f['geometry'] for f in features]) if numeric else None
    removed = set()
    # World-coordinate roundoff can place the residue a few ulps outside either
    # neighbour. Require coverage by the neighbouring polygons together, with a
    # tolerance much smaller than a working pixel.
    precision = max(abs(transform.a),abs(transform.b),abs(transform.d),abs(transform.e))*1e-6
    buffered = {}
    covered = {}
    for i in numeric:
        feature = features[i]
        if protected_feature(feature, result.fields):
            continue
        geometry = feature['geometry']
        neighbors = tuple(sorted(int(j) for j in tree.query(geometry.buffer(precision)) if j not in numeric))
        for j in neighbors:
            if j not in buffered:
                buffered[j] = features[j]['geometry'].buffer(precision)
            if buffered[j].covers(geometry):
                removed.add(i)
                break
        else:
            if len(neighbors)>1:
                if neighbors not in covered:
                    covered[neighbors] = union_all([buffered[j] for j in neighbors])
                if covered[neighbors].covers(geometry):
                    removed.add(i)
    if removed:
        features = [f for i, f in enumerate(features) if i not in removed]
        changed = True
    if not changed:
        return result
    from .editing import _result_from_features
    return _result_from_features(result.raster, features, result.colors, result.fields)
