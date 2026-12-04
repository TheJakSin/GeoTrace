"""Find and align corresponding polygon transitions in narrow strips along sheet joins."""
from collections import defaultdict

import numpy as np
from shapely import STRtree, union_all
from shapely.geometry import LineString, Point
from shapely.ops import substring, transform as map_coordinates

from .automatic import protected_feature
from .boundary_drag import parts
from .local_topology import patch_result
from .sheet_seams import contacts, native_pixel


def transitions(line, features, epsilon):
    before, after = defaultdict(set), defaultdict(set)
    for identifier, features_in_class in features.items():
        for feature in features_in_class:
            boundary = feature['geometry'].boundary
            for edge in parts(boundary.intersection(line), 'LineString'):
                if edge.length>epsilon:
                    low,high = sorted(round(line.project(Point(xy))/epsilon) for xy in (edge.coords[0],edge.coords[-1]))
                    after[low].add(identifier)
                    before[high].add(identifier)
    transitions = []
    for position in sorted(before.keys() & after.keys()):
        if len(before[position])==len(after[position])==1 and before[position]!=after[position]:
            transitions.append((position*epsilon,(next(iter(before[position])),next(iter(after[position])))))
    return transitions


def effective_joins(document, features):
    from shapely import line_merge
    sheets, exact = contacts(document)
    joins = list(exact)
    footprints = [sheet.footprint() for sheet in sheets]
    tree = STRtree(footprints)
    coverage = {}
    for j, footprint in enumerate(footprints):
        for i in tree.query(footprint,predicate='intersects'):
            if i>=j or footprint.intersection(footprints[i]).area<=0:
                continue
            for index in (i,j):
                if index not in coverage:
                    coverage[index] = union_all([f['geometry'] for objects in features[sheets[index].id].values() for f in objects])
            interface = coverage[i].boundary.intersection(coverage[j].boundary)
            # Within overlaps, use the actual vector cut near the upper sheet edge.
            near = footprint.boundary.buffer(2*max(native_pixel(sheets[i]),native_pixel(sheets[j])))
            joined = line_merge(union_all(list(parts(interface.intersection(near),'LineString'))))
            joins.extend((i,j,line) for line in parts(joined,'LineString') if line.length)
    return sheets,joins


def find_seam_alignments(document, result):
    features = defaultdict(lambda:defaultdict(list))
    for feature in result.features:
        p = feature['properties']
        features[p.get('source_sheet','')][p['class_id']].append(feature)
    sheets, joins = effective_joins(document,features)
    candidates = []
    for a,b,line in joins:
        first,second = sheets[a],sheets[b]
        pixel = max(native_pixel(first),native_pixel(second))
        if line.length<16*pixel:
            continue
        epsilon = max(1e-8,pixel*1e-5)
        left = transitions(line,features[first.id],epsilon)
        right = transitions(line,features[second.id],epsilon)
        for position, groups in left:
            matches = [other for other,keys in right if keys==groups and abs(other-position)<=6*pixel]
            if len(matches)!=1:
                continue
            other = matches[0]
            if not .25*pixel<=abs(position-other) or sum(keys==groups and abs(s-other)<=6*pixel for s,keys in left)!=1:
                continue
            center = (position+other)/2
            radius = max(8*pixel, 3*abs(position-other))
            if center<radius or line.length-center<radius:
                continue
            piece = substring(line,center-radius,center+radius)
            baseline = LineString((piece.coords[0],piece.coords[-1]))
            if not baseline.length or piece.hausdorff_distance(baseline)>.15*pixel:
                continue
            stations = [line.interpolate(s) for s in (position,other,center)]
            candidates.append(dict(sheets=[first.id,second.id], names=[first.name,second.name],
                                   points=[[p.x,p.y] for p in stations], radius=radius,
                                   offset_pixels=abs(position-other)/pixel))
    return candidates[:60]


def align_seam(result, record, blocked=()):
    left,right,target = np.asarray(record['points'])
    tangent = right-left
    length = np.linalg.norm(tangent)
    if not length>0:
        raise ValueError('Контакты на стыке уже совпадают.')
    tangent /= length
    radius = record['radius']
    origin = Point(target)
    envelope = origin.buffer(radius+(length/2))
    tree = STRtree([f['geometry'] for f in result.features])
    nearby = list(tree.query(envelope))
    changes = {}
    for index in nearby:
        feature = result.features[index]
        source = feature['properties'].get('source_sheet')
        if source not in record['sheets']:
            continue
        start = left if source==record['sheets'][0] else right
        delta = target-start

        def adjust(x, y, z=None):
            coordinates = np.column_stack((x,y))
            distances = np.linalg.norm(coordinates-start,axis=1)
            t = np.clip(1-distances/radius,0.,1.)
            result = coordinates+(t*t*(3-2*t))[:,None]*delta
            return result[:,0],result[:,1]

        original = feature['geometry']
        geometry = map_coordinates(adjust,original)
        if geometry.equals_exact(original,0):
            continue
        if index in blocked or protected_feature(feature,result.fields):
            raise ValueError('Стык проходит через ручной, подтверждённый или скрытый объект.')
        if not geometry.is_valid:
            raise ValueError('Смещение на стыке нарушает форму полигона.')
        changes[index] = geometry
    if not changes:
        raise ValueError('На стыке нет границ для совмещения.')
    affected = sorted(set(nearby)|set(changes))
    before = union_all([result.features[i]['geometry'] for i in affected])
    updated = [changes.get(i,result.features[i]['geometry']) for i in affected]
    after = union_all(updated)
    tolerance = abs(result.raster.transform.determinant)*1e-6
    if before.symmetric_difference(after).area>tolerance or sum(g.area for g in updated)-after.area>tolerance:
        raise ValueError('У этого стыка совмещение создаёт щель или наложение.')
    return patch_result(result,changes,origin='manual_seam')


def pixel_bounds(record,raster):
    inverse = ~raster.transform
    x,y = inverse*tuple(record['points'][2])
    radius = max(16, 1.5*record['radius']/max(abs(raster.transform.a),abs(raster.transform.e)))
    return [x-radius,y-radius,x+radius,y+radius]
