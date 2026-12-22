"""Read iPhone folders via WPD and verify local copies before opening the gallery."""
from concurrent.futures import ThreadPoolExecutor
import ctypes as c
from datetime import datetime
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import threading
from tkinter import filedialog, messagebox, ttk
import tkinter as tk
from typing import NamedTuple

from PIL import Image
from passport import MEDIA
from transfer import digest, check_folder, identity

FORMATS = MEDIA | {'.aae', '.dng'}
HELP = 'Подключите iPhone по USB, разблокируйте и подтвердите доверие компьютеру. Нажмите «Обновить».'
ROW = c.CFUNCTYPE(c.c_int, c.c_wchar_p, c.c_wchar_p, c.c_int, c.c_uint64, c.c_int)
BLOCK = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_uint32)


class Item(NamedTuple):
    key: str
    name: str
    folder: bool
    size: int = 0
    parent: str = ''
    allowed: bool = False


class Phone:
    def __init__(self):
        self.lib = c.WinDLL(str(Path(__file__).resolve().with_name('phone.dll')))
        for name, args in [('devices',[ROW]), ('startPhone',[c.c_wchar_p,c.c_int]), ('removePhoto',[c.c_wchar_p]),
                           ('children',[c.c_wchar_p,ROW]), ('readPhone',[c.c_wchar_p,BLOCK]),
                           ('finishPhone',[])]:
            fn = getattr(self.lib,name)
            fn.argtypes = args
            fn.restype = c.c_long

    @staticmethod
    def check(hr):
        if hr < 0:
            raise OSError(f'Ошибка связи с устройством (0x{hr & 0xffffffff:08X}). {HELP}')

    def close(self):
        self.lib.finishPhone()

    def listing(self, key=None, stop=None):
        rows = []
        @ROW
        def emit(uid, name, folder, size, allowed):
            if stop and stop.is_set():
                return 0
            if folder or Path(name).suffix.lower() in FORMATS:
                rows.append(Item(uid,name,bool(folder),size,key or "",bool(allowed)))
            return 1
        hr = self.lib.devices(emit) if key is None else self.lib.children(key,emit)
        self.check(hr)
        return sorted(rows,key=lambda row:(not row.folder,row.name.casefold()))

    def connect(self, device, writable=False):
        self.check(self.lib.startPhone(device,writable))

    def erase(self, key):
        if self.lib.removePhoto(key)!=0:
            raise OSError('Удаление не подтверждено. Проверьте телефон и обновите список.')

    def read(self, key, write):
        errors = []
        @BLOCK
        def receive(ptr, size):
            try:
                write(c.string_at(ptr,size))
                return 1
            except Exception as exc:
                errors.append(exc)
                return 0
        hr = self.lib.readPhone(key, receive)
        if errors:
            raise errors[0]
        self.check(hr)


def component(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name).strip(' .')
    if not name or PureWindowsPath(name).is_reserved():
        raise ValueError('Недопустимое имя файла на устройстве.')
    return name


def plan(phone, selected, stop):
    files, seen, names = [], set(), set()

    def visit(rows, parent):
        for row in rows:
            if stop.is_set():
                raise InterruptedError()
            path = parent / component(row.name)
            if row.key in seen or str(path).casefold() in names:
                raise ValueError(f'Повторяется путь или объект на телефоне – {path}')
            seen.add(row.key)
            names.add(str(path).casefold())
            if row.folder:
                visit(phone.listing(row.key,stop),path)
            else:
                files.append((row,path))
    visit(selected,Path())
    if not files:
        raise ValueError('В выбранных папках нет доступных фото и видео. '+HELP)
    return files


