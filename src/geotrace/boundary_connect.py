"""Local boundary attachment, keeping feature identities and attributes intact."""
from dataclasses import dataclass
import numpy as np
from shapely import STRtree, get_coordinates, line_merge, make_valid
from shapely.errors import GEOSException
from shapely.geometry import Point,LineString,MultiLineString,Polygon,box
from shapely.ops import substring,unary_union
from .boundary_drag import Drag,distances,replace_arc,parts,adaptive_arc,bounded_drag
from .editing import transform_geometry,_valid_footprint


def ring_arc(ring,start,end):
    line=LineString(ring.coords);length=line.length
    a,b=line.project(Point(start)),line.project(Point(end))
    if min(abs(a-b),length-abs(a-b))<1e-6:raise ValueError('Начало и конец участка должны различаться.')
    def forward(a,b):
        if b>a:return np.asarray(substring(line,a,b).coords)
        return np.vstack((np.asarray(substring(line,a,length).coords),np.asarray(substring(line,0,b).coords)[1:]))
    if (b-a)%length<=length/2:return forward(a,b)
    return forward(b,a)[::-1]


class Context:
    def __init__(self,result,blocked=(),tree=None):
        self.result=result;self.inverse=~result.raster.transform
        self.tree=tree if tree is not None else STRtree([f['geometry'] for f in result.features])
        self.blocked=set(blocked);self._footprint=None
        self.edge_index=None
        self.coverages={}
        self.rings={}
    @property
    def footprint(self):
        if self._footprint is None:self._footprint=_valid_footprint(self.result.raster)
        return self._footprint
    def ring(self,i,j=0):
        key=i,j
        if key not in self.rings:
            g=self.result.features[i]['geometry']
            self.rings[key]=transform_geometry([g.exterior,*g.interiors][j],self.inverse)
        return self.rings[key]

    def pair_coverage(self, owners):
        key=tuple(sorted(owners))
        if key not in self.coverages:
            self.coverages[key]=unary_union([self.result.features[i]['geometry'] for i in key])
        return self.coverages[key]


@dataclass
class Target:
    owner:int
    ring:int
    pixels:np.ndarray
    world:np.ndarray
    score:float


def attachment_targets(context,drag,moved,tolerance,preferred=None):
    if tolerance<=0 or not np.isfinite(tolerance):
        raise ValueError('Некорректная область захвата.')
    pixel = np.array([context.inverse*tuple(p) for p in moved])
    active = np.flatnonzero(drag.weights > .2)
    if len(active) < 2:
        active = np.arange(len(pixel))
    first, last = pixel[active[0]], pixel[active[-1]]
    center = Point(pixel[np.argmax(drag.weights)])
    transform = context.result.raster.transform
    world_center = Point(transform*(center.x,center.y))
    radius = tolerance*1.35
    bounds = transform_geometry(box(center.x-radius,center.y-radius,center.x+radius,center.y+radius),transform)
    exclude = {i for i, _ in drag.owners}
    targets = []
    interior = None
    active_length = LineString(pixel[active]).length
    artifacts = context.edge_index.artifacts if context.edge_index is not None else ()
    for index in context.tree.query(bounds):
        index = int(index)
        if index in exclude or index in artifacts:
            continue
        polygon = context.result.features[index]['geometry']
        rings = [polygon.exterior, *polygon.interiors]
        if polygon.contains(world_center):
            distance = min(context.ring(index, j).distance(center) for j in range(len(rings)))
            if distance > tolerance*.08:
                # A deliberate incursion takes priority over a different, nearby edge.
                if index in context.blocked:
                    raise ValueError('Правка затрагивает скрытую или заблокированную группу.')
                interior = index
                continue
        if index in context.blocked:
            continue
        capture = radius if index == preferred else tolerance
        for number, native in enumerate(rings):
            ring = context.ring(index, number)
            distance = ring.distance(center)
            if distance > capture or max(ring.distance(Point(first)),ring.distance(Point(last))) > tolerance*4:
                continue
            length = min(active_length, ring.length*.4)
            a, b = first, last
            try:
                arc = LineString(ring_arc(ring,a,b))
            except ValueError:
                arc = LineString()
            if arc.is_empty or arc.length < length*.25 or arc.distance(center) > capture or arc.length > length*2:
                middle = ring.project(center)
                a = ring.interpolate((middle-length*.38)%ring.length).coords[0]
                b = ring.interpolate((middle+length*.38)%ring.length).coords[0]
                if np.dot(last-first,np.subtract(b,a)) < 0:
                    a, b = b, a
            try:
                world = ring_arc(native,transform*tuple(a),transform*tuple(b))
            except ValueError:
                continue
            arc = np.array([context.inverse*tuple(p) for p in world])
            if LineString(arc).length >= max(min(tolerance*.5,length*.25),1e-6):
                bias = tolerance*.22 if index == preferred else 0
                targets.append(Target(index,number,arc,world,distance-bias))
    if interior is not None:
        return [], interior
    return sorted(targets,key=lambda t:(t.score,t.owner,t.ring)), None


