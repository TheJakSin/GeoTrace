"""Pick nearby edges in screen-independent working pixels and reshape a common arc."""
from dataclasses import dataclass

import numpy as np
from shapely import STRtree, make_valid, set_precision
from shapely.geometry import LineString, Point, Polygon, box
from shapely.errors import GEOSException
from shapely.ops import linemerge, substring, unary_union

from .editing import transform_geometry, _valid_footprint


def parts(geometry, kind):
    if geometry.is_empty:
        return
    if geometry.geom_type == kind:
        yield geometry
    elif hasattr(geometry, 'geoms'):
        for child in geometry.geoms:
            yield from parts(child, kind)


def distances(coords):
    return np.r_[0., np.cumsum(np.linalg.norm(np.diff(coords, axis=0), axis=1))]


@dataclass
class Drag:
    owners: list
    world: np.ndarray
    pixels: np.ndarray
    weights: np.ndarray
    length: float
    wider: tuple = ()


@dataclass
class JunctionDrag:
    center: np.ndarray
    sections: dict
    arms: list
    conserve_coverage: bool

    @property
    def owners(self):
        return self.sections.keys()

    @property
    def arcs(self):
        return [arm.pixels for arm in self.arms]

    def guides(self):
        return self.arms

    def reshape(self, context, dx, dy):
        from .local_topology import validate_vertex_patch
        result = context.result
        transform = result.raster.transform
        displacement = np.array([transform.a*dx+transform.b*dy,transform.d*dx+transform.e*dy])
        polygons = {}
        for (index,ring),section in self.sections.items():
            previous = result.features[index]['geometry']
            rings = polygons.setdefault(index,[previous.exterior,*previous.interiors])
            moved = section.world+section.weights[:,None]*displacement
            rings[ring] = replace_arc(rings[ring],section,moved,context.inverse)
        changed = {i:Polygon(rings[0],rings[1:]) for i,rings in polygons.items()}
        if any(not geometry.is_valid or geometry.area<abs(transform.determinant)*.25 for geometry in changed.values()):
            raise ValueError('Граница пересекает себя или схлопывает полигон.')
        if self.conserve_coverage:
            before = context.pair_coverage(tuple(changed))
            if before.symmetric_difference(unary_union(list(changed.values()))).area>abs(transform.determinant)*1e-6:
                raise ValueError('Сдвиг нарушает покрытие у стыка.')
        validate_vertex_patch(context,changed)
        return [arm.world+arm.weights[:,None]*displacement for arm in self.arms],changed


