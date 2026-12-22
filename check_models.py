"""Exercise actual offline encoders on generated samples, never on personal photos."""
from PIL import Image
from local_models import Models

models = Models()
images = [models.image(Image.new('RGB',(256,256),color))[0] for color in ('red','blue')]
scores = [[float(v @ models.text(q)) for v in images] for q in ('красный цвет','синий цвет')]
print('Color retrieval:',scores)
assert scores[0][0] > scores[0][1] and scores[1][1] > scores[1][0]

# Public test images bundled with scikit-image, no access to a user library.
from skimage import data
import numpy as np
from smart import rank_text

coffee, cat, portrait = [models.image(Image.fromarray(im)) for im in
                        (data.coffee(),data.chelsea(),data.astronaut())]
for i,query in enumerate(('чашка кофе','кошка','человек в скафандре')):
    samples = [coffee,cat,portrait]
    scores = rank_text(query, models.text(query), enumerate(x[0] for x in samples),
                       {n for n,x in enumerate(samples) if x[1]})
    print(query,scores)
    assert max(scores,key=scores.get)==i
assert portrait[1]
second = models.image(Image.fromarray(data.astronaut()).resize((448,448)))[1]
assert second and max(float(a @ b) for _,a in portrait[1] for _,b in second) >= .48
