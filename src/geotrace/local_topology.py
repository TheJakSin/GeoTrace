"""Small shared edits of polygon boundaries in working map coordinates."""

from itertools import chain

import numpy as np
from shapely import STRtree, intersects_xy, union_all
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import split

from .editing import _result_from_features, _valid_footprint, transform_geometry

NODE_EPS = 1e-7


def snap_point(index, x, y, tolerance, kind='both', blocked=(), intersections=False):
    point = Point(x, y)
    if tolerance <= 0 or not np.isfinite((x, y, tolerance)).all():
        return {}
    candidates = []
    nearby = []
    for row in index.tree.query(box(x-tolerance, y-tolerance, x+tolerance, y+tolerance)):
        owner = index.owners[row][0]
        if owner in blocked:
            continue
        chunk = index.tree.geometries[row]
        if intersections and chunk.distance(point)<=tolerance:
            nearby.append((owner,chunk))
        if kind in ('both', 'vertex'):
            coordinates = np.asarray(chunk.coords)
            distances = np.linalg.norm(coordinates-(x, y), axis=1)
            vertex = int(np.argmin(distances))
            if distances[vertex] <= tolerance:
                candidates.append((float(distances[vertex]), 0, owner, *coordinates[vertex]))
        if kind in ('both', 'edge'):
            closest = chunk.interpolate(chunk.project(point))
            distance = closest.distance(point)
            if distance <= tolerance:
                # A nearby real vertex wins over a segment within a small part of the radius.
                candidates.append((distance+tolerance*.22, 1, owner, closest.x, closest.y))
    if intersections:
        from .boundary_drag import parts
        for n,(owner,first) in enumerate(nearby[:24]):
            for other,second in nearby[n+1:24]:
                if owner==other:
                    continue
                for cross in parts(first.intersection(second),'Point'):
                    distance=point.distance(cross)
                    if distance<=tolerance:
                        candidates.append((max(0.,distance-tolerance*.2),-1,owner,cross.x,cross.y))
    if not candidates:
        return {}
    _, mode, owner, sx, sy = min(candidates)
    return dict(x=float(sx),y=float(sy),kind={-1:'intersection',0:'vertex',1:'edge'}[mode],owner=int(owner))


def indexed_nodes(index, region, blocked=()):
    coordinates = {}
    for row in index.tree.query(region):
        owner = index.owners[row][0]
        if owner in blocked:
            continue
        points=np.asarray(index.tree.geometries[row].coords)
        for x,y in points[intersects_xy(region,points[:,0],points[:,1])]:
            coordinates.setdefault((round(x,7),round(y,7)),dict(x=float(x),y=float(y)))
    return list(coordinates.values())


def nearby_nodes(index,x,y,radius,blocked=(),limit=32):
    if radius<=0 or not np.isfinite((x,y,radius)).all():
        return []
    center=np.array((x,y))
    nearby={}
    for row in index.tree.query(box(x-radius,y-radius,x+radius,y+radius)):
        if index.owners[row][0] in blocked:
            continue
        vertices=np.asarray(index.tree.geometries[row].coords)
        distance=np.square(vertices-center).sum(axis=1)
        for i in np.flatnonzero(distance<=radius*radius):
            vx,vy=vertices[i]
            nearby.setdefault((round(vx,7),round(vy,7)),(distance[i],vx,vy))
    return [dict(x=float(vx),y=float(vy),distance=float(np.sqrt(d))) for d,vx,vy in sorted(nearby.values())[:limit]]


def vertex_key(point):
    return tuple(int(round(float(value)*1e8)) for value in point)


