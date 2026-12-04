import numpy as np
import pytest
from shapely import union_all
from shapely.geometry import LineString, Polygon, box

from geotrace.boundary_drag import EdgeIndex, plan_drag
from geotrace.digitising_scope import sheet_scope
from geotrace.editing import _result_from_features, merge_polygons, transform_geometry
from geotrace.local_topology import cut_polygons, edit_vertices, snap_point
from geotrace.seam_alignment import align_seam, find_seam_alignments
from geotrace.spatial import project_geometry
from geotrace.workspace_app import prepare_batch, recognise_all
from test_boundary_drag import partition, plan
from test_document import two_sheets
from test_sheet_seams import maps


def assert_coverage(before,after):
    a=union_all([f['geometry'] for f in before.features])
    b=union_all([f['geometry'] for f in after.features])
    tolerance=abs(before.raster.transform.determinant)*1e-5
    assert a.symmetric_difference(b).area<tolerance
    assert sum(f['geometry'].area for f in after.features)-b.area<tolerance
    assert all(f['geometry'].is_valid for f in after.features)


def test_cut_at_unnoded_edge_crosses_two_objects_and_the_pieces_merge():
    result=partition([box(31,3,50,57),box(50,3,80,57)])
    index=EdgeIndex(result)
    start=snap_point(index,31.3,25,.5,'edge')
    end=snap_point(index,80.3,25,.5,'edge')
    assert start['kind']==end['kind']=='edge'
    cut=cut_polygons(result,[(start['x'], start['y']),(55,30),(end['x'],end['y'])])
    assert len(cut.features)==4
    assert_coverage(result,cut)
    merged=merge_polygons(cut,[f['properties']['object_id'] for f in cut.features])
    assert len(merged.features)==1
    assert_coverage(result,merged)
    loop=cut_polygons(result,[(60,20),(70,20),(70,30),(60,30),(60,20)])
    assert len(loop.features)==3
    assert any(f['geometry'].interiors for f in loop.features)
    assert_coverage(result,loop)
    edge_end=cut_polygons(result,[(31,25),(50,25)])
    assert len(edge_end.features)==3
    neighbor=next(f['geometry'] for f in edge_end.features if f['properties']['object_id']==2)
    assert len(neighbor.exterior.coords)==6
    assert_coverage(result,edge_end)


def test_multiple_shared_vertices_can_be_erased_or_moved_as_one_operation():
    seam = [(50,3),(50,20),(54,27),(50,34),(50,57)]
    from shapely.geometry import Polygon
    result=partition([Polygon([(31,3),*seam,(31,57)]),Polygon([*seam,(82,57),(82,3)])])
    original=[f['geometry'].wkb for f in result.features]
    erased=edit_vertices(result,[(50,20),(54,27),(50,34)],erase=True)
    assert_coverage(result,erased)
    assert sum(len(f['geometry'].exterior.coords) for f in erased.features)==10
    moved=edit_vertices(result,[(50,20),(54,27)],dx=-2,dy=2)
    assert_coverage(result,moved)
    assert all(f['geometry'].wkb!=wkb for f,wkb in zip(moved.features,original))
    assert [f['geometry'].wkb for f in result.features]==original
    assert len(merge_polygons(erased,[1,2]).features)==1


def test_retracting_densely_sampled_hook_shortens_its_common_edge():
    from shapely.geometry import Polygon
    seam=[(50,3),(50,20),(54,20),(58,20),(62,20),(65,21),(66,23),(66,25),
          (65,27),(62,28),(58,28),(54,28),(50,28),(50,57)]
    result=partition([Polygon([(31,3),*seam,(31,57)]),Polygon([*seam,(82,57),(82,3)])])
    drag=plan(result,66,24,5)
    arc,changed=plan_drag(result,drag,-15,0)
    assert len(arc)<len(drag.world)
    assert LineString(arc).length < LineString(drag.world).length*.8
    output=_result_from_features(result.raster,[dict(f,geometry=changed[i]) for i,f in enumerate(result.features)],result.colors,result.fields)
    assert_coverage(result,output)


def test_numeric_gap_merge_preserves_real_gaps():
    slight=partition([box(31,3,50,57),box(50+1e-7,3,80,57)])
    assert len(merge_polygons(slight,[1,2]).features)==1
    gap=partition([box(31,3,50,57),box(50.01,3,80,57)])
    with pytest.raises(ValueError,match='соседних'):
        merge_polygons(gap,[1,2])


