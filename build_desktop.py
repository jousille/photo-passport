from pathlib import Path
import subprocess
import sys
from PyInstaller.__main__ import run

mac = sys.platform == 'darwin'
assets = ['gallery.html','earth.svg']+[p.name for p in Path('.').glob('*.js') if not p.name.startswith('test_')]
run(['--noconfirm','--windowed','--onedir','--name','PhotoPassport',
     '--collect-all','geonamescache','--collect-all','pillow_heif',
     *[f'--add-data={name}:.' for name in assets], 'desktop.py'])
exe = Path('dist/PhotoPassport.app/Contents/MacOS/PhotoPassport' if mac else 'dist/PhotoPassport/PhotoPassport.exe')
Path('smoke-ok.txt').unlink(missing_ok=True)
try:
    subprocess.run([str(exe.resolve()),'--self-test'],check=True,timeout=100)
    assert Path('smoke-ok.txt').is_file()
finally:
    if Path('smoke-error.txt').exists():
        print(Path('smoke-error.txt').read_text(encoding='utf8'))
if mac:
    subprocess.run(['ditto','-c','-k','--keepParent','dist/PhotoPassport.app','PhotoPassport-Mac.zip'],check=True)
