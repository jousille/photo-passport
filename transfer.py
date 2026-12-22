"""Plan first, then copy into exclusive new files. No source removal."""
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys
import threading
import unicodedata

from sorting import layout, proposals, safe_name


def choose_folder():
    # Tk needs its own main thread, particularly on macOS.
    code = """import tkinter as tk, sys
from tkinter.filedialog import askdirectory
w=tk.Tk()
w.withdraw()
path=askdirectory(title='Photo Passport · Куда скопировать архив?', mustexist=True)
w.destroy()
sys.stdout.buffer.write(path.encode('utf8'))"""
    return subprocess.check_output([sys.executable, '-c', code]).decode('utf8')


def identity(path):
    info = path.lstat()
    return info.st_dev, info.st_ino


def check_folder(path, expected):
    if path.resolve(strict=True) != path or identity(path) != expected:
        raise RuntimeError(f'Папка или диск изменились: {path}')


def normalized(path):
    return unicodedata.normalize('NFC', str(path)).casefold()


def digest(path, output=None):
    h = hashlib.sha256()
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f'Ожидался обычный файл: {path}')
    with path.open('rb') as source:
        while block := source.read(1024 * 1024):
            h.update(block)
            if output is not None:
                output.write(block)
    return h.digest()


def checked_copy(source, target, expected):
    # 'xb' refuses an existing file, even if it appeared after planning.
    with target.open('xb') as out:
        created = os.fstat(out.fileno())
        try:
            if digest(source, out) != expected:
                raise ValueError(f'Исходный файл изменился: {source}')
            out.flush()
            os.fsync(out.fileno())
        except Exception:
            out.close()
            discard_partial(target, created)
            raise
    try:
        if digest(target) != expected:
            raise ValueError(f'Копия не прошла проверку: {target}')
    except Exception:
        discard_partial(target, created)
        raise


def discard_partial(path, created):
    if created.st_ino and os.path.samestat(path.lstat(), created):
        path.unlink()


def groups(root, extensions):
    def fail(error):
        raise error

    for directory, dirs, files in os.walk(root, onerror=fail):
        base = Path(directory)
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and
                         not (base/d).is_symlink() and not (base/d).is_junction())
        by_stem = defaultdict(list)
        for name in sorted(files):
            path = base/name
            if (not name.startswith('.') and path.suffix.lower() in extensions
                    and stat.S_ISREG(path.lstat().st_mode)):
                by_stem[path.stem].append(path)
        yield from by_stem.values()


@dataclass
class Entry:
    source: Path
    target: Path
    checksum: bytes
    duplicate: bool


def plan(root, dest, extensions, progress, occupied=None):
    if root.is_relative_to(dest) or dest.is_relative_to(root) or root.samefile(dest):
        raise ValueError('Выберите две отдельные папки без вложения друг в друга.')
    extensions = extensions | {'.aae'}
    known, reserved, entries = {}, set(), []
    total = 0
    for base in (dest, root):
        count = 0
        for batch in groups(base, extensions):
            data = []
            for path in batch:
                count += 1
                progress(message=('Проверяем архив' if base == dest else 'Читаем источник')
                         + f' · {count} · {path.name}')
                if path.resolve(strict=True) != path:
                    raise ValueError(f'Изменился путь: {path}')
                data.append((path, digest(path)))
            # A photo, motion clip and sidecar must stay together.
            signature = tuple(sorted((p.suffix.lower() if len(data)>1 else '', h)
                                     for p,h in data))
            if base == dest:
                known[signature] = data
                reserved.add(normalized(batch[0].with_suffix('')))
                if occupied is not None:
                    occupied.add(normalized(batch[0].with_suffix('')))
                continue
            if signature in known:
                matches = list(known[signature])
                for path, h in data:
                    match = next(pair for pair in matches if pair[1] == h and
                                 (len(data)==1 or pair[0].suffix.lower()==path.suffix.lower()))
                    matches.remove(match)
                    entries.append(Entry(path, match[0], h, True))
                continue
            stem = dest/batch[0].relative_to(root).with_suffix('')
            n = 0
            while True:
                candidate = stem if not n else stem.with_name(f'{stem.name} ({n})')
                targets = [candidate.with_name(candidate.name+p.suffix) for p in batch]
                if (normalized(candidate) not in reserved and
                        not any(os.path.lexists(t) for t in targets)):
                    break
                n += 1
            reserved.add(normalized(candidate))
            known[signature] = []
            for (path, h), target in zip(data, targets):
                total += path.stat().st_size
                entries.append(Entry(path, target, h, False))
                known[signature].append((target, h))
    return entries, total


