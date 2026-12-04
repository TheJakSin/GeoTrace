"""The area workspace extends the established editor instead of replacing it."""
import base64
from collections import OrderedDict
from contextlib import contextmanager
import copy
from datetime import datetime
from io import BytesIO
import json
import math
from pathlib import Path
import uuid
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image
from PySide6.QtCore import Property, QTimer, QUrl, Signal, Slot
from rasterio.crs import CRS
from rasterio.transform import from_bounds
from rasterio.warp import reproject, Resampling
from shapely.geometry import Point, box, LineString

from .app import Backend
from .attributes import defaults, validate_schema, values_for
from .cartography import preview_overlay, save_line_overlay, layout_defaults, validate_layout, layout_svg, write_layout, map_image
from .core import Result, save_preview, save_overlay, segment
from .document import Document, load_document, save_document, _copy_result
from .linework import detect_lines, validate_type, draw_line, split_line, join_lines, drag_line, edit_vertex
from .quality import prepare_job, quality_job, release_preparation, Cancelled, progress_scope
from .region import read_kml, save_area_preview
from .spatial import DISPLAY_CRS, measurements, measurement_label, project_geometry
from .styles import validate_style
from .workspace_export import export_workspace
from .editing import transform_geometry


def sheet_count_label(count):
    remainder = count % 100
    if 11 <= remainder <= 14:
        suffix = 'листов'
    else:
        suffix = {1:'лист',2:'листа',3:'листа',4:'листа'}.get(count%10,'листов')
    return f'{count} {suffix}'


def seam_sites(document, result):
    from shapely.ops import unary_union
    from shapely.strtree import STRtree
    from rasterio.features import rasterize
    from .review import marker
    records = []
    raster = result.raster
    pixel_area = abs(raster.transform.determinant)
    inverse = ~raster.transform
    def add(geometry, reason):
        if geometry.is_empty or geometry.area < pixel_area*.2:
            return
        pixels = transform_geometry(geometry, inverse)
        b = pixels.bounds
        bounds = [max(0, b[0]-24), max(0, b[1]-24), min(raster.rgb.shape[1], b[2]+24), min(raster.rgb.shape[0], b[3]+24)]
        mask = rasterize([(geometry, 1)], out_shape=raster.valid.shape, transform=raster.transform, all_touched=True, dtype='uint8').astype(bool)
        if mask.any():
            records.append(dict(bounds=bounds, reason=reason, tool=5, marker=marker(mask, 0, 0)))
    for i, first in enumerate(document.sheets):
        if first.result is None:
            continue
        a = [(project_geometry(f['geometry'], first.raster.crs_wkt), first.groups.get(f['properties']['class_id'],0)) for f in first.result.features]
        for second in document.sheets[i+1:]:
            if second.result is None:
                continue
            overlap = first.footprint().intersection(second.footprint())
            if document.area is not None:
                overlap = overlap.intersection(document.area)
            if overlap.is_empty:
                continue
            b = [(project_geometry(f['geometry'], second.raster.crs_wkt), second.groups.get(f['properties']['class_id'],0)) for f in second.result.features]
            tree = STRtree([g for g, _ in b])
            conflicts = []
            for geometry, cid in a:
                part = geometry.intersection(overlap)
                for j in tree.query(part, predicate='intersects'):
                    if cid != b[j][1]:
                        conflicts.append(part.intersection(b[j][0]))
            if conflicts:
                for geometry in sorted(__import__('geotrace.region', fromlist=['polygon_parts']).polygon_parts(unary_union(conflicts)), key=lambda g:-g.area)[:30]:
                    add(geometry, f'Разные классы в перекрытии: {first.name} / {second.name}. Проверьте соответствия и приоритет листов.')
    if document.area is not None:
        coverage = unary_union([f['geometry'] for f in result.features])
        for geometry in sorted(__import__('geotrace.region', fromlist=['polygon_parts']).polygon_parts(document.area.difference(coverage)), key=lambda g:-g.area)[:30]:
            add(geometry, 'Участок без полигонов: проверьте охват листов, исключённые группы и границы.')
    return records[:120]


def seam_job(document, result):
    from .seam_alignment import align_seam, find_seam_alignments, pixel_bounds
    output = seam_sites(document,result)
    blocked = [i for i,f in enumerate(result.features)
               if f['properties']['class_id'] in document.settings.get('hidden_classes',[])]
    suggestions=[]
    for record in find_seam_alignments(document,result):
        try:
            align_seam(result,record,blocked)
        except ValueError:
            continue
        suggestions.append(dict(bounds=pixel_bounds(record,result.raster),tool=5,marker={},
                                reason=f"Продолжение контакта · {record['names'][0]} / {record['names'][1]} · {record['offset_pixels']:.1f} пикселя",
                                alignment=record))
    return suggestions+output


def seam_preview_job(document,result,record,blocked,folder):
    from .seam_alignment import align_seam
    output=align_seam(result,record,blocked)
    preview_overlay(document,output,Path(folder)/'edit-preview.png')
    return output


def build_workspace(document, folder):
    canvas = document.canvas()
    result = document.compose(canvas)
    from .topology import clean_result_interiors
    result = clean_result_interiors(result)
    save_preview(canvas, Path(folder)/'raster.png')
    preview_overlay(document, result, Path(folder)/'overlay.png', Path(folder)/'lines.png')
    return document, canvas, result


def group_workspace(document, folder):
    """Group edits retain the current objects, including unreviewed geometry."""
    if document.manual is None:
        return build_workspace(document, folder)
    result = document.manual
    if len(document.sheets)>1:
        from dataclasses import replace
        raster=result.raster
        h,w=raster.valid.shape
        bounds=(*raster.transform*(0,h), *raster.transform*(w,0))
        rgb=np.array(map_image(document,bounds,w,h))[:,:,:3]
        result=Result(replace(raster,rgb=rgb),result.labels,result.features,result.colors,result.fields)
        document.manual=result
    save_preview(result.raster, Path(folder)/'raster.png')
    preview_overlay(document, result, Path(folder)/'overlay.png', Path(folder)/'lines.png')
    return document, result.raster, result


def import_sheets(document, paths, folder):
    document.add_paths(paths)
    return build_workspace(document, folder)


def import_tutorial_sheets(document, folder):
    from .tutorial import write_sources

    document.settings['portable_sources'] = True
    paths = write_sources(Path(folder)/'tutorial-sources')
    return import_sheets(document, paths, folder)


def open_workspace(path, folder):
    document = load_document(path, Path(folder)/'sources')
    if document.manual is not None and CRS.from_wkt(document.manual.raster.crs_wkt)==CRS.from_string(DISPLAY_CRS):
        # Reopening is not a request to recompute unreviewed objects. The saved
        # output is authoritative; future explicit digitisation uses the sheets.
        document.dissolve_classes=False
        return group_workspace(document,folder)
    return build_workspace(document, folder)


def prepare_sheet(raster, token, folder, detail=None):
    save_preview(raster, Path(folder)/'palette-source.png')
    return prepare_job(raster, token, folder, detail)


def recognise_sheet(document, token, groups, folder, samples, palette):
    sheet = document.sheet()
    previous = sheet.result
    if previous is not None:
        from .attributes import change_schema
        previous = change_schema(previous, document.fields)
    native, info = quality_job(sheet.raster, previous, token, groups, folder, samples, palette)
    sheet.recipe=dict(groups=groups,samples=samples,palette=palette)
    document.set_sheet_result(sheet.id, native)
    canvas = document.canvas()
    output = document.compose(canvas)
    preview_overlay(document, output, Path(folder)/'auto-preview.png')
    info['sites'] = project_review(info['sites'], sheet.raster, canvas)
    return document, canvas, output, info


def prepare_batch(document, scope, folder):
    from .digitising_scope import sheet_scope
    from .quality import prepare
    recipes = {}
    total = len(document.sheets)
    for index, sheet in enumerate(document.sheets):
        raster, _, _ = sheet_scope(sheet, document.area if scope == 'clip' else None)
        if raster is None:
            continue
        with progress_scope(100*index/total, 1/total, f'{index+1}/{total} · {sheet.name} · '):
            palette = prepare(raster, folder).palette
        recipes[sheet.id] = dict(palette=palette, samples=[], groups=list(range(1, len(palette)+1)))
    if not recipes:
        raise ValueError('В выбранном контуре нет листов для обработки.')
    return recipes


def recognise_all(document, folder, scope='full', recipes=None, fresh=False):
    """Recognise one sheet at a time, keeping the previous project available."""
    from .digitising_scope import sheet_scope, update_sheet, window_detail
    checks = []
    total = len(document.sheets)
    processed = 0
    for index, sheet in enumerate(document.sheets):
        if recipes is not None and sheet.id not in recipes:
            continue
        raster, area, window = sheet_scope(sheet, document.area if scope == 'clip' else None)
        if raster is None:
            continue
        token = uuid.uuid4().hex
        prefix = f'{index+1}/{total} · {sheet.name} · '
        try:
            with progress_scope(100*index/total, .2/total, prefix):
                detail = window_detail(sheet.raster, raster, window)
                prepared = prepare_job(raster, token, folder, detail)
                del detail
            recipe = recipes[sheet.id] if recipes is not None else ({} if fresh else sheet.recipe)
            groups = recipe.get('groups', list(range(1, len(prepared['palette'])+1)))
            with progress_scope(100*(index+.2)/total, .8/total, prefix):
                previous = sheet.result if area is None else None
                output, info = quality_job(raster, previous, token, groups, folder,
                                           recipe.get('samples', ()), recipe.get('palette', prepared['palette']))
        finally:
            release_preparation(token)
        document.set_sheet_result(sheet.id, update_sheet(sheet, output, area))
        if scope == 'full':
            sheet.recipe = dict(groups=groups, samples=recipe.get('samples', []),
                                palette=recipe.get('palette', prepared['palette']))
        checks.append((raster, info['sites']))
        processed += 1
    if not processed:
        raise ValueError('В выбранной области нет листов с подготовленными палитрами.')
    canvas = document.canvas()
    result = document.compose(canvas)
    preview_overlay(document, result, Path(folder)/'auto-preview.png')
    sites = [site for source, items in checks for site in project_review(items, source, canvas)]
    return document, canvas, result, dict(sites=sites[:240])


def detect_sheet_lines(raster,types,folder):
    from .quality import analysis_raster
    from .region import footprint
    from .document import line_parts
    fine,_=analysis_raster(raster)
    found=detect_lines(fine,types,folder)
    domain=project_geometry(footprint(raster),raster.crs_wkt,densify=True)
    return [dict(geometry=part,properties=dict(f['properties'])) for f in found for part in line_parts(f['geometry'].intersection(domain))]


