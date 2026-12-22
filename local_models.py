"""Only the explicit setup command is allowed to retrieve model weights."""
import os
from pathlib import Path

HOME = Path.home()/'.photo-passport'/'models-v1'
CLIP = ('sentence-transformers/clip-ViT-B-32',
        'sentence-transformers/clip-ViT-B-32-multilingual-v1')
FACES = ('face_detection_yunet_2023mar.onnx', 'face_recognition_sface_2021dec.onnx')


def install():
    from huggingface_hub import hf_hub_download
    from sentence_transformers import SentenceTransformer
    HOME.mkdir(parents=True, exist_ok=True)
    for name, repo in zip(('vision','text'), CLIP):
        print('Загружаем',repo,flush=True)
        SentenceTransformer(repo, device='cpu', trust_remote_code=False).save(str(HOME/name))
    for file in FACES:
        hf_hub_download('opencv/'+file.rsplit('_',1)[0], file, local_dir=HOME)
    print('Модели сохранены', HOME)


class Models:
    def __init__(self):
        os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                          HF_HUB_DISABLE_TELEMETRY='1')
        if not (HOME/'text'/'modules.json').exists():
            raise RuntimeError('Установите requirements-ai.txt и запустите local_models.py.')
        import cv2
        from sentence_transformers import SentenceTransformer
        self.visual, self.language = [
            SentenceTransformer(str(HOME/name), device='cpu', local_files_only=True,
                                trust_remote_code=False) for name in ('vision','text')]
        self.detector = cv2.FaceDetectorYN.create(str(HOME/FACES[0]),'',(320,320),0.9)
        self.recognizer = cv2.FaceRecognizerSF.create(str(HOME/FACES[1]),'')

    def image(self, im):
        import numpy as np
        vector = self.visual.encode([im],normalize_embeddings=True,show_progress_bar=False)[0]
        frame = np.ascontiguousarray(np.asarray(im)[:,:,::-1])
        self.detector.setInputSize(im.size)
        _, regions = self.detector.detect(frame)
        faces = []
        if regions is not None:
            for region in regions:
                crop = self.recognizer.alignCrop(frame,region)
                v = self.recognizer.feature(crop).flatten()
                box = region[:4]/[im.width,im.height,im.width,im.height]
                faces.append((box.tolist(),v/max(np.linalg.norm(v),1e-8)))
        return vector, faces

    def text(self, query):
        return self.language.encode([query],normalize_embeddings=True,show_progress_bar=False)[0]


if __name__ == '__main__':
    install()
