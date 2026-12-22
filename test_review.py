from pathlib import Path
import tempfile
import unittest

from cleanup import audit
from events import drafts
from recycle import Bin


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base/'media'
        self.root.mkdir()
        self.bin = Bin(self.root,base/'db')
        self.items = {i:dict(name=f'{i}.mov',video=True,fav=False) for i in (1,2,3)}
        for x in self.items.values():
            (self.root/x['name']).write_bytes(b'abc')
        self.report = audit(self.root,self.items,lambda *_:None)

    def apply(self,action,ids):
        return self.bin.apply(action,ids,self.report,self.items)

    def test_restore_and_purge(self):
        self.assertEqual(self.apply('remove',[2,3]),dict(done=2))
        a,b = self.bin.entries()
        self.assertEqual(self.apply('restore',[a]),dict(done=1))
        self.assertEqual(self.apply('purge',[b]),dict(done=1))
        self.assertEqual(len(list(self.root.glob('*.mov'))),2)
        self.assertFalse(self.bin.entries())

    def test_protect(self):
        with self.assertRaises(ValueError):
            self.apply('remove',[1])
        self.items[2]['fav']=True
        self.assertIn('error',self.apply('remove',[2]))
        (self.root/'3.AAE').touch()
        self.assertIn('error',self.apply('remove',[3]))
        self.items[2]['fav']=False
        (self.root/'1.mov').write_bytes(b'xxx')
        self.assertIn('error',self.apply('remove',[2]))

    def test_conflict_and_missing_keeper(self):
        self.apply('remove',[2])
        code = next(iter(self.bin.entries()))
        path = self.root/'2.mov'
        path.write_bytes(b'new')
        self.assertIn('error',self.apply('restore',[code]))
        self.assertEqual(path.read_bytes(),b'new')
        (self.root/'1.mov').unlink()
        self.assertIn('error',self.apply('purge',[code]))
        self.assertIn(code,self.bin.entries())

    def test_events(self):
        for i,row in self.items.items():
            row.update(date=f'2025-06-07T1{i}:00:00',place=dict(title='Уфа' if i<3 else 'Москва'))
        def groups(similar):
            return drafts(self.root,self.items,similar,None,lambda *_:None)
        self.assertEqual(len(groups([])),2)
        self.assertEqual(groups([[2,3]])[0]['folder'],'2025/2025_06_07_Уфа')
        self.assertEqual(len(groups([[2,3]])),1)

    def test_semantic_boundary_within_one_hour(self):
        topics = ['Кафе и рестораны','Семья и дети','Кафе и рестораны','Море и пляж','Море и пляж']
        items = {i:dict(name=f'{i}.jpg',video=False,date=f'2026-02-03T15:0{i}:00')
                 for i in range(len(topics))}
        result = drafts(self.root,items,[],None,lambda *_:None,dict(enumerate(topics)))
        by_name = {g['folder']:g['ids'] for g in result}
        self.assertEqual(by_name['2026/2026_02_03_Кафе_и_рестораны'],[0,1,2])
        self.assertEqual(by_name['2026/2026_02_03_Море_и_пляж'],[3,4])

    def test_subject_cache_and_undated_live_photo(self):
        from scene_model import themes, classify
        from unittest.mock import Mock
        engine = Mock()
        engine.predict.return_value = 'Животные'
        items = {1:dict(name='1.png',video=False),2:dict(name='1.mov',video=True)}
        path = self.root/'1.png'
        path.write_bytes(b'first')
        for _ in range(2):
            labels = classify(self.root,items,self.bin.catalog,lambda *_:None,engine)
        self.assertEqual(engine.predict.call_count,1)
        self.assertEqual(themes(items,labels),[dict(folder='Животные',ids=[1,2])])
        self.assertEqual(drafts(self.root,items,[],None,lambda *_:None,labels)[0]['folder'],'Без_даты/Животные')
        path.write_bytes(b'second')
        classify(self.root,items,self.bin.catalog,lambda *_:None,engine)
        self.assertEqual(engine.predict.call_count,2)
