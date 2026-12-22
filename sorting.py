"""Propose a sorted copy, keeping original paths and bytes untouched."""
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
import os
import re
import unicodedata


DATE = re.compile(r'^((?:19|20)\d\d)(?:_(\d\d)(?:_(\d\d)(?:-(?:(\d\d)_)?(\d\d))?)?)?(?:_(.+))?$')
STAMP = re.compile(r'(?<!\d)((?:19|20)\d\d)[_-]?(\d\d)[_-]?(\d\d)(?!\d)')


def folder_info(label):
    match = DATE.fullmatch(label)
    if not match:
        return None
    year, month, day, last_month, last_day, title = match.groups()
    try:
        start = datetime(int(year), int(month or 1), int(day or 1))
        end = start
        if last_day:
            m = int(last_month or month)
            end = datetime(start.year + (m < start.month), m, int(last_day))
            if end < start:
                return None
    except ValueError:
        return None
    return year, title, start if day else None, end if day else None


def safe_name(value):
    if not isinstance(value, str):
        raise ValueError('Проверьте имя папки')
    value = re.sub(r'\s+', '_', value.strip())
    if (not value or value.startswith('.') or value.endswith('.') or
            re.search(r'[<>:"/\\|?*\x00-\x1f]', value) or
            re.match(r'(?i)^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)', value)
            or len(value.encode('utf8')) > 240):
        raise ValueError('Недопустимое имя папки')
    return value


def basis(paths, root, dates):
    path = paths[0]
    labels = (root.name, *path.relative_to(root).parent.parts)
    fallback = None
    for label in reversed(labels):
        info = folder_info(label)
        if info:
            year, title, start, _ = info
            if title:
                return Path(year)/label, None, 'Название папки'
            if fallback is None:
                fallback = year, start
    for p in paths:
        stamp = dates.get(p.relative_to(root).as_posix())
        if stamp:
            return None, datetime.fromisoformat(stamp), 'EXIF'
    match = STAMP.search(path.stem)
    if match:
        try:
            return None, datetime(*map(int, match.groups())), 'Имя файла'
        except ValueError:
            pass
    if fallback:
        year, start = fallback
        if start:
            return None, start, 'Дата папки'
        return Path(year)/(year+'_Разное'), None, 'Год папки'
    return Path('Без_даты'), None, 'Нет даты'


def proposals(entries, root, dates):
    batches = defaultdict(list)
    for entry in entries:
        if not entry.duplicate:
            batches[entry.source.with_suffix('')].append(entry.source)
    result, days, reasons = {}, defaultdict(list), {}
    for stem, paths in batches.items():
        folder, stamp, why = basis(paths, root, dates)
        reasons[stem] = why
        if folder:
            result[stem] = folder
        else:
            days[stamp.date()].append((stamp, stem))
    for day, rows in days.items():
        clusters = []
        for stamp, stem in sorted(rows):
            if not clusters or stamp - clusters[-1][-1][0] > timedelta(hours=4):
                clusters.append([])
            clusters[-1].append((stamp, stem))
        number = 0
        for cluster in clusters:
            year = str(day.year)
            label = year+'_Разное'
            if len(cluster) >= 2:
                number += 1
                label = day.strftime('%Y_%m_%d_Событие') + (f'_{number}' if number > 1 else '')
            for _, stem in cluster:
                result[stem] = Path(year)/label
    return result, reasons


def layout(entries, root, dest, folders, reasons, reserved):
    """Rebuild paths from the original plan so edits never change source files."""
    used = set(reserved)
    stems, moved, rows = {}, {}, {}
    output = []
    for entry in entries:
        if entry.duplicate:
            output.append(replace(entry, target=moved.get(entry.target, entry.target)))
            continue
        src = entry.source
        key = src.with_suffix('')
        folder = folders[key]
        if key not in stems:
            parent = dest/folder
            if parent.resolve() != parent or (parent.exists() and not parent.is_dir()):
                raise ValueError(f'Проверьте папку назначения: {folder}')
            number = 0
            while True:
                candidate = parent/(src.stem + (f' ({number})' if number else ''))
                norm = unicodedata.normalize('NFC', str(candidate)).casefold()
                if norm not in used:
                    break
                number += 1
            used.add(norm)
            stems[key] = candidate
        target = stems[key].with_name(stems[key].name + src.suffix)
        if os.path.lexists(target):
            raise ValueError(f'Путь уже занят: {target}')
        moved[entry.target] = target
        output.append(replace(entry, target=target))
        label = folder.as_posix()
        rows.setdefault(label, []).append([src.relative_to(root).as_posix(), target.name, reasons[key]])
    return output, dict(sorted(rows.items()))
