from PySide6.QtCore import QMetaObject, QObject, QPointF, Q_ARG, Qt
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shapely.geometry import Polygon, box

from geotrace.editing import _result_from_features, transform_geometry
from geotrace.spatial import project_geometry
from test_document import sheet
from test_groups_ui import wait
from test_workspace_ux import scene


def choose(window, tool):
    QMetaObject.invokeMethod(window, 'chooseTool', Qt.DirectConnection,
                             Q_ARG('QVariant', tool), Q_ARG('QVariant', False))
    QTest.qWait(70)


def click_map(window, x, y):
    canvas=window.findChild(QQuickItem,'rasterCanvas')
    viewport=window.findChild(QQuickItem,'mapViewport')
    zoom=viewport.property('zoom')
    new=canvas.mapToScene(QPointF(x*zoom,y*zoom)).toPoint()
    QTest.mouseClick(window,Qt.LeftButton,Qt.NoModifier,new)
    QTest.qWait(40)


def test_eraser_marks_are_only_applied_on_enter_and_shift_is_not_stolen(tmp_path):
    with scene(tmp_path) as (backend,window,warnings):
        seam=[(140,32),(140,63),(161,86),(140,115),(140,150)]
        geometries=[Polygon([(35,32),*seam,(35,150)]),
                    Polygon([*seam,(250,150),(250,32)])]
        features=[dict(geometry=transform_geometry(g,backend.raster.transform),
                       properties=dict(backend.result.features[i]['properties'],object_id=i+1))
                  for i,g in enumerate(geometries)]
        before=_result_from_features(backend.raster,features,backend.result.colors,backend.result.fields)
        backend.set_result(before)
        choose(window,4)
        backend.setVertexMode('erase')
        click_map(window,140,63)
        click_map(window,161,86)
        click_map(window,140,115)
        assert len(backend.data['vertexMarks'])==3
        assert backend.result is before
        QTest.keyClick(window,Qt.Key_Return)
        wait(backend)
        assert backend.result is not before and backend.data['vertexMarks']==[]
        assert all(len(f['geometry'].exterior.coords)==5 for f in backend.result.features)
        QTest.keyClick(window,Qt.Key_Shift)
        assert window.property('originalOnly')
        QTest.keyClick(window,Qt.Key_Shift)
        assert not window.property('originalOnly')
        QTest.keyPress(window,Qt.Key_Shift)
        click_map(window,55,80)
        QTest.keyRelease(window,Qt.Key_Shift)
        assert not window.property('originalOnly')
        backend.undo()
        assert all(f['geometry'].equals_exact(g['geometry'],0)
                   for f,g in zip(backend.result.features,before.features))


def test_batch_review_preview_survives_menu_switch_and_crop_auto_applies(tmp_path):
    with scene(tmp_path) as (backend,window,warnings):
        backend.document.areas=[dict(name='Clip',geometry=project_geometry(box(56.02,59.965,56.12,59.99),'EPSG:4326'))]
        backend.document.active_area=0
        backend.refresh_area()
        backend.startDigitising('review','clip')
        wait(backend)
        assert len(backend.data['batchPalettes'])==2
        palette=window.findChild(QObject,'batchPaletteDialog')
        for _ in range(50):
            if palette.property('visible'):
                break
            QTest.qWait(20)
        assert palette.property('visible')
        QMetaObject.invokeMethod(palette,'close')
        backend.confirmBatch()
        wait(backend)
        draft=backend.auto_preview
        assert draft is not None
        choose(window,5)
        backend.activateSheet('b')
        assert backend.auto_preview is draft and not backend.data['autoStale']
        assert window.findChild(QObject,'rasterCanvas').property('showingAuto')
        previous=backend.result
        backend.confirmBatch()
        backend.cancelQuality()
        wait(backend)
        assert backend.auto_preview is draft and backend.result is previous
        backend.discardAuto()
        assert backend.result is previous
        backend.startDigitising('manual','clip')
        backend.openBatchPalette('a')
        wait(backend)
        assert backend.data['paletteBatch'] and backend.data['qualityReady']
        QMetaObject.invokeMethod(window.findChild(QObject,'paletteDialog'),'close')
        backend.confirmBatchPalette()
        assert sum(row['confirmed'] for row in backend.data['batchPalettes'])==1
        assert backend.auto_preview is None
        QMetaObject.invokeMethod(palette,'close')
        backend.confirmBatch()
        wait(backend)
        assert backend.auto_preview is not None and backend.result is previous
        backend.discardAuto()
        backend.startDigitising('auto','clip')
        wait(backend)
        for _ in range(20):
            QTest.qWait(30)
            if not backend.data['autoReady']:
                break
        assert backend.result is not previous and not backend.data['autoReady']
        assert backend.data['canUndo']
        backend.closeProject()
        assert not backend.data['sheets'] and not backend.data['rasterUrl']


