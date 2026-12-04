import numpy as np
import pytest
from shapely import STRtree
from shapely.geometry import Polygon, box

from geotrace.boundary_drag import EdgeIndex, apply_drag
from geotrace.editing import transform_geometry, _result_from_features
from test_editing import baseline, assert_coverage


def partition(shapes):
    result=baseline()
    features=[]
    for i,polygon in enumerate(shapes,1):
        features.append(dict(geometry=transform_geometry(polygon,result.raster.transform),
                             properties=dict(result.features[0]['properties'],object_id=i)))
    return _result_from_features(result.raster,features,result.colors,result.fields)


def plan(result,x,y,tolerance=2,single=False):
    return EdgeIndex(result).plan(x,y,tolerance,single,STRtree([f['geometry'] for f in result.features]))


def test_t_junction_and_extra_collinear_vertex():
    # The left side has one long edge; two right neighbours meet it at y=30.
    right=Polygon([(50,3),(94,3),(94,30),(50,30),(50,16)])
    result=partition([box(32,3,50,57),right,box(50,30,94,57)])
    assert plan(result,43,12) is None
    with pytest.raises(ValueError,match='Стык'):
        plan(result,50,30)
    drag=plan(result,49.5,25,4)
    assert drag.pixels[:,1].max()<=30+1e-7
    edited=apply_drag(result,drag,-3,.2)
    assert_coverage(result,edited)
    assert result.features[2]==edited.features[2]
    assert np.max(drag.weights)==pytest.approx(1)
    assert drag.weights[[0,-1]].tolist()==[0,0]
    point=plan(result,50.6,15.7,2,True)
    assert np.count_nonzero(point.weights)==1
    assert point.pixels[point.weights.argmax()]==pytest.approx([50,16])
    assert_coverage(result,apply_drag(result,point,-2,-.1))


def test_closed_hole_shared_with_island_and_invalid_drop():
    shell=box(32,3,94,57)
    island=box(55,17,75,34)
    result=partition([shell.difference(island),island])
    drag=plan(result,55.1,17.1,2)
    assert len(drag.owners)==2
    assert_coverage(result,apply_drag(result,drag,-1.5,-.5))
    with pytest.raises(ValueError):
        apply_drag(result,drag,100,60)
    assert result.features[1]['properties']['object_id']==2


def test_outer_edge_checks_nodata_and_disconnected_neighbour():
    result=partition([box(31,12,46,35),box(50,12,65,35)])
    with pytest.raises(ValueError,match='данных'):
        apply_drag(result,plan(result,31,25),-7,0)
    with pytest.raises(ValueError,match='соседний'):
        apply_drag(result,plan(result,46,21),7,0)
    edited=apply_drag(result,plan(result,46,21),2,0)
    assert edited.features[1]==result.features[1]
    assert edited.features[0]['properties']['unit_name']==result.features[0]['properties']['unit_name']


def test_retracting_a_long_hook_shortens_the_shared_boundary():
    seam = [(55,3),(55,22),(45,22),(37,24),(36,30),
            (38,35),(45,37),(55,37),(55,57)]
    result = partition([Polygon([(31,3),*seam,(31,57)]),
                        Polygon([*seam,(85,57),(85,3)])])
    drag = plan(result,36,30,4)
    edited = apply_drag(result,drag,19,0)
    assert_coverage(result,edited)
    old,new = ([f['geometry'] for f in r.features] for r in (result,edited))
    assert new[0].boundary.intersection(new[1].boundary).length < old[0].boundary.intersection(old[1].boundary).length*.78
    assert len(edited.features)==2


def test_hidden_edge_cannot_mask_visible_edge_but_shared_hidden_contact_is_protected():
    result = partition([box(31,3,46,57),box(48,3,70,57)])
    index = EdgeIndex(result)
    assert index.hit(47.8,25,3)[0]==1
    assert index.hit(47.8,25,3,{1})[0]==0


def test_boundary_tool_drags_exact_t_junction_as_three_shared_arms():
    from geotrace.boundary_connect import Context, preview
    from geotrace.workspace_app import boundary_drag_plan
    from geotrace.local_topology import patch_result

    right = Polygon([(50,3),(94,3),(94,30),(50,30),(50,16)])
    result = partition([box(32,3,50,57),right,box(50,30,94,57)])
    context = Context(result)
    index = EdgeIndex(result)
    junction = index.plan(50,30,3,False,context.tree,junctions=True)
    assert len(junction.arms)==3
    near = index.plan(50.6,29.7,3,False,context.tree,junctions=True)
    assert near.center==pytest.approx([50,30])
    for mode in ('move','connect'):
        planned = boundary_drag_plan(context,junction,4,3,3,mode,None)
        edited = patch_result(result,planned['changed'])
        assert_coverage(result,edited)
        assert len(planned['changed'])==3
        live = preview(context,planned)
        assert len(live['paths'])==3
        assert all(path[0]['x']==pytest.approx(54) for path in live['paths'])
        assert all(path[0]['y']==pytest.approx(33) for path in live['paths'])
        if mode=='connect':
            assert len(live['sharedArcs'])==3
    with pytest.raises(ValueError,match='скрытой'):
        index.plan(50,30,3,False,context.tree,{2},junctions=True)


def test_machine_width_fragment_does_not_pin_a_real_boundary():
    from geotrace.boundary_connect import Context
    from geotrace.workspace_app import boundary_drag_plan

    result = partition([box(32,3,50,57),box(50,3,94,57),box(50,22,50+2e-8,30)])
    context = Context(result)
    index = context.edge_index = EdgeIndex(result)
    assert index.artifacts=={2}
    drag = index.plan(50,30,3,False,context.tree,junctions=True)
    assert {i for i,_ in drag.owners}=={0,1}
    change = boundary_drag_plan(context,drag,3,0,3,'move',None)
    assert set(change['changed'])=={0,1}


def test_preview_hides_original_outline_beyond_the_initial_grab():
    from shapely.geometry import LineString, Point
    from geotrace.display import polygon_paths, replaced_outlines
    from geotrace.document import Document

    result = partition([box(32,3,50,57),box(50,3,94,57)])
    initial = plan(result,50,30,1)
    widened = plan(result,50,30,4)
    changed = apply_drag(result,widened,4,0)
    masks = replaced_outlines(result,{i:f['geometry'] for i,f in enumerate(changed.features)})
    bounds = (30,2,65,56)
    old = polygon_paths(result,Document(),bounds,20,drag=initial)
    new = polygon_paths(result,Document(),bounds,20,drag=initial,replaced=masks)

    def shown(paths, x, y):
        return any(LineString(row['points']).distance(Point(x,y))<1e-5 for row in paths)

    assert shown(old,50,20)
    assert not shown(new,50,20)
    assert shown(new,50,8)


def test_old_machine_width_residue_is_removed_with_two_adjacent_owners():
    from geotrace.topology import clean_result_interiors

    result = partition([box(32,3,50,57),box(50,3,94,57),box(50-2e-8,20,50+2e-8,28),
                        box(66,12,66.012,35)])
    result.features[2]['properties'].update(review='unreviewed',note='',unit_index='',unit_name='')
    cleaned = clean_result_interiors(result)
    assert [f['properties']['object_id'] for f in cleaned.features]==[1,2,4]
    assert all(f['geometry'].equals_exact(result.features[i]['geometry'],0)
               for i,f in zip((0,1,3),cleaned.features))
    result.features[2]['properties']['note']='Сохранить полевые данные'
    assert len(clean_result_interiors(result).features)==4
