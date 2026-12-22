from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import os

from PIL import Image, ImageDraw, ImageFilter

from cleanup import audit, Cleanup


class CleanupTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.items = {}

    def add(self, name, data, fav=False):
        path = self.root/name
        path.parent.mkdir(exist_ok=True)
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            data.save(path)
        self.items[len(self.items)+1] = dict(name=name, fav=fav, video=name.endswith('.mov'))
        return path

    def check(self):
        before = {p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        report = audit(self.root, self.items, lambda *_:None)
        self.assertEqual(before, {p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        return report

    def test_same_size_different_content_and_favorite(self):
        self.add('а.mov', b'123')
        self.add('б.mov', b'124')
        self.add('в.mov', b'123', True)
        self.add('Разное/г.mov', b'123')
        report = self.check()
        self.assertEqual(report['possible'],6)
        self.assertEqual(report['exact'][0]['ids'][0],3)
        self.assertEqual(set(report['exact'][0]['eligible']),{1,4})

    def test_protected_and_sidecars(self):
        pic = Image.new('RGB',(128,128),'orange')
        self.add('a.png',pic)
        self.add('a.mov',b'clip')
        self.add('b.png',pic)
        (self.root/'b.AAE').write_bytes(b'edit')
        self.add('c.png',pic,True)
        report = self.check()
        self.assertEqual(report['possible'],0)
        self.assertEqual(len(report['exact']),1)

    def test_hard_links(self):
        source = self.add('a.mov',b'123')
        try:
            os.link(source,self.root/'b.mov')
        except OSError:
            self.skipTest('No hard links')
        self.items[2] = dict(name='b.mov',fav=False,video=True)
        self.assertEqual(self.check()['possible'],0)

    def test_similar_blur_dark_and_bright(self):
        img=Image.new('RGB',(300,200),'#404040')
        draw=ImageDraw.Draw(img)
        for x in range(30,260,50):
            draw.rectangle((x,30,x+25,170),fill='#dddddd')
        self.add('original.png',img)
        self.add('small.png',img.resize((240,160)),True)
        self.add('soft.png',img.filter(ImageFilter.GaussianBlur(9)))
        self.add('night.png',Image.new('RGB',(90,90),'black'))
        self.add('light.png',Image.new('RGB',(90,90),'white'))
        report = self.check()
        self.assertEqual(report['possible'],0)
        self.assertTrue(any(group[0]==2 and 1 in group for group in report['similar']))
        self.assertEqual(report['quality'],[[3],[4],[5]])

    def test_broken_and_missing(self):
        self.add('a.jpg',b'broken')
        self.add('b.jpg',b'broken')
        self.add('c.mov',b'')
        self.add('d.jpg',b'a').unlink()
        report = self.check()
        self.assertEqual(report['possible'],0)
        self.assertEqual(sorted(report['errors']),[[1],[2],[3],[4]])

    def test_cancellation(self):
        self.add('a.mov',b'abc')
        job=Cleanup(self.root)
        job.stop.set()
        job.run(self.items)
        self.assertEqual(job.state['phase'],'idle')
