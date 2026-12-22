"""Offline CLIP classification for the packaged app."""
from pathlib import Path
from PIL import Image, ImageOps
import os

HOME = Path(__file__).resolve().parent
MODEL = HOME/'scenes.onnx'
VERSION = 'clip-b32-v1'
PROMPTS = {
    'Кафе и рестораны':['a cup of coffee on a cafe table','a croissant and breakfast pastries','people eating in a cafe or restaurant','a child eating food at a table','a restaurant interior with tables and chairs','restaurant food on a plate'],
    'День рождения':['a birthday cake with candles','children at a birthday party with balloons and presents'],
    'Новый год':['a decorated Christmas tree with lights and ornaments','a family celebrating Christmas or New Year'],
    'Свадьба':['a wedding ceremony with a bride and groom'],
    'Школа и выпускной':['children in a classroom at school','students at a graduation ceremony'],
    'Концерты и спектакли':['a concert stage with lights and performers','a theatre performance on stage'],
    'Покер':['a poker tournament table with chips and playing cards'],
    'Спорт':['a workout in a fitness gym','a person playing sports','ice skating or rollerskating'],
    'Море и пляж':['a sunny beach by the sea','ocean waves on a sandy shore'],
    'Горы':['a mountain landscape','mountains and a ski resort'],
    'Прогулки и природа':['people walking through a park','a forest with trees','a lake and a green meadow'],
    'Город':['a city street and buildings','a famous architectural landmark'],
    'Дорога и поездки':['an airplane or airport terminal','a view from inside a car on the road','a railway station or train'],
    'Животные':['a pet cat','a pet dog','a horse','wild animals'],
    'Цветы':['a bouquet of flowers','a close up of blooming flowers'],
    'Семья и дети':['a family posing together','a child playing with toys','a portrait of a young child','a baby'],
    'Портреты':['a selfie of a person','a close up portrait of a woman or man','a group portrait of friends'],
    'Одежда и образы':['a full length mirror selfie of an outfit','fashion clothing shoes and bags'],
    'Красота и уход':['makeup and beauty products','skincare cosmetics and perfume bottles'],
    'Украшения':['close up of jewelry rings bracelets or earrings'],
    'Дом и интерьер':['a living room at home','a bedroom or kitchen interior'],
    'Скриншоты':['a smartphone screenshot of a social media post','a screenshot of a chat or website','a phone screen full of text'],
    'Документы':['a printed document or paper receipt','a handwritten notebook page'],
    'Творчество':['a painting or drawing on canvas','arts and crafts supplies'],
    'Другое':['an ordinary object','an abstract background','a blurry photograph']
}


def session(path):
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = min(os.cpu_count() or 1,4)
    opts.inter_op_num_threads = 1
    return ort.InferenceSession(str(path),sess_options=opts,providers=['CPUExecutionProvider'])


class Classifier:
    def __init__(self):
        import numpy as np
        self.model = session(MODEL)
        self.labels = [label for label,phrases in PROMPTS.items() for _ in phrases]
        self.text = np.load(HOME/'prompts.npy',allow_pickle=False)
        assert self.text.shape==(len(self.labels),512)

    def predict(self, path):
        import numpy as np
        with Image.open(path) as src:
            src.draft('RGB',(448,448))
            im = ImageOps.fit(ImageOps.exif_transpose(src).convert('RGB'),(224,224),method=Image.Resampling.BICUBIC)
        arr = np.asarray(im,dtype=np.float32)/255
        arr = (arr-[.48145466,.4578275,.40821073])/[.26862954,.26130258,.27577711]
        feed = {self.model.get_inputs()[0].name:arr.transpose(2,0,1)[None].astype('float32')}
        vector = self.model.run(['image_embeds'],feed)[0][0]
        scores = self.text @ (vector/max(np.linalg.norm(vector),1e-8))
        order = scores.argsort()[::-1]
        label = self.labels[order[0]]
        best = float(scores[order[0]])
        second = next(float(scores[i]) for i in order if self.labels[i]!=label)
        if best<.19 or best-second<.004:
            return 'Другое'
        return label


def classify(root,items,catalog,progress,engine=None):
    from contextlib import closing
    import sqlite3
    import stat
    labels = {}
    with closing(sqlite3.connect(catalog,timeout=20)) as db:
        db.execute('''CREATE TABLE IF NOT EXISTS scenes1(
            media INTEGER PRIMARY KEY, revision TEXT, stamp TEXT, label TEXT)''')
        old = {key:(stamp,label) for key,stamp,label in db.execute(
            'SELECT media,stamp,label FROM scenes1 WHERE revision=?',(VERSION,))}
        for n,(key,row) in enumerate(items.items()):
            progress('Распознаём сюжеты на компьютере',n)
            if row['video']:
                continue
            path = root/row['name']
            try:
                s = path.lstat()
                if not stat.S_ISREG(s.st_mode) or path.resolve(strict=True)!=path or not path.is_relative_to(root):
                    continue
                stamp = f'{s.st_mtime_ns}/{s.st_size}'
                if key in old and old[key][0]==stamp:
                    labels[key] = old[key][1]
                    continue
                if engine is None:
                    engine = Classifier()
                label = engine.predict(path)
                after = path.lstat()
                if (s.st_mtime_ns,s.st_size)!=(after.st_mtime_ns,after.st_size):
                    continue
            except (OSError,Image.DecompressionBombError,ValueError,SyntaxError):
                if engine is None:
                    raise
                continue
            labels[key] = label
            with db:
                db.execute('INSERT OR REPLACE INTO scenes1 VALUES (?,?,?,?)',(key,VERSION,stamp,label))
    return labels


def themes(items,labels):
    from collections import defaultdict
    bundles,groups = defaultdict(list),defaultdict(list)
    for i,row in items.items():
        bundles[Path(row['name']).with_suffix('')].append(i)
    for ids in bundles.values():
        topic = next((labels[i] for i in ids if i in labels and labels[i]!='Другое'),None)
        if not topic:
            topic = 'Видео' if all(items[i]['video'] for i in ids) else 'Другое'
        groups[topic].extend(ids)
    return [dict(folder=topic,ids=ids) for topic,ids in sorted(groups.items(),
            key=lambda pair:(pair[0] in {'Видео','Другое'},-len(pair[1]),pair[0]))]
