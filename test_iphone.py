import tempfile
import threading
import unittest
from pathlib import Path
from iphone import Item, plan, copy_one, copy_set


class FakePhone:
    def listing(self, key, stop):
        return [Item('a','IMG_1.HEIC',False,5),Item('b','IMG_1.MOV',False,5)]

    def read(self, key, write):
        write(b'ab')
        write(b'cde')


class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stop = threading.Event()
        self.phone = FakePhone()

    def test_pair(self):
        files = plan(self.phone,[Item('dir','202605',True)],self.stop)
        dest = copy_set(self.phone,files,self.root,self.stop,lambda msg:None)
        for suffix in ('MOV','HEIC'):
            self.assertEqual((dest/'202605'/('IMG_1.'+suffix)).read_bytes(),b'abcde')

    def test_short_and_cancel(self):
        for stopped in (False,True):
            if stopped:
                self.stop.set()
            with self.assertRaises(OSError):
                copy_one(self.phone,Item('a','a.jpg',False,8),self.root/'a.jpg',self.stop)
            self.assertFalse(list(self.root.iterdir()))

    def test_existing(self):
        target = self.root/'a.jpg'
        target.write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            copy_one(self.phone,Item('a','a.jpg',False,5),target,self.stop)
        self.assertEqual(target.read_bytes(),b'keep')

    def test_invalid(self):
        for rows in ([Item('1','..',True)],[Item('1','abc.jpg',False),Item('2','ABC.jpg',False)]):
            with self.assertRaises(ValueError):
                plan(self.phone,rows,self.stop)

    def test_read_only_review(self):
        from io import BytesIO
        from PIL import Image
        from iphone import matches
        def picture(level):
            buf = BytesIO()
            im = Image.linear_gradient('L').point(lambda x:min(x+level,255))
            im.save(buf,format='PNG')
            return buf.getvalue()
        data = [picture(0),picture(0),picture(2)]
        self.phone.read = lambda key,write:write(data[int(key)])
        files = [(Item(str(i),f'{i}.png',False,len(b)),Path(f'{i}.png')) for i,b in enumerate(data)]
        groups, skipped = matches(self.phone,files,self.stop,lambda msg:None)
        self.assertEqual(skipped,0)
        self.assertEqual(groups,[[[Path('0.png'),Path('1.png')]],[[Path('0.png'),Path('2.png')]]])

    def test_phone_removal(self):
        import hashlib
        from iphone import remove_duplicate
        keep = Item('1','IMG_1.HEIC',False,5,'DCIM',True)
        drop = Item('2','IMG_2.HEIC',False,5,'DCIM',True)
        rows = [keep,drop]
        self.phone.listing = lambda key,stop=None:rows
        self.phone.erase = lambda key:rows.remove(next(x for x in rows if x.key==key))
        checksum = hashlib.sha256(b'abcde').digest()
        for bad in [keep,drop._replace(allowed=False),drop._replace(folder=True)]:
            with self.assertRaises(ValueError):
                remove_duplicate(self.phone,keep,bad,checksum,self.stop)
        for name in ['IMG_2.MOV','IMG_2.AAE','IMG_E2.HEIC']:
            rows.append(Item('3',name,False,5,'DCIM',True))
            with self.assertRaises(ValueError):
                remove_duplicate(self.phone,keep,drop,checksum,self.stop)
            rows.pop()
        with self.assertRaises(ValueError):
            remove_duplicate(self.phone,keep,drop,b'changed',self.stop)
        self.assertEqual(rows,[keep,drop])
        remove_duplicate(self.phone,keep,drop,checksum,self.stop)
        self.assertEqual(rows,[keep])

class DirectReviewTests(unittest.TestCase):
    def setUp(self):
        from io import BytesIO
        from PIL import Image
        from unittest.mock import Mock
        def sample(color):
            data = BytesIO()
            Image.new('RGB',(20,30),color).save(data,format='PNG',compress_level=0)
            return data.getvalue()
        self.data = sample('red')
        self.changed = sample('blue')
        self.stop = threading.Event()
        self.row = Item('1','IMG_0001.PNG',False,len(self.data),'DCIM',True)
        self.rows = [self.row]
        self.phone = Mock()
        self.phone.read.side_effect = lambda key,write:write(self.data)
        self.phone.listing.side_effect = lambda key,stop=None:list(self.rows)
        self.phone.erase.side_effect = lambda key:self.rows.remove(self.row)

    def test_preview_uses_exact_bytes_and_rechecks(self):
        from iphone import review_photo,delete_reviewed
        image,checksum = review_photo(self.phone,self.row,self.stop)
        self.assertEqual(image.getpixel((0,0)),(255,0,0))
        self.phone.erase.assert_not_called()
        delete_reviewed(self.phone,self.row,checksum,self.stop)
        self.phone.erase.assert_called_once_with('1')
        self.assertEqual(self.phone.read.call_count,2)
        self.assertEqual(self.rows,[])

    def test_wrong_file_permission_or_sidecar(self):
        from iphone import review_photo,delete_reviewed,deletion_block
        _,checksum = review_photo(self.phone,self.row,self.stop)
        self.assertTrue(deletion_block(self.row,self.rows,False))
        for row in (self.row._replace(allowed=False),self.row._replace(folder=True),
                    self.row._replace(size=0),self.row._replace(name='x.mov')):
            with self.assertRaises(ValueError):
                delete_reviewed(self.phone,row,checksum,self.stop)
        self.rows.append(Item('2','IMG_0001.MOV',False,123,'DCIM'))
        with self.assertRaises(ValueError):
            delete_reviewed(self.phone,self.row,checksum,self.stop)
        self.rows.pop()
        self.assertEqual(len(self.changed),len(self.data))
        self.data = self.changed
        with self.assertRaises(ValueError):
            delete_reviewed(self.phone,self.row,checksum,self.stop)
        self.phone.erase.assert_not_called()

    def test_stop_and_uncertain_device_response(self):
        from iphone import review_photo,delete_reviewed
        _,checksum = review_photo(self.phone,self.row,self.stop)
        self.stop.set()
        with self.assertRaises(InterruptedError):
            delete_reviewed(self.phone,self.row,checksum,self.stop)
        self.phone.erase.assert_not_called()
        self.stop.clear()
        self.phone.erase.side_effect = OSError('USB')
        with self.assertRaises(RuntimeError):
            delete_reviewed(self.phone,self.row,checksum,self.stop)
        self.phone.erase.assert_called_once_with('1')
