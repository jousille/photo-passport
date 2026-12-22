"""Draft event folders without writing to the archive."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import timedelta
from pathlib import Path
import sqlite3
import re

from sorting import basis, safe_name

SCENES = {
    'Кафе':'кофе и еда на столе в кафе или ресторане',
    'День_рождения':'день рождения, праздничный торт со свечами',
    'Новый_год':'наряженная новогодняя ёлка и подарки',
    'Море':'пляж на берегу моря',
    'Горы':'горные пейзажи',
    'Прогулка':'люди на прогулке в парке',
    'Концерт':'сцена и зрители на концерте',
    'Свадьба':'жених и невеста на свадьбе',
    '':'обычная фотография дома, портрет, предмет или экран телефона'
}


def annotations(smart, progress):
    people, scenes = defaultdict(set), {}
    if not smart or not smart.status().get('ready'):
        return people,scenes
    valid = smart.cached()
    with closing(sqlite3.connect(smart.catalog)) as db:
        for key,name in db.execute("SELECT photo,name FROM faces1 WHERE name<>''"):
            if key in valid:
                people[key].add(name)
        try:
            import numpy as np
            with smart.compute:
                prompts = np.stack([smart.engine().text(q) for q in SCENES.values()])
            for idx,(key,blob) in enumerate(db.execute('SELECT id,embedding FROM vision1')):
                if key not in valid:
                    continue
                if idx%100==0:
                    progress('Подбираем названия',idx)
                scores = prompts @ np.frombuffer(blob,'<f4')
                a,b = scores.argsort()[-2:]
                if scores[b]>.22 and scores[b]-scores[a]>.025:
                    scenes[key] = list(SCENES)[b]
        except (ImportError,RuntimeError,ValueError,OSError) as exc:
            if isinstance(exc,InterruptedError):
                raise
            scenes.clear()
    return people, scenes


NEUTRAL = {'Другое','Портреты','Семья и дети','Дом и интерьер'}
SEPARATE = {'Скриншоты','Документы'}


def semantic_batches(batch,scenes):
    # A short sequence of portraits between two café shots stays at the café.
    # A new sustained subject starts a separate event even within one hour.
    tags = [next((scenes[k] for k in ids if scenes.get(k) and scenes[k] not in NEUTRAL),None)
            for ids,_ in batch]
    runs = []
    for i,tag in enumerate(tags):
        if not tag:
            continue
        if not runs or tag!=runs[-1][0]:
            runs.append([tag,i,1])
        else:
            runs[-1][2]+=1
    cuts = [0]
    previous = None
    for tag,start,count in runs:
        if count<2:
            continue
        if previous and previous!=tag:
            cuts.append(start)
        previous = tag
    cuts.append(len(batch))
    return [batch[a:b] for a,b in zip(cuts,cuts[1:])]


def drafts(root, items, similar, smart, progress, predictions=None):
    people, scenes = annotations(smart,progress)
    if predictions:
        scenes.update({k:v for k,v in predictions.items() if v!='Другое'})
    related = {k:n for n,g in enumerate(similar) for k in g}
    dates = {x['name']:x.get('date') for x in items.values()}
    stems, groups, byday = defaultdict(list), defaultdict(list), defaultdict(list)
    for key,row in items.items():
        stems[Path(row['name']).with_suffix('')].append(key)
    for ids in stems.values():
        paths = [root/items[i]['name'] for i in ids]
        folder,t,_ = basis(paths,root,dates)
        topic = next((scenes[k] for k in ids if scenes.get(k)),None)
        if folder:
            if topic and (folder.name=='Без_даты' or folder.name.endswith('_Разное')):
                folder = folder/safe_name(topic) if folder.name=='Без_даты' else folder.parent/safe_name(folder.parent.name+'_'+topic)
            groups[folder.as_posix()].extend(ids)
            continue
        if topic in SEPARATE:
            groups[f'{t.year}/{t.year}_{topic}'].extend(ids)
            continue
        place = next((items[i].get('place') for i in ids if items[i].get('place')),None)
        byday[t.date()].append((t,ids,(place or {}).get('title',''),
                               set().union(*(people[i] for i in ids)),{related[i] for i in ids if i in related}))
    for day in sorted(byday,reverse=True):
        batches = []
        for t,ids,city,names,visual in sorted(byday[day]):
            if batches:
                gap = t-last
                linked = bool(names & known or visual & seen)
            if (not batches or gap>timedelta(hours=4) or
                (gap>timedelta(minutes=45) and city and previous and city!=previous and not linked)):
                batches.append([])
                known,seen,previous = set(),set(),''
            batches[-1].append((ids,city))
            last = t
            previous = city or previous
            known.update(names)
            seen.update(visual)
        batches = [part for batch in batches for part in semantic_batches(batch,scenes)]
        for batch in batches:
            ids = [i for keys,_ in batch for i in keys]
            cities = Counter(c for _,c in batch if c)
            labels = Counter(scenes[k] for k in ids if scenes.get(k))
            names = Counter(n for k in ids for n in people[k])
            parts = [day.strftime('%Y_%m_%d')]
            strong = Counter({k:n for k,n in labels.items() if k not in NEUTRAL and n>=2})
            if labels:
                parts.append((strong or labels).most_common(1)[0][0])
            if cities:
                parts.append(cities.most_common(1)[0][0])
            parts.extend(n for n,count in names.most_common(2) if count>=2)
            if len(parts)==1:
                if len(batch)==1:
                    groups[f'{day.year}/{day.year}_Разное'].extend(ids)
                    continue
                parts.append('Событие')
            title = safe_name(re.sub(r'[^\w -]','', '_'.join(parts))[:70])
            base = f'{day.year}/{title}'
            label,n = base,1
            while label in groups:
                n+=1
                label = f'{base}_{n}'
            groups[label].extend(ids)
    return [dict(folder=name,ids=keys) for name,keys in sorted(groups.items(),reverse=True)]
