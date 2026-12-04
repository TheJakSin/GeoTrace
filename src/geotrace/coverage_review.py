"""Check where polygon coverage is missing or duplicated within the mapped area."""

import hashlib
import math

from affine import Affine
from rasterio.features import rasterize
from shapely import STRtree, normalize, union_all

from .editing import _valid_footprint, transform_geometry
from .region import polygon_parts
from .review import marker


REASONS = {
    'gap': 'Узкая щель между полигонами',
    'overlap': 'Наложение полигонов',
    'uncovered': 'Область без оцифровки',
}


def issue_marker(geometry):
    x0,y0,x1,y1=geometry.bounds
    left,top=math.floor(x0),math.floor(y0)
    width,height=math.ceil(x1)-left,math.ceil(y1)-top
    scale=max(1.,width/640,height/640)
    transform=Affine.translation(left,top)*Affine.scale(scale)
    mask=rasterize([(geometry,1)], out_shape=(math.ceil(height/scale),math.ceil(width/scale)),
                   transform=transform,all_touched=True,dtype='uint8')
    if not mask.any():
        return {}
    image=marker(mask,0,0)
    image.update(x=left+image['x']*scale,y=top+image['y']*scale,w=image['w']*scale,h=image['h']*scale)
    return image


def coverage_sites(result, ignored=()):
    raster=result.raster
    inverse=~raster.transform
    world=[item['geometry'] for item in result.features]
    tree=STRtree(world)
    pixel_area=abs(raster.transform.determinant)
    overlaps=[]
    for i,geometry in enumerate(world):
        for j in tree.query(geometry,predicate='intersects'):
            if j>i:
                shared=geometry.intersection(world[j])
                if shared.area>.2*pixel_area:
                    overlaps.append(shared)
    records=[(transform_geometry(g,inverse),'overlap') for g in polygon_parts(union_all(overlaps))]
    covered=transform_geometry(union_all(world),inverse)
    domain=_valid_footprint(raster)
    for gap in polygon_parts(domain.difference(covered)):
        if gap.area<=.2:
            continue
        # A long narrow void counts as a gap only if it borders two objects.
        width=2*gap.area/gap.length
        kind='uncovered'
        if width<=2:
            context=transform_geometry(gap.buffer(.025),raster.transform)
            adjacent=sum(world[i].boundary.intersection(context).length>.15*math.sqrt(pixel_area)
                         for i in tree.query(context,predicate='intersects'))
            if adjacent>1:
                kind='gap'
        records.append((gap,kind))

    sites=[]
    ignored=set(ignored)
    for geometry,kind in sorted(records,key=lambda item:(item[1]=='uncovered',-item[0].area)):
        native=transform_geometry(geometry,raster.transform)
        key=kind+':'+hashlib.sha256(normalize(native).wkb).hexdigest()
        if key in ignored:
            continue
        x0,y0,x1,y1=geometry.bounds
        m=issue_marker(geometry)
        if not m:
            continue
        sites.append(dict(bounds=[x0-18,y0-18,x1+18,y1+18],reason=REASONS[kind],
                          tool=5,marker=m,coverage=kind,coverage_key=key))
        if len(sites)==120:
            break
    return sites
