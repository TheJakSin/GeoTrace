import pytest
from shapely import STRtree
from shapely.geometry import LineString, box

from geotrace.boundary_connect import Context, connect_drag
from geotrace.boundary_drag import bounded_drag, plan_drag
from geotrace.coverage_review import coverage_sites
from geotrace.editing import merge_polygons
from geotrace.linework import finish_line_extension, line_extension
from geotrace.local_topology import patch_result
from test_boundary_drag import partition, plan
from test_workspace_111 import assert_coverage


def test_large_drag_reaches_last_valid_position_then_merges():
    result=partition([box(31,3,50,57),box(50,3,55,57)])
    drag=plan(result,50,30,4)
    with pytest.raises(ValueError):
        plan_drag(result,drag,12,0,Context(result))
    _,changes,motion,reason=bounded_drag(result,drag,12,0,4,Context(result))
    assert 3<motion[0]<5 and reason
    edited=patch_result(result,changes)
    assert_coverage(result,edited)
    assert all(f['properties']['origin']=='manual_boundary' for f in edited.features)
    merged=merge_polygons(edited,[1,2])
    assert len(merged.features)==1
    assert_coverage(result,merged)


def test_connection_with_no_target_does_not_turn_into_an_ordinary_drag():
    result=partition([box(31,10,46,45),box(56,10,70,45)])
    with pytest.raises(ValueError,match='соседнего полигона'):
        connect_drag(Context(result),plan(result,46,25,1),2,0,1)


def test_coverage_labels_gap_overlap_and_uncovered_then_respects_exception():
    result=partition([box(31,10,49,45),box(50,10,70,45),box(31,5,70,10),
                      box(31,45,70,50),box(33,18,35,28)])
    sites=coverage_sites(result)
    assert {site['coverage'] for site in sites}=={'gap','overlap','uncovered'}
    gap=next(site for site in sites if site['coverage']=='gap')
    assert gap['marker']['url'].startswith('data:image/png;')
    assert all(site['coverage']!='gap' for site in coverage_sites(result,[gap['coverage_key']]))


def test_extend_endpoint_nodes_target_and_keeps_source_direction():
    lines=[LineString([(0,2),(4,2)]),LineString([(7,0),(7,5)]),LineString([(9,1),(9,6)])]
    tree=STRtree(lines)
    assert line_extension(lines,tree,0,-1,(3,6),1) is None
    plan=line_extension(lines,tree,0,-1,(7,2.1),1)
    source,target=finish_line_extension(lines,plan)
    assert list(source.coords)==[(0,2),(4,2),(7,2)]
    assert list(target.coords)==[(7,0),(7,2),(7,5)] and target.equals(lines[1])
