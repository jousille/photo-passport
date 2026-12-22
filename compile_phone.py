"""Compile the Windows x64 WPD reader with MSVC and the Windows SDK."""
import os
from pathlib import Path
import subprocess

where = Path(os.environ['ProgramFiles(x86)'])/'Microsoft Visual Studio/Installer/vswhere.exe'
vs = subprocess.check_output([where,'-latest','-products','*','-requires',
                              'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
                              '-property','installationPath'],text=True).strip()
if not vs:
    raise RuntimeError('Install Visual Studio C++ x64 build tools and Windows SDK')
Path('build').mkdir(exist_ok=True)
Path('build/phone.cmd').write_text(
    f'@call "{vs}\\VC\\Auxiliary\\Build\\vcvars64.bat"\n@if errorlevel 1 exit /b 1\n'
    'cl /nologo /std:c++17 /EHsc /utf-8 /MT /LD phone.cpp /Fo:build/phone.obj '
    '/link /OUT:phone.dll /IMPLIB:build/phone.lib ole32.lib PortableDeviceGuids.lib propsys.lib\n')
subprocess.run(['cmd','/c',r'build\phone.cmd'],check=True)