def moved_arc(context,drag,dx,dy):
    if not np.isfinite((dx,dy)).all():raise ValueError('Некорректное смещение.')
    t=context.result.raster.transform
    return drag.world+drag.weights[:,None]*np.array([t.a*dx+t.b*dy,t.d*dx+t.e*dy])


def _polygon(context,index,geometry,edited_ring=0):
    old = context.result.features[index]['geometry']
    pixel_area = abs(context.result.raster.transform.determinant)
    epsilon = pixel_area*1e-6
    if not geometry.is_valid:
        # Removing a source arc can expose a numerical backtrack at an anchor.
        # Keep the new outline only if all discarded pieces are below pixel precision.
        repaired = sorted(parts(make_valid(geometry),'Polygon'),key=lambda g:-g.area)
        if repaired and sum(part.area for part in repaired[1:])<=epsilon:
            geometry = repaired[0]
    if geometry.geom_type!='Polygon' or not geometry.is_valid or geometry.area<pixel_area*.25:
        raise ValueError('Соединение разрезает или удаляет полигон. Уменьшите участок правки.')
    if len(geometry.interiors)!=len(old.interiors):
        raise ValueError('Соединение затрагивает внутреннюю область. Выберите меньший участок.')
    new_holes = [Polygon(ring) for ring in geometry.interiors]
    for number, hole in enumerate(old.interiors, 1):
        if number == edited_ring:
            continue
        if not any(Polygon(hole).symmetric_difference(ring).area <= epsilon for ring in new_holes):
            raise ValueError('Соединение затрагивает внутреннюю область. Выберите меньший участок.')
    return geometry


def assemble(context,drag,arc):
    result=context.result;changed={};tol=abs(result.raster.transform.determinant)*1e-6
    for i,j in drag.owners:
        if i in context.blocked:raise ValueError('Группа скрыта или заблокирована.')
        old=result.features[i]['geometry'];rings=[old.exterior,*old.interiors]
        rings[j]=replace_arc(rings[j],drag,arc,context.inverse)
        changed[i]=_polygon(context,i,Polygon(rings[0],rings[1:]),j)
    for i,g in list(changed.items()):
        if transform_geometry(g,context.inverse).difference(context.footprint).area>1e-6:
            raise ValueError('Новая граница выходит за участок или попадает в область без данных.')
        for k in context.tree.query(g):
            k=int(k)
            if k in changed:continue
            old=result.features[k]['geometry']
            if g.intersection(old).area<=tol:continue
            if k in context.blocked:raise ValueError('Правка затрагивает скрытую или заблокированную группу.')
            changed[k]=_polygon(context,k,old.difference(g))
    # A pre-existing shared edge can change only inside its original coverage.
    if len(drag.owners)>1:
        indices=[i for i,j in drag.owners]
        before=unary_union([result.features[i]['geometry'] for i in indices]);after=unary_union([changed[i] for i in indices])
        if before.symmetric_difference(after).area>tol:raise ValueError('Правка проходит через стык. Уменьшите участок.')
    geometries=list(changed.values());covered=unary_union(geometries)
    if sum(g.area for g in geometries)-covered.area>tol:raise ValueError('Соединение создаёт наложение. Уменьшите участок.')
    changed={i:g for i,g in changed.items() if not g.equals_exact(result.features[i]['geometry'],0)}
    return changed


