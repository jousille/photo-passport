from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from unittest import TestCase

from passport import MEDIA
from sorting import folder_info
from transfer import Transfer


class SortingTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()/'incoming'
        self.dest = self.root.parent/'backup'
        self.root.mkdir()
        self.dest.mkdir()
        self.job = Transfer(self.root, MEDIA, lambda: self.dest)

    def add(self, name, date=None, data=None):
        source = self.root/name
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(data or name.encode())
        if date:
            self.job.dates[name] = date

    def wait(self, cmd, phase='ready', edits=None):
        state = self.job.action(cmd, self.job.state.get('token'), edits)
        for _ in range(500):
            if state['phase'] not in ('planning','copying'):
                break
            sleep(.01)
            state = self.job.action()
        self.assertEqual(state['phase'], phase, state)
        return state

    def test_original_names(self):
        labels = ['2021_07_Фотосессия','2021_Турция','2024_06_01-03_Поездка',
                  '2024_06_25-07_01_Отпуск','2024_12_27-01_02_Каникулы']
        for folder in labels:
            self.add(folder+'/cam/a.jpg','2020-01-02T15:00:00')
        self.assertEqual(set(self.wait('sort')['preview']),{x[:4]+'/'+x for x in labels})
        self.assertFalse(list(self.dest.iterdir()))
        self.assertIsNone(folder_info('2025_02_29_Ошибка'))

    def test_group_by_time_and_rename(self):
        for i,hour in enumerate([9,10,17,20]):
            self.add(str(i)+'.heic',f'2024-01-02T{hour:02d}:00:00')
        self.add('0.mov')
        self.add('0.aae')
        self.add('unknown.png')
        self.add('2023/other.mp4')
        self.add('solo.jpg','2025-02-01T11:11:11')
        first = self.wait('sort')
        name='2024/2024_01_02_Событие'
        self.assertEqual(len(first['preview'][name]),4)
        self.assertEqual(len(first['preview'][name+'_2']),2)
        for expected in ['Без_даты','2023/2023_Разное','2025/2025_Разное']:
            self.assertIn(expected,first['preview'])
        for invalid in ['..','C:bad','bad/name','bad\\file','CON','']:
            with self.assertRaises(ValueError):
                self.job.action('rename',first['token'],{name:invalid})
        second = self.wait('rename',edits={name:'2024_01_02_Семейный завтрак'})
        label = '2024/2024_01_02_Семейный_завтрак'
        self.assertIn(label,second['preview'])
        with self.assertRaises(ValueError):
            self.job.action('copy',first['token'])
        self.assertFalse(list(self.dest.iterdir()))
        self.wait('copy','done')
        for ext in ('heic','mov','aae'):
            self.assertTrue((self.dest/label/('0.'+ext)).is_file())
        self.assertEqual(self.wait('sort','blocked')['duplicates'],9)

    def test_collision_and_internal_duplicate(self):
        self.add('A/20241201.jpg')
        self.add('B/20241201.jpg')
        self.add('C/20241201.jpg',data=b'A/20241201.jpg')
        label='2024/2024_12_01_Событие'
        existing=self.dest/label/'20241201.jpg'
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b'original')
        plan=self.wait('sort')
        self.assertEqual(plan['duplicates'],1)
        self.assertEqual([row[1] for row in plan['preview'][label]],
                         ['20241201 (1).jpg','20241201 (2).jpg'])
        self.wait('copy','done')
        self.assertEqual(existing.read_bytes(),b'original')
