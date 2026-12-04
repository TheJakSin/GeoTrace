"""Pick native sheet groups without covering the map with a comparison table."""
from pathlib import Path
import math

import cv2
import numpy as np
from PIL import Image
from rasterio.warp import reproject,Resampling
from shapely.geometry import Point

from .spatial import DISPLAY_CRS,project_geometry


def group_at(document,x,y,sheet_id=''):
    sheets=[document.sheet(sheet_id)] if sheet_id else list(reversed(document.sheets))
    for sheet in sheets:
        if sheet is None or sheet.result is None or (not sheet_id and not sheet.visible):continue
        point=project_geometry(Point(x,y),DISPLAY_CRS,sheet.raster.crs_wkt)
        col,row=(~sheet.raster.transform)*(point.x,point.y)
        col,row=math.floor(col),math.floor(row)
        h,w=sheet.result.labels.shape
        if not 0<=col<w or not 0<=row<h or not sheet.raster.valid[row,col]:continue
        group=int(sheet.result.labels[row,col])
        if group:return group_record(document,sheet.id,group)
    return None


def group_record(document,sheet_id,group=0):
    sheet=document.sheet(sheet_id)
    if sheet is None or sheet.result is None:return {}
    if group and not 1<=group<=len(sheet.result.colors):raise ValueError('Группа листа не найдена.')
    cid=sheet.groups.get(group,0)
    return dict(sheet=sheet.id,sheetName=sheet.name,group=group,classId=cid,
        className=document.classes[cid-1]['name'] if cid else '',
        color='#%02x%02x%02x'%tuple(sheet.result.colors[group-1]) if group else '#eef1f6')


def paint_groups(document,raster,first,second,path,additional=(),cache=None):
    """Project each picked sheet at most once while the map view stays fixed."""
    selected = {}
    for record in (second,*additional):
        if record.get('group'):
            selected.setdefault(record['sheet'], []).append(record['group'])
    layers = [(sheet,groups,(215,129,25)) for sheet,groups in selected.items()]
    if first.get('group'):
        layers.append((first['sheet'],[first['group']],(53,106,195)))
    rgba = np.zeros((*raster.valid.shape,4),np.uint8)
    kernel = np.ones((3,3),np.uint8)
    for identity,groups,color in layers:
        sheet = document.sheet(identity)
        if sheet is None or sheet.result is None:
            continue
        key = identity,id(sheet.result.labels),raster.transform,raster.valid.shape
        projected = cache.get(key) if cache is not None else None
        if projected is None:
            projected = np.zeros(raster.valid.shape,np.uint16)
            reproject(sheet.result.labels,projected,src_transform=sheet.raster.transform,
                      src_crs=sheet.raster.crs_wkt,dst_transform=raster.transform,dst_crs=DISPLAY_CRS,
                      resampling=Resampling.nearest,num_threads=1)
            if cache is not None:
                cache[key] = projected
                while len(cache)>5:
                    cache.popitem(last=False)
        elif cache is not None:
            cache.move_to_end(key)
        mask = np.isin(projected,groups) & raster.valid
        border = cv2.morphologyEx(mask.astype(np.uint8),cv2.MORPH_GRADIENT,kernel).astype(bool) & raster.valid
        rgba[mask,:3]=color
        rgba[mask,3]=55
        rgba[border,:3]=color
        rgba[border,3]=230
    Image.fromarray(rgba).save(Path(path))