def node_anchor(context,changed,index,ring,pixel_arc,world_arc):
    """Use identical segment endpoints on both sides, including affine roundoff."""
    old=context.result.features[index]['geometry'];rings=[old.exterior,*old.interiors]
    if index in changed and changed[index].symmetric_difference(old).area>abs(context.result.raster.transform.determinant)*1e-6:
        raise ValueError('Концы выбранного участка пересекают соседа. Выберите меньший участок.')
    original=Drag([(index,ring)],world_arc,pixel_arc,np.ones(len(pixel_arc)),LineString(pixel_arc).length)
    rings[ring]=replace_arc(rings[ring],original,world_arc,context.inverse)
    changed[index]=_polygon(context,index,Polygon(rings[0],rings[1:]))


def validate_contacts(context,changed):
    tolerance=abs(context.result.raster.transform.determinant)*1e-6
    for i,g in changed.items():
        for j in context.tree.query(g):
            j=int(j)
            if j==i or (j in changed and j<i):continue
            other=changed.get(j,context.result.features[j]['geometry'])
            if g.intersection(other).area>tolerance:raise ValueError('Соединение создаёт наложение. Выберите меньший участок.')


def check_connection_scope(changed, source, target):
    if any(i not in (source,target) for i in changed):
        raise ValueError('Соединение задевает третий полигон. Выберите более короткий участок.')


def contact_sections(context,source,target,arc):
    touched=LineString(arc)
    # Intersect against a machine-width belt so equal segments with different
    # vertex densities still identify the same newly shared arc.
    transform=context.result.raster.transform
    epsilon=max(abs(transform.a),abs(transform.b),abs(transform.d),abs(transform.e))*1e-6
    shared=source.boundary.intersection(target.boundary).intersection(touched.buffer(epsilon))
    lines=list(parts(shared,'LineString'))
    if not lines:
        return []
    return [transform_geometry(line,context.inverse) for line in parts(line_merge(MultiLineString(lines)),'LineString') if line.length>epsilon]


def node_intrusion(context,drag,arc,changed):
    """Insert the exact cut nodes created on the neighbour into the source arc."""
    i,j=drag.owners[0]
    if i not in changed or len(changed)!=2:
        return arc
    target=next(g for k,g in changed.items() if k!=i)
    line=LineString(arc)
    transform=context.result.raster.transform
    epsilon=max(abs(transform.a),abs(transform.b),abs(transform.d),abs(transform.e))*1e-6
    stations=list(zip(distances(arc),map(tuple,arc)))
    left,top,right,bottom=line.bounds
    for x,y in get_coordinates(target.boundary):
        if not (left-epsilon<=x<=right+epsilon and top-epsilon<=y<=bottom+epsilon):
            continue
        point=Point(x,y)
        station=line.project(point)
        if epsilon<station<line.length-epsilon and line.distance(point)<=epsilon:
            stations.append((station,(x,y)))
    ordered=[]
    last=-1.
    for station,xy in sorted(stations,key=lambda item:item[0]):
        if station-last>epsilon:
            ordered.append(xy)
            last=station
    noded=np.asarray(ordered)
    previous=context.result.features[i]['geometry']
    rings=[previous.exterior,*previous.interiors]
    rings[j]=replace_arc(rings[j],drag,noded,context.inverse)
    changed[i]=_polygon(context,i,Polygon(rings[0],rings[1:]),j)
    return noded


