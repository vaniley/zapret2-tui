"""Install the pinned upstream distribution and manage the Windows task."""
import hashlib
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
import xml.etree.ElementTree as ET
import zipfile

VERSION = 'v1.0.2'
DIST = 'zapret2-' + VERSION
ASSETS = {
    'tar.gz': '9efb3ed905dc7ce57a53f41e3a07e05b1f0433fc76792bf629a82dc70e688f37',
    'zip': '45f90e1c70db104a735cd0f99e5644cea84689bf05dadb498953f334999b1ebb',
}
TASK = 'zapret2-tui'


def download(folder, extension):
    asset = folder / f'{DIST}.{extension}'
    url = f'https://github.com/bol-van/zapret2/releases/download/{VERSION}/{asset.name}'
    print(f'Загрузка zapret2 {VERSION}…', flush=True)
    with urlopen(url, timeout=60) as response, asset.open('wb') as output:
        shutil.copyfileobj(response, output)
    if hashlib.sha256(asset.read_bytes()).hexdigest() != ASSETS[extension]:
        raise ValueError('Контрольная сумма дистрибутива zapret2 не совпала.')
    return asset


def install_linux(target):
    if (target / 'install_easy.sh').is_file():
        return subprocess.call(['sh', target / 'install_easy.sh'])
    if target.exists():
        raise ValueError(f'Каталог {target} уже существует. Проверьте установленный zapret2.')
    with tempfile.TemporaryDirectory(prefix='zapret2-') as name:
        folder = Path(name)
        archive = download(folder, 'tar.gz')
        subprocess.run(['tar', '-xzf', archive, '-C', folder], check=True)
        return subprocess.call(['sh', folder / DIST / 'install_easy.sh'])


def install_windows(target):
    if platform.machine().lower() not in ('amd64', 'x86_64'):
        raise ValueError('Эта сборка поддерживает Windows x64.')
    if target.exists():
        if (target / 'winws2.exe').is_file():
            print(f'winws2 уже установлен в {target}.')
            return
        raise ValueError(f'Каталог {target} уже существует.')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as name:
        folder = Path(name)
        archive = download(folder, 'zip')
        stage = folder / 'engine'
        stage.mkdir()
        (stage / 'lua').mkdir()
        with zipfile.ZipFile(archive) as release:
            for entry in ('winws2.exe', 'WinDivert.dll', 'WinDivert64.sys', 'cygwin1.dll'):
                (stage / entry).write_bytes(release.read(f'{DIST}/binaries/windows-x86_64/{entry}'))
            for entry in ('zapret-lib.lua', 'zapret-antidpi.lua'):
                (stage / 'lua' / entry).write_bytes(release.read(f'{DIST}/lua/{entry}'))
        stage.rename(target)


def win_task(action, **kwargs):
    return subprocess.run(['schtasks.exe', '/' + action, '/TN', TASK], **kwargs).returncode


def windows_autostart(enabled):
    # Disable only the boot trigger. The task remains available for manual runs.
    value = '$true' if enabled else '$false'
    script = (
        f"$task = Get-ScheduledTask -TaskName '{TASK}'; "
        f"$task.Triggers[0].Enabled = {value}; "
        "Set-ScheduledTask -InputObject $task | Out-Null"
    )
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                    '$ErrorActionPreference = "Stop"; ' + script], check=True)


def windows_args():
    return ['--wf-tcp-out=80,443', '--wf-udp-out=443',
            '--lua-init=@lua/zapret-lib.lua', '--lua-init=@lua/zapret-antidpi.lua']


def windows_validate(target, options):
    subprocess.run([target / 'winws2.exe', '--dry-run', '--wf-dup-check=0', *windows_args(), *options],
                   cwd=target, check=True)


def windows_config(options):
    # The config is read by Cygwin wordexp. All paths in it are relative to the engine.
    return '\n'.join([*windows_args(), *options]) + '\n'


def register_task(target):
    task = ET.Element('Task', {'version': '1.2', 'xmlns': 'http://schemas.microsoft.com/windows/2004/02/mit/task'})
    ET.SubElement(ET.SubElement(task, 'Triggers'), 'BootTrigger')
    principal = ET.SubElement(ET.SubElement(task, 'Principals'), 'Principal', {'id': 'System'})
    ET.SubElement(principal, 'UserId').text = 'S-1-5-18'
    settings = ET.SubElement(task, 'Settings')
    for key, value in {
        'MultipleInstancesPolicy': 'IgnoreNew', 'DisallowStartIfOnBatteries': 'false',
        'StopIfGoingOnBatteries': 'false', 'ExecutionTimeLimit': 'PT0S',
    }.items():
        ET.SubElement(settings, key).text = value
    command = ET.SubElement(ET.SubElement(task, 'Actions', {'Context': 'System'}), 'Exec')
    ET.SubElement(command, 'Command').text = str(target / 'winws2.exe')
    ET.SubElement(command, 'Arguments').text = '@active.args'
    ET.SubElement(command, 'WorkingDirectory').text = str(target)
    with tempfile.TemporaryDirectory() as name:
        xml = Path(name) / 'task.xml'
        ET.ElementTree(task).write(xml, encoding='utf-16', xml_declaration=True)
        subprocess.run(['schtasks.exe', '/Create', '/TN', TASK, '/XML', xml, '/F'], check=True)
