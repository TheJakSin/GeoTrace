from pathlib import Path
import time
from PySide6.QtCore import Qt,QPointF
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shapely.geometry import box
from geotrace.editing import transform_geometry,_result_from_features
from geotrace.document import save_document,load_document
from test_workspace_ux import scene


def wait(b):
 for _ in range(1200):
  QTest.qWait(15);time.sleep(.001)
  if not b.data['busy']:break
 assert not b.data['busy'] and not b.data['error'],b.data['status']


def setup(b):
 features=[]
 for i,g in enumerate([box(10,10,40,50),box(45,10,75,50)]):
  props=dict(b.result.features[i]['properties']);props.update(object_id=i+1,note='Сохранить атрибут')
  features.append(dict(geometry=transform_geometry(g,b.raster.transform),properties=props))
 b.set_result(_result_from_features(b.raster,features,b.result.colors,b.result.fields));b.setEditTool(5)
 return [f['geometry'] for f in b.result.features]


def test_drag_shows_the_shared_arc_then_applies_on_release_and_roundtrip(tmp_path,monkeypatch):
 from threading import Event
 from geotrace import workspace_app
 finish=workspace_app.connection_finish_job
 allow_finish=Event()
 def delayed_finish(*args):
  assert allow_finish.wait(5)
  return finish(*args)
 monkeypatch.setattr(workspace_app,'connection_finish_job',delayed_finish)
 with scene(tmp_path) as (b,w,warnings):
  from test_workspace_111_ui import choose
  before=setup(b);choose(w,5);b.setBoundaryMode('connect')
  choices=w.findChild(QQuickItem,'boundaryModeChoice')
  assert choices.property('count')==2
  canvas=w.findChild(QQuickItem,'rasterCanvas');viewport=w.findChild(QQuickItem,'mapViewport');zoom=float(viewport.property('zoom'))
  def cursor(x,y):return canvas.mapToScene(QPointF(x*zoom,y*zoom)).toPoint()
  mouse=w.findChild(QQuickItem,'mapMouse');feedback=w.findChild(QQuickItem,'connectionCanvas')
  QTest.mousePress(w,Qt.LeftButton,Qt.NoModifier,cursor(40,38))
  QTest.mouseMove(w,cursor(45,38),10)
  assert mouse.property('edgeDragging') and feedback.isVisible()
  for _ in range(150):
   if b.data['connectionLive'].get('sharedArcs'):break
   QTest.qWait(20)
  assert b.data['connectionLive']['sharedArcs']
  assert feedback.property('geometryAtPointer')
  assert [f['geometry'] for f in b.result.features]==before
  QTest.mouseMove(w,cursor(45,38)+QPointF(5,0).toPoint(),2)
  assert not feedback.property('geometryAtPointer') and feedback.property('lastValid')['sharedArcs']
  try:
   QTest.mouseRelease(w,Qt.LeftButton,Qt.NoModifier,cursor(45,38))
   assert b.data['busy'] and mouse.property('edgeFinishing') and feedback.isVisible()
  finally:
   allow_finish.set()
  wait(b)
  QTest.qWait(50)
  assert not mouse.property('edgeFinishing') and not feedback.isVisible()
  assert b.result.features[0]['geometry'].boundary.intersection(b.result.features[1]['geometry'].boundary).length>1
  assert all(f['properties']['note']=='Сохранить атрибут' for f in b.result.features)
  path=tmp_path/'connected.geotrace';save_document(path,b.document,b.raster,b.result);loaded=load_document(path,tmp_path/'sources')
  assert loaded.manual.features[0]['geometry'].equals_exact(b.result.features[0]['geometry'],0)
  b.undo();assert all(f['geometry'].equals_exact(g,0) for f,g in zip(b.result.features,before))
  b.redo();assert b.result.features[0]['geometry'].boundary.intersection(b.result.features[1]['geometry'].boundary).length>1
  assert not warnings,warnings


def test_connection_drag_live_preview_and_final_drop_and_cancel(tmp_path):
 with scene(tmp_path) as (b,w,warnings):
  before=setup(b)
  from PySide6.QtCore import QMetaObject,Q_ARG
  QMetaObject.invokeMethod(w,'chooseTool',Qt.DirectConnection,Q_ARG('QVariant',5),Q_ARG('QVariant',False));QTest.qWait(60)
  b.setBoundaryMode('connect');b.beginEdgeDrag(40,27,1,False)
  b.previewBoundaryConnection(4.5,0,1)
  for _ in range(500):
   QTest.qWait(15)
   if b.data['connectionLive']:break
  assert b.data['connectionLive']['valid'] and b.data['connectionLive']['snapped']
  b.finishEdgeDrag(10,0);b.cancelEdgeDrag();wait(b)
  assert b.result.features[0]['geometry'].boundary.intersection(b.result.features[1]['geometry'].boundary).length>1
  assert not b.data['connectionLive'];b.undo()
  assert all(f['geometry'].equals_exact(g,0) for f,g in zip(b.result.features,before))
  b.setWorkspaceLayer('polygonsLocked',True)
  assert not b.beginEdgeDrag(40,17,2,False)
  assert [f['geometry'] for f in b.result.features]==before


def test_pull_move_updates_both_sides_and_clears_feedback_after_release(tmp_path):
 from test_workspace_111_ui import vertex_scene, choose
 from test_workspace_111 import assert_coverage

 with scene(tmp_path) as (b,w,_):
  before,cursor=vertex_scene(b,w)
  choose(w,5)
  b.setBoundaryMode('move')
  feedback=w.findChild(QQuickItem,'connectionCanvas')
  fill=w.findChild(QQuickItem,'polygonOverlay')
  def old_ink(frame):
   center=cursor(161,86)*(frame.width()/w.width())
   colors=[frame.pixelColor(center.x()+dx,center.y()+dy) for dx in range(-1,2) for dy in range(-1,2)]
   return any(max(c.red(),c.green(),c.blue())<160 for c in colors)
  QTest.qWait(100)
  assert old_ink(w.grabWindow())
  QTest.mousePress(w,Qt.LeftButton,Qt.NoModifier,cursor(161,86))
  QTest.mouseMove(w,cursor(149,86),25)
  assert feedback.isVisible() and b.result is before
  for _ in range(120):
   if b.data['connectionLive'].get('valid'):
    break
   QTest.qWait(20)
  assert feedback.property('geometryAtPointer') and b.data['connectionLive']['arc']
  QTest.qWait(70)
  frame=w.grabWindow()
  assert not frame.isNull() and not old_ink(frame)
  assert not fill.isVisible()
  painted=0
  for node in b.data['connectionLive']['arc']:
   center=cursor(node['x'],node['y'])*(frame.width()/w.width())
   colors=[frame.pixelColor(center.x()+dx,center.y()+dy) for dx in range(-2,3) for dy in range(-2,3)]
   if any(color.blue()>130 and color.green()<160 and color.blue()>color.red()+55 for color in colors):
    painted+=1
  assert painted>=2
  QTest.mouseRelease(w,Qt.LeftButton,Qt.NoModifier,cursor(149,86))
  wait(b)
  QTest.qWait(55)
  assert not feedback.isVisible() and fill.isVisible()
  assert_coverage(before,b.result)
  assert all(not a['geometry'].equals(c['geometry']) for a,c in zip(before.features,b.result.features))