class EdgeIndex:
    def __init__(self, result):
        self.result = result
        self.inverse = ~result.raster.transform
        chunks, self.owners = [], []
        self.artifacts = set()
        for i, feature in enumerate(result.features):
            polygon = transform_geometry(feature['geometry'], self.inverse)
            if polygon.length and 2*polygon.area/polygon.length<=1e-7:
                self.artifacts.add(i)
            for j, ring in enumerate([polygon.exterior, *polygon.interiors]):
                coords = np.asarray(ring.coords)
                for start in range(0,len(coords)-1,32):
                    chunks.append(LineString(coords[start:start+33]))
                    self.owners.append((i,j))
        self.tree = STRtree(chunks)
        self.rings = {}
        self.topology = {}

    def hit(self, x, y, tolerance, blocked=()):
        if not np.isfinite((x,y,tolerance)).all() or tolerance<=0:
            return None
        point = Point(x,y)
        nearby = self.tree.query(box(x-tolerance,y-tolerance,x+tolerance,y+tolerance))
        if blocked:
            nearby = [row for row in nearby if self.owners[row][0] not in blocked]
        if not len(nearby):
            return None
        index = min(nearby,key=lambda k:(self.tree.geometries[k].distance(point),k))
        chunk = self.tree.geometries[index]
        snap = chunk.interpolate(chunk.project(point))
        if point.distance(snap)<=tolerance:
            return (*self.owners[index],snap)

    def _pixel_ring(self, owner, ring, outline):
        key = owner, ring
        if key not in self.rings:
            self.rings[key] = set_precision(LineString(transform_geometry(outline,self.inverse).coords),1e-8)
        return self.rings[key]

    def _ring_topology(self, i, j, polygons, ignore_artifacts=False):
        key = i,j,ignore_artifacts
        if key in self.topology:
            return self.topology[key]
        owner = self.result.features[i]['geometry']
        outline = [owner.exterior,*owner.interiors][j]
        ring = self._pixel_ring(i,j,outline)
        originals = [np.asarray(outline.coords)]
        contacts, pins = [], []
        for k in polygons.query(outline):
            if k==i or (ignore_artifacts and k in self.artifacts):
                continue
            other = self.result.features[k]['geometry']
            for m, neighbor in enumerate([other.exterior,*other.interiors]):
                neighbor_line = self._pixel_ring(k,m,neighbor)
                if not ring.intersects(neighbor_line):
                    continue
                originals.append(np.asarray(neighbor.coords))
                contact = ring.intersection(neighbor_line)
                pins.extend(parts(contact,'Point'))
                lines = list(parts(contact,'LineString'))
                if lines:
                    for line in parts(linemerge(lines),'LineString'):
                        contacts.append(((int(k),m),line))
                        if not line.is_ring:
                            pins.extend([Point(line.coords[0]),Point(line.coords[-1])])
        # Preserve native coordinates at original nodes and junctions. Repeated
        # vertex edits on a ring can reuse this index until the geometry changes.
        source = np.vstack(originals)
        sx,sy = self.inverse @ (source[:,0],source[:,1])
        keys = np.rint(np.column_stack((sx,sy))*1e8).astype(np.int64)
        exact = dict(zip(map(tuple,keys),source))
        free = ring.difference(unary_union([line for _,line in contacts])) if contacts else ring
        free_paths = list(parts(free,'LineString'))
        if free_paths:
            free_paths = list(parts(linemerge(free_paths),'LineString'))
        topology = contacts, pins, exact, free_paths
        self.topology[key] = topology
        return topology

    def _junction(self, point, tolerance, polygons, blocked, single):
        eps = 1e-6
        x,y = point.x,point.y
        incident = {}
        pins, exact = [], {}
        for row in self.tree.query(box(x-eps,y-eps,x+eps,y+eps)):
            if self.tree.geometries[row].distance(point)>eps:
                continue
            key = self.owners[row]
            if key in incident or key[0] in self.artifacts:
                continue
            owner, ring = key
            if owner in blocked:
                raise ValueError('Стык принадлежит скрытой или заблокированной группе.')
            _, anchors, native, _ = self._ring_topology(owner,ring,polygons,ignore_artifacts=True)
            incident[key] = self.rings[key]
            pins.extend(anchors)
            exact.update(native)
        if len(incident)<2:
            return None

        # Noding the incident rings gives each shared arm one set of coordinates.
        # Both polygons then get the identical moved arm, even if a ring omitted nodes.
        network = unary_union(list(incident.values()))
        lines = list(parts(network,'LineString'))
        if not lines:
            return None
        transform = self.result.raster.transform
        center = np.array(point.coords[0])
        center_key = tuple(np.rint(center*1e8).astype(np.int64))
        native_center = exact.get(center_key,transform @ tuple(center))
        arms, by_ring = [], {key:[] for key in incident}
        bands = {key:ring.buffer(eps) for key,ring in incident.items()}
        for path in parts(linemerge(lines),'LineString'):
            if path.distance(point)>eps:
                continue
            station = path.project(point)
            path_pins = [path.project(pin) for pin in pins if pin.distance(path)<eps]
            limits = [0.,path.length,*path_pins]
            for direction in (-1,1):
                available = [direction*(p-station) for p in limits if direction*(p-station)>eps]
                if not available:
                    continue
                reach = min(tolerance*4,min(available))
                end = station+direction*reach
                segment = substring(path,station,end)
                if segment.length<eps:
                    continue
                line = LineString(segment.coords)
                matching = [key for key,band in bands.items() if line.difference(band).length<eps]
                if not 1<=len(matching)<=2:
                    return None
                coords = np.asarray(line.coords)
                stations = distances(coords)
                knots = stations if single else np.unique(np.r_[stations,np.linspace(0,stations[-1],5)])
                pixels = np.column_stack([np.interp(knots,stations,coords[:,axis]) for axis in (0,1)])
                world = np.asarray([exact.get(tuple(key),transform @ tuple(pixel))
                                    for key,pixel in zip(np.rint(pixels*1e8).astype(np.int64),pixels)])
                pixels[0], world[0] = center, native_center
                fraction = knots/knots[-1]
                weight = (knots<eps).astype(float) if single else (1-fraction)**2*(1+2*fraction)
                arm = Drag(matching,world,pixels,weight,float(knots[-1]))
                arms.append(arm)
                for key in matching:
                    by_ring[key].append(arm)
        if not arms or any(len(pair)!=2 for pair in by_ring.values()):
            return None
        sections = {}
        for key,(first,last) in by_ring.items():
            sections[key] = Drag([key],np.vstack((first.world[::-1],last.world[1:])),
                                 np.vstack((first.pixels[::-1],last.pixels[1:])),
                                 np.r_[first.weights[::-1],last.weights[1:]],first.length+last.length)
        return JunctionDrag(center,sections,arms,all(len(arm.owners)==2 for arm in arms))

    def plan(self, x, y, tolerance, single, polygons, blocked=(), junctions=False, ignore_artifacts=False):
        ignore_artifacts = ignore_artifacts or junctions
        excluded = set(blocked)|self.artifacts if ignore_artifacts else blocked
        hit = self.hit(x,y,tolerance,excluded)
        if hit is None:
            return None
        i,j,point = hit
        contacts,pins,exact,free_paths = self._ring_topology(i,j,polygons,ignore_artifacts)
        if junctions and pins:
            cursor = Point(x,y)
            node = min(pins,key=cursor.distance)
            if cursor.distance(node)<=tolerance*.32:
                try:
                    junction = self._junction(node,tolerance,polygons,blocked,single)
                except GEOSException:
                    pass
                except ValueError:
                    # An adjacent visible section is still usable beside a locked node.
                    if point.distance(node)<1e-6:
                        raise
                else:
                    if junction is not None:
                        return junction
        shared = [(other,line) for other,line in contacts if line.distance(point)<1e-6]
        if len(shared)>1:
            raise ValueError('Стык смежных контуров не удалось согласовать.')
        other_owner, path = shared[0] if shared else (None,None)
        if path is None:
            if not free_paths:
                return None
            path = min(free_paths,key=lambda line: line.distance(point))
        if path.distance(point)>1e-6 or path.length<1e-5:
            return None
        owners = [(i,j)] + ([other_owner] if other_owner else [])
        coords = np.asarray(path.coords)
        to_world = self.result.raster.transform
        world = np.asarray([exact[tuple(key)] if tuple(key) in exact else to_world @ tuple(pt)
                            for key,pt in zip(np.rint(coords*1e8).astype(np.int64),coords)])
        s = distances(coords)
        length = s[-1]
        center = path.project(point)
        if single:
            vertex = int(np.argmin(np.linalg.norm(coords-np.array(point.coords[0]),axis=1)))
            if abs(s[vertex]-center)<=tolerance:
                center=s[vertex]
        closed = path.is_ring
        stops = [path.project(pin) for pin in pins if pin.distance(path)<1e-6]
        if not closed:
            stops.extend([0.,length])
        if closed:
            stops = [pos+shift for pos in stops for shift in (-length,0.,length)]
        if any(abs(pos-center)<1e-6 for pos in stops):
            raise ValueError('Стык смежных контуров не удалось согласовать.')
        if closed:
            s=np.r_[s[:-1]-length,s,s[1:]+length]
            coords=np.vstack((coords[:-1],coords,coords[1:]))
            world=np.vstack((world[:-1],world,world[1:]))
        leftmost = max((pos for pos in stops if pos<center), default=center-length*.48)
        rightmost = min((pos for pos in stops if pos>center), default=center+length*.48)

        def section(left, right):
            knots = [left, center, right]
            if not single:
                knots.extend(np.linspace(left,center,5))
                knots.extend(np.linspace(center,right,5))
            nodes = np.unique(np.r_[knots,s[(s>left)&(s<right)]])
            values = np.column_stack([np.interp(nodes,s,world[:,d]) for d in range(2)])
            pixels = np.column_stack([np.interp(nodes,s,coords[:,d]) for d in range(2)])
            t = np.where(nodes<center,(center-nodes)/(center-left),(nodes-center)/(right-center))
            weights = (1-t)**2*(1+2*t) if not single else (abs(nodes-center)<1e-8).astype(float)
            return Drag(owners,values,pixels,weights,right-left)

        if single:
            return section(max(leftmost,s[s<center-1e-6][-1]), min(rightmost,s[s>center+1e-6][0]))
        radius = 5*tolerance
        reach = min(radius,.4*length) if closed else radius
        drag = section(max(leftmost,center-reach), min(rightmost,center+reach))
        if len(owners)==2:
            variants = []
            previous = drag.length
            for reach in (reach*2, reach*4, min(reach*8, length)):
                reach = min(reach,.48*length) if closed else reach
                left, right = max(leftmost,center-reach), min(rightmost,center+reach)
                if right-left>previous+1e-6:
                    variants.append(section(left,right))
                    previous = right-left
            drag.wider = tuple(variants)
        return drag


