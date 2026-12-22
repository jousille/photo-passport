from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from urllib.error import HTTPError
from urllib.request import Request,urlopen

from passport import scan,server
from clips import byte_range,load_projects


class Videos(TestCase):
    def test_ranges(self):
        self.assertEqual(byte_range('bytes=-5',12),(7,12))
        self.assertEqual(byte_range('bytes=4-',12),(4,12))
        self.assertEqual(byte_range('bytes=2-4',12),(2,5))
        for value in ['bytes=1-0','bytes=12-','bytes=-0','bytes=-']:
            with self.assertRaises(ValueError):
                byte_range(value,12)

    def test_clips_and_notes(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            db=root/'test.db'
            clip=root/'ролик.MOV'
            clip.write_bytes(b'0123456789')
            with closing(sqlite3.connect(db)) as conn:
                items=scan(root,conn)
            with server(root,db,items) as http:
                Thread(target=http.serve_forever,daemon=True).start()
                try:
                    with urlopen(Request(http.url+'clip/1',headers={'Range':'bytes=2-4'})) as r:
                        self.assertEqual(r.status,206)
                        self.assertEqual(r.read(),b'234')
                        self.assertEqual(r.headers['Content-Range'],'bytes 2-4/10')
                    req=Request(http.url+'content/1',data=json.dumps({'project':'INAMORA','note':'0:02'}).encode())
                    with self.assertRaises(HTTPError):
                        urlopen(req)
                    req.add_header('Origin','http://'+http.host)
                    with urlopen(req) as r:
                        self.assertEqual(r.status,200)
                finally:
                    http.shutdown()
            reopened={1:{}}
            load_projects(db,reopened)
            self.assertEqual(reopened[1]['content']['note'],'0:02')
            self.assertEqual(clip.read_bytes(),b'0123456789')
