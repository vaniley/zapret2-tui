"""Validate the exact winws2 config format on a Windows build runner."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import engine

spec = importlib.util.spec_from_file_location('app', root / 'zapret2-tui.py')
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

with tempfile.TemporaryDirectory(prefix='zapret2 smoke ') as temp:
    target = Path(temp) / 'engine'
    engine.install_windows(target)
    sets = [
        {'id': key, 'strategy': key, 'domains': ['example.com']}
        for key in app.STRATEGIES
    ]
    lists = target / 'lists'
    lists.mkdir()
    for item in sets:
        (lists / (item['id'] + '.txt')).write_text('example.com\n')
    options = ' --new '.join(app.profiles_for(sets, Path('lists'))).split()
    config = target / 'smoke.args'
    config.write_text(engine.windows_config(options) + '--dry-run\n', encoding='ascii')
    subprocess.run([target / 'winws2.exe', '@smoke.args'], cwd=target, check=True)
    engine.TASK = 'zapret2-tui-ci'
    engine.register_task(target)
    try:
        engine.win_task('Query', check=True)
        engine.windows_autostart(False)
        engine.windows_autostart(True)
    finally:
        subprocess.run(['schtasks.exe', '/Delete', '/TN', engine.TASK, '/F'], check=True)
