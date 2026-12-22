from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from PIL import Image
from passport import scan, preview


class GalleryTest(TestCase):
    def test_archive(self):
        with TemporaryDirectory() as tmp, sqlite3.connect(':memory:') as db:
            root = Path(tmp).resolve()
            album = root/'Архив'
            album.mkdir()
            photo = album/'1.jpg'
            exif = Image.Exif()
            exif[36867] = '2020:12:01 11:00:00'
            Image.new('RGB', (100, 100)).save(photo, exif=exif)
            (album/'clip.MOV').touch()
            (album/'broken.jpg').write_bytes(b'bad')
            (album/'ignore.txt').touch()
            before = {p: p.read_bytes() for p in album.iterdir()}
            items = scan(root, db)
            self.assertEqual(len(items), 3)
            self.assertEqual(sum(x['video'] for x in items.values()), 1)
            first = next(iter(items.values()))
            self.assertEqual(first['date'], '2020-12-01T11:00:00')
            self.assertTrue(preview(root, first['name'], 50))
            db.execute('UPDATE media SET fav=1 WHERE id=?', (first['id'],))
            self.assertTrue(scan(root, db)[first['id']]['fav'])
            self.assertEqual(before, {p: p.read_bytes() for p in album.iterdir()})
            photo.unlink()
            self.assertEqual(len(scan(root, db)), 2)

    def test_local_gallery(self):
        from threading import Thread
        from urllib.request import urlopen, Request
        from urllib.error import HTTPError
        import json
        from passport import server

        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()/'photos'
            root.mkdir()
            catalog = Path(tmp)/'test.db'
            Image.new('RGB', (120, 50)).save(root/'1.png')
            db = sqlite3.connect(catalog)
            with server(root, catalog, scan(root, db)) as http:
                Thread(target=http.serve_forever, daemon=True).start()
                try:
                    self.assertIn(b'Photo Passport', urlopen(http.url).read())
                    row = json.load(urlopen(http.url+'items'))[0]
                    self.assertTrue(urlopen(http.url+'thumb/1').read().startswith(b'\xff\xd8'))
                    self.assertIsNone(row['date'])
                    request = Request(http.url+'favorite/1', method='POST')
                    with self.assertRaises(HTTPError) as error:
                        urlopen(request)
                    self.assertEqual(error.exception.code, 403)
                    request.add_header('Origin', 'http://'+http.host)
                    self.assertTrue(json.load(urlopen(request)))
                    self.assertTrue(scan(root, db)[1]['fav'])
                finally:
                    http.shutdown()
                    db.close()
