"""Stream local videos by catalog ID and keep project notes separate from media."""
from contextlib import closing
import json
import re
import sqlite3

TYPES = {'.webm':'video/webm','.mov':'video/quicktime','.mp4':'video/mp4','.m4v':'video/mp4',
         '.mkv':'video/x-matroska','.avi':'video/x-msvideo'}


def byte_range(value, size):
    if not value:
        return 0,size
    match=re.fullmatch(r'bytes=(\d*)-(\d*)',value.strip())
    if not match or not any(match.groups()):
        raise ValueError()
    a,b=match.groups()
    start=int(a) if a else max(0,size-int(b))
    end=min(int(b)+1,size) if a and b else size
    if not 0<=start<end:
        raise ValueError()
    return start,end


def stream(handler, root, row, head=False):
    if not row or not row['video']:
        return handler.send_error(404)
    path=root/row['name']
    try:
        if path.resolve(strict=True)!=path or not path.is_relative_to(root) or not path.is_file():
            return handler.send_error(404)
        source=path.open('rb')
    except (RuntimeError,OSError):
        return handler.send_error(404)
    with source:
        size=source.seek(0,2)
        requested=handler.headers.get('Range')
        try:
            start,end=byte_range(requested,size)
        except ValueError:
            handler.send_response(416)
            handler.send_header('Content-Range',f'bytes */{size}')
            handler.end_headers()
            return
        handler.send_response(206 if requested else 200)
        handler.send_header('Content-Type',TYPES[path.suffix.lower()])
        handler.send_header('X-Content-Type-Options','nosniff')
        handler.send_header('Cache-Control','no-store')
        handler.send_header('Accept-Ranges','bytes')
        handler.send_header('Content-Length',str(end-start))
        if requested:
            handler.send_header('Content-Range',f'bytes {start}-{end-1}/{size}')
        handler.end_headers()
        if not head:
            source.seek(start)
            try:
                while start<end:
                    block=source.read(min(256*1024,end-start))
                    if not block:
                        break
                    handler.wfile.write(block)
                    start+=len(block)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
                pass


def load_projects(catalog,items):
    with closing(sqlite3.connect(catalog)) as db:
        db.execute('CREATE TABLE IF NOT EXISTS projects1(photo INTEGER PRIMARY KEY,data TEXT)')
        for key,data in db.execute('SELECT photo,data FROM projects1'):
            if key in items:
                items[key]['content']=json.loads(data)


def save_project(catalog,items,key,data):
    if key not in items or not isinstance(data,dict):
        raise ValueError()
    clean={}
    for field,limit in [('project',80),('stage',40),('kind',40),('note',1000)]:
        value=data.get(field,'')
        if not isinstance(value,str) or len(value)>limit:
            raise ValueError()
        clean[field]=value.strip()
    with closing(sqlite3.connect(catalog)) as db,db:
        db.execute('INSERT OR REPLACE INTO projects1 VALUES (?,?)',(key,json.dumps(clean)))
    items[key]['content']=clean
    return clean
