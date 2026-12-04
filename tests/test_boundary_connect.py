import numpy as np
import pytest
from shapely.geometry import box,Polygon,Point
from shapely.ops import unary_union
from geotrace.boundary_connect import Context,connect_drag,finish,preview
from test_boundary_drag import partition,plan


def sample():return partition([box(31,10,46,45),box(50,10,70,45),box(75,10,90,45)])
def pixels(result,i):
 from geotrace.editing import transform_geometry
 return transform_geometry(result.features[i]['geometry'],~result.raster.transform)
def no_overlaps(result):
 gs=[f['geometry'] for f in result.features]
 assert sum(g.area for g in gs)==pytest.approx(unary_union(gs).area,abs=1e-7)
 assert all(g.is_valid and not g.is_empty for g in gs)


def test_drag_snaps_whole_arc_and_keeps_target_and_unrelated_geometry():
 r=sample();c=Context(r);d=plan(r,46,25,1)
 p=connect_drag(c,d,3.5,0,1);out=finish(c,p)
 assert p['snapped'] and p['target']==1
 assert pixels(out,0).boundary.intersection(pixels(out,1).boundary).length>4
 assert out.features[1]['geometry'].hausdorff_distance(r.features[1]['geometry'])<1e-10
 assert out.features[1]['properties']['object_id']==r.features[1]['properties']['object_id']
 assert out.features[2]==r.features[2]
 assert out.features[0]['properties']['object_id']==r.features[0]['properties']['object_id']
 assert out.features[0]['properties']['unit_name']==r.features[0]['properties']['unit_name']
 assert preview(c,p)['areas'] and sum(line.length for line in p['shared'])>4
 no_overlaps(out)


def test_drag_inside_neighbor_makes_new_shared_contact_without_snapping_back():
 r=sample();c=Context(r);p=connect_drag(c,plan(r,46,25,1),10,0,1)
 assert not p['snapped'];out=finish(c,p)
 assert set(p['changed'])=={0,1}
 assert pixels(out,0).boundary.intersection(pixels(out,1).boundary).length>3
 assert pixels(out,0).bounds[2]>55
 assert out.features[2]==r.features[2];no_overlaps(out)


def test_shallow_push_forms_a_shared_line_inside_neighbour():
 r=sample();c=Context(r)
 p=connect_drag(c,plan(r,46,25,1),4.6,0,1)
 out=finish(c,p)
 assert not p['snapped'] and p['target']==1
 assert pixels(out,0).bounds[2]>50.5
 shared=preview(c,p)['sharedArcs']
 assert len(shared)==1 and max(v['x'] for v in shared[0])>50.5
 assert min(v['y'] for v in shared[0])<25<max(v['y'] for v in shared[0])
 assert all(f['properties']['object_id']==i for i,f in enumerate(out.features,1))
 no_overlaps(out)


def test_target_contour_with_many_vertices_is_followed_as_one_arc():
 pts=[(50+np.sin(y/3)*.4,y) for y in range(10,46)]
 r=partition([box(31,10,46,45),Polygon([*pts,(70,45),(70,10)])]);c=Context(r)
 p=connect_drag(c,plan(r,46,25,1),3.7,0,1)
 out=finish(c,p)
 assert out.features[1]['geometry'].hausdorff_distance(r.features[1]['geometry'])<1e-10
 assert len(p['shared'])==1 and p['shared'][0].length>5
 no_overlaps(out)


def test_hidden_neighbor_cannot_be_overwritten_and_invalid_edits_are_rejected():
 r=sample();c=Context(r,blocked=[1]);d=plan(r,46,25,1)
 with pytest.raises(ValueError,match='скрыт'):connect_drag(c,d,10,0,1)
 with pytest.raises(ValueError,match='данных|участок|пересекает|разрезает'):connect_drag(Context(r),d,200,0,1)


def test_real_hole_is_preserved_or_edit_refused():
 shell=box(50,10,70,45).difference(box(52,22,55,28))
 r=partition([box(31,10,46,45),shell]);c=Context(r);d=plan(r,46,25,1)
 with pytest.raises(ValueError,match='внутреннюю'):connect_drag(c,d,10,0,1)
 assert len(r.features[1]['geometry'].interiors)==1


def test_existing_shared_edge_still_moves_both_sides_and_preserves_coverage():
 r=partition([box(31,10,50,45),box(50,10,70,45)])
 p=connect_drag(Context(r),plan(r,50,25,1),2,0,1);out=finish(Context(r),p)
 assert set(p['changed'])=={0,1}
 assert unary_union([f['geometry'] for f in r.features]).equals(unary_union([f['geometry'] for f in out.features]))
 no_overlaps(out)


def test_connect_moves_one_internal_ring_to_an_island_and_keeps_other_holes():
    outline=box(31,3,94,57)
    basin=box(45,12,80,48)
    other_hole=box(34,12,38,18)
    result=partition([outline.difference(basin.union(other_hole)),box(52,19,72,41)])
    context=Context(result)
    drag=plan(result,45,30,1)
    assert drag.owners[0][1]>0 and len(drag.owners)==1
    joined=connect_drag(context,drag,8,0,1)
    out=finish(context,joined)
    assert joined['target']==1 and not joined['snapped']
    assert len(out.features[0]['geometry'].interiors)==2
    assert any(Polygon(ring).symmetric_difference(other_hole).area<1e-8 for ring in pixels(out,0).interiors)
    assert sum(line.length for line in joined['shared'])>1
    no_overlaps(out)


def test_push_into_narrow_neighbor_does_not_snap_to_the_next_polygon():
    result=partition([box(31,10,46,45),box(50,10,53,45),box(53.5,10,70,45)])
    context=Context(result)
    joined=connect_drag(context,plan(result,46,25,3),6.6,0,3,preferred=2)
    assert joined['target']==1 and not joined['snapped']
    out=finish(context,joined)
    assert pixels(out,0).bounds[2]>52.5
    assert out.features[2]==result.features[2]
    no_overlaps(out)


def test_jagged_edges_snap_over_the_part_that_can_be_joined_without_a_crossing():
    heights = range(12,46,3)
    left_x = [45.95,43.29,45.06,44.93,46.69,44.97,44.87,46.85,44.8,43.72,43.87,43.38]
    right_x = [48.5,50.66,52.35,52.17,48.66,51.35,49.27,53.21,49.34,51.63,50.13,51.71]
    source=Polygon([(31,12),*zip(left_x,heights),(31,45)])
    neighbor=Polygon([*zip(right_x,heights),(75,45),(75,12)])
    result=partition([source,neighbor])
    context=Context(result)
    attached=connect_drag(context,plan(result,44.97,27,.75),4,2,1.5)
    out=finish(context,attached)
    assert attached['snapped'] and attached['target']==1
    assert preview(context,attached)['sharedArcs']
    assert pixels(out,0).boundary.intersection(pixels(out,1).boundary).length>1
    assert source.difference(pixels(out,0)).area<1e-8
    assert out.features[1]['geometry'].symmetric_difference(result.features[1]['geometry']).area<1e-8
    no_overlaps(out)