class Transfer:
    def __init__(self, root, extensions, picker=choose_folder, dates=None):
        self.dates = dates or {}
        self.root, self.extensions, self.picker = root, extensions, picker
        self.lock = threading.RLock()
        self.state = dict(phase='idle', source=str(root))
        self.stop = threading.Event()

    def update(self, **values):
        with self.lock:
            self.state.update(values)

    def action(self, command='', token='', edits=None):
        with self.lock:
            phase = self.state['phase']
            if command == 'cancel' and phase in ('planning','copying'):
                self.stop.set()
            elif command == 'rename' and phase == 'ready' and token == self.state['token'] and self.state.get('sorted'):
                if not isinstance(edits, dict) or not edits or not edits.keys() <= self.preview.keys():
                    raise ValueError('Проверьте список папок')
                changes = {Path(k): Path(k).parent/safe_name(v) for k,v in edits.items()}
                self.state = dict(phase='planning', sorted=True, source=str(self.root),
                                  destination=str(self.dest), message='Пересчитываем план')
                self.stop.clear()
                self.folders = {k: changes.get(v, v) for k,v in self.folders.items()}
                threading.Thread(target=self.run, args=(self.finish_plan,)).start()
            elif command in ('choose','sort','events','themes') and phase not in ('planning','copying'):
                self.suggestions = edits if command in ('events','themes') else None
                self.by_theme = command=='themes'
                self.state = dict(phase='planning', sorted=command!='choose', source=str(self.root),
                                  message='Выберите папку в системном окне')
                self.stop.clear()
                threading.Thread(target=self.run, args=(self.prepare,)).start()
            elif command == 'copy' and phase == 'ready' and token == self.state['token']:
                self.update(phase='copying', preview={}, message='Проверяем диск', copied=0, checked=0)
                threading.Thread(target=self.run, args=(self.copy,)).start()
            elif command:
                raise ValueError('Обновите план')
            return self.state.copy()

    def run(self, task):
        try:
            task()
        except Exception as exc:
            self.update(phase='error', message=str(exc))

    def progress(self, **values):
        if self.stop.is_set():
            raise RuntimeError('Остановлено. Для продолжения повторите проверку.')
        self.update(**values)

    def prepare(self):
        selected = self.picker()
        if not selected:
            self.update(phase='idle', message='')
            return
        self.dest = Path(selected).resolve(strict=True)
        self.ids = identity(self.root), identity(self.dest)
        self.progress(destination=str(self.dest))
        self.occupied = set()
        self.entries, self.required = plan(self.root, self.dest, self.extensions, self.progress, self.occupied)
        if self.state.get('sorted'):
            self.original = self.entries
            self.folders, self.reasons = proposals(self.entries, self.root, self.dates)
            if self.suggestions:
                for entry in self.entries:
                    stem = entry.source.with_suffix('')
                    proposed = self.suggestions.get(entry.source.relative_to(self.root).as_posix())
                    if proposed and stem in self.folders:
                        self.folders[stem] = Path(safe_name(proposed)) if self.by_theme else Path(proposed)
                        self.reasons[stem] = 'Интеллектуальный разбор'
        self.finish_plan()

    def finish_plan(self):
        self.preview = {}
        if self.state.get('sorted'):
            self.entries, self.preview = layout(self.original, self.root, self.dest, self.folders,
                                                self.reasons, self.occupied)
        free = shutil.disk_usage(self.dest).free
        count = sum(not e.duplicate for e in self.entries)
        samples = [str(e.target.relative_to(self.dest)) for e in self.entries if not e.duplicate][:5]
        reason = ('Недостаточно места' if free < self.required else
                  'Все файлы уже есть в архиве' if self.entries and not count else
                  'Подходящих файлов нет' if not self.entries else '')
        self.progress(preview=self.preview, themes=self.by_theme, phase='blocked' if reason else 'ready', message=reason,
                      required=self.required, free=free, count=count, samples=samples,
                      duplicates=len(self.entries)-count, token=secrets.token_hex(16))

    def copy(self):
        if shutil.disk_usage(self.dest).free < self.required:
            raise RuntimeError('Недостаточно свободного места')
        copied = 0
        for i, entry in enumerate(self.entries):
            self.progress(message=entry.source.name)
            check_folder(self.root, self.ids[0])
            check_folder(self.dest, self.ids[1])
            src, dst = entry.source, entry.target
            if src.resolve(strict=True) != src or dst.resolve() != dst:
                raise RuntimeError(f'Изменился путь: {dst}')
            if entry.duplicate:
                if digest(src) != entry.checksum or digest(dst) != entry.checksum:
                    raise RuntimeError(f'Дубликат изменился: {src}')
            else:
                parent = self.dest
                for part in dst.parent.relative_to(self.dest).parts:
                    parent = parent/part
                    if parent.is_symlink() or parent.is_junction():
                        raise RuntimeError(f'Папка заменена ссылкой: {parent}')
                    parent.mkdir(exist_ok=True)
                checked_copy(src, dst, entry.checksum)
                copied += 1
            self.update(copied=copied, checked=i+1)
        self.update(phase='done', message='Проверка завершена. Оригиналы сохранены.')