def replace_arc(ring, drag, moved, inverse):
    world=np.asarray(ring.coords)
    pixel_ring=transform_geometry(ring,inverse)
    s=distances(np.asarray(pixel_ring.coords))
    start,end=(pixel_ring.project(Point(p)) for p in drag.pixels[[0,-1]])
    mid=Point(LineString(drag.pixels).interpolate(.5,normalized=True))
    forward=(end-start)%s[-1]
    if (pixel_ring.project(mid)-start)%s[-1] > forward:
        start,end=end,start
        moved=moved[::-1]
    if abs((end-start)%s[-1]-drag.length)>1e-5:
        raise ValueError('Контур изменился. Выберите участок ещё раз.')
    offset=(s[:-1]-end)%s[-1]
    keep=np.flatnonzero((offset>1e-7)&(offset<(start-end)%s[-1]-1e-7))
    return np.vstack((moved,world[keep[np.argsort(offset[keep])]]))


def adaptive_arc(result, drag, dx, dy, straighten=False):
    """Relax a retracting arc towards its shorter path through the grabbed point."""
    transform = result.raster.transform
    delta = np.asarray((dx,dy))
    moved = drag.pixels+drag.weights[:,None]*delta
    if np.count_nonzero(drag.weights > 1e-3)>1:
        left, right = drag.pixels[[0,-1]]
        handle = int(np.argmax(drag.weights))
        span = right-left
        length = np.linalg.norm(span)
        if length>1e-8:
            normal = np.array([-span[1],span[0]])/length
            height = float(np.dot(drag.pixels[handle]-left,normal))
            retract = -float(np.dot(delta,normal))/height if abs(height)>.25 else 0.
            amount = 1. if straighten else np.clip((retract-.20)/.65,0.,1.)
            if amount:
                arc = distances(drag.pixels)
                pivot = arc[handle]
                if pivot>1e-8 and arc[-1]-pivot>1e-8:
                    path = np.vstack((left + (arc[:handle,None]/pivot)*(moved[handle]-left),
                                      moved[handle]+((arc[handle:,None]-pivot)/(arc[-1]-pivot))*(right-moved[handle])))
                    moved = moved*(1-amount)+path*amount
            moved = np.asarray(LineString(moved).simplify(.075, preserve_topology=False).coords)
    world = np.asarray([transform*tuple(point) for point in moved])
    world[[0,-1]] = drag.world[[0,-1]]
    return world


