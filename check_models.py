"""Exercise actual offline encoders on generated samples, never on personal photos."""
from PIL import Image
from local_models import Models

models = Models()
images = [models.image(Image.new('RGB',(256,256),color))[0] for color in ('red','blue')]
scores = [[float(v @ models.text(q)) for v in images] for q in ('красный цвет','синий цвет')]
print('Color retrieval:',scores)
assert scores[0][0] > scores[0][1] and scores[1][1] > scores[1][0]