def project_review(sites, source, canvas):
    from affine import Affine
    output = []
    inverse = ~canvas.transform
    def bounds(values):
        g = box(*values)
        g = transform_geometry(g, source.transform)
        g = project_geometry(g, source.crs_wkt)
        return transform_geometry(g, inverse).bounds
    for site in sites:
        item = copy.deepcopy(site)
        item['bounds'] = list(bounds(site['bounds']))
        marker = site.get('marker')
        if marker and marker.get('url', '').startswith('data:image/png;base64,'):
            x0, y0, x1, y1 = bounds((marker['x'], marker['y'], marker['x']+marker['w'], marker['y']+marker['h']))
            x0, y0 = math.floor(x0), math.floor(y0)
            w, h = max(1, math.ceil(x1)-x0), max(1, math.ceil(y1)-y0)
            rgba = np.array(Image.open(BytesIO(base64.b64decode(marker['url'].split(',', 1)[1]))).convert('RGBA'))
            pixels = np.zeros((h, w, 4), np.uint8)
            for channel in range(4):
                reproject(rgba[:, :, channel], pixels[:, :, channel],
                          src_transform=source.transform*Affine.translation(marker['x'], marker['y']), src_crs=source.crs_wkt,
                          dst_transform=canvas.transform*Affine.translation(x0, y0), dst_crs=DISPLAY_CRS,
                          resampling=Resampling.nearest, num_threads=1)
            buffer = BytesIO()
            Image.fromarray(pixels).save(buffer, format='PNG')
            item['marker'] = dict(x=x0, y=y0, w=w, h=h, url='data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode())
        output.append(item)
    return output


def preview_smoothing(document,result,mode,strength,identities,folder):
    from .smoothing import smooth_result
    def check():
        if (Path(folder)/'smooth-cancel').exists():raise Cancelled('Предпросмотр сглаживания отменён.')
    output,info=smooth_result(document,result,mode,strength,identities,check)
    if info['changed']:
        preview_overlay(document,output,Path(folder)/'edit-preview.png',labels_ready=True)
    return output,info


_render_application = None


def render_application():
    # A process-pool worker reuses its Qt application across previews and exports.
    global _render_application
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.instance() is None:
        import os
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    _render_application = QGuiApplication.instance() or _render_application or QGuiApplication([])
    return _render_application


def viewport_images(document, result, bounds, width, height,labels_only=False):
    def encode(image):
        stream = BytesIO()
        image.save(stream, format='PNG')
        return 'data:image/png;base64,'+base64.b64encode(stream.getvalue()).decode()
    output = {} if labels_only else dict(detailUrl=encode(map_image(document, bounds, width, height, detailed=True)))
    labels=[];occupied=[];visible=box(*bounds)
    kx,ky=width/(bounds[2]-bounds[0]),height/(bounds[3]-bounds[1])
    candidates=[]
    for f in result.features if result is not None else []:
        if f['properties']['class_id'] in document.settings.get('hidden_classes',[]):continue
        cls=document.classes[f['properties']['class_id']-1];key=cls['style'].get('label','')
        if key and f['geometry'].intersects(visible):
            value=cls['name'] if key=='class_name' else f['properties'].get(key)
            if value is not None:candidates.append((f['geometry'].area,f['geometry'].intersection(visible).representative_point(),str(value),cls['style']['outline']))
    types={t['id']:t for t in document.line_types}
    if document.settings.get('lineVisible',True):
        for f in document.clipped_lines():
            t=types[f['properties']['type_id']];key=t['style'].get('label','')
            if key and f['geometry'].intersects(visible):
                value=t['name'] if key=='type_name' else f['properties'].get(key)
                if value is not None:candidates.append((f['geometry'].length,f['geometry'].interpolate(.5,normalized=True),str(value),t['style']['color']))
    for _,point,value,color in sorted(candidates,key=lambda r:-r[0]):
        if point.is_empty:continue
        value=value[:100];x=(point.x-bounds[0])*kx;y=(bounds[3]-point.y)*ky
        rect=box(x-3,y-15,x+max(12,len(value)*7)+3,y+3)
        if any(rect.intersects(r) for r in occupied):continue
        occupied.append(rect);labels.append(dict(x=point.x,y=point.y,text=value,color=color))
        if len(labels)>=300:break
    output['detailLabels']=labels
    return output


def layout_preview(document, result, settings, folder):
    from PySide6.QtCore import QByteArray
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    application = render_application()
    pages = layout_svg(document, result, settings, preview=True)
    renderer = QSvgRenderer(QByteArray(pages[0].encode()))
    if not renderer.isValid():
        raise ValueError('Не удалось построить макет.')
    size = renderer.defaultSize()
    image = QImage(size, QImage.Format_ARGB32_Premultiplied)
    image.fill(0xffffffff)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    image.save(str(Path(folder)/'layout-preview.png'))
    return len(pages)


def export_layout(document, result, settings, path, atlas=False):
    from PySide6.QtGui import QGuiApplication
    application = render_application()
    return write_layout(document, result, settings, path, atlas=atlas)


def boundary_drag_plan(context,drag,dx,dy,tolerance,mode,preferred):
    if mode=='vertices':
        return dict(changed=drag.changes(dx,dy))
    from .boundary_drag import JunctionDrag, bounded_drag
    if isinstance(drag,JunctionDrag):
        from .boundary_connect import contact_sections
        paths,changes,_,message=bounded_drag(context.result,drag,dx,dy,tolerance,context)
        shared = []
        if mode=='connect':
            for arm,path in zip(drag.arms,paths):
                if len(arm.owners)==2:
                    a,b = (i for i,_ in arm.owners)
                    shared.extend(contact_sections(context,changes[a],changes[b],path))
        return dict(arc=None,paths=paths,changed=changes,shared=shared,message=message,
                    involved=sorted(changes),snapped=False,target=None)
    if mode=='connect':
        from .boundary_connect import connect_drag
        return connect_drag(context,drag,dx,dy,tolerance,preferred)
    arc,changes,_,message=bounded_drag(context.result,drag,dx,dy,tolerance,context)
    return dict(arc=arc,changed=changes,message=message)


def connection_live_job(context,generation,result,drag,dx,dy,tolerance,mode,preferred):
    from .boundary_connect import preview
    plan=None
    try:
        plan=boundary_drag_plan(context,drag,dx,dy,tolerance,mode,preferred)
        if mode=='connect' or 'paths' in plan:
            live=preview(context,plan)
        elif mode=='vertices':
            live=dict(valid=True, arc=[], target=None, limited=False,
                      paths=[[dict(x=p['x']+p['weight']*dx, y=p['y']+p['weight']*dy) for p in path]
                             for path in drag.guide()])
        else:
            arc,changes,message=plan['arc'],plan['changed'],plan['message']
            live=dict(valid=True,arc=[dict(x=float(x),y=float(y)) for x,y in [context.inverse*tuple(p) for p in arc]],
                      areas=[],objects=[dict(result.features[i]['properties']) for i in changes],
                      snapped=False,target=None,limited=bool(message),message=message)
    except ValueError as exc:live=dict(valid=False,message=str(exc),arc=[],areas=[],objects=[])
    if live['valid']:
        from .display import replaced_outlines
        plan['replaced_outlines'] = replaced_outlines(result,plan['changed'])
    if mode!='vertices' and (not live['valid'] or live.get('limited')):
        from .boundary_drag import JunctionDrag
        start = drag.center if isinstance(drag,JunctionDrag) else drag.pixels[np.argmax(drag.weights)]
        x,y=start+(dx,dy)
        live['blockedPoint']=dict(x=float(x),y=float(y))
    live['requested']=[dx,dy]
    return generation,result,live,(dx,dy),plan


def connection_finish_job(context,drag,dx,dy,tolerance,preferred,mode,plan=None):
    from .boundary_connect import finish
    plan=plan if plan is not None else boundary_drag_plan(context,drag,dx,dy,tolerance,mode,preferred)
    message=plan.get('message','')
    output=finish(context,plan)
    if message:
        output.edit_status=f'Граница сдвинута до допустимого положения. {message}'
    return output


class WorkspaceBackend(Backend):
    layoutPrepared = Signal()
    workspacePanelRequested = Signal(str)
    exportFrameReady = Signal()
    detailRefreshRequested = Signal()
    externalFileRequested = Signal(QUrl)
    historyRestored = Signal()
    lineStyleSampled = Signal()
    groupsMatched = Signal()

    def __init__(self, *args, **kwargs):
        self.connection_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="geotrace-connection")
        self.connection_generation=0;self.connection_future=None;self.connection_pending=None
        self.connection_geo=None;self.connection_target=None;self.connection_plan=None
        self.display_drag = None
        self.edit_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="geotrace-edit")
        self.document = Document()
        from threading import Event
        self.update_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='geotrace-update')
        self.update_future=None;self.update_cancel=Event();self.update_progress=(0,0);self.update_release=None
        self.update_automatic = False
        self.workspace_future = None
        self.workspace_kind = ''
        self.pending_document = None
        self._installing = False
        self.line_selection = []
        self.line_points = []
        self.line_preview = []
        self.line_drag = None
        self.layout_settings = None
        self.last_view = None
        self.detail_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix='geotrace-detail')
        self.detail_future = None
        self.detail_pending = None
        self.detail_key = None
        self.detail_running = None
        self.line_continue = None
        self.matching_a={}
        self.matching_b={}
        self.matching_cache = OrderedDict()
        self.matching_apply=False
        self.workspace_preview = True
        self.batch_recipes = {}
        self.batch_confirmed = set()
        self.batch_scope = 'clip'
        self.batch_mode = ''
        self.batch_signature = None
        self.batch_apply = False
        self.palette_raster = None
        self.vertex_marks = {}
        self.polygon_epoch=0
        self.polygon_view_key=None
        self.rebuild_selected_ids=[]
        super().__init__(*args, **kwargs)
        from .detail_tiles import DetailTiles
        self.detail_tiles=DetailTiles(self.detail_pool,Path(self.temp.name)/'detail-tiles')
        self.prepare_on_import = False
        recent = self.settings.value('workspace/recent', [], type=list)
        self.notify(boundaryMode='move',connectionLive={},
                    autoDisplay=True,reviewCoverage='',lineEndPreview={},
                    workspaceEnabled=True, tutorialActive=False, tutorialExported=False, sheets=[], projectClasses=[], activeSheet='', lineTypes=[], lineCount=0,
                    lineMode=False, lineTool='select', lineVisible=True, lineLocked=False, polygonsLocked=False,
                    linesUrl='', lineDraft=[], lineSelected=[], lineSelection={}, lineSelectionPaths=[], lineFields=[], linePreviewCount=0,
                    paletteInputUrl='', paletteWidth=1, paletteHeight=1, selectionMeasurement='',
                    summary={}, layoutPreviewUrl='', layoutPages=0, layoutTemplates=[], recentProjects=recent,
                    classMappings=[], checkpointItems=[], workspacePanel='',sheetCountLabel='0 листов',
                    polygonPaths=[],polygonEpoch=0,drawClassId=0,groupFocusId=0,hiddenClassIds=[],
                    editStrokeWidth=float(self.settings.value('editor/strokeWidth',1.4)),
                    detailUrl='', detailRect={}, detailLabels=[],detailTiles=[], lineDragPreview=[],
                    automaticUpdatesEnabled=self.settings.value('updates/automatic',True,type=bool),
                    updateAutoOpen=False, updateState='idle',updateMessage='Проверьте наличие новой версии.',updateProgress=0,updateVersion='',updateNotes='',
                    groupMatching=False,matchingSide='A',matchingA={},matchingB={},matchingUrl='',matchingSources=[],matchingSheet='',
                    batchMode='',batchScope='clip',batchPalettes=[],paletteBatch=False,autoStale=False,
                    vertexMode='drag',vertexMarks=[],snapType='both',snapRadius=8,snapIntersections=False,
                    floatingActions=self.settings.value('editor/floatingActions', True, type=bool),
                    status='Создайте проект участка: добавьте KML и листы карты.')

    batchPalettesPrepared = Signal()

    def task(self, kind, function, *args, quality=False):
        if self.data['busy']:
            return False
        self.workspace_kind = kind
        if quality:
            import time
            self.quality_started = time.monotonic()
            for name in ('quality-cancel', 'quality-progress.json'):
                (Path(self.temp.name)/name).unlink(missing_ok=True)
        self.workspace_future = self.pool.submit(function, *args)
        self.kind = 'quality_segment' if kind == 'recognise' else kind
        if kind=='autosave_workspace':
            self.notify(busy=True,backgroundAutosave=True,autosaveStatus='Создаю копию восстановления…',
                        autosaveError='')
            return True
        labels = {'import':'Добавляю листы и совмещаю координаты…', 'open':'Открываю проект участка…',
                  'rebuild':'Собираю общий результат…', 'prepare':'Готовлю палитру листа…',
                  'prepare_batch':'Подбираю палитры листов…', 'recognise':'Оцифровываю лист…',
                  'recognise_all':'Оцифровываю листы по очереди…', 'save':'Сохраняю проект участка…',
                  'export_workspace':'Сохраняю слои GeoPackage…', 'detect_lines':'Бета-поиск линейных объектов…',
                  'layout':'Готовлю макет…', 'export_layout':'Экспортирую макет…',
                  'smooth':'Сглаживаю общие границы…', 'checkpoint':'Создаю контрольное сохранение…',
                  'seams':'Проверяю стыки и покрытие участка…', 'topology':'Ищу щели и наложения…'}
        self.notify(busy=True,error=False,qualityBusy=quality,qualityCancelPending=False,qualityProgress=0,status=labels[kind])
        return True

    def _install(self, output, fit=False):
        document, canvas, result = output[:3]
        self.detail_key = None
        self.detail_pending = None
        self.detail_running = None
        if self.detail_tiles.reset(document,canvas):self.notify(detailUrl='',detailLabels=[],detailTiles=[])
        self._installing = True
        try:
            self.document, self.raster = document, canvas
            self.view = dict(document.view)
            self.revision += 1
            self.reset_basemap()
            self.points, self.roi, self.proposal = [], None, None
            self.set_result(result)
            self.refresh_area()
            self.notify(width=canvas.rgb.shape[1], height=canvas.rgb.shape[0], rasterUrl=self.url('raster.png'),
                        filename=document.sheets[0].name if len(document.sheets)==1 else f'Новый проект · {sheet_count_label(len(document.sheets))}', metadata=f'EPSG:3857 · {sheet_count_label(len(document.sheets))} · геодезические измерения',
                        sheetCountLabel=sheet_count_label(len(document.sheets)),
                        layerSettings=dict(self.view), hintUrl='', hintCount=0, proposalReady=False)
            self.publish_document()
            if fit:
                self.mapLoaded.emit()
        finally:
            self._installing = False

    @Slot()
    def poll(self):
        if getattr(self,'_closing',False):return
        self.poll_connection()
        self.poll_updates()
        self.poll_detail()
        if self.workspace_future is None or not self.workspace_future.done():
            super().poll()
            return
        future, self.workspace_future = self.workspace_future, None
        kind = self.workspace_kind
        try:
            output = future.result()
            if self.data['qualityBusy'] and (Path(self.temp.name)/'quality-cancel').exists():
                raise Cancelled('Расчёт остановлен. Прежние данные сохранены.')
            if kind in ('import', 'open', 'rebuild'):
                if kind in ('import', 'open') or self.auto_preview is None:
                    self.clear_auto_preview()
                else:
                    self.notify(autoStale=True)
                self.palette_raster = None
                self.reset_quality()
                self._install(output, fit=kind in ('import', 'open'))
                self.restore_batch()

                if kind == 'open':
                    recovering = getattr(self, 'is_recovery', False)
                    self.project_path = self.document.source_project if recovering else self.load_target
                    if recovering:
                        self.restored_path = Path(self.load_target)
                        self.document.source_project = self.project_path
                    self.is_recovery = False
                    self.undo_stack.clear()
                    self.redo_stack.clear()
                    self.autosaved_revision = self.edit_revision
                    if recovering:
                        self.autosaved_revision=self.edit_revision-1
                    self.notify(tutorialActive=False, tutorialExported=False,
                                projectPath=self.project_path, projectName=Path(self.project_path).stem if self.project_path else 'Восстановленный проект', dirty=recovering,
                                canUndo=False, canRedo=False, autosaveStatus='Проект открыт')
                    if self.project_path:
                        self.remember_recent(self.project_path)
                self.notify(status=getattr(self,'rebuild_note','') or 'Листы совмещены. Выберите лист для подготовки или сопоставьте его группы.')
                self.rebuild_note=''
                if kind=='rebuild' and self.matching_apply:
                    self.matching_apply=False
                    self.groupsMatched.emit()
                if kind=='rebuild' and self.rebuild_selected_ids:
                    ids=set(self.rebuild_selected_ids);self.rebuild_selected_ids=[]
                    self.set_edit_selection([i for i,f in enumerate(self.result.features) if f['properties']['object_id'] in ids and self.feature_visible(f)])
            elif kind == 'prepare_batch':
                self.batch_recipes = output
                self.batch_confirmed.clear()
                self.save_batch_palettes()
                self.publish_batch()
                self.notify(status='Палитры готовы. Проверьте нужные листы или подтвердите все.')
                QTimer.singleShot(0, self.batchPalettesPrepared.emit)
            elif kind == 'prepare':
                self.base_palette = output['palette']
                self.quality_original = copy.deepcopy(self.base_palette)
                self.quality_groups = list(range(1, len(self.base_palette)+1))
                self.palette_labels = np.load(Path(self.temp.name)/'palette-labels.npy', allow_pickle=False)
                sheet = self.document.sheet()
                recipe = self.batch_recipes.get(sheet.id, {}) if self.data['paletteBatch'] else sheet.recipe
                if recipe:
                    from .palette import split_labels
                    self.palette_samples=copy.deepcopy(recipe.get('samples',[]))
                    self.quality_groups=list(recipe.get('groups',self.quality_groups))
                    self.quality_original=copy.deepcopy(recipe.get('palette',self.base_palette))
                    if self.palette_samples:
                        self.sample_lab=np.load(Path(self.temp.name)/'palette-lab.npy',allow_pickle=False)
                        for sample in self.palette_samples:
                            self.palette_labels=split_labels(self.sample_lab,self.palette_labels,sample)
                self.revision += 1
                self.update_palette()
                self.notify(qualityReady=True, paletteInputUrl=self.url('palette-source.png'),
                            paletteWidth=(self.palette_raster or sheet.raster).rgb.shape[1], paletteHeight=(self.palette_raster or sheet.raster).rgb.shape[0],
                            qualityNote=f"{sheet.name} · {output['source_note']}",
                            qualityEvidenceUrl=self.url('quality-evidence.png'), status='Палитра листа готова.')
                QTimer.singleShot(0, self.palettePrepared.emit)
            elif kind in ('recognise','recognise_all'):
                from shutil import copyfile
                copyfile(Path(self.temp.name)/'auto-preview.png', Path(self.temp.name)/'workspace-preview.png')
                self.pending_document, canvas, self.auto_preview, info = output
                self.auto_revision = self.edit_revision
                self.review_sites, self.review_index = info['sites'], -1
                self.revision += 1
                self.notify(autoReady=True, autoStale=False, autoPreviewUrl=self.url('workspace-preview.png'), reviewCount=len(self.review_sites),
                            autoSummary=f'Результат участка: {len(self.auto_preview.features)} полигонов',
                            status='Предпросмотр готов. Примените результат после проверки.')
                if kind == 'recognise_all' and self.batch_apply:
                    QTimer.singleShot(0, self.acceptAuto)
                self.batch_apply = False
            elif kind in ('save', 'autosave_workspace'):
                self.autosaved_revision = self.edit_revision
                self.view_dirty = False
                if kind == 'save':
                    self.project_path = self.save_target
                    self.remove_active_recovery(include_restored=True)
                    self.remember_recent(self.project_path)
                    self.notify(dirty=False, projectPath=self.project_path, projectName=Path(self.project_path).stem,
                                autosaveStatus='Проект сохранён', status='Проект участка сохранён.')
                    QTimer.singleShot(0, self.projectSaved.emit)
                else:
                    self.notify(autosaveStatus='Копия восстановления · '+datetime.now().strftime('%H:%M'))
            elif kind == 'detect_lines':
                self.line_preview = output
                self.notify(linePreviewCount=len(output), status=f'Найдено линий: {len(output)}. Проверьте предложения перед применением.')
                self.paint_line_preview()
            elif kind == 'smooth':
                if getattr(self,'smooth_cancelled',False):raise Cancelled('Предпросмотр сглаживания отменён.')
                output,info=output
                self.edit_preview=output if info['changed'] else None
                self.geometry_operation='smooth';self.geometry_primary_id=None
                if info['changed']:
                    message=(f"Сглажено участков: {info['arcs']} · полигонов: {info['changed']}. "
                             f"Смещение до {info['max_shift_working']:.2f} px карты. "
                             f"Вершины: {info['vertices_before']} → {info['vertices_after']}.")
                elif not info['eligible']:
                    message='В выбранной области нет общих границ со ступеньками для сглаживания.'
                else:
                    message='На этой силе границы остались прежними. Увеличьте силу или выберите «Плавное».'
                if info['limited']:message+=' Сила ограничена проверкой геометрии.'
                self.notify(smoothInfo=message,geometryReady=bool(info['changed']),geometryPreviewVisible=True,
                    editPreviewUrl=self.url('edit-preview.png') if info['changed'] else '',editSelectionUrl='',status=message)
            elif kind == 'layout':
                self.revision += 1
                self.notify(layoutPreviewUrl=self.url('layout-preview.png'), layoutPages=output, status='Макет готов к просмотру.')
                self.layoutPrepared.emit()
            elif kind == 'checkpoint':
                self.refresh_checkpoints()
                self.notify(status='Контрольное сохранение создано.')
            elif kind in ('seams','topology'):
                self.review_sites, self.review_index = output, -1
                self.review_started = None
                self.seam_revision = self.edit_revision
                self.notify(reviewCount=len(output), reviewPosition=0, reviewSeam=False, reviewCoverage='',
                            reviewMarker={},reviewText='',reviewDecision='',reviewActive=False,
                            status=f'Участков для проверки: {len(output)}.' if output else 'Проверка завершена. Замечаний нет.')
                if output:
                    QTimer.singleShot(0,self,lambda:self.workspacePanelRequested.emit('review'))
            else:
                self.notify(status=f'Сохранено: {output}')
                if self.data['tutorialActive'] and kind in ('export_workspace', 'export_layout'):
                    self.notify(tutorialExported=True)
        except Cancelled as exc:
            self.batch_apply=False
            self.matching_apply=False
            self.rebuild_note=''
            self.notify(status=str(exc), error=False)
        except Exception as exc:
            self.matching_apply=False
            self.rebuild_note=''
            if kind=='autosave_workspace':
                self.notify(autosaveStatus='Копия восстановления не создана',autosaveError=str(exc))
            else:
                self.notify(status=str(exc), error=True)
        finally:
            self.notify(busy=False, qualityBusy=False, qualityCancelPending=False,backgroundAutosave=False)
        super().poll()

    @Slot()
    def closeProject(self):
        if self.data['busy']:
            return
        self.discardRecovery()
        self.endGroupMatching()
        self.clear_auto_preview()
        self.reset_quality()
        self.batch_mode = ''
        self.batch_scope = 'clip'
        self.batch_signature = None
        self.batch_recipes.clear()
        self.batch_confirmed.clear()
        self.palette_raster = None
        self.document = Document()
        self.project_path = ''
        self.raster = None
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.detail_pending = self.detail_running = self.detail_key = None
        self.detail_tiles.reset(self.document, None)
        self.reset_basemap()
        self.last_view = None
        self.pending_areas = []
        self.line_preview = None
        self.view_dirty = False
        self.review_log.clear()
        self._installing = True
        try:
            self.set_result(None)
        finally:
            self._installing = False
        self.publish_batch()
        self.notify(tutorialActive=False, tutorialExported=False,
                    rasterUrl='', areaName='', areaUrl='', areaOptions=[], linesUrl='', lineCount=0,
                    lineTypes=[], lineMode=False, lineDraft=[], lineSelected=[], lineSelection={}, linePreviewCount=0,
                    lineSelectionPaths=[], lineFields=[], projectPath='', projectName='', filename='',
                    sheets=[], activeSheet='', projectClasses=[], classMappings=[], summary={}, sheetCountLabel='0 листов',
                    detailUrl='', detailTiles=[], detailLabels=[], width=1, height=1, metadata='',
                    dirty=False, canUndo=False, canRedo=False, autosaveStatus='', error=False, reviewLogged=0,
                    status='Новый проект. Добавьте листы карты или контур KML.')

    @Slot()
    def startTutorial(self):
        if self.data['busy'] or self.document.sheets or self.document.areas:
            return
        self.notify(tutorialActive=True, tutorialExported=False)

    @Slot()
    def endTutorial(self):
        self.notify(tutorialActive=False, tutorialExported=False)

    @Slot()
    def addTutorialSheets(self):
        if not self.data['tutorialActive'] or self.data['busy'] or self.document.sheets:
            return
        self.record_undo(None)
        self.task('import', import_tutorial_sheets, self.document.clone(), self.temp.name)

    @Slot()
    def addTutorialArea(self):
        if not self.data['tutorialActive'] or not self.document.sheets or self.document.area is not None:
            return
        self.loadArea(QUrl.fromLocalFile(str(Path(self.temp.name)/'tutorial-sources'/'Учебный участок.kml')))

    @Slot(str, result='QVariantMap')
    def focusTutorialPlace(self, place):
        from .tutorial import PLACES, world_point

        if not self.data['tutorialActive'] or self.data['busy'] or self.raster is None or place not in PLACES:
            return {}
        x, y = (~self.raster.transform) @ world_point(*PLACES[place])
        self.focusPolygon.emit(x-128, y-90, x+128, y+90)
        return dict(x=x, y=y)

    @Slot(QUrl)
    def openFile(self, url):
        path = url.toLocalFile()
        if path.lower().endswith('.kml'):
            self.loadArea(url)
        elif path.lower().endswith('.geotrace'):
            if self.data['busy']:
                return
            self.load_target = path
            self.is_recovery = False
            self.task('open', open_workspace, path, self.temp.name)
        else:
            self.addSheets([url])

    @Slot('QVariantList')
    def addSheets(self, urls):
        if self.data['busy']:
            return
        paths = [u.toLocalFile() if isinstance(u, QUrl) else QUrl(str(u)).toLocalFile() or str(u) for u in urls]
        if not paths:
            return
        if self.data['tutorialActive']:
            self.endTutorial()
        self.record_undo(None)
        self.task('import', import_sheets, self.document.clone(), paths, self.temp.name)

    @Slot(str)
    def activateSheet(self, identity):
        if self.data['busy'] or self.document.sheet(identity) is None:
            return
        self.document.active_sheet = identity
        self.reset_quality()
        self.palette_raster = None
        self.publish_document()
        self.notify(status=f'Активный лист: {self.document.sheet().name}. Подготовка использует весь лист.')

    @Slot(str)
    def removeSheet(self, identity):
        if self.data['busy'] or len(self.document.sheets) <= 1:
            self.notify(status='В проекте должен остаться хотя бы один лист.', error=True)
            return
        self.record_undo(None)
        doc = self.document.clone()
        doc.sheets = [s for s in doc.sheets if s.id != identity]
        doc.active_sheet = doc.sheets[0].id
        self.task('rebuild', build_workspace, doc, self.temp.name)

    @Slot(str, bool)
    def setSheetVisible(self, identity, value):
        if self.data['busy'] or self.document.sheet(identity) is None:
            return
        self.record_undo(None)
        doc = self.document.clone()
        doc.sheet(identity).visible = value
        self.task('rebuild', build_workspace, doc, self.temp.name)

    @Slot(bool)
    def setSmoothScanSeams(self, value):
        if self.data['busy']:return
        doc=self.document.clone()
        doc.settings['smooth_scan_seams']=value
        doc.manual=_copy_result(self.result)
        self._group_change(doc,'Отображение стыков сканов обновлено. Координаты и объекты сохранены.')

    @Slot(QUrl)
    def loadArea(self, url):
        if self.data['busy']:
            return
        try:
            from types import SimpleNamespace
            self.pending_areas = read_kml(url.toLocalFile(), SimpleNamespace(crs_wkt=CRS.from_epsg(3857).to_wkt()))
            self.notify(areaOptions=[name for name, _ in self.pending_areas])
            self.areaPrepared.emit()
        except ValueError as exc:
            self.notify(error=True, status=str(exc))

    @Slot(int)
    def previewArea(self, index):
        if not 0 <= index < len(self.pending_areas):
            return
        if self.raster is None:
            self.notify(status='Участок выбран. После добавления листов появится его карта.')
            return
        from .region import set_area
        try:
            name, geometry = self.pending_areas[index]
            candidate = set_area(self.raster, geometry, name)
            save_preview(candidate, Path(self.temp.name)/'area-draft-raster.png')
            save_area_preview(candidate, candidate.area, Path(self.temp.name)/'area-draft.png')
            self.revision += 1
            self.notify(areaDraftUrl=self.url('area-draft.png'), areaDraftRasterUrl=self.url('area-draft-raster.png'))
        except ValueError as exc:
            self.notify(error=True, status=str(exc))

    @Slot(int)
    def applyArea(self, index):
        if self.data['busy'] or not 0 <= index < len(self.pending_areas):
            return
        name, geometry = self.pending_areas[index]
        self.record_undo(None)
        doc = self.document.clone()
        # Preserve each individual contour for atlas generation.
        doc.areas = [dict(name=n, geometry=g) for n, g in self.pending_areas]
        doc.active_area = index
        if not doc.sheets:
            self.document = doc
            self.notify(areaName=name, areaOptions=[], status='KML добавлен. Теперь добавьте листы карты.')
            self.mark_dirty()
            return
        self.task('rebuild', build_workspace, doc, self.temp.name)

    @Slot()
    def clearArea(self):
        if not self.data['busy'] and self.document.sheets:
            self.record_undo(None)
            doc = self.document.clone()
            doc.active_area = -1
            self.task('rebuild', build_workspace, doc, self.temp.name)

    def refresh_area(self):
        if self.raster is None:
            return
        save_area_preview(self.raster, self.document.area, Path(self.temp.name)/'area.png')
        self.notify(areaName=self.document.areas[self.document.active_area]['name'] if self.document.area is not None else '',
                    areaUrl=self.url('area.png') if self.document.area is not None else '', areaDraftUrl='', areaDraftRasterUrl='', areaOptions=[])

    def clear_auto_preview(self):
        super().clear_auto_preview()
        self.pending_document = None
        if hasattr(self, 'data'):
            self.notify(autoStale=False)

    def scope_signature(self, scope):
        area=self.document.area if scope=='clip' else None
        return dict(area=area.wkb_hex if area is not None else '',
                    sheets={sheet.id:sheet.raster.area.wkb_hex if sheet.raster.area is not None else ''
                            for sheet in self.document.sheets})

    def restore_batch(self):
        saved = self.document.settings.get('batch_palettes', {})
        if not isinstance(saved,dict):
            saved = {}
        scope = saved.get('scope', 'clip')
        signature = self.scope_signature(scope)
        if saved.get('signature') == signature and saved.get('mode') in ('review','manual'):
            self.batch_mode = saved['mode']
            self.batch_scope = scope
            self.batch_signature = signature
            self.batch_recipes = copy.deepcopy(saved.get('recipes', {}))
            self.batch_confirmed = set(saved.get('confirmed', []))
        elif self.batch_signature != self.scope_signature(self.batch_scope):
            self.batch_mode = ''
            self.batch_signature = None
            self.batch_recipes.clear()
            self.batch_confirmed.clear()
        self.publish_batch()

    def save_batch_palettes(self):
        self.document.settings['batch_palettes'] = dict(mode=self.batch_mode,scope=self.batch_scope,
            signature=self.batch_signature,recipes=copy.deepcopy(self.batch_recipes),confirmed=sorted(self.batch_confirmed))
        self.view_dirty = True
        self.notify(dirty=True)

    def publish_batch(self):
        rows = [dict(id=sheet.id, name=sheet.name, confirmed=sheet.id in self.batch_confirmed,
                     prepared=sheet.id in self.batch_recipes,
                     swatches=[value.get('color', '') for value in self.batch_recipes.get(sheet.id, {}).get('palette', [])][:10])
                for sheet in self.document.sheets
                if self.batch_mode == 'manual' or sheet.id in self.batch_recipes]
        self.notify(batchMode=self.batch_mode, batchScope=self.batch_scope, batchPalettes=rows)

    @Slot(str,str)
    def startDigitising(self, mode, scope):
        if self.data['busy'] or self.polygon_locked() or not self.document.sheets:
            return
        if mode not in ('auto', 'review', 'manual') or scope not in ('clip', 'full'):
            return
        if scope == 'clip' and self.document.area is None:
            self.notify(status='Выберите участок KML или переключитесь на полные листы.', error=True)
            return
        signature=self.scope_signature(scope)
        if mode != self.batch_mode or scope != self.batch_scope or signature != self.batch_signature:
            self.batch_recipes.clear()
            self.batch_confirmed.clear()
        self.batch_mode, self.batch_scope, self.batch_signature = mode, scope, signature
        self.publish_batch()
        if mode == 'auto':
            self.run_batch(None, apply=True)
        elif mode == 'review' and not self.batch_recipes:
            self.task('prepare_batch', prepare_batch, self.document.clone(), scope, self.temp.name, quality=True)
        else:
            self.batchPalettesPrepared.emit()

    def run_batch(self, recipes, apply=False):
        self.batch_apply = apply
        self.auto_revision = self.edit_revision
        self.task('recognise_all', recognise_all, self.document.clone(), self.temp.name,
                  self.batch_scope, recipes, True, quality=True)

    @Slot(str)
    def openBatchPalette(self, identity):
        if self.data['busy'] or self.document.sheet(identity) is None:
            return
        from .digitising_scope import sheet_scope
        sheet = self.document.sheet(identity)
        raster, _, _ = sheet_scope(sheet, self.document.area if self.batch_scope == 'clip' else None)
        if raster is None:
            self.notify(status='Этот лист находится вне выбранной обрезки.', error=True)
            return
        self.document.active_sheet = identity
        self.publish_document()
        self.prepare_palette(raster, batch=True)

    @Slot()
    def confirmBatchPalette(self):
        if self.data['busy'] or not self.data['paletteBatch'] or not any(self.quality_groups):
            return
        identity = self.document.active_sheet
        self.batch_recipes[identity] = dict(palette=copy.deepcopy(self.quality_original),
                                           groups=list(self.quality_groups),
                                           samples=copy.deepcopy(self.palette_samples))
        self.batch_confirmed.add(identity)
        self.save_batch_palettes()
        self.publish_batch()
        self.batchPalettesPrepared.emit()

    @Slot()
    def showBatchPalettes(self):
        self.batchPalettesPrepared.emit()

    @Slot()
    def confirmBatch(self):
        if self.data['busy'] or self.polygon_locked():
            return
        recipes = {key: value for key, value in self.batch_recipes.items()
                   if self.batch_mode == 'review' or key in self.batch_confirmed}
        if recipes:
            self.batch_confirmed.update(recipes)
            self.save_batch_palettes()
            self.publish_batch()
            self.run_batch(recipes)

    def prepare_palette(self, raster, batch=False):
        self.reset_quality()
        self.palette_raster = raster
        self.notify(paletteBatch=batch,error=False)
        self.quality_token = uuid.uuid4().hex
        detail = (raster, 'Палитра выбранной обрезки') if batch and self.batch_scope == 'clip' else None
        self.task('prepare', prepare_sheet, raster, self.quality_token, self.temp.name, detail, quality=True)

    @Slot()
    def prepareQuality(self):
        if self.document.sheet() is None or self.data['busy']:
            return
        self.prepare_palette(self.document.sheet().raster)

    @Slot(float, float, float, float)
    def setSheetFrame(self, x0, y0, x1, y1):
        if self.data['busy'] or self.document.sheet() is None:
            return
        try:
            from .region import set_area
            doc = self.document.clone()
            sheet = doc.sheet()
            reference = self.palette_raster or sheet.raster
            geometry = transform_geometry(box(x0, y0, x1, y1), reference.transform)
            sheet.raster = set_area(sheet.raster, geometry, 'Рамка листа')
            self.record_undo(None)
            self.reset_quality()
            self.task('rebuild', build_workspace, doc, self.temp.name)
        except ValueError as exc:
            self.notify(error=True, status=str(exc))

    @Slot()
    def resetSheetFrame(self):
        if self.data['busy'] or self.document.sheet() is None:
            return
        from dataclasses import replace
        doc = self.document.clone()
        sheet = doc.sheet()
        if sheet.raster.source_valid is None:
            return
        sheet.raster = replace(sheet.raster, valid=sheet.raster.source_valid, source_valid=None, area=None, area_name='')
        self.record_undo(None)
        self.reset_quality()
        self.task('rebuild', build_workspace, doc, self.temp.name)

    @contextmanager
    def palette_source(self):
        previous = self.raster
        if self.document.sheet() is not None:
            self.raster = self.palette_raster or self.document.sheet().raster
        try:
            yield
        finally:
            self.raster = previous

    @Slot(int, int, result=int)
    def samplePalette(self, x, y):
        with self.palette_source():
            return super().samplePalette(x, y)

    @Slot(int)
    def focusPalette(self, identity):
        with self.palette_source():
            super().focusPalette(identity)

    @Slot()
    def previewQuality(self):
        if self.polygon_locked():
            return
        if self.document.sheet() is None or self.data['busy']:
            return
        if not self.data['qualityReady']:
            self.prepareQuality()
            return
        if not any(self.quality_groups):
            self.notify(status='Оставьте хотя бы одну целевую заливку.', error=True)
            return
        self.auto_revision = self.edit_revision
        self.task('recognise', recognise_sheet, self.document.clone(), self.quality_token,
                  list(self.quality_groups), self.temp.name, list(self.palette_samples), list(self.quality_original), quality=True)

    @Slot()
    def digitiseAll(self):
        if self.polygon_locked():
            return
        if self.document.sheets and not self.data['busy']:
            self.auto_revision=self.edit_revision
            self.task('recognise_all', recognise_all, self.document.clone(), self.temp.name, quality=True)

    @Slot()
    def acceptAuto(self):
        if self.polygon_locked():
            return
        if self.pending_document is None:
            super().acceptAuto()
            return
        if self.data['busy'] or self.auto_preview is None:
            return
        if self.data['autoStale'] or self.auto_revision != self.edit_revision:
            self.notify(status='Предпросмотр устарел после изменения проекта. Запустите обработку снова.', error=True)
            return
        self.record_undo(None)
        document, result = self.pending_document, self.auto_preview
        self.pending_document = None
        self.document = document
        save_preview(result.raster, Path(self.temp.name)/'raster.png')
        preview_overlay(document, result, Path(self.temp.name)/'overlay.png', Path(self.temp.name)/'lines.png')
        self.auto_preview = None
        self._install((document, result.raster, result))
        self.notify(autoReady=False, autoStale=False, autoPreviewUrl='', status='Оцифровка применена. Можно сопоставить группы листов.')

    def install_geometry_overlay(self):
        # set_result draws the authoritative styled overlay from the edited labels.
        pass

    def notify(self, **changes):
        if 'lineDraft' in changes:
            changes['lineContinuing'] = self.line_continue is not None
        if 'autosaveStatus' in changes:
            changes.setdefault('autosaveError','')
        super().notify(**changes)

    def set_result(self, output):
        from .topology import clean_result_interiors
        output=clean_result_interiors(output)
        self.polygon_epoch+=1
        self.polygon_view_key=None
        if output is not None and self.document.sheets:
            self.document.fields = copy.deepcopy(output.fields)
            while len(self.document.classes) < len(output.colors):
                index = len(self.document.classes)
                self.document.classes.append(dict(id=index+1, name=f'Класс {index+1}',
                    style=validate_style(dict(fill='#%02x%02x%02x' % tuple(output.colors[index])))))
            preview_overlay(self.document, output, Path(self.temp.name)/'overlay.png', Path(self.temp.name)/'lines.png',
                            labels_ready=True)
        super().set_result(output)
        self.notify(polygonEpoch=self.polygon_epoch)
        if self.document.sheets and output is not None:
            self.publish_document()

    def mark_dirty(self):
        super().mark_dirty()
        if not self._installing and self.result is not None:
            self.document.manual = _copy_result(self.result)
            self.document.fields = copy.deepcopy(self.result.fields)
        self.document.view = dict(self.view)
        self.detailRefreshRequested.emit()

    def refresh_selection(self):
        super().refresh_selection()
        if self.result is not None and 0 <= self.selected < len(self.result.features):
            indices = self.edit_selected or [self.selected]
            area = sum(measurements(self.result.features[i]['geometry'])['area_m2'] for i in indices)
            self.notify(selectionMeasurement=f'{area/10000:,.3f} га · {area/1e6:,.4f} км²'.replace(',', ' '))
        else:
            self.notify(selectionMeasurement='')

    def feature_visible(self,feature):
        return feature['properties']['class_id'] not in self.document.settings.get('hidden_classes',[])

    @Slot(float,float,float,float,float)
    @Slot(float,float,float,float,float,bool)
    def requestPolygonVectors(self,x,y,width,height,zoom,show_auto=False):
        if not np.isfinite((x,y,width,height,zoom)).all() or min(width,height,zoom)<=0:return
        result=self.edit_preview if self.data.get('geometryReady') and self.data.get('geometryPreviewVisible',True) and self.edit_preview is not None else self.result
        if show_auto and self.auto_preview is not None:result=self.auto_preview
        selected=[self.result.features[i]['properties']['object_id'] for i in self.edit_selected] if self.result else []
        if not selected and self.result is not None and 0<=self.selected<len(self.result.features):selected=[self.result.features[self.selected]['properties']['object_id']]
        if result is not self.result and result is not None:
            old={f['properties']['object_id']:f['geometry'] for f in self.result.features} if self.result else {}
            selected=[f['properties']['object_id'] for f in result.features if f['properties']['object_id'] not in old or not f['geometry'].equals_exact(old[f['properties']['object_id']],0)]
        active_drag = (self.edge_drag or (self.display_drag if self.data['busy'] else None)) if result is self.result else None
        checked = self.connection_plan if active_drag is not None else None
        replaced = checked[1].get('replaced_outlines') if checked else None
        doc=self.pending_document if show_auto and self.pending_document is not None else self.document
        bounds = x,y,width,height
        base_key = id(result),id(doc),self.polygon_epoch,tuple(selected),bounds,zoom
        key = base_key,id(active_drag),id(replaced)
        if key==self.polygon_view_key:
            return
        from .display import polygon_paths
        cut_key=(id(result),id(doc),self.polygon_epoch)
        if getattr(self,'polygon_cut_key',None)!=cut_key:
            from .sheet_seams import technical_boundaries
            self.polygon_cuts=technical_boundaries(doc,result)
            self.polygon_cut_key=cut_key
        tree = self.tree if result is self.result else None
        if getattr(self,'polygon_base_view_key',None)!=base_key:
            self.polygon_base_paths = polygon_paths(result,doc,bounds,zoom,selected,tree=tree,cuts=self.polygon_cuts)
            self.polygon_base_view_key = base_key
        paths = self.polygon_base_paths
        if active_drag is not None:
            affected = set(replaced) if replaced is not None else {index for index,_ in active_drag.owners}
            replacement = polygon_paths(result,doc,bounds,zoom,selected,active_drag,tree,self.polygon_cuts,
                                        replaced=replaced,indices=affected) if affected else []
            paths = [row for row in paths if row['featureIndex'] not in affected] + replacement
        self.polygon_view_key=key
        self.notify(polygonPaths=paths)

    def edit_index(self):
        if self.edge_index is None:
            from .boundary_drag import EdgeIndex
            self.edge_index = EdgeIndex(self.result)
        return self.edge_index

    def blocked_features(self):
        hidden = tuple(self.data.get('hiddenClassIds', []))
        key = (id(self.result), hidden)
        if getattr(self,'blocked_key',None)!=key:
            hidden_set = set(hidden)
            self.blocked_nodes = {index for index, feature in enumerate(self.result.features)
                                  if feature['properties']['class_id'] in hidden_set}
            self.blocked_key = key
        return self.blocked_nodes

    @Slot(str,int)
    def setSnapOptions(self, kind, radius):
        if kind in ('both','vertex','edge') and 2<=radius<=32:
            self.notify(snapType=kind,snapRadius=radius)

    @Slot(bool)
    def setSnapIntersections(self, enabled):
        self.notify(snapIntersections=enabled)

    @Slot(bool)
    def setFloatingActions(self, enabled):
        self.settings.setValue('editor/floatingActions', enabled)
        self.notify(floatingActions=enabled)

    @Slot()
    def discardGeometryPreview(self):
        if self.data['busy'] or not self.data['geometryReady']:
            return
        self.invalidate_edit_preview()
        self.notify(status='Предпросмотр отменён.',error=False)

    @Slot(float,float,float,str,result='QVariantMap')
    def snapEditPoint(self, x, y, tolerance, kind):
        if self.result is None or self.data['busy'] or self.data['polygonsLocked']:
            return {}
        from .local_topology import snap_point
        return snap_point(self.edit_index(),x,y,tolerance,kind,self.blocked_features(),
                          kind!='vertex' and self.data['snapIntersections'])

    @Slot(float,float,result=bool)
    def pickDrawGroup(self, x,y):
        if not self.tree or self.data['busy']:
            return False
        for index in self.tree.query(Point(self.world(x,y)), predicate='intersects'):
            feature = self.result.features[index]
            if self.feature_visible(feature):
                self.setDrawGroup(feature['properties']['class_id'])
                return True
        return False

    @Slot(str)
    def setVertexMode(self, mode):
        if mode not in ('drag','erase','select') or self.data['busy'] or mode==self.data['vertexMode']:
            return
        self.cancelEdgeDrag()
        self.clearVertexMarks()
        self.notify(vertexMode=mode)

    @Slot()
    def clearVertexMarks(self):
        self.brush_marks = None
        self.vertex_marks.clear()
        if self.data.get('vertexMarks'):
            self.notify(vertexMarks=[])

    def can_edit_vertices(self):
        return (self.result is not None and not self.data['busy'] and not self.polygon_locked()
                and not self.auto_overlay_active() and not self.data.get('geometryReady'))

    @Slot(result=bool)
    def beginVertexBrush(self):
        if not self.can_edit_vertices():
            return False
        self.brush_marks = self.vertex_marks.copy()
        return True

    @Slot(bool)
    def finishVertexBrush(self, keep):
        previous = getattr(self, 'brush_marks', None)
        self.brush_marks = None
        if not keep and previous is not None:
            self.vertex_marks = previous
            self.notify(vertexMarks=list(previous.values()))

    @Slot(float,float,float,result='QVariantMap')
    def beginMarkedVertexDrag(self, x, y, tolerance):
        if not self.can_edit_vertices() or not self.vertex_marks:
            return {}
        point = self.snapEditPoint(x,y,tolerance,'vertex')
        if not point or (round(point['x'],7),round(point['y'],7)) not in self.vertex_marks:
            return {}
        self.clearBoundaryConnection()
        from .local_topology import VertexSelection
        points = [(p['x'],p['y']) for p in self.vertex_marks.values()]
        try:
            self.edge_drag = VertexSelection(self.result, points, self.connection_context())
        except ValueError as exc:
            self.notify(status=str(exc),error=True)
            return dict(point=point, paths=[])
        self.connection_tolerance = tolerance
        return dict(point=point, paths=self.edge_drag.guide())

    @Slot(float,float,float,bool)
    def markVertexPoints(self, x,y,radius,toggle):
        if not self.can_edit_vertices():
            return
        from .local_topology import indexed_nodes
        if toggle:
            node = self.snapEditPoint(x,y,radius,'vertex')
            nodes = [node] if node else []
        else:
            nodes = indexed_nodes(self.edit_index(),Point(x,y).buffer(radius),self.blocked_features())
        self.store_vertex_marks(nodes,toggle)

    @Slot(float,float,float)
    def unmarkVertex(self,x,y,radius):
        if not self.can_edit_vertices() or self.data['vertexMode']!='erase' or not self.vertex_marks:
            return
        key = min(self.vertex_marks,key=lambda point:math.hypot(point[0]-x,point[1]-y))
        if math.hypot(key[0]-x,key[1]-y)<=radius:
            del self.vertex_marks[key]
            self.notify(vertexMarks=list(self.vertex_marks.values()))

    @Slot(float,float,float,float,float)
    def markVertexStroke(self,x0,y0,x1,y1,radius):
        if not self.can_edit_vertices():
            return
        from .local_topology import indexed_nodes
        brush=LineString(((x0,y0),(x1,y1))).buffer(radius)
        self.store_vertex_marks(indexed_nodes(self.edit_index(),brush,self.blocked_features()))

    def store_vertex_marks(self,nodes,toggle=False):
        changed=False
        for point in nodes:
            key = round(point['x'],7),round(point['y'],7)
            if toggle and key in self.vertex_marks:
                self.vertex_marks.pop(key)
                changed=True
            elif key not in self.vertex_marks:
                self.vertex_marks[key] = dict(x=point['x'],y=point['y'])
                changed=True
        if changed:
            self.notify(vertexMarks=list(self.vertex_marks.values()))

    @Slot(str)
    def lassoVertices(self, encoded):
        if not self.can_edit_vertices():
            return
        from shapely import make_valid
        from shapely.geometry import Polygon
        from .local_topology import indexed_nodes
        try:
            points = np.asarray(json.loads(encoded), dtype=float)
        except (ValueError,TypeError):
            return
        if points.ndim!=2 or points.shape[1]!=2 or not 3<=len(points)<=4096 or not np.isfinite(points).all():
            return
        region = make_valid(Polygon(points))
        if region.area>0:
            self.store_vertex_marks(indexed_nodes(self.edit_index(),region,self.blocked_features()))

    @Slot()
    def eraseMarkedVertices(self):
        if not self.vertex_marks or not self.can_edit_vertices() or self.data['vertexMode']!='erase':
            return
        from .app import edit_job
        points = [(p['x'],p['y']) for p in self.vertex_marks.values()]
        self.geometry_operation = 'erase_vertices'
        self.geometry_primary_id = None
        self.start('drag',edit_job,self.result,list(self.blocked_features()),'erase_vertices',
                   (points,0.,0.),self.temp.name,self.raster)

    def polygon_at(self, x, y):
        if self.tree is None or self.data['busy'] or not np.isfinite((x,y)).all():
            return None
        matches = self.tree.query(Point(self.world(x,y)), predicate='intersects')
        visible = [int(i) for i in matches if self.feature_visible(self.result.features[i])]
        if visible:
            return min(visible,key=lambda i:(self.result.features[i]['geometry'].area,i))
        return None

    @Slot(float,float,result=bool)
    def inspectPolygon(self, x, y):
        index = self.polygon_at(x,y)
        if index is None:
            return False
        self.selected = index
        self.edit_selected = []
        self.refresh_selection()
        self.notify(status='',error=False)
        return True

    @Slot(float,float,result='QVariantMap')
    def samplePolygonAttributes(self, x, y):
        if self.polygon_locked() or self.auto_overlay_active() or self.data['geometryReady']:
            return {}
        index = self.polygon_at(x,y)
        if index is None:
            return {}
        from .table import display, editable_fields, empty
        values = self.result.features[index]['properties']
        fields = [dict(key=f['key'],label=f['label'],value=values[f['key']],display=display(values[f['key']]))
                  for f in editable_fields(self.result) if not empty(values.get(f['key']))]
        if not fields:
            self.notify(status='В этом полигоне нет заполненных полей для копирования.',error=False)
            return {}
        self.inspectPolygon(x,y)
        return dict(id=values['object_id'],fields=fields)

    @Slot(float,float,int,str,bool,result=bool)
    def paintPolygonAttributes(self, x, y, source, encoded, only_empty):
        if self.polygon_locked() or self.auto_overlay_active() or self.data['geometryReady']:
            return False
        index = self.polygon_at(x,y)
        if index is None:
            return False
        identity = self.result.features[index]['properties']['object_id']
        if identity==source:
            self.notify(status='Укажите другой полигон, чтобы перенести поля образца.',error=False)
            return False
        try:
            patch = json.loads(encoded)
            if not isinstance(patch,dict) or not patch:
                raise ValueError('Выберите поля для переноса.')
            changes = self.plan_attribute_patch({identity},patch,only_empty)
        except (ValueError,TypeError) as exc:
            self.notify(status=str(exc),error=True)
            return False
        if not changes:
            self.notify(status=f'Полигон № {identity} уже заполнен или значения совпадают.',error=False)
            return False
        self.pending_bulk = self.edit_revision,changes
        self.applyBulk()
        self.notify(status=f'Поля перенесены в полигон № {identity}.',error=False)
        return True

    @Slot()
    def closeCut(self):
        if len(self.edit_points)<3 or self.edit_tool!=1 or self.data['busy'] or self.polygon_locked():
            return
        self.finish_cut(self.edit_points+[self.edit_points[0]],True)

    @Slot(int,float,float,bool)
    def changeDraftPoint(self,index,x,y,remove):
        if not self.polygon_locked():
            super().changeDraftPoint(index,x,y,remove)

    @Slot(float,float,float)
    def cutClick(self,x,y,tolerance):
        if self.result is None or not self.result.features or self.data['busy'] or self.polygon_locked():
            return
        snap = self.snapEditPoint(x,y,tolerance,self.data['snapType'])
        if not self.edit_points and not snap:
            # An internal loop can also be finished by snapping back to its start.
            self.notify(status='Начните на границе или замкните петлю в начальной точке.',error=False)
        closing = len(self.edit_points)>2 and math.hypot(self.edit_points[0][0]-x,self.edit_points[0][1]-y)<=tolerance
        if closing:
            x,y = self.edit_points[0]
        elif snap:
            x,y = snap['x'],snap['y']
        before = len(self.edit_points)
        self.addEditPoint(x,y)
        if len(self.edit_points)>before and len(self.edit_points)>=2 and (closing or snap):
            self.finishCut(True)

    @Slot(bool)
    def finishCut(self, apply):
        if len(self.edit_points)<2 or self.result is None or self.data['busy'] or self.polygon_locked():
            return
        self.finish_cut(list(self.edit_points),apply)

    def finish_cut(self, points, apply):
        from .app import edit_job
        self.geometry_operation = 'cut'
        self.geometry_primary_id = None
        self.start('drag' if apply else 'geometry',edit_job,self.result,list(self.blocked_features()),
                   'cut',points,self.temp.name,self.raster)

    @Slot(str)
    def previewAndApply(self, operation):
        if self.data['geometryReady']:
            self.acceptGeometry()
        elif operation=='cut':
            self.finishCut(True)
        elif operation=='draw' and len(self.edit_points)>=3 and not self.polygon_locked():
            from .app import edit_job
            self.geometry_operation='draw'
            self.geometry_primary_id=None
            self.start('drag',edit_job,self.result,[],'draw',list(self.edit_points),
                       self.temp.name,self.raster,self.data.get('drawClassId'))
        elif operation=='merge':
            self.mergeSelected()

    def connection_context(self):
        from .boundary_connect import Context
        blocked=self.blocked_features()
        if self.connection_geo is None or self.connection_geo.result is not self.result or self.connection_geo.blocked!=blocked:
            self.connection_geo=Context(self.result,blocked,self.tree)
            self.connection_geo.edge_index=self.edge_index
        return self.connection_geo

    @Slot(str)
    def setBoundaryMode(self,mode):
        if mode not in ('move','connect') or self.data['busy']:return
        self.clearBoundaryConnection()
        self.notify(boundaryMode=mode,status='Потяните границу. Подходящий сосед подсветится во время движения.' if mode=='connect' else 'Потяните участок общей границы.')

    @Slot()
    def clearBoundaryConnection(self):
        self.connection_generation+=1;self.connection_pending=None
        self.connection_target=None;self.connection_plan=None
        self.display_drag=None
        self.edge_drag=None
        if self.data.get('connectionLive'):
            self.notify(connectionLive={})

    def reset_editor(self):
        super().reset_editor()
        if hasattr(self,'connection_generation'):self.clearBoundaryConnection()
        if hasattr(self,'vertex_marks'):self.clearVertexMarks()

    @Slot(float,float,float,result='QVariantMap')
    def hoverVertices(self,x,y,tolerance):
        if self.result is None or self.data['busy'] or self.data.get('polygonsLocked'):
            return {}
        from .local_topology import nearby_nodes
        nodes=nearby_nodes(self.edit_index(),x,y,tolerance,self.blocked_features(),limit=32)
        return dict(nodes=nodes, **(nodes[0] if nodes else {}))

    @Slot(float,float,float,result='QVariantMap')
    def edgeHover(self,x,y,tolerance):
        if self.edit_tool==4:
            hovered = self.hoverVertices(x,y,tolerance*2)
            if hovered.get('distance',float('inf'))>tolerance:
                return dict(nodes=hovered.get('nodes',[]))
            return hovered
        index = self.direct_index()
        blocked = self.blocked_features()
        if index is not None:
            blocked = blocked | index.artifacts
        hit = index.hit(x,y,tolerance,blocked) if index is not None else None
        if hit is None:
            return {}
        from .local_topology import nearby_nodes
        point = hit[2]
        return dict(x=point.x,y=point.y,nodes=nearby_nodes(index,point.x,point.y,tolerance*5,blocked,limit=48))

    @Slot(bool)
    def setAutoOverlayVisible(self,visible):
        self.notify(autoDisplay=visible)

    def auto_overlay_active(self):
        return self.data['autoReady'] and not self.data.get('autoStale',False) and self.data['autoDisplay']

    @Slot(float,float,float,bool,result='QVariantList')
    def beginEdgeDrag(self,x,y,tolerance,single):
        if self.data.get('polygonsLocked'):
            return []
        if self.auto_overlay_active() or self.data.get('geometryReady'):
            self.notify(status='Сначала примените или закройте текущий предпросмотр.')
            return []
        self.clearBoundaryConnection()
        self.edge_drag = None
        index = self.direct_index()
        if index is None:
            return []
        context = self.connection_context()
        self.connection_tolerance = tolerance
        if self.edit_tool==4:
            point = self.snapEditPoint(x,y,tolerance,'vertex')
            if not point:
                return []
            x,y = point['x'],point['y']
            single = True
        elif self.data['boundaryMode']=='connect':
            self.connection_tolerance = tolerance*self.data['snapRadius']/8
            single = False
        try:
            drag = index.plan(x,y,tolerance,single,context.tree,context.blocked,junctions=self.edit_tool==5)
            if drag is None:
                return []
            if any(i in context.blocked for i,_ in drag.owners):
                raise ValueError('Граница принадлежит скрытой или заблокированной группе.')
        except ValueError as exc:
            self.notify(status=str(exc),error=True)
            return []
        self.edge_drag = drag
        from .boundary_drag import JunctionDrag
        guides = drag.guides() if isinstance(drag,JunctionDrag) else [drag]
        return [dict(x=float(x),y=float(y),weight=float(weight),start=index==0)
                for guide in guides for index,((x,y),weight) in enumerate(zip(guide.pixels,guide.weights))]

    @Slot()
    def cancelEdgeDrag(self):
        super().cancelEdgeDrag()
        self.connection_generation+=1
        self.connection_pending=None
        self.connection_target=None
        self.connection_plan=None
        self.display_drag=None
        if self.data.get('connectionLive'):
            generation=self.connection_generation
            QTimer.singleShot(0,lambda:self.notify(connectionLive={}) if generation==self.connection_generation and not getattr(self,'_closing',False) else None)

    def drag_mode(self):
        if self.edit_tool==5:
            return self.data['boundaryMode']
        return 'vertices' if self.data['vertexMode']=='select' else 'move'

    @Slot(float,float,float)
    def previewBoundaryConnection(self,dx,dy,tolerance):
        if self.edge_drag is None or self.data['busy']:
            return
        self.connection_pending=(self.connection_generation,self.result,self.edge_drag,float(dx),float(dy),
                                 self.connection_tolerance,self.drag_mode())
        self.poll_connection()

    def poll_connection(self):
        if self.connection_future is not None and self.connection_future.done():
            future=self.connection_future
            self.connection_future=None
            generation=self.connection_future_generation
            if generation==self.connection_generation and self.edge_drag is not None:
                try:
                    _,result,live,delta,plan=future.result()
                    if result is self.result:
                        if live.get('valid'):
                            self.connection_target=live.get('target')
                            self.connection_plan=delta,plan
                        self.notify(connectionLive=live)
                except Exception as exc:
                    self.notify(connectionLive=dict(valid=False,message=str(exc),arc=[],areas=[],objects=[]))
        if self.connection_future is None and self.connection_pending is not None:
            args,self.connection_pending=self.connection_pending,None
            self.connection_future_generation=args[0]
            self.connection_future=self.connection_pool.submit(connection_live_job,self.connection_context(),*args,self.connection_target)

    @Slot(float,float)
    def finishEdgeDrag(self,dx,dy):
        drag,self.edge_drag=self.edge_drag,None
        if drag is None or self.data['busy'] or self.edit_tool not in (4,5):
            return
        mode = self.drag_mode()
        if mode=='vertices':
            operation='move_vertices'
        elif self.edit_tool==4:
            operation='move_vertex'
        else:
            operation='connect' if mode=='connect' else 'boundary'
        self.geometry_primary_id=None
        self.geometry_operation=operation
        self.connection_pending=None
        self.display_drag=drag
        cached=self.connection_plan
        plan=cached[1] if cached is not None and cached[0]==(dx,dy) else None
        self.start('drag',connection_finish_job,self.connection_context(),drag,dx,dy,
                   self.connection_tolerance,self.connection_target,mode,plan)

    @Slot()
    def acceptGeometry(self):
        if not self.polygon_locked():super().acceptGeometry()


    @Slot(result=bool)
    def beginSmoothing(self):
        if self.data['busy'] or self.auto_overlay_active() or (self.data.get('geometryReady') and getattr(self,'geometry_operation','')!='smooth'):
            self.notify(status='Сначала примените или закройте текущий предпросмотр.');return False
        self.notify(smoothingOpen=True,smoothInfo='',geometryPreviewVisible=True)
        return True

    @Slot(str,int,str,float)
    def previewSmoothing(self,scope,group,mode,strength):
        if self.data['busy'] or self.result is None or self.polygon_locked():return
        if scope not in ('selected','group','all'):
            self.notify(error=True,status='Выберите область сглаживания.');return
        identities=None
        if scope=='selected':identities={self.result.features[i]['properties']['object_id'] for i in (self.edit_selected or ([self.selected] if 0<=self.selected<len(self.result.features) else []))}
        elif scope=='group':identities={f['properties']['object_id'] for f in self.result.features if f['properties']['class_id']==group}
        if identities is not None and not identities:
            self.notify(smoothInfo='В выбранной области нет полигонов.');return
        self.smooth_cancelled=False
        (Path(self.temp.name)/'smooth-cancel').unlink(missing_ok=True)
        self.task('smooth',preview_smoothing,self.document.clone(),_copy_result(self.result),mode,strength,identities,self.temp.name)

    @Slot(bool)
    def showSmoothPreview(self,visible):
        self.notify(geometryPreviewVisible=visible)

    @Slot()
    def cancelSmoothing(self):
        if self.workspace_kind=='smooth' and self.workspace_future is not None:
            self.smooth_cancelled=True;(Path(self.temp.name)/'smooth-cancel').touch()
        if getattr(self,'geometry_operation','')=='smooth':self.invalidate_edit_preview()
        self.notify(smoothingOpen=False,geometryPreviewVisible=True)

    @Slot(float)
    def setEditStrokeWidth(self,width):
        if np.isfinite(width) and .5<=width<=4:
            self.settings.setValue('editor/strokeWidth',float(width))
            self.notify(editStrokeWidth=float(width))

    @Slot(int)
    def setDrawGroup(self,identity):
        if 0<=identity<=len(self.document.classes):
            self.document.settings['draw_class']=identity
            recent = [value for value in self.data.get('drawRecentGroups', []) if value!=identity]
            self.notify(drawClassId=identity, drawRecentGroups=([identity,*recent][:5] if identity else recent))

    def _group_change(self,doc,status,focus=0):
        doc.dissolve_classes=False
        if doc.manual is not None:
            from .groups import palette
            doc.manual.colors=palette(doc)
        self.record_undo(None)
        self.rebuild_selected_ids=[f['properties']['object_id'] for i,f in enumerate(self.result.features) if i in self.edit_selected or i==self.selected] if self.result else []
        self.rebuild_note=status
        self.notify(groupFocusId=focus)
        self.task('rebuild',group_workspace,doc,self.temp.name)

    @Slot(str,str,result=bool)
    def createGroup(self,name,color):
        if self.data['busy']:return False
        try:
            from .groups import create_group
            doc=self.document.clone();doc.manual=_copy_result(self.result)
            identity=create_group(doc,name,color);doc.settings['draw_class']=identity
            self._group_change(doc,'Новая группа создана.',identity)
            return True
        except ValueError as exc:self.notify(error=True,status=str(exc));return False

    @Slot(int,int,result=bool)
    def deleteGroup(self,identity,target):
        if self.data['busy'] or self.polygon_locked():return False
        try:
            from .groups import remove_group
            doc=self.document.clone();doc.manual=_copy_result(self.result)
            focus=remove_group(doc,identity,target)
            self._group_change(doc,'Группа удалена. Её объекты сохранены в выбранной группе.',focus)
            return True
        except ValueError as exc:self.notify(error=True,status=str(exc));return False

    @Slot(int,result=bool)
    def setObjectsGroup(self,identity):
        if self.data['busy'] or self.polygon_locked() or self.result is None:return False
        if not 1<=identity<=len(self.document.classes):return False
        indices=self.edit_selected or ([self.selected] if self.selected>=0 else [])
        if not indices:return False
        doc=self.document.clone();doc.manual=_copy_result(self.result)
        for i in indices:doc.manual.features[i]['properties'].update(class_id=identity,origin='manual_group',review='edited')
        from .editing import _result_from_features
        doc.manual=_result_from_features(self.raster,doc.manual.features,doc.manual.colors,doc.manual.fields)
        self._group_change(doc,f'Группа изменена у {len(indices)} объектов.',identity)
        return True

    @Slot(int,bool)
    def setGroupVisible(self,identity,visible):
        if self.data['busy'] or not 1<=identity<=len(self.document.classes):return
        doc=self.document.clone();doc.manual=_copy_result(self.result)
        hidden=set(doc.settings.get('hidden_classes',[]))
        if visible:hidden.discard(identity)
        else:hidden.add(identity)
        doc.settings['hidden_classes']=sorted(hidden)
        self._group_change(doc,'Видимость группы изменена.',identity)

    @Slot(int)
    def focusGroup(self,identity):
        self.notify(groupFocusId=identity)

    @Slot(str, int, int, str)
    def assignGroup(self, sheet_id, local, class_id, name):
        if self.data['busy']:
            return
        try:
            doc = self.document.clone()
            doc.assign_group(sheet_id, local, class_id, name)
            self.record_undo(None)
            self.task('rebuild', build_workspace, doc, self.temp.name)
        except ValueError as exc:
            self.notify(error=True, status=str(exc))

    @Slot(bool)
    def stitchClasses(self, enabled):
        self.notify(status='Автоматическая сшивка временно отключена. Сопоставление групп доступно без изменения геометрии.')

    @Slot(int, str, str)
    def styleClass(self, identity, name, encoded):
        if self.data['busy']:
            return
        try:
            style = validate_style(json.loads(encoded))
            doc = self.document.clone()
            if not 1<=identity<=len(doc.classes):raise ValueError('Группа не найдена.')
            item = doc.classes[identity-1]
            item['name'], item['style'] = name.strip() or item['name'], style
            if len(item['name'])>200:raise ValueError('Название группы не должно превышать 200 символов.')
            doc.manual=_copy_result(self.result)
            self._group_change(doc,'Оформление группы обновлено.',identity)
        except (ValueError, IndexError, TypeError) as exc:
            self.notify(error=True, status=str(exc))

    def publish_document(self):
        if not hasattr(self, 'data'):
            return
        mappings = []
        for s in self.document.sheets:
            if s.result:
                mappings.extend(dict(sheet=s.id, sheetName=s.name, group=local, classId=cid,
                    color='#%02x%02x%02x' % tuple(s.result.colors[local-1]),
                    matched=f'{s.id}:{local}' in self.document.settings.get('matched_groups',[])) for local, cid in s.groups.items())
        self.notify(sheets=[dict(id=s.id, name=s.name, path=s.raster.path, visible=s.visible, locked=s.locked,
                                processed=s.result is not None, polygons=len(s.result.features) if s.result else 0) for s in self.document.sheets],
                    activeSheet=self.document.active_sheet, projectClasses=copy.deepcopy(self.document.classes),
                    smoothScanSeams=self.document.settings.get('smooth_scan_seams',True),
                    classMappings=mappings, lineTypes=copy.deepcopy(self.document.line_types), lineCount=len(self.document.lines),
                    lineFields=copy.deepcopy(self.document.line_fields), linesUrl=self.url('lines.png') if self.document.lines else '',
                    layoutTemplates=[dict(name=l['name'], index=i) for i, l in enumerate(self.document.layouts)],
                    summary=self.document.summary(self.result) if self.result is not None else {},
                    fitBounds=list(transform_geometry(self.raster.area,~self.raster.transform).bounds) if self.raster is not None and self.document.area is not None else [],
                    stitching=False,hiddenClassIds=self.document.settings.get('hidden_classes',[]),
                    drawClassId=self.document.settings.get('draw_class',0),
                    canUndo=bool(self.undo_stack), canRedo=bool(self.redo_stack))
        valid_types = {t['id'] for t in self.document.line_types}
        self.notify(currentLineType=self.data.get('currentLineType') if self.data.get('currentLineType') in valid_types else next(iter(sorted(valid_types)), 0),
                    lineVisible=self.document.settings.get('lineVisible', True),
                    lineLocked=self.document.settings.get('lineLocked', False),
                    polygonsLocked=self.document.settings.get('polygonsLocked', False),
                    colors=[dict(label=c['name'], color=c['style']['fill'], count=sum(f['properties']['class_id']==c['id'] for f in self.result.features) if self.result else 0) for c in self.document.classes])
        if self.data.get('groupMatching'):
            from .group_matching import group_record
            try:
                self.matching_a=group_record(self.document,self.matching_a.get('sheet',''),self.matching_a.get('group',0))
                self.matching_b=group_record(self.document,self.matching_b.get('sheet',''),self.matching_b.get('group',0))
            except ValueError:self.matching_a,self.matching_b={},{}
            self.notify(matchingA=self.matching_a,matchingB=self.matching_b)

    @Slot(QUrl)
    def saveProject(self, url):
        self._save(url, False)

    @Slot(QUrl)
    def savePortable(self, url):
        self._save(url, True)

    def _save(self, url, portable):
        if self.data['busy'] or not self.document.sheets:
            return
        path = url.toLocalFile() or self.project_path
        if not path:
            return
        if not path.lower().endswith('.geotrace'):
            path += '.geotrace'
        self.save_target = str(Path(path).resolve())
        self.document.source_project = self.save_target
        self.document.view = dict(self.view)
        if self.result is not None:
            self.document.manual = _copy_result(self.result)
        self.task('save', save_document, self.save_target, self.document.clone(), self.raster, self.result, portable)

    @Slot()
    def autosave(self):
        if (not self.document.sheets or self.autosave_paused or self.data['busy']
                or (self.edit_revision == self.autosaved_revision and not self.view_dirty)):
            return
        self.document.source_project = self.project_path
        self.document.view = dict(self.view)
        self.document.manual = _copy_result(self.result)
        self.task('autosave_workspace', save_document, str(self.recovery_path), self.document.clone(), self.raster, self.result)

    @Slot(str)
    def restoreRecovery(self, path):
        if not self.data['busy'] and path in {i['path'] for i in self.data['recoveries']}:
            self.load_target = path
            self.is_recovery = True
            self.task('open', open_workspace, path, self.temp.name)

    def remember_recent(self, path):
        items = self.settings.value('workspace/recent', [], type=list)
        items = [path]+[p for p in items if p != path]
        self.settings.setValue('workspace/recent', items[:8])
        self.notify(recentProjects=items[:8])

    @Slot(str)
    def openRecent(self, path):
        self.openFile(QUrl.fromLocalFile(path))

    @Slot(QUrl)
    def exportFile(self, url):
        if self.result is not None and not self.data['busy']:
            path = url.toLocalFile()
            if not path.lower().endswith('.gpkg'):
                path += '.gpkg'
            self.task('export_workspace', export_workspace, self.document.clone(), self.result, path)

    def record_undo(self, entry):
        # One transaction includes source sheets, class mappings, lines and edits.
        if not hasattr(self, 'data'):
            return
        super().record_undo(('workspace', (self.document.clone(), self.history_snapshot())))
        self.undo_stack = self.undo_stack[-12:]

    @Slot()
    def undo(self):
        if self.data['busy'] or not self.undo_stack:
            return
        kind, previous = self.undo_stack[-1]
        if kind != 'workspace':
            return super().undo()
        self.redo_stack.append((self.document.clone(), self.history_snapshot()))
        self.undo_stack.pop()
        self.restoring_history = True
        try:
            self.restore_workspace(previous)
        finally:
            self.restoring_history = False

    @Slot()
    def redo(self):
        if self.data['busy'] or not self.redo_stack:
            return
        self.undo_stack.append(('workspace', (self.document.clone(), self.history_snapshot())))
        self.restoring_history = True
        try:
            self.restore_workspace(self.redo_stack.pop())
        finally:
            self.restoring_history = False

    def restore_workspace(self, snapshot):
        doc, old = snapshot
        self.document = doc
        self.line_drag=None
        self.line_points=[]
        self.line_continue=None
        self.line_preview=[]
        self.notify(lineDraft=[],lineDragPreview=[],linePreviewUrl='',linePreviewCount=0)
        if old[0] is not None:
            self._installing = True
            try:
                self.restore_snapshot(old)
            finally:
                self._installing = False
        else:
            self.raster, self.result = None, None
            self.notify(rasterUrl='', overlayUrl='', detailUrl='', width=1, height=1, count=0,
                        areaName=doc.areas[doc.active_area]['name'] if doc.area is not None else '')
        self.mark_dirty()
        self.publish_document()
        self.publish_line_selection()
        self.historyRestored.emit()
        self.notify(status='Изменение отменено или повторено.', error=False)

    @Slot(str)
    def createCheckpoint(self, title):
        if not self.document.sheets or self.data['busy']:
            return
        key = self.document.settings.get('checkpoint_id', '')
        if not isinstance(key, str) or len(key) != 32 or not key.isalnum():
            key = uuid.uuid4().hex
            self.document.settings['checkpoint_id'] = key
        folder = self.recovery_dir.parent/'checkpoints'/key
        filename = datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]+'.geotrace'
        self.document.settings['checkpoint_title'] = title.strip()[:100]
        self.mark_dirty()
        self.task('checkpoint', save_document, str(folder/filename), self.document.clone(), self.raster, self.result)

    def refresh_checkpoints(self):
        key = self.document.settings.get('checkpoint_id', '')
        if not key or not key.isalnum():
            self.notify(checkpointItems=[])
            return
        folder = self.recovery_dir.parent/'checkpoints'/key
        import zipfile
        items = []
        for p in sorted(folder.glob('*.geotrace'), reverse=True):
            try:
                with zipfile.ZipFile(p) as archive:
                    info = archive.getinfo('workspace.json')
                    if info.file_size > 8_000_000:
                        continue
                    title = json.loads(archive.read(info)).get('settings', {}).get('checkpoint_title', '')
                items.append(dict(path=str(p), name=(title+' · ' if title else '')+datetime.fromtimestamp(p.stat().st_mtime).strftime('%d.%m.%Y %H:%M')))
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                continue
        self.notify(checkpointItems=items)

    @Slot()
    def refreshCheckpoints(self):
        self.refresh_checkpoints()

    @Slot(str, int)
    def moveSheet(self, identity, direction):
        if self.data['busy']:
            return
        doc = self.document.clone()
        index = next((i for i, s in enumerate(doc.sheets) if s.id == identity), -1)
        target = index+(1 if direction > 0 else -1)
        if index < 0 or not 0 <= target < len(doc.sheets):
            return
        self.record_undo(None)
        doc.sheets[index], doc.sheets[target] = doc.sheets[target], doc.sheets[index]
        self.task('rebuild', build_workspace, doc, self.temp.name)

    @Slot(str, bool)
    def assignGroups(self, encoded, stitch):
        if self.data['busy']:
            return
        try:
            records = json.loads(encoded)
            doc = self.document.clone()
            for row in records:
                doc.assign_group(row['sheet'], int(row['group']), int(row['classId']), str(row.get('newName', '')))
            doc.dissolve_classes = stitch
            self.record_undo(None)
            self.task('rebuild', build_workspace, doc, self.temp.name)
        except (ValueError, TypeError, KeyError) as exc:
            self.notify(error=True, status=str(exc))

    @Slot()
    def beginGroupMatching(self):
        from .group_matching import group_record
        sheets=[s for s in self.document.sheets if s.result is not None]
        if not sheets:
            self.notify(error=True,status='Сначала примените оцифровку листов, затем сопоставьте группы.')
            return
        self.matching_a=group_record(self.document,sheets[0].id)
        self.matching_b=group_record(self.document,sheets[min(1,len(sheets)-1)].id)
        self.matching_sources = []
        self.multi_matching = False
        self.setLineMode(False)
        self.notify(groupMatching=True,matchingSide='A',matchingA=self.matching_a,matchingB=self.matching_b,
                    status='Выберите группу A на карте, затем группу B. Можно также выбрать заливку в карточке листа.',error=False)

    @Slot()
    def endGroupMatching(self):
        self.notify(groupMatching=False,matchingUrl='',matchingSources=[],matchingSheet='')
        self.matching_cache.clear()
        self.multi_matching = False

    @Slot()
    def startMatching(self):
        self.beginGroupMatching()
        if self.data.get('groupMatching'):
            self.multi_matching = True
            self.resetMatching()

    @Slot()
    def resetMatching(self):
        if self.data['busy']:
            return
        self.matching_a = {}
        self.matching_sources = []
        self.notify(matchingA={}, matchingSources=[], matchingSheet='', matchingUrl='',
                    status='Выберите основную группу на любом листе.', error=False)

    @Slot(str)
    def useMatchingSheet(self, identity):
        self.notify(matchingSheet=identity)

    def publish_matching(self):
        from .group_matching import paint_groups
        path = Path(self.temp.name)/'matching.png'
        paint_groups(self.document, self.raster, self.matching_a, {}, path, self.matching_sources,self.matching_cache)
        self.revision += 1
        self.notify(matchingA=self.matching_a, matchingSources=list(self.matching_sources),
                    matchingUrl=self.url('matching.png'), error=False)

    @Slot(str,int)
    def toggleMatchingSource(self, sheet, group):
        from .group_matching import group_record
        if self.data['busy'] or not group or self.document.sheet(sheet) is None:
            return
        try:
            record = group_record(self.document, sheet, group)
            if not record.get('group'):
                return
            if not self.matching_a.get('group'):
                self.matching_a = record
                self.notify(status='Основная группа выбрана. Отметьте соответствующие группы на других листах.')
            else:
                index = next((i for i, row in enumerate(self.matching_sources)
                              if row['sheet'] == sheet and row['group'] == group), None)
                if index is not None:
                    self.matching_sources.pop(index)
                elif sheet == self.matching_a['sheet']:
                    raise ValueError('Выберите соответствующую группу на другом листе.')
                elif f'{sheet}:{group}' in self.document.settings.get('matched_groups', []):
                    raise ValueError('Эта группа уже сопоставлена.')
                else:
                    self.matching_sources.append(record)
            self.publish_matching()
        except ValueError as exc:
            self.notify(status=str(exc), error=True)

    @Slot()
    def applyMatchingSources(self):
        if self.data['busy'] or not self.matching_sources or self.polygon_locked():
            return
        from .group_matching import group_record
        from .groups import match_groups
        try:
            anchor = self.matching_a
            doc = self.document.clone()
            doc.manual = _copy_result(self.result)
            identity = match_groups(doc, [anchor,*self.matching_sources], anchor['classId'])
            self.matching_a = group_record(doc, anchor['sheet'], anchor['group'])
            self.matching_sources = []
            self.matching_apply = True
            self.notify(matchingA=self.matching_a, matchingSources=[], matchingUrl='')
            self._group_change(doc, 'Группы привязаны к основной. Можно добавить другие листы.', identity)
        except ValueError as exc:
            self.notify(status=str(exc), error=True)

    @Slot(str)
    def setMatchingSide(self,side):
        if side in ('A','B'):self.notify(matchingSide=side)

    @Slot(str,str,int)
    def chooseMatchingGroup(self,side,sheet_id,group):
        if self.data['busy'] or side not in ('A','B'):return
        from .group_matching import group_record,paint_groups
        try:
            if group and f'{sheet_id}:{group}' in self.document.settings.get('matched_groups',[]):
                raise ValueError('Эта группа уже сопоставлена. Выберите следующую несопоставленную заливку.')
            record=group_record(self.document,sheet_id,group)
            if side=='A':self.matching_a=record
            else:self.matching_b=record
            self.notify(matchingA=self.matching_a,matchingB=self.matching_b)
            if self.raster is not None:
                paint_groups(self.document,self.raster,self.matching_a,self.matching_b,Path(self.temp.name)/'matching.png')
                self.revision+=1;self.notify(matchingUrl=self.url('matching.png'))
        except ValueError as exc:self.notify(error=True,status=str(exc))

    @Slot(float,float)
    def pickMatchingGroup(self,x,y):
        if self.raster is None or self.data['busy'] or not self.data.get('groupMatching'):return
        from .group_matching import group_at
        if getattr(self, 'multi_matching', False):
            record = group_at(self.document, *self.world(x,y), self.data['matchingSheet'])
            if record:
                self.toggleMatchingSource(record['sheet'], record['group'])
            else:
                self.notify(status='В этой точке нет группы выбранного листа.')
            return
        side=self.data['matchingSide']
        record=group_at(self.document,*self.world(x,y),(self.matching_a if side=='A' else self.matching_b).get('sheet',''))
        if record is None:
            self.notify(status='В этой точке нет распознанной группы. Выберите заливку внутри полигона.')
            return
        side=self.data['matchingSide']
        self.chooseMatchingGroup(side,record['sheet'],record['group'])
        self.notify(matchingSide='B' if side=='A' else 'A',error=False)

    @Slot(int,str)
    def applyMatchedGroups(self,target,name):
        if self.data['busy']:return
        try:
            doc=self.document.clone()
            doc.manual=_copy_result(self.result)
            records=[r for r in (self.matching_a,self.matching_b) if r.get('group')]
            if not records:return
            from .groups import match_groups
            target=match_groups(doc,records,target,name)
            from .group_matching import group_record
            self.matching_a=group_record(doc,self.matching_a.get('sheet',''))
            self.matching_b=group_record(doc,self.matching_b.get('sheet',''))
            self.matching_apply=True
            self.notify(matchingSide='A',matchingA=self.matching_a,matchingB=self.matching_b,matchingUrl='')
            self._group_change(doc,'Группы сопоставлены. Дубликаты удалены, обработанные заливки скрыты из списка.',target)
        except ValueError as exc:self.notify(error=True,status=str(exc))

    @Slot()
    def stitchMatchedGroups(self):
        self.stitchClasses(False)

    @Slot(str)
    def restoreCheckpoint(self, path):
        self.refresh_checkpoints()
        if not self.data['busy'] and path in {r['path'] for r in self.data['checkpointItems']}:
            self.record_undo(None)
            self.task('rebuild', open_workspace, path, self.temp.name)

    @Slot(bool)
    def setLineMode(self, enabled):
        self.line_points = []
        self.line_selection = []
        self.line_drag=None
        self.line_continue=None
        self.extension_source=None
        self.clearEditSelection()
        self.notify(lineMode=enabled, lineDraft=[], lineSelection={}, lineSelected=[],lineSelectionUrl='',lineDragPreview=[],lineSelectionPaths=[],lineEndPreview={})

    @Slot(str)
    def setLineTool(self, tool):
        if tool not in ('select', 'draw', 'drag', 'vertex', 'split', 'insert', 'remove_vertex', 'extend'):
            return
        self.line_points = []
        self.line_continue = None
        self.extension_source=None
        self.notify(lineTool=tool,lineDraft=[],lineEndPreview={})
        if tool=='extend':
            self.notify(status='Щёлкните рядом со свободным концом линии.')

    @Slot(str, bool)
    def setWorkspaceLayer(self, key, value):
        if key not in ('lineVisible', 'lineLocked', 'polygonsLocked') or self.data['busy']:
            return
        self.record_undo(None)
        self.document.settings[key] = value
        self.notify(**{key:value})
        self.mark_dirty()

    @Slot(str, result=bool)
    def saveLineType(self, encoded):
        if self.data['busy']:
            return False
        try:
            item = json.loads(encoded)
            if not item.get('id'):
                item['id'] = max((t['id'] for t in self.document.line_types), default=0)+1
            item = validate_type(item)
            self.record_undo(None)
            existing = next((i for i, t in enumerate(self.document.line_types) if t['id'] == item['id']), None)
            if existing is None:
                self.document.line_types.append(item)
            else:
                self.document.line_types[existing] = item
            self.notify(currentLineType=item['id'])
            self.line_changed()
            return True
        except (ValueError, TypeError, KeyError) as exc:
            self.notify(error=True, status=str(exc))
            return False

    @Slot(int)
    def chooseLineType(self, identity):
        if any(t['id'] == identity for t in self.document.line_types):
            self.notify(currentLineType=identity)

    @Slot(int, int, int, result=str)
    def sampleLineColour(self, x, y, identity):
        sheet = self.document.sheet()
        if sheet is None or self.data['busy']:
            return ''
        raster = self.palette_raster or sheet.raster
        h, w = raster.valid.shape
        if not (0 <= x < w and 0 <= y < h and raster.valid[y, x]):
            return ''
        item = next((t for t in self.document.line_types if t['id'] == identity), None)
        if item is None:
            return ''
        color = '#%02x%02x%02x' % tuple(raster.rgb[y, x])
        if color not in item['colors']:
            proposed = dict(item, colors=item['colors']+[color])
            if not self.saveLineType(json.dumps(proposed)):
                return ''
        return color

    @Slot(float,float,int,bool,result=str)
    def sampleWorkspaceLineColor(self,x,y,identity,source_only=False):
        if self.raster is None or self.data['busy']:return ''
        row,col=math.floor(y),math.floor(x)
        h,w=self.raster.valid.shape
        if not 0<=row<h or not 0<=col<w or not self.raster.valid[row,col]:return ''
        item=next((t for t in self.document.line_types if t['id']==identity),None)
        if item is None:return ''
        world=self.world(x,y)
        from .detail import source_window
        for sheet in reversed(self.document.sheets):
            if not sheet.visible:continue
            pixel=abs(self.raster.transform.a)
            fine=source_window(sheet.raster,(world[0]-pixel,world[1]-pixel,world[0]+pixel,world[1]+pixel),side=64)
            if fine is None:continue
            point=project_geometry(Point(world),DISPLAY_CRS,fine.crs_wkt)
            col,row=(~fine.transform)*(point.x,point.y);col,row=math.floor(col),math.floor(row)
            h,w=fine.valid.shape
            if not 0<=col<w or not 0<=row<h or not fine.valid[row,col]:continue
            color='#%02x%02x%02x'%tuple(fine.rgb[row,col])
            proposed=copy.deepcopy(item)
            if not source_only:proposed['style']['color']=color
            if color not in proposed['colors']:proposed['colors']=(proposed['colors']+[color])[-12:]
            if self.saveLineType(json.dumps(proposed)):
                self.lineStyleSampled.emit()
                return color
        self.notify(status='Укажите цвет внутри видимой карты.',error=False)
        return ''

    @Slot()
    def detectLines(self):
        if self.data['busy'] or self.document.sheet() is None:
            return
        if not self.document.line_types:
            self.notify(error=True, status='Сначала добавьте тип линий и образец цвета.')
            return
        self.task('detect_lines', detect_sheet_lines, self.document.sheet().raster,
                  copy.deepcopy(self.document.line_types), self.temp.name, quality=True)

    def paint_line_preview(self):
        from PIL import ImageDraw
        image = Image.new('RGBA', (self.data['width'], self.data['height']))
        draw = ImageDraw.Draw(image)
        inverse = ~self.raster.transform
        for f in self.line_preview:
            draw.line([inverse*p for p in f['geometry'].coords], fill='#e32b8e', width=2)
        image.save(Path(self.temp.name)/'line-preview.png')
        self.revision += 1
        self.notify(linePreviewUrl=self.url('line-preview.png'))

    @Slot()
    def acceptLines(self):
        if self.data['busy'] or not self.line_preview:
            return
        self.record_undo(None)
        sheet = self.document.active_sheet
        self.document.lines = [f for f in self.document.lines if f['properties'].get('source_sheet') != sheet
                               or f['properties'].get('review') in ('edited', 'accepted')]
        next_id = max((f['properties']['object_id'] for f in self.document.lines), default=0)+1
        for number, feature in enumerate(self.line_preview):
            props = dict(feature['properties'], **defaults(self.document.line_fields), object_id=next_id+number, source_sheet=sheet)
            self.document.lines.append(dict(geometry=feature['geometry'], properties=props))
        self.line_preview = []
        self.notify(linePreviewCount=0, linePreviewUrl='')
        self.line_changed()

    @Slot()
    def discardLines(self):
        self.line_preview = []
        self.notify(linePreviewCount=0, linePreviewUrl='')

    def line_changed(self):
        self.line_index_key=None
        if self.raster is not None:
            save_line_overlay(self.document,self.raster,Path(self.temp.name)/'lines.png')
        self.revision += 1
        self.mark_dirty()
        self.publish_document()
        self.publish_line_selection()
        self.notify(linesUrl=self.url('lines.png') if self.document.lines else '', error=False,
                    webMapRevision=self.data.get('webMapRevision',0)+1)

    def world(self, x, y):
        return self.raster.transform*(x, y)

    def line_mutable(self):
        return self.raster is not None and not self.data['busy'] and not self.data['lineLocked']

    def line_geometry_allowed(self,geometry,originals=()):
        from .region import footprint
        from shapely.ops import unary_union
        outside=geometry.difference(footprint(self.raster))
        if originals and not outside.is_empty:
            outside=outside.difference(unary_union(originals).buffer(abs(self.raster.transform.a)*1e-7))
        return outside.length<=max(1e-8,geometry.length*1e-9)

    def line_index(self):
        key=id(self.document),id(self.document.lines)
        if getattr(self,'line_index_key',None)!=key:
            from shapely import STRtree
            geometries=[feature['geometry'] for feature in self.document.lines]
            self.line_index_value=geometries,STRtree(geometries)
            self.line_index_key=key
        return self.line_index_value

    def extension_plan(self,x,y,tolerance):
        from .linework import line_extension
        lines,tree=self.line_index()
        source=getattr(self,'extension_source',None)
        if source is None or source[0]>=len(lines):
            return None
        return line_extension(lines,tree,*source,self.world(x,y),tolerance*abs(self.raster.transform.a))

    @Slot(float,float,float)
    def previewLineEnd(self,x,y,tolerance):
        if not self.line_mutable() or self.data['lineTool']!='extend':
            return
        source=getattr(self,'extension_source',None)
        lines,_=self.line_index()
        if source is None or source[0]>=len(lines):
            return
        i,end=source
        plan=self.extension_plan(x,y,tolerance)
        transform=~self.raster.transform
        start=transform*tuple(lines[i].coords[end])
        target=transform*plan[2] if plan else None
        value=dict(start=dict(x=start[0],y=start[1]),target=dict(x=target[0],y=target[1]) if target else {})
        if self.data['lineEndPreview']!=value:
            self.notify(lineEndPreview=value)

    def extend_line_click(self,x,y,tolerance):
        from .linework import finish_line_extension
        if not self.line_mutable():
            return
        lines,tree=self.line_index()
        point=Point(self.world(x,y))
        radius=tolerance*abs(self.raster.transform.a)
        source=getattr(self,'extension_source',None)
        if source is None:
            choices=[]
            for i in tree.query(point.buffer(radius)):
                if lines[i].is_ring:
                    continue
                for end in (0,-1):
                    distance=point.distance(Point(lines[i].coords[end]))
                    if distance<=radius:
                        choices.append((distance,int(i),end))
            if not choices:
                self.notify(status='Подведите указатель к концу линии.')
                return
            _,i,end=min(choices)
            self.extension_source=i,end
            self.previewLineEnd(x,y,tolerance)
            self.notify(status='Наведите на линию впереди выбранного конца и щёлкните для соединения.')
            return
        plan=self.extension_plan(x,y,tolerance)
        if plan is None:
            self.notify(status='Подведите указатель к линии на продолжении выбранного конца.')
            return
        i,end=source
        j=plan[0]
        try:
            extended,noded=finish_line_extension(lines,plan)
            if end==0:
                extended=LineString(list(extended.coords)[::-1])
            if not self.line_geometry_allowed(extended,[lines[i]]):
                raise ValueError('Соединение выходит за границу участка.')
            self.record_undo(None)
            for index,geometry in ((i,extended),(j,noded)):
                feature=self.document.lines[index]
                feature['geometry']=geometry
                feature['properties']['review']='edited'
            self.extension_source=None
            self.line_selection=[self.document.lines[i]['properties']['object_id']]
            self.line_changed()
            self.notify(lineEndPreview={},status='Конец линии соединён. Атрибуты обеих линий сохранены.')
        except ValueError as exc:
            self.notify(error=True,status=str(exc))

    @Slot(float, float, float, bool)
    def lineClick(self, x, y, tolerance, additive=False):
        if self.raster is None or self.data['busy']:
            return
        p = self.world(x, y)
        if self.document.area is not None and not self.document.area.covers(Point(p)):
            return
        tool = self.data['lineTool']
        if tool=='extend':
            self.extend_line_click(x,y,tolerance)
            return
        if tool == 'draw' and self.line_mutable():
            self.line_points.append(p)
            inverse = ~self.raster.transform
            self.notify(lineDraft=[dict(x=(inverse*q)[0], y=(inverse*q)[1]) for q in self.line_points])
            return
        distance = tolerance*abs(self.raster.transform.a)
        nearby = [(f['geometry'].distance(Point(p)), f) for f in self.document.lines]
        nearby = sorted((row for row in nearby if row[0] <= distance), key=lambda row: row[0])
        if not nearby:
            self.line_selection = []
        else:
            feature = nearby[0][1]
            identity = feature['properties']['object_id']
            if tool in ('insert', 'remove_vertex') and self.line_mutable():
                try:
                    geometry = edit_vertex(feature['geometry'], p, remove=tool == 'remove_vertex')
                    if not self.line_geometry_allowed(geometry,[feature['geometry']]):
                        raise ValueError('Правка изменяет линию вне доступного участка.')
                    self.record_undo(None)
                    feature['geometry'] = geometry
                    feature['properties']['review'] = 'edited'
                    self.line_selection = [identity]
                    self.line_changed()
                except ValueError as exc:
                    self.notify(error=True, status=str(exc))
                return
            if tool == 'split' and self.line_mutable():
                try:
                    parts = split_line(feature['geometry'], p)
                    self.record_undo(None)
                    feature['geometry'] = parts[0]
                    props = dict(feature['properties'], object_id=max(f['properties']['object_id'] for f in self.document.lines)+1, review='edited')
                    feature['properties']['review'] = 'edited'
                    self.document.lines.append(dict(geometry=parts[1], properties=props))
                    self.line_changed()
                except ValueError as exc:
                    self.notify(error=True, status=str(exc))
                return
            if additive:
                self.line_selection = [i for i in self.line_selection if i != identity] if identity in self.line_selection else self.line_selection+[identity]
            else:
                self.line_selection = [identity]
        self.publish_line_selection()

    def publish_line_selection(self):
        chosen = [f for f in self.document.clipped_lines() if f['properties']['object_id'] in self.line_selection]
        value = dict(chosen[0]['properties']) if chosen else {}
        if chosen:
            value['length_m'] = sum(measurements(f['geometry'])['length_m'] for f in chosen)
        self.notify(lineSelected=list(dict.fromkeys(f['properties']['object_id'] for f in chosen)), lineSelection=value)
        if self.raster is None:
            return
        from PIL import ImageDraw
        image = Image.new('RGBA', (self.data['width'], self.data['height']))
        draw = ImageDraw.Draw(image)
        inverse = ~self.raster.transform
        paths=[]
        for f in chosen:
            points = [inverse*p for p in f['geometry'].coords]
            paths.append([dict(x=p[0],y=p[1]) for p in points])
            draw.line(points, fill='white', width=5)
            draw.line(points, fill='#356ac3', width=2)
        image.save(Path(self.temp.name)/'line-selection.png')
        self.revision += 1
        self.notify(lineSelectionUrl=self.url('line-selection.png') if chosen else '',lineSelectionPaths=paths)

    @Slot()
    def finishLine(self):
        if not self.line_mutable() or len(self.line_points) < 2:
            return
        try:
            line = draw_line(self.line_points)
            from .region import footprint
            if line.difference(footprint(self.raster)).length > line.length*1e-9:
                raise ValueError('Линия выходит за доступную карту или участок.')
            type_id = self.data.get('currentLineType')
            if type_id is None:
                raise ValueError('Выберите тип линии.')
            self.record_undo(None)
            identity = max((f['properties']['object_id'] for f in self.document.lines), default=0)+1
            props = dict(defaults(self.document.line_fields), object_id=identity, type_id=type_id, name='', note='', review='edited', origin='manual')
            if self.line_continue is not None:
                old = next(f for f in self.document.lines if f['properties']['object_id'] == self.line_continue)
                coords = list(old['geometry'].coords)
                if math.dist(coords[0], self.line_points[0]) < math.dist(coords[-1], self.line_points[0]):
                    coords.reverse()
                old['geometry'] = draw_line(coords+self.line_points[1:])
                old['properties']['review'] = 'edited'
                identity = self.line_continue
                self.line_continue = None
            else:
                self.document.lines.append(dict(geometry=line, properties=props))
            self.line_points, self.line_selection = [], [identity]
            self.notify(lineDraft=[])
            self.line_changed()
        except ValueError as exc:
            self.notify(error=True, status=str(exc))

    @Slot()
    def clearLineDraft(self):
        self.line_points = []
        self.line_selection = []
        self.line_continue = None
        self.line_drag = None
        self.extension_source=None
        self.notify(lineDraft=[], lineSelected=[], lineSelection={}, lineSelectionUrl='', lineDragPreview=[],lineSelectionPaths=[],lineEndPreview={})

    @Slot()
    def continueLine(self):
        if not self.line_mutable() or len(self.line_selection) != 1:
            return
        feature = next(f for f in self.document.lines if f['properties']['object_id'] == self.line_selection[0])
        from .region import footprint
        domain=footprint(self.raster)
        ends=[tuple(feature['geometry'].coords[-1]),tuple(feature['geometry'].coords[0])]
        end=next((p for p in ends if domain.covers(Point(p))),None)
        if end is None:
            self.notify(error=True,status='Оба конца линии за пределами участка. Расширьте участок или разделите линию в нужном месте.')
            return
        self.line_continue = self.line_selection[0]
        self.line_points = [end]
        p = (~self.raster.transform)*self.line_points[0]
        self.notify(lineTool='draw', lineDraft=[dict(x=p[0], y=p[1])], currentLineType=feature['properties']['type_id'],
                    status='Продолжение с конца выбранной линии. Щёлкайте точки; Enter — завершить, Escape — отменить.')

    @Slot()
    def reverseContinuation(self):
        if self.line_continue is None:
            return
        feature = next(f for f in self.document.lines if f['properties']['object_id'] == self.line_continue)
        end = tuple(feature['geometry'].coords[0])
        if self.line_points and self.line_points[0] == end:
            end = tuple(feature['geometry'].coords[-1])
        from .region import footprint
        if not footprint(self.raster).covers(Point(end)):
            self.notify(error=True,status='Другой конец находится за пределами участка.')
            return
        self.line_points = [end]
        p = (~self.raster.transform)*end
        self.notify(lineDraft=[dict(x=p[0], y=p[1])])

    @Slot(int,float,float,bool)
    def changeLineDraftPoint(self,index,x,y,remove):
        if self.data['busy'] or self.data['lineTool']!='draw' or not self.line_mutable():
            return
        if not 0<=index<len(self.line_points):
            return
        if index==0 and self.line_continue is not None:
            self.notify(status='Начальная точка закреплена на конце продолженной линии.',error=False)
            return
        if remove:
            self.line_points.pop(index)
        else:
            if not np.isfinite((x,y)).all():
                return
            point=self.world(x,y)
            if self.document.area is not None and not self.document.area.covers(Point(point)):
                self.notify(status='Переместите точку внутрь участка.',error=True)
                return
            self.line_points[index]=point
        inverse=~self.raster.transform
        self.notify(lineDraft=[dict(x=float(px),y=float(py)) for px,py in (inverse*p for p in self.line_points)],
                    status='',error=False)

    @Slot()
    def removeLinePoint(self):
        self.changeLineDraftPoint(len(self.line_points)-1,0.,0.,True)

    @Slot(float, float, float, result=bool)
    def beginLineDrag(self, x, y, tolerance):
        if not self.line_mutable():
            return False
        p = self.world(x, y)
        near = sorted([(f['geometry'].distance(Point(p)), f) for f in self.document.lines], key=lambda row: row[0])
        if not near or near[0][0] > tolerance*abs(self.raster.transform.a):
            return False
        self.line_drag = (near[0][1]['properties']['object_id'], p, tolerance*8*abs(self.raster.transform.a))
        self.line_selection = [self.line_drag[0]]
        self.publish_line_selection()
        self.previewLineDrag(0, 0)
        return True

    @Slot(float, float)
    def previewLineDrag(self, dx, dy):
        if self.line_drag is None or self.raster is None:
            return
        identity, p, radius = self.line_drag
        feature = next(f for f in self.document.lines if f['properties']['object_id'] == identity)
        t = self.raster.transform
        geometry = drag_line(feature['geometry'], p, t.a*dx+t.b*dy, t.d*dx+t.e*dy, radius, self.data['lineTool'] == 'vertex')
        inverse = ~t
        coords = list(geometry.coords)
        if len(coords) > 1500:
            coords = list(geometry.simplify(abs(t.a)*.25).coords)
        self.notify(lineDragPreview=[dict(x=(inverse*q)[0], y=(inverse*q)[1]) for q in coords])

    @Slot(float, float)
    def finishLineDrag(self, dx, dy):
        if self.line_drag is None or not self.line_mutable():
            return
        identity, p, radius = self.line_drag
        self.line_drag = None
        self.notify(lineDragPreview=[])
        feature = next(f for f in self.document.lines if f['properties']['object_id'] == identity)
        try:
            t = self.raster.transform
            geometry = drag_line(feature['geometry'], p, t.a*dx+t.b*dy, t.d*dx+t.e*dy, radius, self.data['lineTool'] == 'vertex')
            if not self.line_geometry_allowed(geometry,[feature['geometry']]):
                raise ValueError('Изменение выводит линию за участок.')
            self.record_undo(None)
            feature['geometry'] = geometry
            feature['properties']['review'] = 'edited'
            self.line_changed()
        except ValueError as exc:
            self.notify(error=True, status=str(exc))

    @Slot()
    def cancelLineDrag(self):
        self.line_drag=None
        self.notify(lineDragPreview=[])

    @Slot()
    def deleteSelectedLines(self):
        if self.line_mutable() and self.line_selection:
            self.record_undo(None)
            self.document.lines = [f for f in self.document.lines if f['properties']['object_id'] not in self.line_selection]
            self.line_selection = []
            self.line_changed()

    @Slot()
    def joinSelectedLines(self):
        if not self.line_mutable() or len(self.line_selection) < 2:
            return
        chosen = [f for f in self.document.lines if f['properties']['object_id'] in self.line_selection]
        if len({f['properties']['type_id'] for f in chosen}) != 1:
            self.notify(error=True, status='Соединяйте линии одного типа.')
            return
        try:
            geometry = join_lines([f['geometry'] for f in chosen])
            if not self.line_geometry_allowed(geometry,[f['geometry'] for f in chosen]):
                raise ValueError('Соединение выходит за доступную карту или участок.')
            self.record_undo(None)
            props = dict(chosen[0]['properties'], review='edited')
            self.document.lines = [f for f in self.document.lines if f['properties']['object_id'] not in self.line_selection]
            self.document.lines.append(dict(geometry=geometry, properties=props))
            self.line_selection = [props['object_id']]
            self.line_changed()
        except ValueError as exc:
            self.notify(error=True, status=str(exc))

    @Slot(str, result=bool)
    def applyLineAttributes(self, encoded):
        if not self.line_mutable() or not self.line_selection:
            return False
        try:
            values = json.loads(encoded)
            if not isinstance(values, dict) or set(values)-({'name', 'note', 'type_id'} | {f['key'] for f in self.document.line_fields}):
                raise ValueError('Неизвестные или вычисляемые поля линии.')
            if any(k in values and (not isinstance(values[k], str) or len(values[k]) > 10000) for k in ('name', 'note')):
                raise ValueError('Некорректное название или примечание.')
            if 'type_id' in values and values['type_id'] not in {t['id'] for t in self.document.line_types}:
                raise ValueError('Тип линии не найден.')
            updates = []
            for f in self.document.lines:
                if f['properties']['object_id'] not in self.line_selection:
                    continue
                props = dict(f['properties'], **values)
                props.update(values_for(self.document.line_fields, props), review='edited')
                updates.append((f, props))
            self.record_undo(None)
            for feature, props in updates:
                feature['properties'] = props
            self.line_changed()
            return True
        except (ValueError, TypeError) as exc:
            self.notify(error=True, status=str(exc))
            return False

    @Slot(str, str, result=bool)
    def saveLineField(self, encoded, original):
        if self.data['busy'] or self.data.get('lineLocked'):
            return False
        try:
            definition = json.loads(encoded)
            fields = [f for f in self.document.line_fields if f['key'] != original]+[definition]
            fields = validate_schema(fields)
            forbidden={'type_id','type_name','name','length_m','area_m2','area_ha','source_sheet','source_group','class_name','perimeter_m'}
            if any(f['key'] in forbidden for f in fields):
                raise ValueError('Этот код зарезервирован для свойств объекта.')
            updates = [values_for(fields, f['properties']) for f in self.document.lines]
            self.record_undo(None)
            self.document.line_fields = fields
            for f, values in zip(self.document.lines, updates):
                for old in list(f['properties']):
                    if old == original and original not in {f['key'] for f in fields}:
                        f['properties'].pop(old)
                f['properties'].update(values)
            self.line_changed()
            return True
        except (ValueError, TypeError, KeyError) as exc:
            self.notify(error=True, status=str(exc))
            return False

    @Slot(result='QVariantMap')
    def defaultLayout(self):
        settings=layout_defaults(self.document)
        if self.result is not None:
            present={f['properties']['class_id'] for f in self.result.features}
            settings['class_ids']=[c['id'] for c in self.document.classes if c['id'] in present]
        return settings

    @Slot(str)
    def previewLayout(self, encoded):
        if self.data['busy'] or self.result is None:
            return
        try:
            self.layout_settings = validate_layout(json.loads(encoded), self.document)
            self.task('layout', layout_preview, self.document.clone(), self.result, self.layout_settings, self.temp.name)
        except (ValueError, TypeError) as exc:
            self.notify(error=True, status=str(exc))

    @Slot(str, result=bool)
    def saveLayoutTemplate(self, encoded):
        try:
            settings = validate_layout(json.loads(encoded), self.document)
            self.record_undo(None)
            self.document.layouts = [s for s in self.document.layouts if s['name'] != settings['name']]+[settings]
            self.mark_dirty()
            self.publish_document()
            return True
        except (ValueError, TypeError) as exc:
            self.notify(error=True, status=str(exc))
            return False

    @Slot(int, result='QVariantMap')
    def loadLayoutTemplate(self, index):
        if 0 <= index < len(self.document.layouts):
            return copy.deepcopy(self.document.layouts[index])
        return layout_defaults(self.document)

    @Slot(QUrl, str)
    def exportLayout(self, url, encoded):
        if self.data['busy'] or self.result is None:
            return
        try:
            settings = validate_layout(json.loads(encoded), self.document)
            path = url.toLocalFile()
            if not Path(path).suffix:
                path += '.pdf'
            self.task('export_layout', export_layout, self.document.clone(), self.result, settings, path)
        except (ValueError, TypeError) as exc:
            self.notify(error=True, status=str(exc))

    @Slot(QUrl, str)
    def exportAtlas(self, url, encoded):
        if self.data['busy'] or self.result is None:
            return
        try:
            settings = validate_layout(json.loads(encoded), self.document)
            path = url.toLocalFile()
            if not Path(path).suffix:
                path += '.pdf'
            self.task('export_layout', export_layout, self.document.clone(), self.result, settings, path, True)
        except (ValueError, TypeError) as exc:
            self.notify(error=True, status=str(exc))

    @Slot()
    def checkSeams(self):
        if not self.data['busy'] and self.result is not None:
            self.task('seams', seam_job, self.document.clone(), self.result)

    @Slot()
    def checkTopology(self):
        if self.raster is not None and not self.data['busy']:
            from .coverage_review import coverage_sites
            result=self.result if self.result is not None else Result(self.raster,None,[],[])
            ignored=tuple(self.document.settings.get('coverage_ignored',[]))
            self.task('topology',coverage_sites,result,ignored)

    def show_review(self):
        super().show_review()
        site=self.review_sites[self.review_index]
        self.notify(reviewSeam=bool(site.get('alignment')),reviewCoverage=site.get('coverage',''))

    @Slot()
    def confirmReviewSite(self):
        if not self.data['busy'] and self.review_started is not None and self.review_index>=0:
            key=self.review_sites[self.review_index].get('coverage_key')
            if key:
                ignored=self.document.settings.get('coverage_ignored',[])
                if key not in ignored:
                    self.record_undo(None)
                    self.document.settings['coverage_ignored']=[*ignored,key]
                    self.view_dirty=True
                    self.notify(dirty=True)
                self.finish_review('Оставлено как есть')
                self.nextReviewSite()
                return
        super().confirmReviewSite()

    @Slot()
    def previewSeam(self):
        if self.data['busy'] or self.polygon_locked() or not 0<=self.review_index<len(self.review_sites):
            return
        if getattr(self,'seam_revision',None)!=self.edit_revision:
            self.notify(status='Границы изменились. Проверьте стыки снова.',error=True)
            return
        record=self.review_sites[self.review_index].get('alignment')
        if record:
            self.geometry_operation='seam'
            self.geometry_primary_id=None
            self.start('geometry',seam_preview_job,self.document.clone(),self.result,
                       record,list(self.blocked_features()),self.temp.name)

    @Slot(float, float, float, float)
    def rememberMapView(self, x, y, width, height):
        if self.raster is not None:
            self.last_view = [*self.world(x, y+height), *self.world(x+width, y)]

    @Slot(float, float, float, float, int, int)
    def requestDetail(self, x, y, width, height, pixels_w, pixels_h):
        if self.raster is None or width <= 0 or height <= 0:
            return
        bounds = [*self.world(x, y+height), *self.world(x+width, y)]
        self.detail_tiles.request(bounds,pixels_w,pixels_h)
        self.publish_detail_tiles()
        ratio = min(1., 2400/max(1, pixels_w, pixels_h), math.sqrt(4_000_000/max(1, pixels_w*pixels_h)))
        w, h = max(1, round(pixels_w*ratio)), max(1, round(pixels_h*ratio))
        key = (tuple(bounds), w, h, self.edit_revision, id(self.raster))
        if key == self.detail_key:
            return
        self.detail_key = key
        self.detail_pending = (key, self.document.clone(), _copy_result(self.result), bounds, w, h, dict(x=x,y=y,w=width,h=height))
        self.poll_detail()

    def publish_detail_tiles(self):
        rows=self.detail_tiles.rows()
        if rows!=self.data.get('detailTiles',[]):
            values=dict(detailTiles=rows)
            if rows:values.update(detailUrl=rows[-1]['url'],detailRect={k:rows[-1][k] for k in ('x','y','w','h')})
            self.notify(**values)

    def poll_detail(self):
        if hasattr(self,'detail_tiles') and self.detail_tiles.pump():self.publish_detail_tiles()
        if self.detail_future is not None and self.detail_future.done():
            future, self.detail_future = self.detail_future, None
            try:
                output = future.result()
                if self.detail_running is not None and self.detail_running[0] == self.detail_key:
                    rect = self.detail_running[-1]
                    inverse=~self.raster.transform
                    for item in output.get('detailLabels',[]):
                        item['x'],item['y']=inverse*(item['x'],item['y'])
                    self.notify(**output, detailRect=rect)
            except Exception as exc:
                # The low-resolution working image remains usable on read failure.
                self.detail_error=f'{type(exc).__name__}: {exc}'
            self.detail_running = None
        if self.detail_future is None and self.detail_pending is not None:
            item, self.detail_pending = self.detail_pending, None
            self.detail_running = item
            _, doc, result, bounds, w, h, _ = item
            self.detail_future = self.detail_pool.submit(viewport_images, doc, result, bounds, w, h,True)

    def close_details(self):
        self.connection_pool.shutdown(wait=True,cancel_futures=True)
        self.setCompareShortcutEnabled(False)
        self.detail_pool.shutdown(wait=True, cancel_futures=True)
        self.edit_pool.shutdown(wait=True, cancel_futures=True)
        self.update_cancel.set()
        self.update_pool.shutdown(wait=False,cancel_futures=True)

    updateInstallerOpened = Signal()

    @Slot(bool)
    def setAutomaticUpdates(self, enabled):
        self.settings.setValue('updates/automatic',enabled)
        if not enabled:
            if self.update_automatic and self.data['updateState']=='downloading':
                self.update_cancel.set()
            self.update_automatic = False
        self.notify(automaticUpdatesEnabled=enabled, updateAutoOpen=False)

    @Slot()
    def startAutomaticUpdates(self):
        if self.data['automaticUpdatesEnabled'] and self.data['updateState']=='idle':
            self.check_for_updates(automatic=True)

    @Slot()
    def checkUpdates(self):
        self.check_for_updates(automatic=False)

    def check_for_updates(self, automatic):
        if self.update_future is not None or self._closing:
            return
        from .updates import DEFAULT_FEED, check_updates
        from . import __version__
        self.update_release = None
        self.update_automatic = automatic
        self.update_kind = 'check'
        # Source overrides are available for manually initiated checks only.
        if automatic:
            self.update_future = self.update_pool.submit(check_updates,__version__,feed=DEFAULT_FEED)
        else:
            self.update_future = self.update_pool.submit(check_updates,__version__)
        self.notify(updateState='checking',updateMessage='Проверяю выпуски…',updateProgress=0,updateVersion='',updateNotes='',
                    updateAutoOpen=False)

    @Slot()
    def downloadUpdate(self):
        self.start_update_download(automatic=False)

    def start_update_download(self, automatic):
        if self.update_future is not None or not self.update_release or self._closing:
            return
        from .updates import download_update
        from PySide6.QtCore import QStandardPaths
        self.update_automatic = automatic
        self.update_cancel.clear()
        self.update_progress = (0,self.update_release['size'])
        self.update_kind = 'download'
        folder = Path(QStandardPaths.writableLocation(QStandardPaths.CacheLocation))/'updates'

        def progress(done,total):
            self.update_progress = (done,total)

        self.update_future = self.update_pool.submit(download_update,self.update_release,folder,progress,self.update_cancel)
        self.notify(updateState='downloading',updateMessage='Загружаю установщик…',updateProgress=0,updateAutoOpen=False)

    @Slot()
    def cancelUpdateDownload(self):
        if self.data['updateState']=='downloading':
            self.update_automatic = False
            self.update_cancel.set()

    @Slot()
    def deferUpdate(self):
        if self.data['updateState']=='ready' and self.update_release:
            self.settings.setValue('updates/lastOfferedInstaller',self.update_release['name'])
            self.notify(updateAutoOpen=False)

    def poll_updates(self):
        future = self.update_future
        if future is None:
            return
        if self.update_kind=='download':
            done,total = self.update_progress
            percent = round(done/max(1,total)*100)
            if percent!=self.data['updateProgress']:
                self.notify(updateProgress=percent)
        if not future.done():
            return
        self.update_future = None
        try:
            result = future.result()
            if self.update_kind=='check':
                self.update_release = result if result['state']=='available' else None
                if self.update_release and self.update_automatic:
                    self.notify(updateVersion=result['version'],updateNotes=result.get('notes',''))
                    self.start_update_download(automatic=True)
                else:
                    self.notify(updateState=result['state'],updateMessage=result['message'],
                                updateVersion=result.get('version',''),updateNotes=result.get('notes',''))
            elif self.update_kind=='download':
                self.update_release = result
                auto_open = (self.update_automatic and self.data['automaticUpdatesEnabled']
                             and result['name']!=self.settings.value('updates/lastOfferedInstaller',''))
                self.notify(updateState='ready',updateProgress=100,updateAutoOpen=auto_open,
                            updateMessage='Установщик загружен и проверен.')
            else:
                self.notify(updateState='opened',updateMessage='Установщик открыт.',updateAutoOpen=False)
                self.updateInstallerOpened.emit()
        except Exception as exc:
            from .updates import DownloadCancelled
            cancelled = isinstance(exc,DownloadCancelled) and self.update_release
            self.notify(updateState='available' if cancelled else 'error',updateMessage=str(exc),updateAutoOpen=False)

    @Slot(result=bool)
    def launchUpdate(self):
        if (self._closing or self.data['busy'] or self.data['updateState']!='ready'
                or self.update_future is not None or not self.update_release):
            return False
        from .updates import launch_installer
        # Cancelling the system installer must not trigger it again at every startup.
        self.settings.setValue('updates/lastOfferedInstaller',self.update_release['name'])
        self.update_kind = 'launch'
        self.update_future = self.update_pool.submit(launch_installer,self.update_release)
        self.notify(updateState='launching',updateAutoOpen=False,updateMessage='Проверяю и открываю установщик…')
        return True

    @Slot()
    def openReleasePage(self):
        from .updates import RELEASES
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(RELEASES))

    @Slot(str, result=bool)
    def removeLineField(self, key):
        if self.data['busy'] or self.data.get('lineLocked'):
            return False
        if not any(f['key'] == key for f in self.document.line_fields):
            return False
        self.record_undo(None)
        self.document.line_fields = [f for f in self.document.line_fields if f['key'] != key]
        for f in self.document.lines:
            f['properties'].pop(key, None)
        self.line_changed()
        return True

    @Slot(result='QVariantList')
    def currentMapBounds(self):
        return self.last_view or (list(self.raster.area.bounds) if self.raster is not None else [])

    @Slot(float, float, float, float)
    def setExportFrame(self, x0, y0, x1, y1):
        if self.raster is None or x1-x0 < 2 or y1-y0 < 2:
            self.notify(error=True, status='Выделите прямоугольную область карты.')
            return
        self.notify(exportFrameBounds=[*self.world(x0, y1), *self.world(x1, y0)])
        self.exportFrameReady.emit()

    def task_executor(self, kind):
        if kind in ('geometry','drag','merge_direct'):
            return self.edit_pool
        return super().task_executor(kind)

    def start(self, kind, function, *args):
        if self.data.get('polygonsLocked') and kind in ('geometry', 'drag', 'merge_direct', 'apply', 'segment', 'auto_preview'):
            self.notify(error=True, status='Слой полигонов заблокирован. Разблокируйте его в слоях.')
            return
        from .app import edit_job
        if function is edit_job:
            args=tuple(args)+(None,)*(7-len(args))+(True,kind in ('drag','merge_direct'))
        super().start(kind, function, *args)

    def polygon_locked(self):
        if self.data.get('polygonsLocked'):
            self.notify(error=True, status='Слой полигонов заблокирован. Разблокируйте его в слоях.')
            return True
        return False

    @Slot()
    def refreshWebMapContext(self):
        try:
            self.web_map.set_project(self.raster,self.result,self.document,self.edit_revision)
        except (ValueError,OSError):
            self.web_map.set_project(None,None)

    @Slot()
    def applyBulk(self):
        if not self.polygon_locked():
            super().applyBulk()

    @Slot(str, str, bool, int, result=bool)
    def applyAttributeScope(self, encoded, patch, only_empty, epoch):
        return False if self.polygon_locked() else super().applyAttributeScope(encoded, patch, only_empty, epoch)

    @Slot(str, str)
    def saveAttributes(self, note, custom_json):
        if not self.polygon_locked():
            super().saveAttributes(note, custom_json)

    @Slot(str, str, result=bool)
    def saveField(self, definition, original_key):
        if self.polygon_locked():
            return False
        try:
            key=json.loads(definition)['key']
            if key in {'area_m2','area_ha','perimeter_m','length_m','source_sheet','source_group','class_name','type_id','type_name'}:
                raise ValueError('Этот код зарезервирован для вычисляемых свойств объекта.')
        except (ValueError, TypeError, KeyError) as exc:
            self.notify(error=True, status=str(exc), schemaError=str(exc))
            return False
        return super().saveField(definition, original_key)

    @Slot(str)
    def removeField(self, key):
        if not self.polygon_locked():
            super().removeField(key)

    @Slot()
    def openManual(self):
        from PySide6.QtGui import QDesktopServices
        local=Path(__file__).parent/'resources/docs/USER_GUIDE.html'
        if local.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(local)))
        else:
            path=Path(__file__).resolve().parents[2]/'docs/USER_GUIDE.md'
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
