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
