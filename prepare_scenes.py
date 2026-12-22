"""Build-time only. Ship the vision encoder and fixed text vectors."""
import os
from pathlib import Path
import shutil
import sys
import subprocess
import zipfile

os.environ.update(HF_HUB_DISABLE_XET='1',HF_HUB_DOWNLOAD_TIMEOUT='180')
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer
import numpy as np
from scene_model import session, PROMPTS, Classifier

def get(name):
    return hf_hub_download('Xenova/clip-vit-base-patch32',name,revision='d15189d7028b43f1d3e65039190477f6af591c2a')

shutil.copyfile(get('onnx/vision_model_quantized.onnx'),'scenes.onnx')
tok = Tokenizer.from_file(get('tokenizer.json'))
encoder = session(get('onnx/text_model.onnx'))
vecs = []
for phrases in PROMPTS.values():
    for phrase in phrases:
        tokens = tok.encode('a photo of '+phrase.lower())
        ids = np.array([tokens.ids],dtype=np.int64)
        args = {'input_ids':ids,'attention_mask':np.ones_like(ids)}
        vec = encoder.run(['text_embeds'],{x.name:args[x.name] for x in encoder.get_inputs()})[0][0]
        vecs.append(vec/np.linalg.norm(vec))
np.save('prompts.npy',np.stack(vecs))
del encoder
model = Classifier()
# Read only public image fixtures from the wheel, without installing scikit-image.
Path('build').mkdir(exist_ok=True)
subprocess.run([sys.executable,'-m','pip','download','--no-deps','--only-binary=:all:',
                'scikit-image==0.25.2','-d','build'],check=True)
with zipfile.ZipFile(next(Path('build').glob('scikit_image-*.whl'))) as wheel:
    for name,expected in [('coffee.png','Кафе и рестораны'),('chelsea.png','Животные')]:
        path = wheel.extract('skimage/data/'+name,'build')
        actual = model.predict(path)
        print('Semantic fixture',name,actual,flush=True)
        assert actual==expected, (name,actual)