def test_batch_clip_skips_outside_sheet_and_retains_native_results(tmp_path):
    doc=two_sheets()
    doc.areas=[dict(name='Clip',geometry=project_geometry(box(56.025,59.978,56.055,59.992),'EPSG:4326'))]
    doc.active_area=0
    original=doc.sheets[0].raster
    old_other=doc.sheets[1].result
    clipped,area,window=sheet_scope(doc.sheets[0],doc.area)
    assert clipped.rgb.size<original.rgb.size*.6
    assert sheet_scope(doc.sheets[1],doc.area)[0] is None
    recipes=prepare_batch(doc,'clip',tmp_path)
    assert set(recipes)=={'a'}
    output,canvas,result,_=recognise_all(doc.clone(),tmp_path,'clip',recipes)
    assert result.features and canvas.area is not None
    assert output.sheets[0].result.labels.shape==original.valid.shape
    assert np.array_equal(output.sheets[1].result.labels,old_other.labels)
    assert sum(f['geometry'].difference(doc.area).area for f in result.features)<.01
    native=union_all([f['geometry'] for f in output.sheets[0].result.features])
    assert native.difference(area).area>0


def test_join_alignment_moves_only_the_local_contact_and_ignores_true_gap():
    document=maps()
    raster=document.canvas(80)
    boxes=[box(1000,1000,1038,1040),box(1038,1000,1080,1040),
           box(1000,960,1042,1000),box(1042,960,1080,1000)]
    features=[dict(geometry=g,properties=dict(object_id=i+1,class_id=i%2+1,source_sheet='a' if i<2 else 'b',origin='automatic',review='new'))
              for i,g in enumerate(boxes)]
    result=_result_from_features(raster,features,[[1,2,3],[3,4,5]])
    items=find_seam_alignments(document,result)
    assert len(items)==1 and items[0]['offset_pixels']==pytest.approx(4)
    output=align_seam(result,items[0])
    assert_coverage(result,output)
    north,south=[output.features[i]['geometry'] for i in (0,2)]
    edge=north.boundary.intersection(south.boundary)
    assert edge.length==pytest.approx(40,abs=1e-4)
    assert find_seam_alignments(maps(gap=1),result)==[]


def test_vertex_movement_nodes_only_the_immediate_supports_on_a_sparse_neighbor():
    sparse = box(31,3,50,57)
    dense = Polygon([(50,3),(80,3),(80,57),(50,57),(50,40),(50,30),(50,20)])
    result = partition([sparse,dense])
    moved = edit_vertices(result,[(50,30)],dx=4)
    assert_coverage(result,moved)
    for feature in moved.features:
        coords = np.asarray(transform_geometry(feature['geometry'],~result.raster.transform).exterior.coords)
        assert any(np.allclose(node,[54,30]) for node in coords)
        assert any(np.allclose(node,[50,20]) for node in coords)
        assert any(np.allclose(node,[50,40]) for node in coords)
        assert feature['properties']['origin']=='manual_boundary'
    erased = edit_vertices(result,[(50,30)],erase=True)
    assert_coverage(result,erased)
    assert all(not any(np.allclose(node,[50,30]) for node in
                       transform_geometry(f['geometry'],~result.raster.transform).exterior.coords)
               for f in erased.features)


def test_one_vertex_gesture_can_include_free_vertices_on_disjoint_and_shared_polygons():
    result = partition([box(31,8,47,38),box(58,8,75,38)])
    moved = edit_vertices(result,[(47,8),(75,8)],dx=3)
    assert all(f['geometry'].is_valid for f in moved.features)
    assert all(not a['geometry'].equals(b['geometry']) for a,b in zip(result.features,moved.features))
    seam = Polygon([(50,3),(80,3),(80,57),(50,57),(50,40),(50,30),(50,20)])
    result = partition([box(31,3,50,57),seam])
    mixed = edit_vertices(result,[(50,30),(80,3)],dx=4)
    assert all(f['geometry'].is_valid for f in mixed.features)
    assert mixed.features[0]['geometry'].intersection(mixed.features[1]['geometry']).area<1e-8
    for feature in mixed.features:
        coords=transform_geometry(feature['geometry'],~result.raster.transform).exterior.coords
        assert any(np.allclose(node,[54,30]) for node in coords)