def copy_one(phone, row, target, stop):
    h = hashlib.sha256()
    tmp = target.with_name(target.name+'.part')
    with tmp.open('xb') as out:
        try:
            def write(data):
                if stop.is_set():
                    raise InterruptedError()
                out.write(data)
                h.update(data)
            phone.read(row.key,write)
            if not out.tell() or (row.size and out.tell()!=row.size):
                raise IOError(f'Размер копии не совпадает – {row.name}')
            out.flush()
            os.fsync(out.fileno())
            out.close()
            if digest(tmp)!=h.digest():
                raise IOError(f'Ошибка проверки копии – {row.name}')
            if stop.is_set():
                raise InterruptedError()
            if target.exists():
                raise FileExistsError(target)
            tmp.rename(target)  # Windows refuses an existing destination.
        except Exception:
            out.close()
            tmp.unlink(missing_ok=True)
            raise


def copy_set(phone, files, base, stop, progress):
    base = base.resolve(strict=True)
    if shutil.disk_usage(base).free < sum(row.size for row,_ in files):
        raise OSError('Недостаточно места на диске.')
    root = base / datetime.now().strftime('iPhone_%Y-%m-%d_%H-%M-%S')
    root.mkdir()
    token = identity(root)
    count = 0
    try:
        for row,path in files:
            if stop.is_set():
                raise InterruptedError()
            check_folder(root,token)
            target = root/path
            if not target.resolve().is_relative_to(root):
                raise ValueError('Неверный путь для копирования.')
            target.parent.mkdir(parents=True,exist_ok=True)
            progress(f'Копируем {count+1} из {len(files)} · {row.name}')
            copy_one(phone,row,target,stop)
            count += 1
    except Exception as exc:
        reason = 'Остановлено' if stop.is_set() else str(exc)
        raise RuntimeError(f'{reason}\nПроверено файлов – {count} из {len(files)}.\n{root}') from exc
    return root


def component_key(row):
    return row.parent, re.sub(r'^img_e(?=\d)', 'img_', Path(row.name).stem.casefold())


def standalone(row, peers):
    return (row.size>0 and not row.folder and row.parent and
            Path(row.name).suffix.lower() in {'.jpg','.jpeg','.heic','.heif','.png'} and
            [x for x in peers if component_key(x)==component_key(row)]==[row])


PREVIEW_LIMIT = 64*1024*1024


def review_photo(phone, row, stop):
    """Read only the selected photo into RAM, binding the preview to the USB bytes."""
    from io import BytesIO
    from PIL import ImageOps
    if row.folder or not row.parent or Path(row.name).suffix.lower() not in {
            '.jpg','.jpeg','.heic','.heif','.png'}:
        raise ValueError('Для просмотра выберите одну фотографию JPEG, HEIC, HEIF или PNG.')
    if row.size>PREVIEW_LIMIT:
        raise ValueError('Для просмотра на телефоне выберите снимок до 64 МиБ.')
    with BytesIO() as data:
        def receive(block):
            if stop.is_set():
                raise InterruptedError()
            if data.tell()+len(block)>PREVIEW_LIMIT:
                raise ValueError('Снимок больше 64 МиБ.')
            data.write(block)
        phone.read(row.key,receive)
        if not data.tell() or (row.size and row.size!=data.tell()):
            raise ValueError('Не удалось прочитать снимок полностью.')
        checksum = hashlib.sha256(data.getbuffer()).digest()
        data.seek(0)
        with Image.open(data) as raw:
            raw.draft('RGB',(1000,1000))
            raw.thumbnail((680,430))
            image = ImageOps.exif_transpose(raw).convert('RGB')
    if stop.is_set():
        raise InterruptedError()
    return image,checksum


def deletion_block(row, peers, writable):
    if not writable:
        return 'Только просмотр. В разделе «Устройства» включите «Разрешить удаление с iPhone» и откройте телефон снова.'
    if not row.allowed:
        return 'Устройство не подтвердило право удаления этого снимка по USB.'
    if not standalone(row,peers):
        return 'Удаление недоступно. Есть связанные файлы, размер неизвестен или список изменился.'
    return ''


def delete_reviewed(phone,row,checksum,stop):
    if not checksum or not row.allowed or not standalone(row,[row]):
        raise ValueError('Удаление запрещено.')
    if stop.is_set():
        raise InterruptedError()
    _,current = review_photo(phone,row,stop)
    if current!=checksum:
        raise ValueError('Снимок изменился после просмотра. Удаление отменено.')
    reason = deletion_block(row,phone.listing(row.parent,stop),True)
    if reason:
        raise ValueError(reason)
    if stop.is_set():
        raise InterruptedError()
    erase_and_verify(phone,row)