def test_matching_takes_anchor_on_third_sheet_and_reset_keeps_project_intact(tmp_path):
    from geotrace.core import segment
    from geotrace.workspace_app import build_workspace
    with scene(tmp_path) as (backend,window,warnings):
        c=sheet('c',56.15,[180,160,110])
        backend.document.sheets.append(c)
        backend.document.set_sheet_result('c',segment(c.raster,2,5))
        backend._install(build_workspace(backend.document,backend.temp.name),fit=True)
        initial=backend.result
        backend.startMatching()
        backend.toggleMatchingSource('c',1)
        backend.toggleMatchingSource('a',1)
        backend.toggleMatchingSource('b',1)
        assert len(backend.data['matchingSources'])==2
        backend.resetMatching()
        assert not backend.data['matchingSources'] and backend.result is initial
        backend.toggleMatchingSource('c',1)
        backend.toggleMatchingSource('a',1)
        backend.toggleMatchingSource('b',1)
        backend.applyMatchingSources()
        wait(backend)
        groups=[backend.document.sheet(name).groups[1] for name in ('a','b','c')]
        assert len(set(groups))==1
        assert backend.data['matchingA']['sheet']=='c'
        assert not backend.data['matchingSources']


def test_magnetic_cut_commits_and_floating_draw_preview_leaves_edit_points_alone(tmp_path):
    with scene(tmp_path) as (backend,window,warnings):
        shapes=[box(40,40,120,150),box(120,40,200,150)]
        features=[dict(geometry=transform_geometry(g,backend.raster.transform),
                       properties=dict(backend.result.features[i]['properties'],object_id=i+1))
                  for i,g in enumerate(shapes)]
        baseline=_result_from_features(backend.raster,features,backend.result.colors,backend.result.fields)
        backend.set_result(baseline)
        choose(window,1)
        click_map(window,40,90)
        click_map(window,101,87)
        click_map(window,200,100)
        wait(backend)
        assert len(backend.result.features)==4
        assert not backend.data['editPoints'] and not backend.data['geometryReady']
        assert {f['properties']['object_id'] for f in backend.result.features}=={1,2,3,4}
        backend.undo()
        choose(window,3)
        backend.setFloatingActions(True)
        click_map(window,60,74)
        click_map(window,80,74)
        click_map(window,70,95)
        popup=window.findChild(QQuickItem,'floatingEditActions')
        assert popup.isVisible() and len(backend.data['editPoints'])==3
        backend.previewAndApply('draw')
        wait(backend)
        assert len(backend.result.features)==3 and not popup.isVisible()




def vertex_scene(backend,window):
    seam=[(140,32),(140,63),(161,86),(140,115),(140,150)]
    geometry=[Polygon([(35,32),*seam,(35,150)]), Polygon([*seam,(250,150),(250,32)])]
    features=[dict(geometry=transform_geometry(g,backend.raster.transform),
                   properties=dict(backend.result.features[i]['properties'],object_id=i+1,note='Полевые данные'))
              for i,g in enumerate(geometry)]
    before=_result_from_features(backend.raster,features,backend.result.colors,backend.result.fields)
    backend.set_result(before)
    choose(window,4)
    canvas=window.findChild(QQuickItem,'rasterCanvas')
    scale=window.findChild(QQuickItem,'mapViewport').property('zoom')
    return before, lambda x,y: canvas.mapToScene(QPointF(x*scale,y*scale)).toPoint()


