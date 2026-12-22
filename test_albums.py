from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,skipUnless
from unittest.mock import patch
import sqlite3
from importlib.util import find_spec

from PIL import Image
from PIL.TiffImagePlugin import IFDRational
from places import coordinates,Cities,gazetteer
from passport import scan
from smart import Smart
from test_smart import FixtureEngine


class TestAlbums(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.db=self.root/'catalog.db'

    def test_person(self):
        photos={}
        for i,color in enumerate(('red','blue','cyan')):
            photos[i]=dict(name=f'{i}.png',video=False)
            Image.new('RGB',(96,96),color).save(self.root/photos[i]['name'])
        ai=Smart(self.root,self.db,photos,FixtureEngine)
        ai.build()
        groups=ai.albums()['groups']
        self.assertEqual([g['count'] for g in groups],[2,1])
        first,second=groups[0]['members']
        ai.name(first['id'],'Анна')
        self.assertEqual(ai.albums()['groups'][0]['count'],2)
        ai.action('separate',dict(id=second['id']))
        reopened=Smart(self.root,self.db,photos,FixtureEngine)
        self.assertEqual(len(reopened.albums()['groups']),3)
        self.assertEqual(reopened.search('Анна')['ids'],[first['photo']])
        reopened.name(second['id'],'Анна')
        self.assertEqual(reopened.albums()['groups'][0]['count'],2)
        reopened.name(second['id'],'Катя')
        self.assertEqual(len(reopened.albums()['groups']),3)

    def test_same_photo(self):
        from portraits import albums
        import numpy as np
        v=np.array([1,0],dtype='<f4').tobytes()
        self.assertEqual(len(albums([(i,1,'[]',v,'',0) for i in [1,2]])),2)

    def test_validate(self):
        data={1:b'S',2:(12,30,0),3:'W',4:(2,15,0)}
        self.assertEqual(coordinates(data),(-12.5,-2.25))
        for bad in [{1:'E'},{2:(90,1,0)},{4:(0,60,0)},{4:(0,0,float('nan'))}]:
            self.assertIsNone(coordinates({**data,**bad}))
        self.assertIsNone(coordinates({}))

    def test_scan_and_cache(self):
        cities=Cities({1:dict(name='Almaty',countrycode='KZ',latitude=43.25,longitude=76.95)})
        self.assertFalse(cities.place(0,179)['country'])
        pic=self.root/'gps.jpg'
        exif=Image.Exif()
        exif[34853]={1:'N',2:tuple(map(IFDRational,(43,15,0))),3:'E',4:tuple(map(IFDRational,(76,57,0)))}
        Image.new('RGB',(100,100)).save(pic,exif=exif)
        before=pic.read_bytes()
        db=sqlite3.connect(self.db)
        try:
            with patch('places.gazetteer',return_value=cities), patch('passport.gazetteer',return_value=cities) as mocked:
                for _ in range(2):
                    row=next(iter(scan(self.root,db).values()))
                    self.assertEqual(row['place']['title'],'Almaty')
                    self.assertEqual(row['place']['center'],[43.25,76.95])
                mocked.assert_called_once()
            self.assertEqual(pic.read_bytes(),before)
            Image.new('RGB',(80,90)).save(pic)
            self.assertIsNone(next(iter(scan(self.root,db).values()))['place'])
        finally:
            db.close()

    @skipUnless(find_spec('geonamescache'),'GeoNames is tested in CI')
    def test_real_dictionary(self):
        self.assertEqual(gazetteer().place(43.25,76.95)['country'],'KZ')