def erase_and_verify(phone,row):
    # A lost response must never trigger a second delete request.
    try:
        phone.erase(row.key)
        remaining = phone.listing(row.parent)
        if any(x.key==row.key or x.name.casefold()==row.name.casefold() for x in remaining):
            raise ValueError()
    except Exception as exc:
        raise RuntimeError('Не удалось подтвердить результат удаления. Проверьте снимок на телефоне и обновите список.') from exc


def remove_duplicate(phone, keep, drop, checksum, stop):
    if (not drop.allowed or keep.key==drop.key or not checksum or keep.size!=drop.size or
            Path(keep.name).suffix.lower()!=Path(drop.name).suffix.lower()):
        raise ValueError('Удаление запрещено.')
    for row in (drop,keep):
        peers = phone.listing(row.parent,stop)
        if not standalone(row,peers):
            raise ValueError('Есть связанные файлы или список изменился. Повторите проверку.')
        h = hashlib.sha256()
        count = 0

        def write(block):
            nonlocal count
            if stop.is_set():
                raise InterruptedError()
            count += len(block)
            h.update(block)
        phone.read(row.key,write)
        if count!=row.size or h.digest()!=checksum:
            raise ValueError('Снимки изменились. Удаление отменено.')
    if stop.is_set():
        raise InterruptedError()
    erase_and_verify(phone,drop)


def matches(phone, files, stop, progress, checks=None):
    from collections import defaultdict
    from io import BytesIO
    from cleanup import Similar, fingerprint
    from passport import VIDEO

    twins = defaultdict(list)
    similar = Similar()
    skipped = 0
    decoded = set()
    limit = 64*1024*1024
    for index,(row,path) in enumerate(files,1):
        if stop.is_set():
            raise InterruptedError()
        suffix = path.suffix.lower()
        if suffix=='.aae':
            continue
        progress(f'Проверяем {index} из {len(files)} · {row.name}')
        h = hashlib.sha256()
        count = 0
        image = BytesIO() if suffix not in VIDEO and row.size<=limit else None

        def write(data):
            nonlocal count, image
            if stop.is_set():
                raise InterruptedError()
            h.update(data)
            count += len(data)
            if count>limit:
                image = None
            if image is not None:
                image.write(data)
        phone.read(row.key,write)
        if not count or (row.size and count!=row.size):
            raise IOError(f'Не удалось прочитать полностью – {path}')
        if checks is not None:
            checks[path] = h.digest()
        group = twins[h.digest()]
        group.append(path)
        if len(group)>1 or suffix in VIDEO:
            continue
        if image is None:
            skipped += 1
            continue
        try:
            image.seek(0)
            _, features = fingerprint(image)
            decoded.add(h.digest())
        except (OSError,ValueError,SyntaxError,Image.DecompressionBombError):
            features = None
        if features:
            similar.add(path,features)
        else:
            skipped += 1
    if checks is not None:
        for path in list(checks):
            if checks[path] not in decoded:
                del checks[path]
    return [[g for g in groups if len(g)>1] for groups in
            (twins.values(),similar.groups.values())], skipped


