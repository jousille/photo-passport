"""Deterministic fixtures exercise catalog mechanics without personal photos."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from PIL import Image
import numpy as np
from smart import Smart


class FixtureEngine:
    def __init__(self):
        self.calls=0

    def image(self, im):
        self.calls+=1
        r,g,b = im.getpixel((0,0))
        vector = np.array([r,b])/255
        face = np.array([0,1] if g else [1,0])
        return vector, [([.2,.2,.5,.5],face)]

    def text(self, query):
        return np.array([0,1] if 'море' in query else [1,0])


class SmartTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.catalog=self.root/'test.db'
        self.items={}
        for i,color in enumerate(['red','blue','cyan']):
            name=f'{i}.png'
            self.items[i]=dict(name=name,video=False)
            Image.new('RGB',(128,128),color).save(self.root/name)
        self.items[3]=dict(name='clip.mov',video=True)
        self.model=FixtureEngine()
        self.ai=self.open()
        self.ai.build()
        self.assertEqual(self.ai.status()['ready'],3)

    def open(self):
        return Smart(self.root,self.catalog,self.items,lambda:self.model)

    def test_person_and_text(self):
        ai=self.ai
        ai.name(ai.people()['faces'][0]['id'],'Юля')
        self.assertEqual(ai.search('Юля на море')['ids'],[1,0])
        self.assertEqual(ai.search('кофе')['ids'][0],0)
        self.assertEqual(self.open().people()['names'],['Юля'])
        ai.name(ai.people()['faces'][0]['id'],'')
        self.assertFalse(ai.people()['names'])

    def test_resume(self):
        ai=self.open()
        ai.build()
        self.assertEqual(self.model.calls,3)
        Image.new('RGB',(200,240),'blue').save(self.root/'0.png')
        self.assertEqual(self.open().status()['ready'],2)
        ai.build()
        self.assertEqual(self.model.calls,4)

    def test_skipped_and_stop(self):
        (self.root/'0.png').write_bytes(b'bad')
        self.ai.build()
        self.assertEqual(self.ai.status()['skipped'],1)
        self.assertNotIn(0,self.ai.search('море')['ids'])
        self.ai.stop.set()
        self.ai.build()
        self.assertEqual(self.ai.status()['message'],'Остановлено')

    def test_other_catalog(self):
        ai=Smart(self.root,self.catalog,{4:dict(name='new.jpg',video=False)},lambda:self.model)
        self.assertFalse(ai.people()['faces'])
        with self.assertRaises(ValueError):
            ai.name(1,'Нет доступа')
