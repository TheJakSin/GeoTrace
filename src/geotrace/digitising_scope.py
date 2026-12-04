"""Restrict recognition to the selected area while keeping full-size sheet results."""
from dataclasses import replace
import math
from pathlib import Path

import numpy as np
from affine import Affine
from rasterio.features import rasterize
from shapely.geometry import box
from .editing import transform_geometry, _result_from_features
from .region import polygon_parts
from .spatial import DISPLAY_CRS, project_geometry


def sheet_scope(sheet, area):
    raster = sheet.raster
    if area is None:
        return raster, None, None
    h, w = raster.valid.shape
    inverse = ~raster.transform
    native_area = project_geometry(area, DISPLAY_CRS, raster.crs_wkt, densify=True)
    pixels = transform_geometry(native_area, inverse).intersection(box(0, 0, w, h))
    if pixels.is_empty or pixels.area == 0:
        return None, None, None
    x0, y0, x1, y1 = pixels.bounds
    # Keep contextual colours and line continuations near the KML edge.
    margin = 12
    x0, y0 = max(0, math.floor(x0)-margin), max(0, math.floor(y0)-margin)
    x1, y1 = min(w, math.ceil(x1)+margin), min(h, math.ceil(y1)+margin)
    section = np.s_[y0:y1, x0:x1]
    transform = raster.transform * Affine.translation(x0, y0)
    valid = raster.valid[section].copy()
    belt = transform_geometry(pixels.buffer(margin), raster.transform)
    context = rasterize([(belt, 1)], out_shape=valid.shape, transform=transform,
                        all_touched=True, dtype='uint8')
    valid &= context.astype(bool)
    local = rasterize([(native_area, 1)], out_shape=valid.shape, transform=transform,
                      all_touched=True, dtype='uint8')
    if not (valid & local.astype(bool)).any():
        return None, None, None
    width, height = raster.source_size
    size = (max(1, round(width*(x1-x0)/w)), max(1, round(height*(y1-y0)/h)))
    source = raster.source_valid[section].copy() if raster.source_valid is not None else None
    working = replace(raster, rgb=np.ascontiguousarray(raster.rgb[section]), valid=valid,
                      transform=transform, source_size=size, source_valid=source)
    return working, native_area, (x0, y0, x1, y1)


def window_detail(source, working, window):
    """Read the TIFF window at detail resolution only after verifying its overview."""
    if window is None or not Path(source.path).is_file():
        return None
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.windows import Window
    from .core import read_raster
    from .raster_colors import read_rgb
    try:
        check = read_raster(source.path)
        source_valid = source.source_valid if source.source_valid is not None else source.valid
        if check.transform != source.transform or check.crs_wkt != source.crs_wkt:
            return working, 'Встроенное изображение обрезки'
        if not np.array_equal(check.rgb, source.rgb) or not np.array_equal(check.valid, source_valid):
            return working, 'Встроенное изображение обрезки'
        x0, y0, x1, y1 = window
        height, width = source.valid.shape
        with rasterio.open(source.path) as dataset:
            region = Window(x0*dataset.width/width, y0*dataset.height/height,
                            (x1-x0)*dataset.width/width, (y1-y0)*dataset.height/height)
            scale = min(1., math.sqrt(12_000_000/(region.width*region.height)))
            w, h = max(1, int(region.width*scale)), max(1, int(region.height*scale))
            if w <= working.valid.shape[1] and h <= working.valid.shape[0]:
                return working, 'Доступное разрешение обрезки'
            rgb = np.moveaxis(read_rgb(dataset, w, h, window=region), 0, -1).copy()
            mask = dataset.dataset_mask(window=region, out_shape=(h, w), resampling=Resampling.nearest)>0
        import cv2
        from scipy import ndimage
        valid = cv2.resize(working.valid.astype('uint8'), (w, h), interpolation=cv2.INTER_NEAREST)>0
        valid = ndimage.binary_dilation(valid,iterations=2)
        if not mask.any():
            return working, 'Встроенное изображение обрезки'
        if not mask[valid].all():
            indices = ndimage.distance_transform_edt(~mask,return_distances=False,return_indices=True)
            needs_fill = valid & ~mask
            rgb[needs_fill] = rgb[indices[0][needs_fill],indices[1][needs_fill]]
        transform = working.transform * Affine.scale(working.valid.shape[1]/w, working.valid.shape[0]/h)
        return replace(working, rgb=rgb, valid=valid, transform=transform,
                       source_valid=mask if working.area is not None else None), 'Подробный фрагмент TIFF'
    except (OSError, ValueError, rasterio.errors.RasterioError):
        return working, 'Встроенное изображение обрезки'


def update_sheet(sheet, recognised, area):
    if area is None:
        return recognised
    previous = sheet.result
    colors = [list(color) for color in previous.colors] if previous is not None else []
    identifiers = {tuple(color): n for n, color in enumerate(colors, 1)}
    group_map = {}
    for local, color in enumerate(recognised.colors, 1):
        key = tuple(color)
        if key not in identifiers:
            colors.append(list(color))
            identifiers[key] = len(colors)
        group_map[local] = identifiers[key]
    features = []
    next_id = max((f['properties']['object_id'] for f in previous.features), default=0)+1 if previous else 1
    protected = None
    if previous:
        from shapely import union_all
        from .automatic import protected_feature
        protected = union_all([feature['geometry'] for feature in previous.features
                               if protected_feature(feature, previous.fields)])
        for feature in previous.features:
            if protected_feature(feature, previous.fields) or not feature['geometry'].intersects(area):
                features.append(feature)
                continue
            remainder = feature['geometry'].difference(area)
            for index, part in enumerate(sorted(polygon_parts(remainder), key=lambda p: -p.area)):
                props = dict(feature['properties'])
                if index:
                    props['object_id'] = next_id
                    next_id += 1
                features.append(dict(geometry=part, properties=props))
    for feature in recognised.features:
        geometry = feature['geometry'].intersection(area)
        if protected is not None and not protected.is_empty:
            geometry = geometry.difference(protected)
        for part in polygon_parts(geometry):
            props = dict(feature['properties'])
            props.update(class_id=group_map[props['class_id']], object_id=next_id)
            next_id += 1
            features.append(dict(geometry=part, properties=props))
    return _result_from_features(sheet.raster, features, colors, recognised.fields)