def report(win, result, files, checks, erase):
    groups, skipped = result
    dialog = tk.Toplevel(win)
    dialog.title('Проверка iPhone · Результаты')
    dialog.transient(win)
    dialog.grab_set()
    from tkinter.scrolledtext import ScrolledText
    text = ScrolledText(dialog,width=72,height=26,padx=12,pady=12,wrap='word')
    text.pack(fill='both',expand=True)
    text.insert('end',f'Точные совпадения · {len(groups[0])} групп\nПохожие кадры · {len(groups[1])} групп\n'
                f'Без визуального сравнения · {skipped} уникальных изображений\n'
                'Видео сравниваются только по содержимому файла. Компоненты Live Photos проверяются отдельно. '
                'Похожие кадры могут отличаться. Ничего не удалено.\n')
    for title, section in zip(('Точные совпадения','Похожие кадры'),groups):
        for n,group in enumerate(section,1):
            text.insert('end',f'\n{title} · {n}\n'+'\n'.join(map(str,group))+'\n')
    text.config(state='disabled')
    def dismiss():
        dialog.destroy()
        win.grab_set()
    if erase and groups[0]:
        lookup = dict((p,row) for row,p in files)
        from collections import defaultdict
        peers = defaultdict(list)
        for row,_ in files:
            peers[component_key(row)].append(row)
        options = []
        for group in groups[0]:
            for candidate in group[1:]:
                row = lookup[candidate]
                keep = lookup[group[0]]
                if (row.allowed and candidate in checks and keep.size==row.size and
                        candidate.suffix.lower()==group[0].suffix.lower() and
                        standalone(row,peers[component_key(row)]) and
                        standalone(keep,peers[component_key(keep)])):
                    options.append((group[0],candidate))
        if options:
            ttk.Label(dialog,text='Выберите одну точную копию. Первый снимок группы останется.').pack()
            choices = ttk.Combobox(dialog,state='readonly',width=65,values=[str(b) for a,b in options])
            choices.pack(pady=5)
            def request():
                if choices.current()<0:
                    return
                a,b = options[choices.current()]
                if messagebox.askyesno('Удалить с устройства?',
                        f'Оставить – {a}\nУдалить – {b}\n\n'
                        'Проверьте резервную копию. Удаление может быть необратимым. '
                        'При включённых «Фото iCloud» оно затронет и другие устройства. '
                        'Избранное, альбомы и скрытые связи Live Photos по USB проверить нельзя. Продолжить?',
                        parent=dialog,default='no',icon='warning'):
                    dismiss()
                    erase(lookup[a],lookup[b],checks[b])
            ttk.Button(dialog,text='Удалить одну копию с телефона…',command=request).pack()
        else:
            ttk.Label(dialog,text='Нет отдельных снимков с подтверждённым разрешением на удаление.').pack()
    dialog.protocol('WM_DELETE_WINDOW',dismiss)
    ttk.Button(dialog,text='Закрыть',command=dismiss).pack(pady=8)