def connect_drag(context,drag,dx,dy,tolerance,preferred=None):
    # Widen the moving section for a long pull, avoiding a needle-shaped tip.
    # Junctions still stop the section and an explicit single vertex stays single.
    travel=float(np.hypot(dx,dy))
    if len(drag.owners)>1:
        arc,changed,_,message=bounded_drag(context.result,drag,dx,dy,tolerance,context)
        source,target=changed
        sections=contact_sections(context,changed[source],changed[target],arc)
        if not sections:
            raise ValueError('Участок не образует общую линию.')
        return dict(changed=changed,arc=arc,target=target,shared=sections,involved=sorted(changed),
                    snapped=False,source_arc=drag.pixels,message=message)
    from .boundary_drag import EdgeIndex
    if context.edge_index is None:
        context.edge_index = EdgeIndex(context.result)
    center = drag.pixels[int(np.argmax(drag.weights))]
    scale = drag.length/10
    radii = [None,scale*.6,scale*1.6]
    if travel*2.5 > drag.length*1.05:
        radii.insert(0,max(scale*2.2,travel/3))
    def candidates():
        tried = [drag]
        for radius in radii:
            if radius is None:
                yield drag
                continue
            try:
                section = context.edge_index.plan(*center,radius,False,context.tree,context.blocked,ignore_artifacts=True)
            except ValueError:
                continue
            if section is None or section.owners!=drag.owners:
                continue
            if all(np.max(np.abs(section.pixels[[0,-1]]-other.pixels[[0,-1]]))>1e-6 for other in tried):
                tried.append(section)
                yield section

    failures = []
    for section in candidates():
        try:
            return attach_arc(context,section,dx,dy,tolerance,preferred)
        except ValueError as exc:
            failures.append(exc)
        except GEOSException:
            failures.append(ValueError('Не удалось согласовать контуры. Выберите более короткий участок.'))
    raise failures[0]


def attach_arc(context, drag, dx, dy, tolerance, preferred):
    moved = moved_arc(context,drag,dx,dy)
    targets, interior = attachment_targets(context,drag,moved,tolerance,preferred)
    owner = drag.owners[0][0]
    failure = None
    for target in targets:
        try:
            return snap_arc(context,drag,target,owner,tolerance)
        except ValueError as exc:
            if failure is None:
                failure = exc
        except GEOSException:
            continue

    for straighten in (False,True):
        arc = adaptive_arc(context.result,drag,dx,dy,straighten=straighten)
        try:
            changed = assemble(context,drag,arc)
            arc = node_intrusion(context,drag,arc,changed)
            validate_contacts(context,changed)
            source = changed.get(owner)
            neighbors = set(changed) - {owner}
            if interior is not None and neighbors != {interior}:
                raise ValueError('Участок должен образовать общую линию внутри выбранного полигона.')
            if len(neighbors)>1:
                raise ValueError('Участок касается нескольких полигонов. Подведите его к одному контуру.')
            if source is not None and neighbors:
                joined = neighbors.pop()
                sections = contact_sections(context,source,changed[joined],arc)
                if sum(line.length for line in sections)>min(tolerance*.35,drag.length*.1):
                    return dict(changed=changed,arc=arc,target=joined,involved=sorted(changed),
                                snapped=False,shared=sections,source_arc=drag.pixels)
        except ValueError as exc:
            if failure is None:
                failure = exc
    if failure is not None:
        raise failure
    raise ValueError('Подведите участок ближе к границе или внутрь соседнего полигона.')


