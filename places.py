"""Offline place approximation. Store a city ID or a coarse grid, never raw GPS."""
from collections import defaultdict
from functools import lru_cache
import re
from itertools import product
from math import cos, sin, radians, floor, dist, isfinite

RADIUS = 25


def coordinates(gps):
    def axis(key, letters, limit):
        ref = gps[key]
        if isinstance(ref, bytes):
            ref = ref.decode('ascii')
        ref = ref.strip('\x00 ').upper()
        d,m,s = map(float,gps[key+1])
        if ref not in tuple(letters) or not (0<=d<=limit and 0<=m<60 and 0<=s<60):
            raise ValueError()
        value = d+m/60+s/3600
        if value>limit or not isfinite(value):
            raise ValueError()
        return value if ref==letters[0] else -value
    try:
        lat,lon = axis(1,'NS',90),axis(3,'EW',180)
        return (lat,lon) if lat or lon else None
    except (AttributeError,KeyError,TypeError,ArithmeticError,ValueError):
        return None


def xyz(lat,lon):
    a,b = radians(lat),radians(lon)
    return 6371*cos(a)*cos(b),6371*cos(a)*sin(b),6371*sin(a)


def cell(point):
    return tuple(floor(x/RADIUS) for x in point)


class Cities:
    def __init__(self, cities):
        self.cells = defaultdict(list)
        self.centers = {}
        for code,row in cities.items():
            point = xyz(row['latitude'],row['longitude'])
            self.centers[str(code)] = [row['latitude'],row['longitude']]
            aliases = [name for name in row.get('alternatenames',[]) if re.search('[А-Яа-яЁё]',name)]
            self.cells[cell(point)].append((point,str(code),row['name'],row['countrycode'],aliases))

    def place(self,lat,lon):
        point = xyz(lat,lon)
        closest, result = RADIUS, None
        for neighbor in product(*(range(n-1,n+2) for n in cell(point))):
            for other,key,name,country,aliases in self.cells.get(neighbor,()):
                distance = dist(point,other)
                if distance <= closest:
                    closest = distance
                    result = dict(key=key,title=name,country=country,aliases=aliases)
        if result:
            return result
        area = f'{lat:.1f}°, {lon:.1f}°'
        return dict(key=area,title=area,country='')


@lru_cache(maxsize=1)
def gazetteer():
    from geonamescache import GeonamesCache
    return Cities(GeonamesCache(min_city_population=5000).get_cities())


def mapped_place(place):
    # Catalogs from older versions already hold the GeoNames ID.
    if not place:
        return None
    if place['country']:
        center = gazetteer().centers.get(place['key'])
    else:
        try:
            center = [float(v.strip().rstrip('°')) for v in place['key'].split(',')]
        except ValueError:
            center = None
    return dict(place,center=center)
