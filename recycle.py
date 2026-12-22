"""Local, reversible duplicate removal. All paths come from the local catalog."""
from contextlib import closing
from pathlib import Path
import os
import secrets
import sqlite3
import stat

from transfer import digest, identity
from cleanup import stamp


def checked(root, path, checksum, single=False):
    if not path.is_relative_to(root) or path.resolve(strict=True)!=path:
        raise ValueError('Путь изменился')
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or (single and before.st_nlink!=1):
        raise ValueError('Файл защищён')
    if not before.st_size or digest(path).hex()!=checksum or stamp(path.lstat())!=stamp(before):
        raise ValueError('Содержимое изменилось. Повторите проверку.')
    return stamp(before)


def relocate(source, target):
    # Exclusive reservation prevents overwriting a file restored by another process.
    with target.open('xb'):
        token = identity(target)
    try:
        os.replace(source,target)
    except OSError:
        if target.exists() and identity(target)==token:
            target.unlink()
        raise


class Bin:
    def __init__(self, root, catalog):
        self.root, self.catalog = root, catalog
        self.disk = identity(root)
        with closing(sqlite3.connect(catalog)) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS removed1(
                code TEXT PRIMARY KEY, root TEXT, media INTEGER, original TEXT,
                keeper TEXT, checksum TEXT)''')

    def entries(self):
        with closing(sqlite3.connect(self.catalog)) as db:
            return {code:(key, self.root/name, self.root/keep, checksum)
                    for code,key,name,keep,checksum in db.execute(
                    'SELECT code,media,original,keeper,checksum FROM removed1 WHERE root=? ORDER BY rowid DESC',
                    (str(self.root),)) if self.location(self.root/name,code).is_file()}

    def location(self, original, code):
        return original.parent/'.photo-passport-trash'/code/original.name

    def apply(self, action, ids, report, items):
        if self.disk!=identity(self.root) or self.root.resolve(strict=True)!=self.root:
            raise ValueError('Диск изменился.')
        if not isinstance(ids,list) or not 1<=len(ids)<=500 or len(set(ids))!=len(ids):
            raise ValueError('Выберите от 1 до 500 файлов.')
        if action=='remove':
            allowed = {k:(g['ids'][0],g['checksum']) for g in report.get('exact',[]) for k in g['eligible']}
            if any(type(i)!=int or i not in allowed or i not in items for i in ids):
                raise ValueError('Повторите проверку дублей.')
        else:
            entries = self.entries()
            if action not in ('restore','purge') or any(i not in entries for i in ids):
                raise ValueError('Обновите корзину.')
        done = 0
        try:
            with closing(sqlite3.connect(self.catalog)) as db:
                for i in ids:
                    if action=='remove':
                        keeper, checksum = allowed[i]
                        row = items[i]
                        orig, keep = self.root/row['name'], self.root/items[keeper]['name']
                        if row['fav'] or row.get('content') or any(
                                p!=orig and p.stem.casefold()==orig.stem.casefold()
                                for p in orig.parent.iterdir()):
                            raise ValueError('Есть избранное, проект или связанный файл.')
                        mark = checked(self.root,orig,checksum,True)
                        checked(self.root,keep,checksum)
                        code = secrets.token_hex(16)
                        dest = self.location(orig,code)
                        folder = dest.parent.parent
                        folder.mkdir(exist_ok=True)
                        if folder.resolve(strict=True)!=folder or folder.is_symlink():
                            raise ValueError('Проверьте папку корзины.')
                        dest.parent.mkdir()
                        with db:
                            db.execute('INSERT INTO removed1 VALUES (?,?,?,?,?,?)',
                                (code,str(self.root),i,row['name'],items[keeper]['name'],checksum))
                        if stamp(orig.lstat())!=mark:
                            raise ValueError('Файл изменён')
                        relocate(orig,dest)
                        del items[i]
                    else:
                        key,orig,keep,checksum = entries[i]
                        src = self.location(orig,i)
                        mark = checked(self.root,src,checksum,True)
                        if action=='restore':
                            relocate(src,orig)
                        else:
                            checked(self.root,keep,checksum)
                            if stamp(src.lstat())!=mark:
                                raise ValueError('Файл изменён')
                            src.unlink()
                        with db:
                            db.execute('DELETE FROM removed1 WHERE code=?',(i,))
                        try:
                            src.parent.rmdir()
                            src.parent.parent.rmdir()
                        except OSError:
                            pass
                    done += 1
        except (ValueError,OSError,sqlite3.Error,KeyError) as exc:
            return dict(done=done,error=f'Операция остановлена. Обработано {done} из {len(ids)}. {exc}')
        return dict(done=done)