def snap_arc(context, drag, target, owner, tolerance):
    arc = np.vstack((drag.world[0],target.world,drag.world[-1]))
    try:
        changed = assemble(context,drag,arc)
        node_anchor(context,changed,target.owner,target.ring,target.pixels,target.world)
        check_connection_scope(changed,owner,target.owner)
        validate_contacts(context,changed)
        source = changed.get(owner)
        if source is not None:
            sections = contact_sections(context,source,changed[target.owner],arc)
            if sum(line.length for line in sections) >= LineString(target.pixels).length*.95:
                return dict(changed=changed,arc=arc,target=target.owner,
                            involved=sorted(changed),snapped=True,shared=sections,source_arc=drag.pixels)
    except (ValueError,GEOSException):
        pass
    return snap_across_gap(context,drag,target,arc,tolerance)


def snap_across_gap(context, drag, target, arc, tolerance):
    owner, ring = drag.owners[0]
    source = context.result.features[owner]['geometry']
    neighbor = context.result.features[target.owner]['geometry']
    epsilon = abs(context.result.raster.transform.determinant)*1e-6
    bridge = Polygon(np.vstack((arc,drag.world[::-1])))
    pieces = list(parts(make_valid(bridge),'Polygon'))
    if not pieces:
        raise ValueError('Границы уже совпадают на выбранном участке.')
    # The connectors can cross the original contour when one coast is jagged.
    # Extend through the swept area and clip to the exact target. Neither a
    # crossing connector nor a hole along the target should be inherited by the source.
    joined = _polygon(context,owner,unary_union([source,*pieces]).difference(neighbor),ring)
    if source.difference(joined).area>epsilon:
        raise ValueError('Примыкание пересекает соседний полигон. Выберите более короткий участок.')
    if transform_geometry(joined,context.inverse).difference(context.footprint).area>1e-6:
        raise ValueError('Новая граница выходит за участок или попадает в область без данных.')
    changed = {owner:joined}
    validate_contacts(context,changed)
    shared = contact_sections(context,joined,neighbor,target.world)
    previous = transform_geometry(source.boundary,context.inverse).buffer(1e-6)
    sections = [part for line in shared for part in parts(line.difference(previous),'LineString')]
    expected = LineString(target.pixels).length
    minimum = max(1e-6, min(tolerance*.45,expected*.35))
    if max((line.length for line in sections), default=0.) < minimum or joined.difference(source).area<=epsilon:
        raise ValueError('Выбранный участок не удалось совместить целиком с контуром соседа.')
    transform = context.result.raster.transform
    precision = max(abs(transform.a),abs(transform.b),abs(transform.d),abs(transform.e))*1e-6
    trail = joined.boundary.intersection(LineString(arc).buffer(precision))
    segments = [list(line.coords) for line in parts(trail,'LineString') if line.length>precision]
    return dict(changed=changed,arc=None,paths=segments,target=target.owner,involved=[owner,target.owner],
                snapped=True,shared=sections,source_arc=drag.pixels)


def finish(context,plan):
    if not plan['changed']:raise ValueError('Границы уже совпадают на выбранном участке.')
    from .local_topology import patch_result
    return patch_result(context.result,plan['changed'],tree=context.tree)


def preview(context,plan):
    def coords(points):return [dict(x=float(x),y=float(y)) for x,y in points]
    areas=[]
    for i,g in plan['changed'].items():
        delta=g.symmetric_difference(context.result.features[i]['geometry'])
        for p in parts(delta,'Polygon'):
            pixel=transform_geometry(p,context.inverse).simplify(.12,preserve_topology=True)
            areas.append([coords(pixel.exterior.coords),*[coords(r.coords) for r in pixel.interiors]])
    arc = [context.inverse*tuple(p) for p in plan['arc']] if plan['arc'] is not None else []
    paths = [coords(context.inverse*tuple(p) for p in segment) for segment in plan.get('paths', [])]
    message=plan.get('message','')
    return dict(valid=True,arc=coords(arc),paths=paths,sharedArcs=[coords(line.coords) for line in plan['shared']],
                sourceArc=coords(plan.get('source_arc',())),areas=areas,
                limited=bool(message),message=message,
                objects=[dict(context.result.features[i]['properties']) for i in plan['involved']],snapped=plan['snapped'],target=plan['target'])