def plan_drag(result, drag, dx, dy, context=None):
    if not np.isfinite((dx,dy)).all():
        raise ValueError('Некорректное смещение.')
    original = None
    for section in (drag,*drag.wider):
        modes = (False,True) if np.count_nonzero(section.weights>1e-3)>1 else (False,)
        for straighten in modes:
            moved = adaptive_arc(result,section,dx,dy,straighten=straighten)
            try:
                return moved, validate_drag(result,section,moved,context)
            except ValueError as exc:
                if original is None:
                    original = exc
    raise original


def bounded_drag(result, drag, dx, dy, tolerance, context):
    """Keep the furthest valid motion along the user's drag direction."""
    def attempt(x,y):
        if isinstance(drag,JunctionDrag):
            try:
                return drag.reshape(context,x,y)
            except GEOSException as exc:
                raise ValueError('Не удалось согласовать границы у стыка.') from exc
        return plan_drag(result,drag,x,y,context)

    try:
        moved, changes = attempt(dx,dy)
        return moved,changes,(dx,dy),''
    except ValueError as blocked:
        if len(drag.owners)<2:
            raise
        upper=1.
        motion=float(np.hypot(dx,dy))
        minimum = min(tolerance*.045, .12)
        for step in range(1,9):
            lower = .5**step
            if lower*motion < minimum:
                break
            try:
                best=attempt(dx*lower,dy*lower)
            except ValueError:
                upper=lower
                continue
            for _ in range(4):
                effort=(lower+upper)*.5
                try:
                    best=attempt(dx*effort,dy*effort)
                except ValueError:
                    upper=effort
                else:
                    lower=effort
            return *best,(dx*lower,dy*lower),str(blocked)
        raise


