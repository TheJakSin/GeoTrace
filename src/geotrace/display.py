"""Clipped, simplified drawing paths; the stored vector geometry stays exact."""
from shapely.geometry import box, LineString, MultiLineString
from shapely.strtree import STRtree

from .document import line_parts
from .editing import transform_geometry
from .styles import validate_style


def replaced_outlines(result, changes):
    """Mask original pieces that the validated edit replaces, including widened arcs."""
    inverse = ~result.raster.transform
    masks = {}
    for index, geometry in changes.items():
        before = transform_geometry(result.features[index]['geometry'].boundary,inverse)
        after = transform_geometry(geometry.boundary,inverse)
        retired = before.difference(after.buffer(1e-6))
        if not retired.is_empty:
            masks[index] = retired.buffer(2e-6)
    return masks


def polygon_paths(result, document, bounds, zoom, selected=(), drag=None, tree=None, cuts=None, replaced=None, indices=None):
    if result is None or not result.features or zoom <= 0:
        return []
    x, y, width, height = bounds
    padding = 8 / zoom
    region = box(x-padding, y-padding, x+width+padding, y+height+padding)
    world = transform_geometry(region, result.raster.transform)
    tree = tree or STRtree([f['geometry'] for f in result.features])
    hidden = set(document.settings.get('hidden_classes', []))
    selected = set(selected)
    outlines = []
    if cuts is None:
        from .sheet_seams import technical_boundaries
        cuts = technical_boundaries(document, result)
    arc = None
    if drag is not None and replaced is None:
        from .local_topology import VertexSelection
        from .boundary_drag import JunctionDrag
        if isinstance(drag, (VertexSelection,JunctionDrag)):
            guides = MultiLineString(drag.arcs)
            arc = guides.intersection(region).buffer(1e-6)
        else:
            arc = LineString(drag.pixels).buffer(1e-6)
    owners = {i for i, _ in drag.owners} if drag is not None else set()
    for index in tree.query(world):
        index = int(index)
        if indices is not None and index not in indices:
            continue
        feature = result.features[index]
        cid = feature['properties']['class_id']
        if cid in hidden:
            continue
        style = document.classes[cid-1]['style'] if cid <= len(document.classes) else validate_style({})
        boundary = feature['geometry'].boundary
        if index in cuts and feature['properties']['object_id'] not in selected:
            boundary = boundary.difference(cuts[index])
        boundary = transform_geometry(boundary, ~result.raster.transform)
        if replaced is not None:
            mask = replaced.get(index)
        else:
            mask = arc if index in owners else None
        if mask is not None:
            boundary = boundary.difference(mask)
        boundary = boundary.intersection(region).simplify(.18 / zoom, preserve_topology=False)
        for line in line_parts(boundary):
            outlines.append(dict(featureIndex=index, points=[[float(a), float(b)] for a, b in line.coords],
                color=style['outline'], width=style['width'], selected=feature['properties']['object_id'] in selected))
    return outlines
