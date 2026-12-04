import json

from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest

from test_groups_ui import click
from test_workspace_ux import scene


def visual(container, name):
    if container.objectName()==name:
        return container
    for child in container.childItems():
        found=visual(child,name)
        if found is not None:
            return found


def test_line_tools_move_to_rail_and_cursor_setting_is_enabled_by_default(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        assert backend.data['floatingActions'] is True
        rail=window.findChild(QQuickItem,'toolRail')
        settings=window.findChild(QObject,'mapSettings')
        click(window,window.findChild(QQuickItem,'openMapSettings'))
        assert settings.property('visible')
        cursor=window.findChild(QQuickItem,'floatingActionsToggle')
        click(window,cursor)
        assert not backend.data['floatingActions']
        assert not backend.settings.value('editor/floatingActions',True,type=bool)
        QTest.keyClick(window,Qt.Key_Escape)
        for _ in range(25):
            if not settings.property('visible'):
                break
            QTest.qWait(25)
        assert not settings.property('visible')
        assert backend.saveLineType(json.dumps(dict(id=0,name='Разлом',colors=['#675780'],style={})))
        click(window,window.findChild(QQuickItem,'lineToolsMode'))
        assert backend.data['lineMode']
        QTest.qWait(50)
        draw=visual(rail,'lineTool_draw')
        assert draw.isVisible()
        click(window,draw)
        assert backend.data['lineTool']=='draw' and not window.property('viewing')
        viewport=window.findChild(QQuickItem,'mapViewport')
        before=viewport.mapToScene(QPointF()).y()
        click(window,visual(rail,'lineTool_vertex'))
        assert window.findChild(QQuickItem,'lineActionsBar').isVisible()
        assert viewport.mapToScene(QPointF()).y()==before
        click(window,window.findChild(QQuickItem,'polygonToolsMode'))
        assert not backend.data['lineMode'] and window.property('viewing')
        assert visual(rail,'lineTool_draw') is None


def test_sheet_modes_require_confirmation_and_auto_has_neutral_style(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        click(window,window.findChild(QQuickItem,'workspaceSheetsButton'))
        sheet_dialog=window.findChild(QObject,'workspaceSheetsDialog')
        assert sheet_dialog.property('visible')
        scope=window.findChild(QQuickItem,'digitisingScope')
        scope.setProperty('currentIndex',1)
        backend.notify(status=backend.data['status'])
        QTest.qWait(160)
        assert scope.property('currentIndex')==1
        modal=window.findChild(QObject,'digitisingConfirmation')
        for mode,caption in (('auto','Начать обработку'),('review','Подготовить палитры'),
                             ('manual','Открыть список палитр')):
            button=visual(window.contentItem(),'digitisingMode_'+mode)
            assert button is not None and not button.property('highlighted')
            click(window,button)
            assert modal.property('visible')
            assert backend.batch_mode=='' and not backend.data['busy']
            accept=window.findChild(QQuickItem,'acceptDigitising')
            assert accept.property('text')==caption
            if mode!='manual':
                click(window,window.findChild(QQuickItem,'cancelDigitising'))
                QTest.qWait(150)
                assert sheet_dialog.property('visible') and not modal.property('visible')
            else:
                click(window,accept)
        assert backend.batch_mode=='manual' and backend.batch_scope=='full'
        assert not backend.data['busy'] and not sheet_dialog.property('visible')
        assert window.findChild(QObject,'batchPaletteDialog').property('visible')


def test_welcome_contours_are_animated_even_with_old_disabled_setting(tmp_path):
    with scene(tmp_path) as (backend,window,_):
        welcome=window.findChild(QQuickItem,'welcomeScreen')
        assert not welcome.isVisible() and not welcome.property('movingContours')
        backend.settings.setValue('editor/animateWelcome',False)
        backend.closeProject()
        QTest.qWait(100)
        assert welcome.isVisible() and welcome.property('movingContours')
        art=visual(welcome,'welcomeContours_0')
        assert art.width()>welcome.width()
        assert window.findChild(QQuickItem,'welcomeAnimationToggle') is None


def test_map_shortcuts_open_the_expected_tools_and_do_not_leak_through_dialogs(tmp_path):
    from PySide6.QtCore import QMetaObject
    from test_workspace_111_ui import vertex_scene

    with scene(tmp_path) as (backend,window,_):
        vertex_scene(backend,window)
        def key(code,modifier=Qt.NoModifier):
            QTest.keyClick(window,code,modifier)
            QTest.qWait(45)
        def dismiss(item):
            QMetaObject.invokeMethod(item,'close')
            for _ in range(25):
                if not item.property('visible'):
                    break
                QTest.qWait(20)
            assert not item.property('visible')

        for shortcut,tool in [(Qt.Key_V,0),(Qt.Key_L,0),(Qt.Key_B,5),(Qt.Key_C,1),(Qt.Key_P,3),(Qt.Key_N,4)]:
            key(shortcut)
            assert not window.property('viewing') and backend.edit_tool==tool
        key(Qt.Key_Q)
        assert window.property('viewing')
        key(Qt.Key_G)
        assert window.property('sidebarOpen') and window.property('layersMode')
        key(Qt.Key_G)
        assert not window.property('sidebarOpen')
        key(Qt.Key_A)
        assert window.property('attributesPinned')
        key(Qt.Key_A)
        key(Qt.Key_B)
        for shortcut in (Qt.Key_D,Qt.Key_K):
            key(shortcut)
            sheets=window.findChild(QObject,'workspaceSheetsDialog')
            assert sheets.property('visible')
            old=backend.edit_tool
            key(Qt.Key_B)
            assert backend.edit_tool==old
            dismiss(sheets)
            assert not window.property('viewing') and backend.edit_tool==5
        key(Qt.Key_Q)
        backend.review_sites=[
            dict(reason=reason,tool=5,marker={},bounds=bounds)
            for reason,bounds in [('Первый участок',(50,40,65,56)),('Второй участок',(70,40,85,56))]
        ]
        backend.notify(reviewCount=2)
        key(Qt.Key_R)
        assert window.property('reviewOpen')
        for shortcut,position in ((Qt.Key_BracketRight,1),(Qt.Key_BracketRight,2),(Qt.Key_BracketLeft,1)):
            key(shortcut)
            assert backend.data['reviewPosition']==position
        key(Qt.Key_R)
        assert not window.property('reviewOpen')
        key(Qt.Key_T)
        table=window.findChild(QObject,'polygonDialog')
        assert table.property('visible')
        key(Qt.Key_N,Qt.ControlModifier)
        assert table.property('visible') and not window.findChild(QObject,'unsavedDialog').property('visible')
        dismiss(table)
        view=window.findChild(QQuickItem,'mapViewport')
        key(Qt.Key_F)
        base=view.property('zoom')
        key(Qt.Key_Equal)
        assert view.property('zoom')>base
        key(Qt.Key_Minus)
        assert abs(view.property('zoom')-base)<1e-8
        key(Qt.Key_K,Qt.ControlModifier)
        search=window.findChild(QObject,'workspaceCommandSearch')
        assert search.property('visible')
        dismiss(search)
        key(Qt.Key_F1)
        help_dialog=window.findChild(QObject,'helpDialog')
        assert help_dialog.property('visible')
        key(Qt.Key_Escape)
        QTest.qWait(250)
        assert not help_dialog.property('visible')

        backend.notify(dirty=False)
        open_dialog=window.findChild(QObject,'openFileDialog')
        key(Qt.Key_O,Qt.ControlModifier)
        assert open_dialog.property('visible')
        dismiss(open_dialog)
        save_dialog=window.findChild(QObject,'projectSaveDialog')
        backend.notify(projectPath='')
        for modifier in (Qt.ControlModifier,Qt.ControlModifier|Qt.ShiftModifier):
            key(Qt.Key_S,modifier)
            assert save_dialog.property('visible')
            dismiss(save_dialog)
        key(Qt.Key_N,Qt.ControlModifier)
        assert not backend.data['rasterUrl'] and sheets.property('visible')


def test_guided_practice_runs_from_sources_to_export(tmp_path):
    from PySide6.QtCore import QUrl
    from fiona import listlayers
    from geotrace.document import load_document
    from geotrace.tutorial import world_point
    from test_groups_ui import wait
    from test_workspace_111_ui import click_map

    with scene(tmp_path) as (backend, window, _):
        original = backend.result
        backend.startTutorial()
        assert not backend.data['tutorialActive'] and backend.result is original
        backend.closeProject()

        def action(name):
            QTest.qWait(120)
            item = visual(window.contentItem(), name)
            assert item is not None and item.isVisible() and item.isEnabled(), name
            click(window, item)

        def map_click(x, y):
            raster_x, raster_y = (~backend.raster.transform) @ world_point(x, y)
            click_map(window, raster_x, raster_y)

        action('startTutorialButton')
        guide = window.findChild(QQuickItem, 'tutorialGuide')
        assert guide.isVisible() and guide.property('step') == 0
        assert not visual(window.contentItem(), 'tutorialNext').isEnabled()

        action('tutorialStepAction')
        wait(backend)
        assert [sheet.name for sheet in backend.document.sheets] == ['Запад', 'Восток']
        assert not backend.result or not backend.result.features
        action('tutorialStepAction')
        QTest.qWait(170)
        action('applyAreaButton')
        wait(backend)
        assert backend.document.area is not None

        action('tutorialNext')
        action('tutorialStepAction')
        QTest.qWait(170)
        action('digitisingMode_review')
        QTest.qWait(170)
        action('acceptDigitising')
        wait(backend)
        QTest.qWait(200)
        action('confirmBatchPalettes')
        wait(backend)
        assert backend.data['autoReady']
        QTest.qWait(160)
        assert not visual(window.contentItem(), 'tutorialNext').isEnabled()
        action('tutorialStepAction')
        wait(backend)
        assert all(sheet.result and sheet.result.features for sheet in backend.document.sheets)

        action('tutorialNext')
        action('tutorialStepAction')
        assert not window.property('viewing') and backend.edit_tool == 0
        action('tutorialPlace_island')
        assert window.findChild(QQuickItem, 'tutorialMapPin').isVisible()
        size = len(backend.result.features)
        map_click(172, 176)
        map_click(200, 176)
        assert len(backend.edit_selected) == 2
        action('quickMergeButton')
        wait(backend)
        assert len(backend.result.features) == size-1

        while guide.property('step') < 7:
            action('tutorialNext')
        action('tutorialStepAction')
        assert backend.data['groupMatching']
        action('tutorialPlace_west_match')
        map_click(302, 151)
        action('tutorialPlace_east_match')
        map_click(520, 158)
        assert backend.data['matchingA'].get('group') and len(backend.data['matchingSources']) == 1
        action('applyMatchingSources')
        wait(backend)
        assert len(backend.document.settings['matched_groups']) == 2
        assert len(backend.result.features) == size-1

        action('tutorialNext')
        assert guide.property('step') == 8 and not backend.data['groupMatching']
        action('tutorialStepAction')
        wait(backend)
        assert backend.data['reviewCount'] > 0

        action('tutorialNext')
        action('tutorialStepAction')
        QTest.qWait(170)
        action('previewSmoothingButton')
        wait(backend)
        assert backend.geometry_operation == 'smooth' and backend.data['smoothInfo']
        if backend.data['geometryReady']:
            action('applySmoothingButton')
        else:
            window.findChild(QObject,'workspaceSmoothing').setProperty('visible',False)
        QTest.qWait(170)
        action('tutorialNext')
        assert guide.property('step') == 10
        action('tutorialStepAction')
        layout = window.findChild(QObject,'workspaceLayoutWindow')
        assert layout.property('visible')
        layout.setProperty('visible',False)

        target = tmp_path/'учебная карта.gpkg'
        backend.exportFile(QUrl.fromLocalFile(str(target)))
        wait(backend)
        assert backend.data['tutorialExported']
        assert 'polygons' in listlayers(target)
        pdf = tmp_path/'учебная карта.pdf'
        backend.exportLayout(QUrl.fromLocalFile(str(pdf)), json.dumps(backend.defaultLayout()))
        wait(backend)
        assert pdf.read_bytes().startswith(b'%PDF-')
        action('tutorialNext')
        assert not guide.isVisible() and backend.result.features

        saved = tmp_path/'учебный проект.geotrace'
        backend.saveProject(QUrl.fromLocalFile(str(saved)))
        wait(backend)
        reopened = load_document(saved, tmp_path/'reopened')
        assert all('reopened' in sheet.raster.path for sheet in reopened.sheets)
        assert len(reopened.manual.features) == size-1
