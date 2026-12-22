from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from PIL import Image
from editor import Editor


class TestEditor(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name).resolve()
        self.root=base/'source'
        self.out=base/'copies'
        self.root.mkdir()
        self.out.mkdir()
        self.rows={1:dict(name='a.png',video=False),2:dict(name='more/a.png',video=False),
                   3:dict(name='b.mov',video=True)}
        self.db=base/'catalog.db'
        self.app=Editor(self.root,self.db,self.rows,lambda:self.out)
        data=BytesIO()
        Image.new('RGB',(60,40),'red').save(data,'JPEG')
        self.data=data.getvalue()

    def test_presets_and_versions(self):
        for key in (-1,1):
            self.app.settings('save',dict(id=key,label='Первая',settings={'contrast':10}))
        reopened=Editor(self.root,self.db,self.rows)
        self.assertEqual(len(reopened.settings('load',dict(id=1))),2)
        self.assertEqual(len(reopened.settings('load',dict(id=2))),1)
        reopened.settings('remove',dict(id=-1,label='Первая'))
        self.assertEqual(reopened.settings('load',dict(id=2)),[])
        self.assertEqual(reopened.settings('load',dict(id=1))[0]['settings']['contrast'],10)

    def test_readonly_and_collision(self):
        source=self.root/'a.png'
        Image.new('RGBA',(60,40),'green').save(source)
        before=source.read_bytes()
        with Image.open(BytesIO(self.app.source(1))) as im:
            self.assertEqual(im.size,(60,40))
        taken=self.out/'a_edit.jpg'
        taken.write_bytes(b'old')
        token=self.app.begin([1,2])['token']
        for i in [1,2]:
            result=self.app.write(token,i,self.data)
            self.assertEqual((self.out/result['name']).read_bytes(),self.data)
        self.assertEqual(taken.read_bytes(),b'old')
        self.assertEqual(source.read_bytes(),before)
        self.assertEqual(len(list(self.out.iterdir())),3)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            self.app.begin([3])
        token=self.app.begin([1])['token']
        with self.assertRaises(ValueError):
            self.app.write(token,2,self.data)
        self.app.finish(token)
        with self.assertRaises(ValueError):
            self.app.write(token,1,self.data)
        self.app.picker=lambda:self.root
        with self.assertRaises(ValueError):
            self.app.begin([1])
        self.assertEqual(list(self.out.iterdir()),[])