def import_window(parent, opened):
    try:
        phone = Phone()
    except (AttributeError,OSError) as exc:
        messagebox.showerror('Импорт с iPhone',f'Не удалось загрузить phone.dll. Распакуйте сборку целиком.\n{exc}',parent=parent)
        return
    win = tk.Toplevel(parent)
    win.title('Photo Passport · Импорт с iPhone')
    win.geometry('680x560')
    win.minsize(600,460)
    win.transient(parent)
    win.grab_set()
    worker = ThreadPoolExecutor(max_workers=1)
    stop = threading.Event()
    path, rows = [], []
    state = {'busy': False, 'progress': ''}
    title = tk.StringVar()
    status = tk.StringVar()
    top = ttk.Frame(win,padding=12)
    top.pack(fill='x')
    writable = tk.BooleanVar(value=False)
    access = ttk.Checkbutton(win,text='Разрешить удаление с iPhone · с подтверждением каждого снимка',
                             variable=writable)
    access.pack()
    ttk.Label(win,textvariable=title,wraplength=500).pack()
    bottom = ttk.Frame(win,padding=12)
    bottom.pack(side='bottom',fill='x')
    ttk.Label(win,textvariable=status,wraplength=490,justify='center').pack(side='bottom',pady=6)
    box = ttk.Frame(win,padding=12)
    box.pack(fill='both',expand=True)
    view = tk.Listbox(box,selectmode='extended',exportselection=False,activestyle='none')
    scroll = ttk.Scrollbar(box,command=view.yview)
    view.config(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y')
    view.pack(fill='both',expand=True)

    def close():
        if state['busy']:
            cancel()
            return
        worker.submit(phone.close)
        worker.shutdown(wait=False)
        win.destroy()

    def cancel():
        stop.set()
        status.set('Останавливаем после ответа устройства…')

    def run(label, task, done):
        if state['busy']:
            return
        state.update(busy=True,progress=label)
        stop.clear()
        access.config(state='disabled')
        for btn in controls:
            btn.config(state='disabled')
        halt.config(state='normal')
        future = worker.submit(task)

        def poll():
            if not future.done():
                if not stop.is_set():
                    status.set(state['progress'])
                win.after(100,poll)
                return
            state['busy'] = False
            access.config(state='disabled' if path else 'normal')
            for btn in controls:
                btn.config(state='normal')
            halt.config(state='disabled')
            try:
                result = future.result()
            except Exception as exc:
                status.set('Остановлено.' if stop.is_set() and not isinstance(exc,RuntimeError) else str(exc))
                if not stop.is_set() or isinstance(exc,RuntimeError):
                    messagebox.showinfo('Импорт с iPhone',str(exc),parent=win)
                return
            done(result)
        poll()

    def load(new):
        if state['busy']:
            return
        access.config(state='disabled' if new else 'normal')
        path[:] = new
        rows.clear()
        view.delete(0,'end')
        title.set('  ›  '.join(x.name for x in path) or 'Подключённые устройства')
        allow = writable.get()
        def fetch():
            if not new:
                return phone.listing(stop=stop)
            if len(new)==1:
                try:
                    phone.connect(new[0].key,allow)
                except OSError as exc:
                    if allow:
                        raise OSError('Нет доступа для записи. Нажмите «Устройства», снимите флажок удаления и подключитесь снова.') from exc
                    raise
            return phone.listing(new[-1].key if len(new)>1 else 'DEVICE',stop)
        def show(items):
            rows.extend(items)
            for row in items:
                view.insert('end',('▸  ' if row.folder else '     ')+row.name)
            status.set(('Двойной щелчок открывает папку или снимок. Удаление доступно в просмотре, если устройство разрешает.'
                        if new else 'Дважды нажмите на свой iPhone.') if rows else 'Список пуст. '+HELP)
        run('Читаем список…',fetch,show)

    def enter(event=None):
        selected = view.curselection()
        if not state['busy'] and len(selected)==1 and rows[selected[0]].folder:
            load(path+[rows[selected[0]]])
        elif not state['busy'] and len(selected)==1:
            inspect_selected()

    def inspect_selected():
        selected = view.curselection()
        if len(selected)!=1 or rows[selected[0]].folder:
            status.set('Выберите одну фотографию внутри папки.')
            return
        row = rows[selected[0]]
        folder = path[:]
        def preview_ready(result):
            from PIL import ImageTk
            image,checksum = result
            dialog = tk.Toplevel(win)
            dialog.transient(win)
            dialog.title('Photo Passport · Просмотр на устройстве')
            dialog.grab_set()
            frame = ttk.Frame(dialog,padding=14)
            frame.pack(fill='both',expand=True)
            ttk.Label(frame,text='  ›  '.join(x.name for x in folder)+'  ›  '+row.name,
                      wraplength=485).pack(pady=5)
            image.thumbnail((max(250,min(680,win.winfo_screenwidth()-100)),
                             max(150,min(430,win.winfo_screenheight()-320))))
            thumb = ImageTk.PhotoImage(image,master=dialog)
            picture = ttk.Label(frame,image=thumb)
            picture.image = thumb
            picture.pack()
            reason = deletion_block(row,rows,writable.get())
            ttk.Label(frame,wraplength=450,justify='center',text=reason or
                      'Оригинал на устройстве. Копия на диске не создавалась. Это фото может быть единственным.').pack(pady=10)
            status.set('Просмотр без импорта.')
            def dismiss():
                dialog.destroy()
                win.grab_set()
            def request():
                if reason or state['busy']:
                    return
                if not messagebox.askyesno('Удалить оригинал с устройства?',
                        f'Удалить {row.name} с устройства «{folder[0].name}»?\n\n'
                        'Программа не проверяет наличие резервной копии. Корзина Photo Passport здесь не действует. '
                        'Удаление может быть необратимым. При включённых «Фото iCloud» снимок удалится и на других устройствах. '
                        'По USB могут быть не видны избранное и связи Live Photos.',
                        icon='warning',default='no',parent=dialog):
                    return
                dismiss()
                def finished(_):
                    messagebox.showinfo('Photo Passport',f'Файл {row.name} удалён с устройства.',parent=win)
                    load(folder)
                run('Перепроверяем выбранный снимок…',
                    lambda:delete_reviewed(phone,row,checksum,stop),finished)
            dialog.protocol('WM_DELETE_WINDOW',dismiss)
            dialog.bind('<Escape>',lambda event:dismiss())
            bar = ttk.Frame(frame)
            bar.pack()
            back = button(bar,'Закрыть',dismiss)
            back.focus_set()
            if not reason:
                button(bar,'Удалить с iPhone…',request)
        run('Читаем снимок с телефона…',lambda:review_photo(phone,row,stop),preview_ready)

    def copy(review=False):
        selected = [rows[i] for i in view.curselection()]
        if not path:
            enter()
            return
        if not selected:
            status.set('Сначала выделите файлы или папки.')
            return
        stems = {Path(x.name).stem.casefold() for x in selected if not x.folder}
        selected = [x for x in rows if (x.folder and x in selected) or
                    (not x.folder and Path(x.name).stem.casefold() in stems)]
        def confirm(files):
            total = sum(x.size for x,_ in files)
            size = f'{total/1024**3:.2f} ГБ' if all(x.size for x,_ in files) else 'размер уточняется'
            status.set(f'Выбрано файлов – {len(files)} · {size}')
            if review:
                if messagebox.askokcancel('Поиск дублей и похожих',
                        f'Прочитать по USB {len(files)} файлов ({size})? Это может занять много времени. '
                        'Копии на диск не записываются. При проверке ничего не удаляется.',parent=win):
                    checks = {}
                    def erase(a,b,checksum):
                        def finished(_):
                            messagebox.showinfo('Photo Passport','Копия удалена с устройства.',parent=win)
                            load(path[:])
                        run('Перепроверяем обе фотографии…',
                            lambda:remove_duplicate(phone,a,b,checksum,stop),finished)
                    def show_report(result):
                        status.set('Проверка завершена. Файлы на телефоне не изменены.')
                        report(win,result,files,checks,erase if writable.get() else None)
                    run('Сравниваем…',lambda:matches(phone,files,stop,
                        lambda msg:state.update(progress=msg),checks),show_report)
                return
            dest = filedialog.askdirectory(parent=win,title='Куда скопировать с iPhone?',mustexist=True)
            if not dest or not messagebox.askokcancel('Импорт с iPhone',
                    f'Скопировать {len(files)} файлов ({size}) в новую папку внутри {dest}?\n'
                    'Включены одноимённые компоненты Live Photos и файлы правок. На телефоне всё останется.',parent=win):
                return
            def complete(root):
                close()
                messagebox.showinfo('Импорт завершён',f'Проверено файлов – {len(files)}.\n{root}',parent=parent)
                opened(root)
            run('Начинаем копирование…',lambda:copy_set(phone,files,Path(dest),stop,
                lambda msg:state.update(progress=msg)),complete)
        run('Считаем файлы…',lambda:plan(phone,selected,stop),confirm)

    def button(frame,label,action):
        btn = ttk.Button(frame,text=label,command=action)
        btn.pack(side='left',padx=3)
        return btn
    controls = [button(top,'Назад',lambda:load(path[:-1])),
                button(top,'Обновить',lambda:load(path[:])),
                button(top,'Устройства',lambda:load([])),
                button(top,'Найти дубли и похожие',lambda:copy(True)),
                button(bottom,'Просмотр фото…',inspect_selected),
                button(bottom,'Выбрать все',lambda:view.selection_set(0,'end')),
                button(bottom,'Скопировать на диск…',copy)]
    halt = button(bottom,'Стоп',cancel)
    view.bind('<Double-Button-1>',enter)
    view.bind('<Return>',enter)
    win.protocol('WM_DELETE_WINDOW',close)
    load([])
