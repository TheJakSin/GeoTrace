"""Small synthetic geological sheets for the guided practice project."""
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from affine import Affine
from pyproj import Transformer
import rasterio

ORIGIN = (6_350_000, 7_550_000)
PIXEL = 20
HEIGHT = 320
SHEETS = (("Запад", 0), ("Восток", 412))
WIDTH = 420
AREA = ((38, 52), (365, 25), (767, 36), (799, 91), (775, 275),
        (486, 300), (76, 288), (36, 215), (38, 52))

# Points on the synthetic map, independent of the current canvas or crop.
PLACES = {
    'island': (172, 176),
    'contact': (235, 111),
    'east': (610, 155),
    'fault': (665, 158),
    'paint': (540, 142),
    'west_match': (302, 151),
    'east_match': (520, 158),
    'seam': (412, 110),
}


def world_point(x, y):
    return ORIGIN[0] + x * PIXEL, ORIGIN[1] - y * PIXEL


def write_sources(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    colors = (
        [(234, 213, 155), (164, 196, 146), (218, 172, 180), (150, 189, 201)],
        [(238, 219, 171), (133, 186, 212), (216, 164, 130), (158, 194, 146)],
    )
    paths = []
    rng = np.random.default_rng(42)
    for side, (name, start) in enumerate(SHEETS):
        row, x = np.indices((HEIGHT, WIDTH))
        x = x + start
        # The upper contact is offset on the east sheet to make the join visible.
        upper = 112 + 12*np.sin(x/73) + 5.4*side
        lower = 208 + 24*np.sin((x-47)/102)
        lower += 15*np.maximum(0, 1-np.abs(x-230)/22)
        inclusion = ((x-622)/39)**2 + ((row-224)/26)**2 < 1
        island = ((x-172)/11)**2 + ((row-176)/8)**2 < 1
        labels = np.select((inclusion, island, row<upper, row>lower), (3, 0, 0, 2), 1)
        image = np.array(colors[side],dtype=np.int16)[labels]
        image += rng.integers(-2,3,(HEIGHT,WIDTH,1),dtype=np.int16)
        # Ink contours and a coloured mapped fault. The false yellow island
        # above is deliberately large enough to survive despeckling.
        contacts = (np.abs(row-upper)<.75) | (np.abs(row-lower)<.75)
        contours = (np.abs((row+4*np.sin(x/44))%36-18)<.5) & ~contacts
        image[contacts] = (96, 93, 82)
        image[contours] -= 18
        fault = (x>604) & (x<735) & (np.abs(row-(231-(x-604)*1.24+6*np.sin(x/21)))<1.6)
        image[fault] = (149, 52, 65)
        path = folder / f'{name}.tif'
        transform = Affine.translation(*world_point(start,0)) * Affine.scale(PIXEL,-PIXEL)
        with rasterio.open(path,'w',driver='GTiff',width=WIDTH,height=HEIGHT,count=3,
                           dtype='uint8',crs='EPSG:3857',transform=transform,compress='deflate') as dataset:
            dataset.write(np.moveaxis(image.clip(0,255).astype('uint8'),-1,0))
        paths.append(str(path))

    to_wgs84 = Transformer.from_crs(3857,4326,always_xy=True)
    kml = ET.Element('kml',xmlns='http://www.opengis.net/kml/2.2')
    placemark = ET.SubElement(ET.SubElement(kml,'Document'),'Placemark')
    ET.SubElement(placemark,'name').text = 'Учебный участок'
    outer = ET.SubElement(ET.SubElement(placemark,'Polygon'),'outerBoundaryIs')
    coordinates = ET.SubElement(ET.SubElement(outer,'LinearRing'),'coordinates')
    coordinates.text = ' '.join(f'{lon:.9f},{lat:.9f},0' for lon,lat in
                                (to_wgs84.transform(*world_point(x,y)) for x,y in AREA))
    ET.ElementTree(kml).write(folder/'Учебный участок.kml',encoding='utf-8',xml_declaration=True)
    return paths
