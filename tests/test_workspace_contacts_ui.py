from PySide6.QtCore import QMetaObject, QPointF, Q_ARG, Qt
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shapely.geometry import LineString, Polygon, box

from geotrace.editing import _result_from_features, transform_geometry
from test_groups_ui import wait
from test_workspace_111_ui import choose, click_map
from test_workspace_ux import scene


def test_primary_action_keeps_first_row_and_zoom_goes_past_old_limit(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        window.setWidth(1500)
        choose(window,1)
        backend.notify(editPoints=[dict(x=30,y=60),dict(x=60,y=70)])
        action=window.findChild(QQuickItem,'linePreviewButton')
        viewport=window.findChild(QQuickItem,'mapViewport')
        QTest.qWait(120)
        # The main toolbar may wrap with a larger system font. The preview
        # must stay in the first row of the map's own editing controls.
        before=action.mapToItem(viewport,QPointF()).y()
        window.setWidth(1100)
        window.setProperty('sidebarOpen',True)
        window.setProperty('attributesPinned',True)
        QTest.qWait(120)
        after=action.mapToItem(viewport,QPointF())
        controls=window.findChild(QQuickItem,'contextActions')
        assert action.isVisible() and after.y()==before
        assert controls.x()<=after.x() and after.x()+action.width()<=controls.x()+viewport.property('usableWidth')
        QMetaObject.invokeMethod(viewport,'zoomAtCenter',Qt.DirectConnection,Q_ARG('QVariant',10000.))
        assert viewport.property('zoom')==96


def test_polygon_magnet_snaps_points_without_tracing_the_existing_boundary(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        source=backend.result
        props=dict(source.features[0]['properties'],object_id=1)
        geometry=transform_geometry(box(50,60,150,155),source.raster.transform)
        backend.set_result(_result_from_features(source.raster,[dict(geometry=geometry,properties=props)],
                                                 source.colors,source.fields))
        choose(window,3)
        assert not window.property('drawSnap')
        window.setProperty('drawSnap',True)
        backend.setSnapOptions('edge',16)
        QTest.qWait(120)
        assert window.findChild(QQuickItem,'cutSnapType').isVisible()
        click_map(window,52,101)
        click_map(window,53,133)
        assert len(backend.edit_points)==2
        assert [round(point[0],6) for point in backend.edit_points]==[50,50]


def test_vertex_tool_moves_one_vertex_and_shows_nearby_erase_and_select_targets(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        seam=[(120,50),(120,80),(120,95),(120,125),(120,155)]
        geometries=[Polygon([(40,50),*seam,(40,155)]),Polygon([*seam,(200,155),(200,50)])]
        features=[dict(geometry=transform_geometry(g,backend.raster.transform),
                       properties=dict(backend.result.features[i]['properties'],object_id=i+1)) for i,g in enumerate(geometries)]
        original=_result_from_features(backend.raster,features,backend.result.colors,backend.result.fields)
        backend.set_result(original)
        choose(window,4)
        canvas=window.findChild(QQuickItem,'rasterCanvas')
        viewport=window.findChild(QQuickItem,'mapViewport')
        mouse=window.findChild(QQuickItem,'mapMouse')
        zoom=viewport.property('zoom')
        for mode,y in (('erase',95),('select',80)):
            backend.setVertexMode(mode)
            targets=backend.hoverVertices(119,88,10)['nodes']
            assert len(targets)==2 and {round(p['y'],6) for p in targets}=={80,95}
            QTest.mouseMove(window,canvas.mapToScene(QPointF(120*zoom,y*zoom)).toPoint(),20)
            QTest.qWait(60)
            assert round(mouse.property('toolSnap')['nodes'][0]['y'],6)==y
        backend.setVertexMode('drag')
        assert not backend.beginEdgeDrag(120,108,3,False)
        drag=backend.beginEdgeDrag(121,95,3,False)
        assert [round(p['y'],6) for p in drag if p['weight']]==[95]
        backend.finishEdgeDrag(4,0)
        wait(backend)
        coords={(round(x,6),round(y,6)) for x,y in transform_geometry(backend.result.features[0]['geometry'],~backend.raster.transform).exterior.coords}
        assert (124,95) in coords and (120,80) in coords and (120,125) in coords
        backend.auto_preview=original
        backend.notify(autoReady=True)
        assert not backend.beginEdgeDrag(124,95,3,False)
        backend.setAutoOverlayVisible(False)
        assert backend.beginEdgeDrag(124,95,3,False)
        backend.finishEdgeDrag(-2,0)
        wait(backend)
        assert backend.auto_preview is original and backend.data['autoStale']


def test_line_extension_on_map_preserves_attributes_and_undo(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        specs=[([(35,78),(60,78)],'a'), ([(75,65),(75,96)],'b')]
        backend.document.lines=[dict(geometry=transform_geometry(LineString(coords),backend.raster.transform),
                           properties=dict(object_id=n,type_id=1,name=name)) for n,(coords,name) in enumerate(specs,1)]
        old=[f['geometry'] for f in backend.document.lines]
        backend.setLineMode(True)
        backend.setLineTool('extend')
        window.setProperty('viewing',False)
        click_map(window,60,78)
        canvas=window.findChild(QQuickItem,'rasterCanvas')
        viewport=window.findChild(QQuickItem,'mapViewport')
        zoom=viewport.property('zoom')
        QTest.mouseMove(window,canvas.mapToScene(QPointF(75*zoom,78*zoom)).toPoint(),20)
        QTest.qWait(80)
        assert backend.data['lineEndPreview']['target']
        click_map(window,75,78)
        lines=backend.document.lines
        assert lines[0]['geometry'].coords[-1]==lines[1]['geometry'].coords[1]
        assert [f['properties']['name'] for f in lines]==['a','b']
        backend.undo()
        assert [f['geometry'] for f in backend.document.lines]==old


def test_review_exception_is_saved_without_changing_polygons(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        baseline=backend.result
        features=[dict(geometry=transform_geometry(box(50,45,180,120),baseline.raster.transform),
                       properties=dict(baseline.features[0]['properties'],object_id=1))]
        expected=_result_from_features(baseline.raster,features,baseline.colors,baseline.fields)
        backend.set_result(expected)
        backend.checkTopology()
        wait(backend)
        assert backend.data['reviewCount']>0
        if not backend.data['reviewActive']:
            backend.nextReviewSite()
        assert backend.data['reviewCoverage']=='uncovered'
        key=backend.review_sites[backend.review_index]['coverage_key']
        backend.confirmReviewSite()
        assert key in backend.document.settings['coverage_ignored']
        assert backend.result is expected
        backend.checkTopology()
        wait(backend)
        assert all(site['coverage_key']!=key for site in backend.review_sites)