class VertexSelection:
    """A fixed selection and its immediate supports on both sides of each contact."""

    def __init__(self, result, points, context):
        from .boundary_drag import EdgeIndex

        selected = np.asarray(points, dtype=float)
        if selected.ndim != 2 or selected.shape[1] != 2 or not np.isfinite(selected).all():
            raise ValueError('Отметьте вершины для правки.')
        self.context = context
        self.result = result
        self.transform = result.raster.transform
        self.shared = {}
        self.free = {}
        self.arcs = []
        if context.edge_index is None:
            context.edge_index = EdgeIndex(result)
        index = context.edge_index
        first = {}
        for node in selected:
            snap = snap_point(index, *node, NODE_EPS * 4, 'vertex', context.blocked)
            if not snap:
                raise ValueError('Вершина больше недоступна. Выберите её ещё раз.')
            xy = snap['x'], snap['y']
            plan = index.plan(*xy, NODE_EPS * 4, True, context.tree, context.blocked)
            if plan is None or any(i in context.blocked for i, _ in plan.owners):
                raise ValueError('Вершина принадлежит скрытой или заблокированной группе.')
            handle = int(np.argmax(plan.weights))
            key = vertex_key(plan.pixels[handle])
            if key in first:
                continue
            first[key] = plan.world[handle]
            self.arcs.append(plan.pixels)
            entries = self.shared if len(plan.owners) == 2 else self.free
            for ring in plan.owners:
                supports = entries.setdefault(ring, {})
                for pixel, world in zip(plan.pixels, plan.world):
                    supports[vertex_key(pixel)] = (pixel, world)
        self.nodes = first

    @property
    def owners(self):
        return self.shared.keys() | self.free.keys()

    def guide(self):
        return [[dict(x=float(x), y=float(y), weight=int(vertex_key((x,y)) in self.nodes))
                 for x,y in arc] for arc in self.arcs]

    def _patch(self, entries, changed, offset, erase):
        from .boundary_drag import distances

        grouped = {}
        for (index, ring), supports in entries.items():
            grouped.setdefault(index, {})[ring] = supports
        patch = {}
        for index, updates in grouped.items():
            original = changed.get(index, self.result.features[index]['geometry'])
            rings = [original.exterior, *original.interiors]
            for ring, supports in updates.items():
                outline = rings[ring]
                line = transform_geometry(outline, self.context.inverse)
                coords = np.asarray(line.coords)[:-1]
                native = np.asarray(outline.coords)[:-1]
                stations = distances(coords)
                ordered = []
                found = set()
                keys = np.rint(coords*1e8).astype(np.int64)
                for station, pixel_key, world in zip(stations, keys, native):
                    key = tuple(pixel_key)
                    if key in supports:
                        found.add(key)
                        if key in self.nodes:
                            if not erase:
                                ordered.append((station, self.nodes[key] + offset))
                            continue
                        world = supports[key][1]
                    ordered.append((station, world))
                for key in supports.keys() - found:
                    pixel, world = supports[key]
                    if key in self.nodes:
                        if erase:
                            continue
                        world = self.nodes[key] + offset
                    ordered.append((line.project(Point(pixel)), world))
                rings[ring] = [tuple(xy) for _, xy in sorted(ordered, key=lambda row: row[0])]
                if len(set(rings[ring])) < 3:
                    raise ValueError('Оставьте минимум три разные вершины на каждом контуре.')
            geometry = Polygon(rings[0], rings[1:])
            if not geometry.is_valid or geometry.area <= abs(self.transform.determinant) * .25:
                raise ValueError('Правка вершин пересекает границу или схлопывает полигон.')
            if not original.equals_exact(geometry, 0):
                patch[index] = geometry
        return patch

    def changes(self, dx=0., dy=0., erase=False):
        if not np.isfinite((dx,dy)).all():
            raise ValueError('Некорректное смещение.')
        t = self.transform
        offset = np.array([t.a*dx+t.b*dy, t.d*dx+t.e*dy])
        changed = self._patch(self.shared, {}, offset, erase)
        if changed:
            # Shared changes alone must conserve the footprint. A free edge may
            # then change the footprint, with the usual overlap and raster checks.
            before = union_all([self.result.features[i]['geometry'] for i in changed])
            after = union_all(list(changed.values()))
            if before.symmetric_difference(after).area > abs(t.determinant) * 1e-6:
                raise ValueError('Правка нарушает общую границу.')
        changed.update(self._patch(self.free, changed, offset, erase))
        if not changed:
            raise ValueError('На участке нет вершин для изменения.')
        validate_vertex_patch(self.context, changed)
        return changed


def edit_vertices(result, points, dx=0., dy=0., erase=False, blocked=()):
    from .boundary_connect import Context

    context = Context(result, blocked)
    selection = VertexSelection(result, points, context)
    return patch_result(result, selection.changes(dx, dy, erase), tree=context.tree)


def validate_vertex_patch(context, changes):
    transform = context.result.raster.transform
    epsilon = abs(transform.determinant) * 1e-6
    indices = list(changes)
    moved_tree = STRtree(list(changes.values()))
    for i, geometry in changes.items():
        if transform_geometry(geometry, context.inverse).difference(context.footprint).area > 1e-6:
            raise ValueError('Правка выходит за границу карты.')
        neighbors = (
            context.result.features[j]['geometry']
            for j in context.tree.query(geometry) if j not in changes
        )
        other_edits = (changes[indices[j]] for j in moved_tree.query(geometry) if indices[j] < i)
        if any(geometry.intersection(other).area > epsilon for other in chain(neighbors, other_edits)):
            raise ValueError('Правка создаёт наложение. Выберите меньший участок.')


