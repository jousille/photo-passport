"""Desktop entry point for the lightweight gallery."""
from contextlib import closing
from pathlib import Path
import queue
import sqlite3
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import time
import traceback
from urllib.request import urlopen
import webbrowser

from PIL import Image
from passport import scan, server, MEDIA
from editor import Editor
from transfer import Transfer


def open_gallery(root, catalog, picker):
    root = root.resolve(strict=True)
    if not root.is_dir() or catalog.resolve().is_relative_to(root):
        raise ValueError('Выберите папку со снимками вне каталога приложения.')
    catalog.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(catalog)) as db:
        items = scan(root, db)
    transfer = Transfer(root, MEDIA, picker, {x['name']:x['date'] for x in items.values() if x['date']})
    editor = Editor(root, catalog, items, picker)
    http = server(root, catalog, items, transfer=transfer, editor=editor)
    threading.Thread(target=http.serve_forever,daemon=True).start()
    return http, transfer, editor, len(items)


def smoke():
    if sys.platform == "win32":
        from iphone import Phone
        Phone()
        from PIL import ImageTk
        window = tk.Tk()
        window.withdraw()
        thumb = ImageTk.PhotoImage(Image.new('RGB',(25,30)),master=window)
        assert thumb.width()==25
        del thumb
        window.destroy()
    import pillow_heif
    from places import gazetteer
    assert gazetteer().place(43.25,76.95)['country']=='KZ'
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        root = base/'Проверка'
        root.mkdir()
        Image.new('RGB',(120,90),'red').save(root/'1.jpg')
        http, _, _, count = open_gallery(root,base/'test.db',lambda: '')
        try:
            assert count==1
            from cleanup import Cleanup
            from smart import Smart
            with closing(sqlite3.connect(base/'test.db')) as db:
                items = scan(root,db)
            review = Cleanup(root,Smart(root,base/'test.db',items))
            review.run(items)
            assert review.state.get('themes') and len(review.state['labels'])==1, review.state
            for route in ('','items','clips.js','thumb/1','earth.svg','editor.js','archive.js','albums.js',
                          'memories.js','travel.js','smart.js','cleanup.js'):
                with urlopen(http.url+route,timeout=10) as response:
                    assert response.read()
        finally:
            http.shutdown()
            http.server_close()


def main():
    window = tk.Tk()
    window.title('Photo Passport')
    window.configure(bg='#fcfaf7')
    window.geometry('530x390')
    window.minsize(470,365)
    events = queue.Queue()
    current = None
    scanning = False
    status = tk.StringVar(value='Выберите папку на компьютере или внешнем диске.')
    tk.Label(window,text='Photo Passport',font=('Georgia',29),bg='#fcfaf7',fg='#932f52').pack(pady=(28,10))
    tk.Label(window,textvariable=status,wraplength=410,bg='#fcfaf7',fg='#382933').pack(pady=8)
    progress=ttk.Progressbar(window,mode='indeterminate',length=320)
    progress.pack(pady=12)

    def destination():
        # The HTTP worker waits while the Tk main thread shows the native picker.
        reply = queue.Queue()
        events.put(('picker',reply))
        return reply.get()

    def worker(root):
        try:
            opened = open_gallery(root, Path.home()/'.photo-passport'/'catalog.sqlite3', destination)
            events.put(('ready',opened))
        except Exception as exc:
            events.put(('error',str(exc)))

    def browse():
        if current:
            webbrowser.open(current[0].url)

    def choose(folder=None):
        nonlocal scanning
        folder=folder or filedialog.askdirectory(parent=window,title='Photo Passport · Папка с фото',mustexist=True)
        if not folder:
            return
        scanning=True
        select.config(state='disabled')
        phone.pack_forget()
        progress.start()
        status.set('Читаем каталог. Для большого архива это может занять несколько минут.')
        threading.Thread(target=worker,args=(Path(folder),),daemon=True).start()

    def poll():
        nonlocal scanning,current
        try:
            kind,data=events.get_nowait()
        except queue.Empty:
            window.after(100,poll)
            return
        if kind=='picker':
            try:
                folder=filedialog.askdirectory(parent=window,title='Куда сохранить копии?',mustexist=True)
            except tk.TclError:
                folder=''
            data.put(folder)
        else:
            scanning=False
            progress.stop()
            if kind=='ready':
                current=data
                status.set(f'Файлов в каталоге · {current[3]}\nОставьте это окно открытым во время работы в браузере.')
                select.pack_forget()
                launch.pack(pady=5)
                browse()
            else:
                select.config(state='normal')
                if sys.platform=='win32':
                    phone.pack(pady=5)
                status.set('Не удалось открыть папку.')
                messagebox.showerror('Photo Passport',data,parent=window)
        window.after(100,poll)

    def close():
        if current:
            http, transfer, editor, _ = current
            if transfer.action()['phase'] in ('planning','copying') or any(
                    x[3]>time.monotonic() for x in list(editor.sessions.values())):
                messagebox.showinfo('Photo Passport','Сначала завершите или остановите копирование и экспорт.')
                return
            if not messagebox.askokcancel('Photo Passport','Закрыть фототеку? Несохранённые настройки редактора будут потеряны.'):
                return
            http.shutdown()
            http.server_close()
        window.destroy()

    select=ttk.Button(window,text='Выбрать папку с фото',command=choose)
    select.pack(pady=5)
    def usb():
        from iphone import import_window
        import_window(window,choose)

    phone=ttk.Button(window,text='Импорт с iPhone',command=usb)
    if sys.platform=='win32':
        phone.pack(pady=5)
    launch=ttk.Button(window,text='Открыть галерею в браузере',command=browse)
    ttk.Button(window,text='Завершить работу',command=close).pack(side='bottom',pady=22)
    window.protocol('WM_DELETE_WINDOW',close)
    window.after(100,poll)
    window.mainloop()


if __name__=='__main__':
    if '--self-test' in sys.argv:
        try:
            smoke()
        except Exception:
            Path('smoke-error.txt').write_text(traceback.format_exc(),encoding='utf8')
            sys.exit(1)
        Path('smoke-ok.txt').write_text('OK')
    else:
        main()