def validate_drag(result, drag, moved, context=None):
    transform = result.raster.transform
    tol=abs(transform.determinant)*1e-6
    changed={}
    for i,j in drag.owners:
        old=result.features[i]['geometry']
        rings=[old.exterior,*old.interiors]
        rings[j]=replace_arc(rings[j],drag,moved,~transform)
        if len(rings[j])<3:
            raise ValueError('Граница схлопывает полигон. Уменьшите сдвиг.')
        polygon=Polygon(rings[0],rings[1:])
        if not polygon.is_valid and len(drag.owners)==2:
            # Overlay and reprojection may leave the new line crossing an
            # anchor by a few ulps. Discard only collapsed numeric fragments.
            repaired=sorted(parts(make_valid(polygon),'Polygon'),key=lambda g:-g.area)
            if repaired and sum(part.area for part in repaired[1:])<=tol:
                polygon=repaired[0]
        if not polygon.is_valid or polygon.area<.25*abs(transform.determinant):
            raise ValueError('Граница пересекает себя или схлопывает полигон. Уменьшите сдвиг.')
        changed[i]=polygon
    after=unary_union(list(changed.values()))
    if len(changed)==2:
        before=context.pair_coverage(tuple(changed)) if context is not None else unary_union([result.features[i]['geometry'] for i in changed])
        if after.symmetric_difference(before).area>tol or sum(g.area for g in changed.values())-after.area>tol:
            raise ValueError('Сдвиг создаёт щель или наложение. Уменьшите смещение.')
    else:
        if transform_geometry(after,~transform).difference(context.footprint if context is not None else _valid_footprint(result.raster)).area>1e-6:
            raise ValueError('Новая граница выходит за карту или попадает в область без данных.')
        tree=context.tree if context is not None else STRtree([f['geometry'] for f in result.features])
        nearby=tree.query(after)
        # Imported layers may contain tiny numeric discrepancies on coincident
        # edges. If a neighbouring arc could not be paired, refuse a one-sided edit.
        original_arc = LineString(drag.pixels)
        for k in nearby:
            if k in changed:
                continue
            neighbor = result.features[k]['geometry']
            if after.intersection(neighbor).area>tol:
                raise ValueError('Граница заходит на соседний полигон. Уменьшите смещение.')
        envelope = transform_geometry(original_arc.buffer(1e-6).envelope, transform)
        edge_index = context.edge_index if context is not None else None
        artifacts = edge_index.artifacts if edge_index is not None else ()
        for k in tree.query(envelope):
            if k not in changed and k not in artifacts:
                boundary = transform_geometry(result.features[k]['geometry'].boundary,~transform)
                if original_arc.intersection(boundary.buffer(1e-6)).length > 1e-3:
                    raise ValueError('Не удалось согласовать общую линию с соседом.')
    return changed


def apply_drag(result, drag, dx, dy):
    _, changed = plan_drag(result,drag,dx,dy)
    from .local_topology import patch_result
    return patch_result(result,changed)
