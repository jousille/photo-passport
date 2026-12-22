"""Local gallery with optional verified archive copies."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import threading
import webbrowser

from PIL import Image, ImageOps
from transfer import Transfer
from editor import Editor
from clips import stream, load_projects, save_project
from cleanup import Cleanup
from smart import Smart
from places import coordinates, gazetteer, mapped_place

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

VIDEO = {'.webm', '.mov', '.mp4', '.m4v', '.avi', '.mkv'}
MEDIA = VIDEO | {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.webp', '.tif', '.tiff'}
LIMIT = threading.Semaphore(2)


def report(*args, **kwargs):
    """Do not abort a scan when a redirected Windows console lacks Cyrillic."""
    if sys.stdout is None:
        return
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        message = ' '.join(map(str, args)).encode('utf-8') + b'\n'
        sys.stdout.buffer.write(message)
        sys.stdout.buffer.flush()


def inspect(path):
    try:
        stat = path.stat()
    except OSError:
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    taken = location = None
    video = path.suffix.lower() in VIDEO
    if not video:
        try:
            with Image.open(path) as im:
                exif = im.getexif()
                if 34853 in exif:
                    try:
                        location = coordinates(exif.get_ifd(34853))
                    except Exception:
                        pass
                value = exif.get(36867) or exif.get_ifd(34665).get(36867)
                if value:
                    taken = datetime.strptime(value, '%Y:%m:%d %H:%M:%S').isoformat()
        except Exception:
            # Keep unreadable files visible, without guessing their capture date.
            pass
    return (*stamp, taken, video, location)


def scan(root, db):
    db.execute('''CREATE TABLE IF NOT EXISTS media(
        id INTEGER PRIMARY KEY, root TEXT, name TEXT, modified INTEGER,
        size INTEGER, taken TEXT, video INTEGER, fav INTEGER DEFAULT 0,
        UNIQUE(root, name))''')
    if 'place' not in {r[1] for r in db.execute('PRAGMA table_info(media)')}:
        db.execute('ALTER TABLE media ADD COLUMN place TEXT')
    old = {name: (mtime, size) for name, mtime, size in db.execute(
        'SELECT name, modified, size FROM media WHERE root=? AND place IS NOT NULL', (str(root),))}
    found, changed = set(), []

    def warn(err):
        report('Пропущено:', err)

    for folder, dirs, files in os.walk(root, onerror=warn):
        base = Path(folder)
        dirs[:] = [d for d in dirs if not d.startswith('.') and
                   not (base/d).is_symlink() and not (base/d).is_junction()]
        for file in files:
            path = base/file
            if file.startswith('.') or path.suffix.lower() not in MEDIA or path.is_symlink():
                continue
            name = str(path.relative_to(root))
            found.add(name)
            try:
                s = path.stat()
                if old.get(name) != (s.st_mtime_ns, s.st_size):
                    changed.append(path)
            except OSError as err:
                warn(err)
    report(f'Найдено: {len(found)}. Проверяем файлы: {len(changed)}', flush=True)
    with ThreadPoolExecutor(3) as workers, db:
        for i, (path, data) in enumerate(zip(changed, workers.map(inspect, changed)), 1):
            if data:
                *metadata, gps = data
                place = gazetteer().place(*gps) if gps else None
                db.execute('''INSERT INTO media(root,name,modified,size,taken,video,place)
                    VALUES (?,?,?,?,?,?,?) ON CONFLICT(root,name) DO UPDATE SET
                    modified=excluded.modified,size=excluded.size,
                    taken=excluded.taken,video=excluded.video,place=excluded.place''',
                           (str(root), str(path.relative_to(root)), *metadata, json.dumps(place)))
            if i % 500 == 0:
                report(i, '/', len(changed), flush=True)
                db.commit()
    rows = db.execute('''SELECT id,name,taken,video,fav,place,size FROM media
        WHERE root=? ORDER BY taken DESC,name''', (str(root),))
    return {key: dict(id=key, name=Path(name).as_posix(), date=date,
                      size=size,video=bool(video), fav=bool(fav),place=mapped_place(json.loads(place or 'null')))
            for key, name, date, video, fav, place, size in rows if name in found}


def preview(root, name, edge):
    path = (root/name).resolve(strict=True)
    if not path.is_relative_to(root):
        raise ValueError()
    with LIMIT, Image.open(path) as im:
        im.draft('RGB', (edge, edge))
        im.thumbnail((edge, edge))
        out = BytesIO()
        ImageOps.exif_transpose(im).convert('RGB').save(out, 'JPEG', quality=86, exif=b'')
        return out.getvalue()


def server(root, catalog, items, transfer=None, smart=None, editor=None):
    editor = editor or Editor(root,catalog,items)
    smart = smart or Smart(root, catalog, items)
    transfer = transfer or Transfer(root, MEDIA, dates={
        row['name']: row['date'] for row in items.values() if row['date']})
    load_projects(catalog,items)
    from recycle import Bin
    trash = Bin(root,catalog)
    cleanup = Cleanup(root,smart)
    prefix = '/' + secrets.token_urlsafe(32) + '/'
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, data, mime='application/json'):
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy',
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def route(self):
            if self.headers.get('Host') != self.server.host or not self.path.startswith(prefix):
                return ''
            return self.path[len(prefix):] or 'home'

        def do_HEAD(self):
            kind,_,key=self.route().partition('/')
            if kind=='clip' and key.isdecimal():
                return stream(self,root,items.get(int(key)),True)
            self.send_error(404)

        def do_GET(self):
            route = self.route()
            if route == 'home':
                page = Path(__file__).with_name('gallery.html').read_bytes()
                if getattr(sys,'frozen',False):
                    page = page.replace(b'</style>',b'#openSmart, [data-view="portraits"] {display:none}</style>',1)
                return self.reply(page,'text/html; charset=utf-8')
            if route == 'earth.svg':
                return self.reply(Path(__file__).with_name(route).read_bytes(), 'image/svg+xml')
            if route in ('clips.js','editor.js','archive.js','albums.js','memories.js','travel.js'):
                return self.reply(Path(__file__).with_name(route).read_bytes(),
                                  'text/javascript; charset=utf-8')
            if route == 'smart.js':
                return self.reply(Path(__file__).with_name('smart.js').read_bytes(),
                                  'text/javascript; charset=utf-8')
            if route == 'smart':
                return self.reply(json.dumps(smart.status()).encode())
            if route == 'cleanup.js':
                return self.reply(Path(__file__).with_name('cleanup.js').read_bytes(),
                                  'text/javascript; charset=utf-8')
            if route == 'bin':
                with lock:
                    rows = [dict(code=code,name=path.relative_to(root).as_posix())
                            for code,(_,path,_,_) in trash.entries().items()]
                return self.reply(json.dumps(rows).encode())
            if route == 'cleanup':
                return self.reply(json.dumps(cleanup.action()).encode())
            if route == 'transfer':
                return self.reply(json.dumps(transfer.action()).encode())
            if route == 'items':
                with lock:
                    data = json.dumps(list(items.values()), ensure_ascii=False).encode()
                return self.reply(data)
            kind, _, key = route.partition('/')
            if kind=='clip' and key.isdecimal():
                return stream(self,root,items.get(int(key)))
            if kind=='source' and key.isdecimal():
                try:
                    with LIMIT:
                        data = editor.source(int(key))
                except Exception:
                    return self.send_error(404)
                return self.reply(data,'image/png')
            if kind in ('thumb', 'large') and key.isdecimal() and int(key) in items:
                try:
                    data = preview(root, items[int(key)]['name'], 480 if kind == 'thumb' else 1800)
                except Exception:
                    return self.send_error(404)
                return self.reply(data, 'image/jpeg')
            self.send_error(404)

        def do_POST(self):
            kind, _, key = self.route().partition('/')
            if kind=='content' and self.headers.get('Origin')=='http://'+self.server.host:
                try:
                    length=int(self.headers.get('Content-Length',0))
                    if not 0<length<=16384:
                        raise ValueError()
                    with lock:
                        saved=save_project(catalog,items,int(key),json.loads(self.rfile.read(length)))
                    return self.reply(json.dumps(saved).encode())
                except (ValueError,KeyError):
                    return self.send_error(400)
            if kind == 'editor' and self.headers.get('Origin') == 'http://' + self.server.host:
                try:
                    length = int(self.headers.get('Content-Length',0))
                    if not 0 < length <= (128*1024*1024 if key=='write' else 2_000_000):
                        raise ValueError('Превышен размер запроса')
                    result = editor.action(key,self.rfile.read(length),self.headers)
                except Exception as exc:
                    result = dict(error=str(exc))
                return self.reply(json.dumps(result).encode())
            if kind == 'smart' and self.headers.get('Origin') == 'http://' + self.server.host:
                try:
                    length = int(self.headers.get('Content-Length',0))
                    if not 0 <= length <= 4096:
                        raise ValueError('Слишком длинный запрос')
                    payload = json.loads(self.rfile.read(length) or b'{}')
                    if not isinstance(payload,dict):
                        raise ValueError('Проверьте запрос')
                    result = smart.action(key,payload)
                except Exception as exc:
                    result = dict(error=str(exc))
                return self.reply(json.dumps(result).encode())
            if kind=='bin' and self.headers.get('Origin')=='http://'+self.server.host:
                try:
                    length = int(self.headers.get('Content-Length',0))
                    if not 0<length<=65536:
                        return self.send_error(400)
                    ids = json.loads(self.rfile.read(length))
                    with lock,transfer.lock,cleanup.lock:
                        if (transfer.state['phase'] in ('planning','copying') or
                                cleanup.state['phase']=='running' or smart.status()['phase']=='running'):
                            raise ValueError('Дождитесь окончания анализа или копирования.')
                        if key=='remove' and (cleanup.state['phase']!='done' or
                                self.headers.get('X-Plan')!=cleanup.state['token']):
                            raise ValueError('Повторите проверку.')
                        result = trash.apply(key,ids,cleanup.state,items)
                        cleanup.state = dict(phase='idle')
                        transfer.state = dict(phase='idle',source=str(root))
                        if key=='restore':
                            with sqlite3.connect(catalog) as db:
                                fresh = scan(root,db)
                            load_projects(catalog,fresh)
                            items.clear()
                            items.update(fresh)
                        photos = {i:root[x['name']] for i,x in items.items() if not x['video']}
                        editor.photos = photos
                        with smart.lock:
                            smart.photos = photos
                            smart.valid.intersection_update(photos)
                            smart.state['total'] = len(photos)
                except Exception as exc:
                    result = dict(error=str(exc))
                return self.reply(json.dumps(result).encode())
            if kind == 'cleanup' and key in ('start', 'cancel') and self.headers.get('Origin') == 'http://' + self.server.host:
                with lock:
                    snapshot = {k: v.copy() for k,v in items.items()} if key == 'start' else None
                    result = cleanup.action(key,snapshot)
                return self.reply(json.dumps(result).encode())
            if kind == 'transfer' and self.headers.get('Origin') == 'http://' + self.server.host:
                try:
                    edits = None
                    if key == 'rename':
                        length = int(self.headers.get('Content-Length', 0))
                        if not 0 < length <= 2_000_000:
                            return self.send_error(400)
                        edits = json.loads(self.rfile.read(length))
                    with lock:
                        if key in ('events','themes'):
                            report = cleanup.action()
                            if report['phase']!='done' or report['token']!=self.headers.get('X-Plan'):
                                raise ValueError()
                            if not report[key]:
                                raise ValueError()
                            edits = {items[i]['name']:g['folder'] for g in report[key] for i in g['ids']}
                        result = transfer.action(key, self.headers.get('X-Plan'), edits)
                except ValueError:
                    return self.send_error(409)
                return self.reply(json.dumps(result).encode())
            if (self.headers.get('Origin') != 'http://' + self.server.host or
                    kind != 'favorite' or not key.isdecimal() or int(key) not in items):
                return self.send_error(403)
            with lock:
                row = items[int(key)]
                db = sqlite3.connect(catalog)
                try:
                    with db:
                        db.execute('UPDATE media SET fav=? WHERE id=?', (not row['fav'], row['id']))
                    row['fav'] = not row['fav']
                    data = json.dumps(row['fav']).encode()
                finally:
                    db.close()
            self.reply(data)

    http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    http.host = '127.0.0.1:' + str(http.server_port)
    http.url = 'http://' + http.host + prefix
    return http


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', nargs='?')
    folder = parser.parse_args().folder
    if not folder:
        import tkinter as tk
        from tkinter.filedialog import askdirectory
        window = tk.Tk()
        window.withdraw()
        folder = askdirectory(title='Photo Passport · Выберите папку с фото', mustexist=True)
        window.destroy()
        if not folder:
            return
    root = Path(folder).expanduser().resolve()
    catalog = (Path.home()/'.photo-passport'/'catalog.sqlite3').resolve()
    if not root.is_dir() or catalog.is_relative_to(root):
        raise SystemExit('Выберите отдельную папку с фотографиями вне каталога приложения.')
    catalog.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(catalog)
    try:
        items = scan(root, db)
    finally:
        db.close()
    with server(root, catalog, items) as http:
        report('Для остановки нажмите Ctrl+C\n', http.url, flush=True)
        webbrowser.open(http.url)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
