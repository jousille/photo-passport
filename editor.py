"""Local editor storage. Only the native folder picker defines the export root."""
from contextlib import closing
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time

from PIL import Image, ImageCms, ImageOps

from transfer import check_folder, choose_folder, identity, discard_partial


class Editor:
    def __init__(self, root, catalog, items, picker=choose_folder):
        self.root, self.catalog, self.picker = root, catalog, picker
        self.photos = {key: root/row['name'] for key,row in items.items() if not row['video']}
        self.lock = threading.Lock()
        self.sessions = {}
        with closing(sqlite3.connect(catalog)) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS edits1(
                photo INTEGER, label TEXT, settings TEXT, PRIMARY KEY(photo,label))''')

    def source(self, key):
        path = self.photos[key]
        if path.resolve(strict=True) != path or not path.is_relative_to(self.root):
            raise ValueError('Путь изменился')
        with Image.open(path) as raw:
            image = ImageOps.exif_transpose(raw)
            profile = image.info.get('icc_profile')
            if profile and image.mode in ('RGB','CMYK','RGBA'):
                image = ImageCms.profileToProfile(image, BytesIO(profile),
                                                  ImageCms.createProfile('sRGB'),
                                                  outputMode='RGBA' if image.mode=='RGBA' else 'RGB')
            if image.mode not in ('RGB','RGBA'):
                image = image.convert('RGBA')
            image.info.clear()
            stream = BytesIO()
            image.save(stream,'PNG',compress_level=1)
            return stream.getvalue()

    def settings(self, action, data):
        key = data['id']
        if type(key) is not int or (key != -1 and key not in self.photos):
            raise ValueError('Фото не найдено')
        with closing(sqlite3.connect(self.catalog)) as db, db:
            if action in ('save','remove'):
                label = data['label'].strip()
                if not 1 <= len(label) <= 64:
                    raise ValueError('Укажите название до 64 символов')
                if action == 'save':
                    settings = data['settings']
                    if not isinstance(settings,dict) or not all(type(v) in (float,int,str) for v in settings.values()):
                        raise ValueError('Проверьте настройки')
                    db.execute('INSERT INTO edits1 VALUES(?,?,?) ON CONFLICT(photo,label) DO UPDATE SET settings=excluded.settings',
                               (key,label,json.dumps(settings,allow_nan=False)))
                else:
                    db.execute('DELETE FROM edits1 WHERE photo=? AND label=?',(key,label))
            return [dict(id=k,label=n,settings=json.loads(s)) for k,n,s in db.execute(
                'SELECT photo,label,settings FROM edits1 WHERE photo IN (-1,?) ORDER BY label',(key,))]

    def begin(self, ids):
        if not isinstance(ids,list) or not ids or any(type(i) is not int or i not in self.photos for i in ids):
            raise ValueError('Выберите фотографии')
        folder = self.picker()
        if not folder:
            return dict(cancelled=True)
        dest = Path(folder).resolve(strict=True)
        if not dest.is_dir() or dest.is_relative_to(self.root) or dest.samefile(self.root):
            raise ValueError('Для экспорта выберите папку вне исходного архива')
        token = secrets.token_urlsafe(24)
        with self.lock:
            now = time.monotonic()
            self.sessions = {k:v for k,v in self.sessions.items() if v[3]>now}
            self.sessions[token] = (dest,identity(dest),set(ids),now+3600)
        return dict(token=token,folder=str(dest))

    def finish(self, token):
        with self.lock:
            self.sessions.pop(token,None)
        return dict(closed=True)

    def write(self, token, key, body):
        with self.lock:
            session = self.sessions.get(token)
            if not session or key not in session[2] or session[3]<time.monotonic():
                raise ValueError('Снова выберите папку экспорта')
            dest, expected, allowed, _ = session
            allowed.remove(key)
            self.sessions[token] = (dest,expected,allowed,time.monotonic()+3600)
        with Image.open(BytesIO(body)) as image:
            if image.format != 'JPEG':
                raise ValueError('Ожидался JPEG')
            image.load()
        check_folder(dest,expected)
        base = self.photos[key].stem[:80] + '_edit'
        for number in range(1,100001):
            target = dest/(base+('' if number==1 else f'_{number}')+'.jpg')
            try:
                out = target.open('xb')
            except FileExistsError:
                continue
            created = os.fstat(out.fileno())
            try:
                with out:
                    out.write(body)
                    out.flush()
                    os.fsync(out.fileno())
                if target.read_bytes()!=body:
                    raise OSError('Ошибка проверки записи')
            except Exception:
                discard_partial(target,created)
                raise
            return dict(name=target.name)
        raise ValueError('Слишком много совпадающих имён')

    def action(self,command,body,headers):
        if command=='write':
            return self.write(headers.get('X-Export'),int(headers['X-Photo']),body)
        data=json.loads(body)
        if command=='begin':
            return self.begin(data['ids'])
        if command=='finish':
            return self.finish(data['token'])
        if command in ('load','save','remove'):
            return self.settings(command,data)
        raise ValueError('Неизвестная операция')
