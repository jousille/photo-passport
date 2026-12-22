"""Read-only duplicate and image-quality review for a catalog snapshot."""
from collections import Counter, defaultdict, deque
import hashlib
from pathlib import Path
import stat
import threading

from PIL import Image, ImageFilter, ImageOps, ImageStat


def fingerprint(path):
    with Image.open(path) as original:
        pixels = original.width * original.height
        original.draft('RGB', (512, 512))
        original.thumbnail((384, 384))
        img = ImageOps.exif_transpose(original).convert('RGB')
    grey = img.convert('L')
    tone = ImageStat.Stat(grey)
    light = tone.mean[0]
    flags = []
    if light < 38:
        flags.append('Очень тёмный кадр')
    if light > 222:
        flags.append('Очень светлый кадр')
    sharp = 0
    if min(img.size) >= 64:
        edges = grey.filter(ImageFilter.Kernel((3,3), (0,1,0,1,-4,1,0,1,0), scale=1, offset=128))
        sharp = ImageStat.Stat(edges.crop((1,1,img.width-1,img.height-1))).stddev[0]
        if sharp < 3 and tone.stddev[0] > 12:
            flags.append('Возможна нерезкость')
    info = dict(pixels=pixels, flags=flags, sharp=round(sharp,1))
    if tone.stddev[0] < 9 or min(img.size) < 32:
        return info, None
    small = grey.resize((9,8), Image.Resampling.LANCZOS).tobytes()
    bits = 0
    for y in range(8):
        for x in range(8):
            pos = y*9+x
            bits = bits*2 + (small[pos] > small[pos+1])
    colors = img.resize((8,8), Image.Resampling.BILINEAR).tobytes()
    return info, (bits, colors, img.width/img.height)


class Similar:
    """Bound candidate counts, and compare with the group leader to avoid chains."""
    def __init__(self):
        self.bands = defaultdict(lambda: deque(maxlen=64))
        self.keys = {}
        self.groups = {}

    def add(self, key, features):
        bits, colors, ratio = features
        bands = [(i, (bits >> i) & 65535) for i in range(0,64,16)]
        seen = set()
        for band in bands:
            for other in reversed(self.bands[band]):
                if other in seen:
                    continue
                seen.add(other)
                h, palette, aspect = self.keys[other]
                if (h ^ bits).bit_count() > 7 or abs(ratio/aspect-1) > .06:
                    continue
                if sum(abs(a-b) for a,b in zip(colors,palette)) <= 16*len(colors):
                    self.groups[other].append(key)
                    return
        self.keys[key] = features
        self.groups[key] = [key]
        for band in bands:
            self.bands[band].append(key)


def stamp(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_nlink


def audit(root, items, progress):
    sizes = Counter()
    paths, files, errors = {}, {}, []
    twins = defaultdict(list)
    similar = Similar()
    bad = []
    siblings = Counter(Path(row['name']).with_suffix('') for row in items.values())
    for key,row in items.items():
        progress('Проверяем размеры', len(paths)+len(errors))
        path = root/row['name']
        try:
            s = path.lstat()
            if not stat.S_ISREG(s.st_mode) or path.resolve(strict=True) != path or not path.is_relative_to(root):
                raise ValueError()
            if not s.st_size:
                raise ValueError()
        except (ValueError,OSError,RuntimeError):
            errors.append(key)
            continue
        paths[key] = (path,s)
        sizes[s.st_size] += 1
    seen = set()
    unreadable = set()
    for i,(key,(path,s)) in enumerate(paths.items()):
        progress('Сравниваем файлы', i)
        media = items[key]
        info = dict(size=s.st_size,flags=[])
        checksum = None
        try:
            if sizes[s.st_size] > 1:
                h = hashlib.sha256()
                with path.open('rb') as stream:
                    while chunk := stream.read(1024*1024):
                        progress('Сравниваем файлы', i)
                        h.update(chunk)
                checksum = h.digest()
            check_visual = not media['video'] and (checksum is None or checksum not in seen)
            if check_visual:
                try:
                    metrics, features = fingerprint(path)
                    info.update(metrics)
                except Exception:
                    errors.append(key)
                    unreadable.add(checksum)
                    features = None
            if stamp(path.lstat()) != stamp(s):
                raise ValueError()
            if not check_visual and not media['video'] and checksum in unreadable:
                errors.append(key)
            info['protected'] = bool(media['fav'] or media.get('content') or s.st_nlink != 1 or
                siblings[Path(media['name']).with_suffix('')] > 1 or
                any(path.with_suffix(ext).is_file() for ext in ('.aae','.AAE')))
        except (OSError,ValueError):
            if key not in errors:
                errors.append(key)
            continue
        files[key] = info
        if checksum is not None:
            twins[checksum].append(key)
            seen.add(checksum)
        if check_visual:
            if features:
                similar.add(key, features)
            if info['flags']:
                bad.append([key])
    failed = set(errors)
    exact, possible = [], 0
    for checksum,group in twins.items():
        if len(group)<2:
            continue
        group.sort(key=lambda k:(not items[k]['fav'],not files[k]['protected'],items[k]['name']))
        eligible = [k for k in group[1:] if not files[k]['protected'] and k not in failed]
        amount = len(eligible)*files[group[0]]['size']
        possible += amount
        exact.append(dict(ids=group, checksum=checksum.hex(), amount=amount, eligible=eligible))
    def rank(k):
        f = files[k]
        return (items[k]['fav'],not f['flags'],f['sharp'],f['pixels'])
    matches = [sorted(g,key=rank,reverse=True) for g in similar.groups.values() if len(g)>1]
    ids = {k for g in exact for k in g['ids']}
    ids.update(k for g in matches+bad for k in g)
    return dict(exact=sorted(exact,key=lambda g:-g['amount']), similar=matches,
                quality=bad, errors=[[k] for k in errors], possible=possible,
                meta={k:files[k] for k in ids})


class Cleanup:
    def __init__(self, root, smart=None):
        self.smart = smart
        self.root = root
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.state = dict(phase='idle')

    def action(self, command='', items=None):
        with self.lock:
            if command == 'start' and self.state['phase'] != 'running':
                self.stop.clear()
                self.state = dict(phase='running',step='Подготовка',done=0,total=len(items))
                threading.Thread(target=self.run,args=(items,),daemon=True).start()
            elif command == 'cancel' and self.state['phase']=='running':
                self.stop.set()
            return self.state.copy()

    def progress(self, step, done):
        if self.stop.is_set():
            raise InterruptedError()
        with self.lock:
            self.state.update(step=step,done=done)

    def run(self, items):
        try:
            result = audit(self.root,items,self.progress)
            from events import drafts
            import secrets
            from scene_model import MODEL, classify, themes
            labels,topics = {},[]
            if MODEL.is_file() and self.smart:
                labels = classify(self.root,items,self.smart.catalog,self.progress)
                topics = themes(items,labels)
            self.progress('Группируем события',len(items))
            events = drafts(self.root,items,result['similar'],self.smart,self.progress,labels)
            state = dict(phase='done',total=len(items),token=secrets.token_hex(16),events=events,themes=topics,labels=labels,**result)
        except InterruptedError:
            state = dict(phase='idle',step='Проверка остановлена')
        except Exception as exc:
            state = dict(phase='error',step=str(exc))
        with self.lock:
            self.state = state