def patch_result(result, changes, origin='manual_boundary', tree=None):
    features = list(result.features)
    for i, geometry in changes.items():
        features[i] = dict(geometry=geometry, properties=dict(features[i]['properties'],review='edited',origin=origin))
    from affine import Affine
    from rasterio.features import rasterize
    from shapely import total_bounds

    raster = result.raster
    inverse = ~raster.transform
    affected = [transform_geometry(result.features[index]['geometry'].symmetric_difference(current),inverse)
                for index,current in changes.items()]
    if not any(not geometry.is_empty for geometry in affected):
        from .core import Result
        return Result(raster,result.labels,features,result.colors,result.fields)
    x0,y0,x1,y1 = total_bounds(affected)
    h,w = raster.valid.shape
    left,top = max(0,int(np.floor(x0))-1),max(0,int(np.floor(y0))-1)
    right,bottom = min(w,int(np.ceil(x1))+1),min(h,int(np.ceil(y1))+1)
    if right<=left or bottom<=top or (right-left)*(bottom-top)>w*h*.6:
        return _result_from_features(raster,features,result.colors,result.fields)
    region = transform_geometry(box(left,top,right,bottom),raster.transform)
    if tree is None:
        tree = STRtree([feature['geometry'] for feature in result.features])
    candidates = set(tree.query(region, predicate='intersects')) | changes.keys()
    relevant = [(features[index]['geometry'],features[index]['properties']['class_id'])
                for index in sorted(candidates,key=lambda i:features[i]['properties']['object_id'])
                if features[index]['geometry'].intersects(region)]
    labels = result.labels.copy()
    field = np.s_[top:bottom,left:right]
    if relevant:
        labels[field] = rasterize(relevant, out_shape=(bottom-top,right-left),
                                  transform=raster.transform*Affine.translation(left,top),dtype='uint16')
    else:
        labels[field] = 0
    labels[field][~raster.valid[field]]=0
    from .core import Result
    return Result(raster,labels,features,result.colors,result.fields)


def insert_cut_nodes(original, line, transform):
    """Node the untouched neighbour at a cut endpoint on a shared edge."""
    from .boundary_drag import parts
    rings = []
    inverse = ~transform
    changed = False
    for ring in [original.exterior,*original.interiors]:
        pixels = transform_geometry(ring,inverse)
        coordinates = np.asarray(pixels.coords)
        native = list(ring.coords)[:-1]
        lengths = np.r_[0.,np.cumsum(np.linalg.norm(np.diff(coordinates,axis=0),axis=1))]
        nodes = [(distance,tuple(point)) for distance,point in zip(lengths,native)]
        for hit in parts(pixels.intersection(line),'Point'):
            if np.min(np.linalg.norm(coordinates-(hit.x,hit.y),axis=1))>NODE_EPS:
                nodes.append((pixels.project(hit),transform*(hit.x,hit.y)))
                changed = True
        rings.append([point for _,point in sorted(nodes)])
    return Polygon(rings[0],rings[1:]) if changed else original


def cut_polygons(result, points, blocked=()):
    points = np.array(points, dtype=float, copy=True)
    if result is None or not result.features:
        raise ValueError("Добавьте полигоны перед разрезом.")
    if not 2 <= len(points) <= 256 or not np.isfinite(points).all():
        raise ValueError('Проведите линию разреза.')
    line = LineString(points)
    if not line.is_simple or line.length<=NODE_EPS:
        raise ValueError('Линия разреза пересекает себя.')
    if not line.is_ring:
        # Extend only far enough to cross numerical roundoff at snapped endpoints.
        for endpoint, neighbor in ((0,1),(-1,-2)):
            vector = points[endpoint]-points[neighbor]
            length = np.linalg.norm(vector)
            if length<=NODE_EPS:
                raise ValueError('Уберите повторяющиеся точки разреза.')
            points[endpoint] += vector/length*0.00001
        line = LineString(points)
    transform = result.raster.transform
    inverse = ~transform
    world = transform_geometry(line,transform)
    tree = STRtree([f['geometry'] for f in result.features])
    features = list(result.features)
    extra = []
    next_id = max(f['properties']['object_id'] for f in features)+1
    for index in sorted(tree.query(world)):
        old = features[index]
        polygon = transform_geometry(old['geometry'],inverse)
        pieces = sorted(split(polygon,line).geoms,key=lambda g:-g.area)
        if len(pieces)<2:
            if index not in blocked:
                noded = insert_cut_nodes(old['geometry'],line,transform)
                if noded is not old['geometry']:
                    features[index] = dict(old,geometry=noded)
            continue
        if index in blocked:
            raise ValueError('Разрез проходит через скрытую группу.')
        if any(not p.is_valid or p.area<.25 for p in pieces):
            raise ValueError('Разрез создаёт слишком маленький или некорректный полигон.')
        for number, polygon in enumerate(pieces):
            props = dict(old['properties'],review='edited',origin='manual_split')
            geometry = transform_geometry(polygon,transform)
            if number:
                props['object_id'] = next_id
                next_id += 1
                extra.append(dict(geometry=geometry,properties=props))
            else:
                features[index] = dict(geometry=geometry,properties=props)
    if not extra:
        raise ValueError('Линия пока не замыкает разрез. Продолжите до другой границы.')
    return _result_from_features(result.raster,features+extra,result.colors,result.fields)
