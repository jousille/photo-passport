import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from passport import MEDIA
from transfer import Transfer, digest, checked_copy


class TransferTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.src, self.dst = root/'Входящие', root/'Архив'
        self.src.mkdir()
        self.dst.mkdir()
        self.job = Transfer(self.src, MEDIA, lambda: self.dst)

    def wait(self, action, phase):
        state = self.job.action(action, self.job.state.get('token'))
        for _ in range(500):
            if state['phase'] not in ('planning', 'copying'):
                break
            time.sleep(.01)
            state = self.job.action()
        self.assertEqual(state['phase'], phase, state)
        return state

    def test_verified_and_repeat(self):
        (self.src/'1.jpg').write_bytes(b'one')
        (self.src/'2.png').write_bytes(b'one')
        (self.src/'3.mov').write_bytes(b'two')
        (self.dst/'other.mov').write_bytes(b'two')
        plan = self.wait('choose','ready')
        self.assertEqual((plan['required'], plan['duplicates']), (3,2))
        self.assertEqual(len(list(self.dst.iterdir())),1)
        with self.assertRaises(ValueError):
            self.job.action('copy','wrong')
        self.assertEqual(self.wait('copy','done')['copied'],1)
        self.assertEqual(self.wait('choose','blocked')['duplicates'],3)
        self.assertEqual(len(list(self.src.iterdir())),3)

    def test_group_collision(self):
        for folder in (self.src,self.dst):
            (folder/'Лето').mkdir()
        (self.dst/'Лето'/'A.heic').write_bytes(b'old')
        for ext in ('heic','mov','AAE'):
            (self.src/'Лето'/('A.'+ext)).write_bytes(ext.encode())
        self.wait('choose','ready')
        self.wait('copy','done')
        self.assertEqual((self.dst/'Лето'/'A.heic').read_bytes(),b'old')
        for ext in ('heic','mov','AAE'):
            self.assertEqual((self.dst/'Лето'/('A (1).'+ext)).read_bytes(),ext.encode())
        self.assertEqual(self.wait('choose','blocked')['duplicates'],3)

    def test_existing_target_appears(self):
        (self.src/'a.jpg').write_bytes(b'new')
        self.wait('choose','ready')
        (self.dst/'a.jpg').write_bytes(b'old')
        self.wait('copy','error')
        self.assertEqual((self.dst/'a.jpg').read_bytes(),b'old')

    def test_source_changed(self):
        (self.src/'a.jpg').write_bytes(b'new')
        self.wait('choose','ready')
        (self.src/'a.jpg').write_bytes(b'bad')
        self.wait('copy','error')
        self.assertFalse(list(self.dst.iterdir()))

    def test_no_space(self):
        (self.src/'a.jpg').write_bytes(b'new')
        with patch('transfer.shutil.disk_usage', return_value=SimpleNamespace(free=1)):
            self.wait('choose','blocked')
        self.assertFalse(list(self.dst.iterdir()))

    def test_bad_readback(self):
        src = self.src/'a.jpg'
        src.write_bytes(b'new')
        with patch('transfer.digest',side_effect=[digest(src),b'wrong']):
            with self.assertRaises(ValueError):
                checked_copy(src,self.dst/'a.jpg',digest(src))
        self.assertFalse(list(self.dst.iterdir()))

    def test_nested(self):
        self.dst = self.src/'nested'
        self.dst.mkdir()
        self.wait('choose','error')

    def test_detached(self):
        (self.src/'a.jpg').write_bytes(b'new')
        self.wait('choose','ready')
        self.dst.rename(self.dst.with_name('other'))
        self.dst.mkdir()
        self.wait('copy','error')
        self.assertFalse(list(self.dst.iterdir()))
