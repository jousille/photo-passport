"""Local resumable image index. Names are assigned to individual reference faces."""
from contextlib import closing
import json
import re
import sqlite3
import threading
from PIL import Image, ImageOps
from local_models import Models
from portraits import albums


PERSON = re.compile(
    r'\b(?:человек|люди|людей|мужчин[аы]|женщин[аы]|девушк[аи]|реб[её]нок|дети|детей|'
    r'мальчик|девочка|парень|друзья|семья|селфи|портрет)\b',re.IGNORECASE)


def rank_text(query, text, vectors, visible_faces):
    # Boost, do not exclude: the person can be turned away or distant.
    bonus = 0.075 if PERSON.search(query) else 0
    return {key:float(vector @ text) + (bonus if key in visible_faces else 0)
            for key,vector in vectors}


class Smart:
    def __init__(self, root, catalog, items, factory=Models):
        self.root, self.catalog = root, catalog
        self.photos = {i: root/x['name'] for i,x in items.items() if not x['video']}
        self.factory = factory
        self.models = None
        self.lock = threading.Lock()
        self.compute = threading.Lock()
        self.stop = threading.Event()
        self.state = dict(phase='idle',total=len(self.photos),done=0,skipped=0)
        with closing(sqlite3.connect(catalog)) as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS vision1(
                id INTEGER PRIMARY KEY, stamp TEXT, embedding BLOB);
            CREATE TABLE IF NOT EXISTS faces1(
                face INTEGER PRIMARY KEY AUTOINCREMENT, photo INTEGER, box TEXT,
                embedding BLOB, name TEXT DEFAULT '');
            CREATE INDEX IF NOT EXISTS face_photo ON faces1(photo);
            ''')
            if 'separate' not in {r[1] for r in db.execute('PRAGMA table_info(faces1)')}:
                db.execute('ALTER TABLE faces1 ADD COLUMN separate INTEGER NOT NULL DEFAULT 0')
        self.valid = self.cached()

    def stamp(self, path):
        if path.resolve(strict=True) != path or not path.is_relative_to(self.root):
            raise ValueError('Изменился путь')
        s = path.stat()
        return f'{s.st_mtime_ns}/{s.st_size}'

    def cached(self):
        with closing(sqlite3.connect(self.catalog)) as db:
            stamps = dict(db.execute('SELECT id,stamp FROM vision1'))
        ids = set()
        for key,path in self.photos.items():
            try:
                if key in stamps and stamps[key] == self.stamp(path):
                    ids.add(key)
            except (OSError, ValueError, RuntimeError):
                pass
        return ids

    def status(self):
        with self.lock:
            return dict(self.state,ready=len(self.valid))

    def start(self):
        with self.lock:
            if self.state['phase'] != 'running':
                self.stop.clear()
                self.state.update(phase='running',done=0,skipped=0,message='Проверяем каталог')
                threading.Thread(target=self.build,daemon=True).start()
        return self.status()

    def engine(self):
        if self.models is None:
            self.models = self.factory()
        return self.models

    def build(self):
        try:
            ids = self.cached()
            with self.lock:
                self.valid = ids
                self.state.update(done=len(ids),message='Загружаем модели с диска')
            with self.compute:
                engine = self.engine()
            with closing(sqlite3.connect(self.catalog,timeout=20)) as db:
                for key,path in self.photos.items():
                    if self.stop.is_set():
                        break
                    if key in ids:
                        continue
                    try:
                        stamp = self.stamp(path)
                        with Image.open(path) as src:
                            src.draft('RGB',(960,960))
                            src.thumbnail((960,960))
                            image = ImageOps.exif_transpose(src).convert('RGB')
                    except (ValueError,OSError,RuntimeError,Image.DecompressionBombError):
                        with self.lock:
                            self.state['skipped'] += 1
                            self.state['done'] += 1
                        continue
                    with self.compute:
                        vector, faces = engine.image(image)
                    if self.stamp(path) != stamp:
                        raise ValueError('Файл изменился. Запустите проверку ещё раз.')
                    with db:
                        db.execute('INSERT OR REPLACE INTO vision1 VALUES(?,?,?)',
                                   (key,stamp,vector.astype('<f4').tobytes()))
                        db.execute('DELETE FROM faces1 WHERE photo=?',(key,))
                        db.executemany('INSERT INTO faces1(photo,box,embedding) VALUES(?,?,?)',
                                       [(key,json.dumps(box),v.astype('<f4').tobytes()) for box,v in faces])
                    with self.lock:
                        self.valid.add(key)
                        self.state['done'] += 1
                        self.state['message'] = 'Анализируем фотографии'
            with self.lock:
                self.state.update(phase='idle',message='Остановлено' if self.stop.is_set() else 'Проверка завершена')
        except Exception as exc:
            with self.lock:
                self.state.update(phase='error',message=str(exc))

    def people(self, offset=0):
        with self.lock:
            ids = self.valid.copy()
        with closing(sqlite3.connect(self.catalog)) as db:
            rows = [(face,key,box,name) for face,key,box,name in db.execute(
                'SELECT face,photo,box,name FROM faces1 ORDER BY face') if key in ids]
        return dict(names=sorted({r[3] for r in rows if r[3]}), total=len(rows),
                    faces=[dict(id=f,photo=k,box=json.loads(b),name=n)
                           for f,k,b,n in rows[offset:offset+24]])

    def albums(self):
        with self.lock:
            ids = self.valid.copy()
        with closing(sqlite3.connect(self.catalog)) as db:
            rows = [row for row in db.execute(
                'SELECT face,photo,box,embedding,name,separate FROM faces1') if row[1] in ids]
        return dict(groups=albums(rows))

    def name(self, face, label, separate=False):
        if not isinstance(label,str) or len(label)>64 or type(face) is not int:
            raise ValueError('Проверьте имя')
        with closing(sqlite3.connect(self.catalog)) as db, db:
            row = db.execute('SELECT photo FROM faces1 WHERE face=?',(face,)).fetchone()
            with self.lock:
                if not row or row[0] not in self.valid:
                    raise ValueError('Лицо недоступно')
            db.execute('UPDATE faces1 SET name=?,separate=? WHERE face=?',
                       (label.strip(),int(separate and not label.strip()),face))
        return dict(saved=True)

    def search(self, query):
        import numpy as np
        if not isinstance(query,str) or not query.strip() or len(query)>250:
            raise ValueError('Введите запрос до 250 символов')
        query = query.strip()
        with self.lock:
            ids = self.valid.copy()
        if not ids:
            raise ValueError('Сначала запустите анализ фотографий')
        scores = {}
        with closing(sqlite3.connect(self.catalog)) as db:
            refs = [(name,np.frombuffer(blob,'<f4')) for key,name,blob in db.execute(
                "SELECT photo,name,embedding FROM faces1 WHERE name<>''") if key in ids and
                (query.casefold()==name.casefold() or query.casefold().startswith(name.casefold()+' '))]
            if refs:
                selected=max(refs,key=lambda r:len(r[0]))[0].casefold()
                length=len(selected)
                examples=np.stack([v for name,v in refs if len(name)==length])
                query=query[length:].strip()
                for key,name,blob in db.execute('SELECT photo,name,embedding FROM faces1 WHERE separate=0'):
                    if key not in ids or (name and name.casefold()!=selected):
                        continue
                    score=float((examples @ np.frombuffer(blob,'<f4')).max())
                    if score>=.48:
                        scores[key]=max(score,scores.get(key,-1))
                ids.intersection_update(scores)
            if query and ids:
                with self.compute:
                    text=self.engine().text(query)
                visible = {r[0] for r in db.execute('SELECT DISTINCT photo FROM faces1')} if PERSON.search(query) else set()
                vectors = ((key,np.frombuffer(blob,'<f4')) for key,blob in
                           db.execute('SELECT id,embedding FROM vision1') if key in ids)
                scores = rank_text(query,text,vectors,visible)
        return dict(ids=sorted(scores,key=scores.get,reverse=True)[:200],person=bool(refs))

    def action(self, command, data):
        if command=='start':
            return self.start()
        if command=='stop':
            self.stop.set()
            return self.status()
        if command=='search':
            return self.search(data.get('query'))
        if command=='albums':
            return self.albums()
        if command=='separate':
            return self.name(data.get('id'),'',True)
        if command=='people':
            return self.people(max(0,int(data.get('offset',0))))
        if command=='name':
            return self.name(data.get('id'),data.get('name'))
        raise ValueError('Неизвестная команда')