def test_single_vertex_and_escape_during_drag(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        from test_workspace_111 import assert_coverage

        before,cursor=vertex_scene(backend,window)
        feedback=window.findChild(QQuickItem,'connectionCanvas')
        QTest.mousePress(window,Qt.LeftButton,Qt.NoModifier,cursor(161,86))
        QTest.mouseMove(window,cursor(150,86),25)
        assert feedback.isVisible()
        QTest.keyClick(window,Qt.Key_Escape)
        QTest.mouseRelease(window,Qt.LeftButton,Qt.NoModifier,cursor(150,86))
        assert not feedback.isVisible() and backend.result is before
        QTest.mousePress(window,Qt.LeftButton,Qt.NoModifier,cursor(161,86))
        QTest.mouseMove(window,cursor(150,86),25)
        QTest.mouseRelease(window,Qt.LeftButton,Qt.NoModifier,cursor(150,86))
        wait(backend)
        assert_coverage(before,backend.result)
        for past,current in zip(before.features,backend.result.features):
            assert current['properties']['note']=='Полевые данные'
            assert len(set(past['geometry'].exterior.coords)-set(current['geometry'].exterior.coords))==1
        backend.undo()
        assert all(a['geometry'].equals_exact(b['geometry'],0) for a,b in zip(before.features,backend.result.features))
        backend.redo()
        assert_coverage(before,backend.result)


def test_lasso_click_and_whole_vertex_selection_preview_drop_and_undo(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        from test_workspace_111 import assert_coverage

        before,cursor=vertex_scene(backend,window)
        backend.setVertexMode('select')
        feedback=window.findChild(QQuickItem,'connectionCanvas')
        QTest.mousePress(window,Qt.LeftButton,Qt.NoModifier,cursor(125,52))
        for x,y in [(175,52),(175,100),(125,100)]:
            QTest.mouseMove(window,cursor(x,y),20)
        QTest.mouseRelease(window,Qt.LeftButton,Qt.NoModifier,cursor(125,52))
        assert len(backend.data['vertexMarks'])==2
        click_map(window,140,115)
        assert len(backend.data['vertexMarks'])==3
        click_map(window,140,115)
        assert len(backend.data['vertexMarks'])==2 and backend.result is before
        QTest.mousePress(window,Qt.LeftButton,Qt.NoModifier,cursor(161,86))
        QTest.mouseMove(window,cursor(150,86),30)
        assert feedback.isVisible()
        for _ in range(120):
            if backend.data['connectionLive'].get('paths'):
                break
            QTest.qWait(20)
        assert len(backend.data['connectionLive']['paths'])==2
        assert feedback.property('geometryAtPointer') and backend.result is before
        QTest.mouseRelease(window,Qt.LeftButton,Qt.NoModifier,cursor(150,86))
        wait(backend)
        assert_coverage(before,backend.result)
        assert all(len(set(a['geometry'].exterior.coords)-set(b['geometry'].exterior.coords))==2
                   for a,b in zip(before.features,backend.result.features))
        backend.undo()
        assert all(a['geometry'].equals_exact(b['geometry'],0) for a,b in zip(before.features,backend.result.features))


def test_eraser_escape_rolls_back_only_the_current_stroke(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        before,cursor=vertex_scene(backend,window)
        backend.setVertexMode('erase')
        click_map(window,140,63)
        previous=list(backend.data['vertexMarks'])
        assert len(previous)==1
        QTest.mousePress(window,Qt.LeftButton,Qt.NoModifier,cursor(161,86))
        QTest.mouseMove(window,cursor(140,115),20)
        assert len(backend.data['vertexMarks'])==3 and backend.result is before
        QTest.qWait(60)
        frame=window.grabWindow()
        assert not frame.isNull()
        # A stored brush mark must paint over its actual map vertex. NumPy
        # scalars can reach Python correctly while painting at the QML origin.
        for x,y in [(140,63),(161,86)]:
            center=cursor(x,y)*(frame.width()/window.width())
            pixels=[frame.pixelColor(center.x()+dx,center.y()+dy)
                    for dx in range(-2,3) for dy in range(-2,3)]
            assert any(color.red()>150 and color.green()<95 and color.blue()<110 for color in pixels)

        QTest.keyClick(window,Qt.Key_Escape)
        QTest.mouseRelease(window,Qt.LeftButton,Qt.NoModifier,cursor(140,115))
        assert backend.data['vertexMarks']==previous and backend.result is before
        QTest.mousePress(window,Qt.LeftButton,Qt.NoModifier,cursor(161,86))
        QTest.mouseRelease(window,Qt.LeftButton,Qt.NoModifier,cursor(140,115))
        assert len(backend.data['vertexMarks'])==3 and backend.result is before
        QTest.mouseClick(window,Qt.RightButton,Qt.NoModifier,cursor(140,63))
        assert len(backend.data['vertexMarks'])==2 and backend.result is before
        assert not window.findChild(QQuickItem,'attributesPanel').isVisible()
        click_map(window,140,63)
        QTest.keyClick(window,Qt.Key_Return)
        wait(backend)
        assert not backend.data['vertexMarks'] and backend.result is not before
        assert all(len(f['geometry'].exterior.coords)==5 for f in backend.result.features)


def test_draft_points_move_remove_and_escape_on_polygon_cut_and_line(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        _,cursor=vertex_scene(backend,window)
        mouse=window.findChild(QQuickItem,'mapMouse')

        def drag(start, end):
            QTest.mousePress(window,Qt.LeftButton,Qt.NoModifier,cursor(*start))
            QTest.mouseMove(window,cursor(*end),25)
            assert mouse.property('draftIndex')>=0 and mouse.property('draftMoved')
            QTest.mouseRelease(window,Qt.LeftButton,Qt.NoModifier,cursor(*end))
            QTest.qWait(20)

        choose(window,3)
        for point in [(65,65),(92,72),(85,104)]:
            click_map(window,*point)
        assert len(backend.edit_points)==3
        drag((92,72),(106,80))
        assert abs(backend.edit_points[1][0]-106)<3 and len(backend.edit_points)==3
        QTest.mouseClick(window,Qt.RightButton,Qt.NoModifier,cursor(106,80))
        assert not window.findChild(QQuickItem,"attributesPanel").isVisible()
        assert len(backend.edit_points)==2
        before=backend.edit_points.copy()
        QTest.mousePress(window,Qt.LeftButton,Qt.NoModifier,cursor(65,65))
        QTest.mouseMove(window,cursor(68,80),25)
        QTest.keyClick(window,Qt.Key_Escape)
        QTest.mouseRelease(window,Qt.LeftButton,Qt.NoModifier,cursor(68,80))
        assert backend.edit_points==before

        choose(window,1)
        for point in [(65,65),(89,73),(84,103)]:
            click_map(window,*point)
        drag((89,73),(102,81))
        QTest.mouseClick(window,Qt.RightButton,Qt.NoModifier,cursor(102,81))
        assert not window.findChild(QQuickItem,"attributesPanel").isVisible()
        assert len(backend.edit_points)==2 and not backend.data['busy']

        backend.saveLineType('{"name":"Разлом","colors":["#b53239"],"style":{}}')
        backend.setLineMode(True)
        QMetaObject.invokeMethod(window,'chooseLineTool',Qt.DirectConnection,Q_ARG('QVariant','draw'))
        for point in [(67,64),(92,75),(84,105)]:
            click_map(window,*point)
        drag((92,75),(106,81))
        assert len(backend.line_points)==3 and abs(backend.data['lineDraft'][1]['x']-106)<3
        QTest.mouseClick(window,Qt.RightButton,Qt.NoModifier,cursor(106,81))
        assert not window.findChild(QQuickItem,"attributesPanel").isVisible()
        assert len(backend.line_points)==2


def test_status_follows_current_selection_and_right_click_opens_polygon_attributes(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        _,cursor=vertex_scene(backend,window)
        choose(window,0)
        backend.set_edit_selection([0,1])
        QTest.qWait(30)
        status=window.findChild(QQuickItem,'mapStatus')
        assert 'Выбрано полигонов: 2' in status.property('text')
        QMetaObject.invokeMethod(window,'chooseView')
        QTest.qWait(30)
        assert not backend.data['editSelected'] and 'Выбрано полигонов' not in status.property('text')
        QTest.mouseClick(window,Qt.RightButton,Qt.NoModifier,cursor(75,73))
        QTest.qWait(40)
        assert backend.data['selection']['object_id']==1
        assert window.findChild(QQuickItem,'attributesPanel').isVisible()
        assert 'Полигон № 1' in status.property('text')
        QTest.mouseClick(window,Qt.RightButton,Qt.NoModifier,cursor(210,73))
        assert backend.data['selection']['object_id']==2
        from test_groups_ui import click
        from test_workspace_workflow_ui import visual
        window.findChild(QQuickItem,'attributeTarget').setProperty('currentIndex',1)
        picker=window.findChild(QQuickItem,'attributeGroup')
        click(window,picker)
        search=visual(window.contentItem(),'attributeGroupSearch')
        assert search is not None and search.isVisible()
        search.setProperty('text','2')
        QTest.qWait(40)
        click(window,search)
        QTest.keyClick(window,Qt.Key_Return)
        assert picker.property('currentValue')==2



def test_workspace_eyedroppers_sample_the_sheet_and_line_style(tmp_path):
    import rasterio
    from dataclasses import replace
    import numpy as np
    from shapely.geometry import Point
    from test_groups_ui import click
    from test_workspace_workflow_ui import visual

    with scene(tmp_path) as (backend,window,_):
        active=backend.document.sheet()
        raster=active.raster
        rgb=raster.rgb.copy()
        rgb[:,24:34]=[224,192,128]
        path=tmp_path/'геологический лист.tif'
        with rasterio.open(path,'w',driver='GTiff',width=80,height=60,count=3,
                           dtype='uint8',crs=raster.crs_wkt,transform=raster.transform) as output:
            output.write(np.moveaxis(rgb,-1,0))
        active.raster=replace(raster,path=str(path),rgb=rgb)

        backend.prepareQuality()
        wait(backend)
        QTest.qWait(150)
        popup=window.findChild(QObject,'paletteDialog')
        assert popup.property('visible')
        layer=visual(window.contentItem(),'paletteMapLayer')
        click(window,visual(window.contentItem(),'sampleGroupButton'))
        pos=layer.mapToScene(QPointF(layer.width()*.35,layer.height()*.48)).toPoint()
        QTest.mouseClick(window,Qt.LeftButton,Qt.NoModifier,pos)
        assert backend.sample_lab is not None and not popup.property('picking')
        assert popup.property('focused')==3
        assert len(backend.quality_groups)==3
        QMetaObject.invokeMethod(popup,'close')
        QTest.qWait(140)

        assert backend.saveLineType('{"name":"Разлом","colors":["#b53239"],"style":{}}')
        QMetaObject.invokeMethod(window,'openWorkspacePanel',Qt.DirectConnection,Q_ARG('QVariant','lines'))
        QTest.qWait(140)
        click(window,visual(window.contentItem(),'sampleLineStyleButton'))
        assert window.property('lineSampleType')==1
        world=project_geometry(Point(56.018,59.971),'EPSG:4326')
        x,y=(~backend.raster.transform) @ (world.x,world.y)
        click_map(window,x,y)
        assert window.property('lineSampleType')==0
        assert backend.document.line_types[0]['style']['color']=='#f0c878'


def test_attribute_brush_shortcut_fields_only_empty_and_undo(tmp_path):
    import json
    from test_groups_ui import click
    from test_workspace_workflow_ui import visual

    with scene(tmp_path) as (backend,window,_):
        vertex_scene(backend,window)
        field=dict(key='lithology',label='Литология',type='text',required=False,default=None)
        assert backend.saveField(json.dumps(field),'')
        backend.inspectPolygon(75,73)
        backend.saveAttributes('Образец',json.dumps({'lithology':'Песчаник'}))
        backend.inspectPolygon(210,73)
        backend.saveAttributes('Оставить',json.dumps({}))
        QTest.keyClick(window,Qt.Key_H)
        assert window.property('attributeBrushMode')
        click_map(window,75,73)
        dialog=window.findChild(QObject,'attributeBrushDialog')
        assert dialog.property('visible')
        QTest.qWait(170)
        note=visual(window.contentItem(),'brushField_note')
        click(window,note)
        assert not note.property('checked')
        click(window,visual(window.contentItem(),'applyBrushFields'))
        QTest.qWait(120)
        original=backend.result.features[1]['geometry']
        click_map(window,210,73)
        feature=backend.result.features[1]
        assert feature['properties']['lithology']=='Песчаник'
        assert feature['properties']['note']=='Оставить'
        assert feature['geometry'].equals_exact(original,0)
        QTest.keyClick(window,Qt.Key_Z,Qt.ControlModifier)
        assert backend.result.features[1]['properties'].get('lithology') is None

        click(window,visual(window.contentItem(),'editBrushFields'))
        assert dialog.property('opened')
        note=visual(window.contentItem(),'brushField_note')
        click(window,note)
        assert note.property('checked')
        QTest.keyClick(window,Qt.Key_Return)
        click_map(window,210,73)
        assert backend.result.features[1]['properties']['note']=='Оставить'
        assert backend.result.features[1]['properties']['lithology']=='Песчаник'

        click(window,visual(window.contentItem(),'editBrushFields'))
        assert dialog.property('opened')
        click(window,visual(window.contentItem(),'brushOnlyEmpty'))
        QTest.keyClick(window,Qt.Key_Return)
        click_map(window,210,73)
        assert backend.result.features[1]['properties']['note']=='Образец'
        QTest.keyClick(window,Qt.Key_Escape)
        assert not window.property('attributeBrushMode')
