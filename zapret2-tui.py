#!/usr/bin/env python3
"""Терминальный помощник для установленного zapret2 (Linux/systemd)."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import urlopen
import engine

WINDOWS = os.name == 'nt'
if WINDOWS:
    import ctypes

    ROOT = Path(os.environ['ProgramFiles']) / 'zapret2-tui'
    ZAPRET = ROOT / 'engine'
else:
    ROOT = Path('/etc/zapret2-tui')
    ZAPRET = Path('/opt/zapret2')
STATE = ROOT / 'sets.json'
BEGIN = '# BEGIN zapret2-tui managed settings'
END = '# END zapret2-tui managed settings'
STRATEGIES = {
    '1': ('Стандартная', 'fake:blob=fake_default_tls:tcp_md5:tcp_seq=-10000', 'multidisorder:pos=1,midsld'),
    '2': ('Разделение', None, 'multisplit:pos=1,midsld'),
    '3': ('Обратный порядок', None, 'multidisorder:pos=1,midsld'),
}


def atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.tmp-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(content)
        os.chmod(name, 0o644)
        os.replace(name, path)
    finally:
        if os.path.exists(name): os.unlink(name)


def load():
    if not STATE.exists(): return []
    data = json.loads(STATE.read_text(encoding='utf-8'))
    if not isinstance(data, list): raise ValueError('Некорректный файл наборов')
    return data


def save(sets):
    atomic(STATE, json.dumps(sets, ensure_ascii=False, indent=2) + '\n')


def domain(value):
    value = value.strip().lower().rstrip('.')
    try: value = value.encode('idna').decode('ascii')
    except UnicodeError: raise ValueError('Некорректный домен')
    if len(value) > 253 or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', p) for p in value.split('.')) or '.' not in value:
        raise ValueError('Укажите домен, например example.com, без https:// и пути')
    return value


def profiles_for(sets, lists):
    profiles = []
    for item in sets:
        if not item['domains']:
            continue
        path = lists / (item['id'] + '.txt')
        if not re.fullmatch(r'[A-Za-z0-9_-]+', item['id']):
            raise ValueError('Некорректный идентификатор набора.')
        _, fake, split = STRATEGIES[item['strategy']]
        host = '--hostlist=' + path.as_posix()
        http = f'--filter-tcp=80 --filter-l7=http {host} --payload=http_req --lua-desync=multisplit:pos=method+2'
        tls = f'--filter-tcp=443 --filter-l7=tls {host} --payload=tls_client_hello'
        if fake: tls += ' --lua-desync=' + fake
        tls += ' --lua-desync=' + split
        quic = f'--filter-udp=443 --filter-l7=quic {host} --payload=quic_initial --lua-desync=fake:blob=fake_default_quic:repeats=6'
        profiles.extend((http, tls, quic))
    return profiles


def generate(sets):
    profiles = profiles_for(sets, ROOT / 'lists')
    return '\n'.join([BEGIN, 'NFQWS2_ENABLE=1', 'MODE_FILTER=none', 'NFQWS2_PORTS_TCP=80,443', 'NFQWS2_PORTS_UDP=443', 'NFQWS2_OPT="', ' --new\n'.join(profiles), '"', END])


def apply(sets):
    if not sets or not any(s['domains'] for s in sets): raise ValueError('Добавьте хотя бы один домен в набор')
    if WINDOWS:
        with tempfile.TemporaryDirectory(dir=ZAPRET, prefix='lists-') as name:
            folder = Path(name)
            options = ' --new '.join(profiles_for(sets, Path('lists') / folder.name)).split()
            for item in sets:
                if item['domains']:
                    atomic(folder / (item['id'] + '.txt'), '\n'.join(item['domains']) + '\n')
            active = ZAPRET / 'active.args'
            previous = active.read_text(encoding='utf-8') if active.exists() else None
            if previous is not None:
                atomic(ZAPRET / 'backup.args', previous)
            # Keep the new lists only once validation succeeds. Active and backup each refer to their own lists.
            stable = ZAPRET / 'lists'
            stable.mkdir(exist_ok=True)
            folder.rename(stable / folder.name)
            try:
                engine.windows_validate(ZAPRET, options)
                atomic(active, engine.windows_config(options))
            except (OSError, subprocess.CalledProcessError):
                shutil.rmtree(stable / folder.name)
                raise
            if engine.win_task('Query', capture_output=True):
                engine.register_task(ZAPRET)
            engine.win_task('End', capture_output=True)
            engine.win_task('Run', check=True)
        return
    config = ZAPRET / 'config'
    old = config.read_text(encoding='utf-8')
    if old.count(BEGIN) != old.count(END) or old.count(BEGIN) > 1: raise ValueError('Повреждён блок настроек меню; конфигурация не изменена')
    if BEGIN in old:
        start, rest = old.split(BEGIN, 1)
        _, end = rest.split(END, 1)
        old = start.rstrip() + '\n' + end.lstrip('\n')
    generated = generate(sets)
    for item in sets:
        if not item['domains']:
            continue
        atomic(ROOT / 'lists' / (item['id'] + '.txt'), '\n'.join(item['domains']) + '\n')
    shutil.copy2(config, str(config) + '.tui-backup')
    atomic(config, old.rstrip() + '\n\n' + generated + '\n')


def ask(prompt, default=''):
    v = input(prompt + (f' [{default}]' if default else '') + ': ').strip()
    return v or default


def choose(sets):
    if not sets: print('Наборов пока нет.'); return None
    for n, s in enumerate(sets, 1): print(f" {n}. {s['name']} — {STRATEGIES[s['strategy']][0]}, доменов: {len(s['domains'])}")
    v = ask('Номер набора (Enter — назад)')
    if v.isdigit() and 1 <= int(v) <= len(sets): return int(v)-1
    return None


def strategy(default='1'):
    for key, val in STRATEGIES.items(): print(f' {key}. {val[0]}')
    while True:
        v = ask('Стратегия', default)
        if v in STRATEGIES: return v
        print('Выберите номер из списка.')


def edit(sets):
    print('\n1. Создать набор  2. Изменить набор  3. Удалить  4. Переместить  0. Назад')
    action = ask('Выбор', '0')
    if action == '1':
        print('Шаблон: 1. Свой  2. YouTube  3. Discord (веб)')
        template = ask('Выбор', '1')
        presets = {'2': ('YouTube', ['youtube.com', 'youtu.be', 'googlevideo.com', 'ytimg.com']), '3': ('Discord', ['discord.com', 'discord.gg', 'discordapp.com', 'discordapp.net'])}
        default_name, domains = presets.get(template, ('', []))
        name = ask('Название набора', default_name)
        if not name: return
        import uuid
        sets.append({'id': uuid.uuid4().hex, 'name': name, 'strategy': strategy(), 'domains': domains})
        i = len(sets)-1
    elif action in ('2', '3', '4'):
        i = choose(sets)
        if i is None: return
        if action == '3':
            if ask('Удалить набор? да/нет', 'нет').lower() == 'да': sets.pop(i); save(sets)
            return
        if action == '4':
            pos = ask('Новая позиция (1 — выше всех)')
            if pos.isdigit() and 1 <= int(pos) <= len(sets): sets.insert(int(pos)-1, sets.pop(i)); save(sets)
            return
    else: return
    s = sets[i]
    while True:
        print(f"\n{s['name']} · {STRATEGIES[s['strategy']][0]} · {len(s['domains'])} доменов")
        print('1. Добавить домены  2. Удалить домен  3. Показать домены  4. Стратегия  5. Переименовать  0. Назад')
        a = ask('Выбор', '0')
        if a == '0': break
        if a == '1':
            for v in re.split(r'[,\s]+', ask('Домены через пробел или запятую')):
                if not v: continue
                try:
                    d = domain(v)
                    if d not in s['domains']: s['domains'].append(d)
                except ValueError as e: print(f'{v}: {e}')
        elif a == '2':
            for n, d in enumerate(s['domains'], 1): print(f' {n}. {d}')
            n = ask('Номер домена')
            if n.isdigit() and 1 <= int(n) <= len(s['domains']): s['domains'].pop(int(n)-1)
        elif a == '3': print('\n'.join(s['domains']) or 'Список пуст')
        elif a == '4': s['strategy'] = strategy(s['strategy'])
        elif a == '5': s['name'] = ask('Название', s['name'])
        save(sets)
    save(sets)


def run(cmd, **kwargs):
    print('\n$', ' '.join(map(str, cmd)), flush=True)
    result = subprocess.run(cmd, **kwargs)
    if result.returncode: print(f'Команда завершилась с кодом {result.returncode}.')
    return result.returncode


def main():
    if not (ctypes.windll.shell32.IsUserAnAdmin() if WINDOWS else os.geteuid() == 0):
        print('Запустите меню от имени администратора.' if WINDOWS else 'Запустите: sudo zapret2-tui'); return 1
    if not sys.stdin.isatty():
        print('Меню требует интерактивного терминала.'); return 1
    while True:
        print('\n╭─ zapret2 · управление ──────────────────')
        print('│ 1  Установить zapret2')
        print('│ 2  Наборы доменов и стратегии')
        print('│ 3  Применить настройки и перезапустить')
        print('│ 4  Подобрать стратегию для этой сети')
        print('│ 5  Состояние и управление службой')
        print('│ 0  Выход\n╰──────────────────────────────────────────')
        a = ask('Выбор', '0')
        try:
            if a == '0': return 0
            if a == '1':
                if WINDOWS:
                    engine.install_windows(ZAPRET)
                elif engine.install_linux(ZAPRET):
                    print('Установщик zapret2 завершился с ошибкой.')
            elif a == '2': edit(load())
            elif a == '3':
                sets = load()
                if not sets: print('Сначала создайте набор.'); continue
                for n, s in enumerate(sets, 1): print(f" {n}. {s['name']} — {STRATEGIES[s['strategy']][0]}, доменов: {len(s['domains'])}")
                print('Меню сохранит предыдущую конфигурацию перед применением.')
                if ask('Применить? да/нет', 'нет').lower() == 'да':
                    apply(sets)
                    if not WINDOWS:
                        run(['systemctl', 'restart', 'zapret2'])
            elif a == '4' and WINDOWS:
                for value in ask('Домены для проверки HTTPS через пробел').split():
                    host = domain(value)
                    try:
                        with urlopen(f'https://{host}/', timeout=8) as response:
                            print(f'{host} — HTTP {response.status}')
                    except HTTPError as exc:
                        print(f'{host} — HTTP {exc.code}')
                    except OSError as exc:
                        print(f'{host} — {exc}')
                print('Можно сменить стратегию набора, применить её и повторить проверку.')
            elif a == '4':
                print('Для достоверной проверки остановите другие средства обхода DPI. Проверка может занять много времени.')
                print('blockcheck2 выведет работающие варианты; готовые стратегии меню могут отличаться от результата.')
                if ask('Запустить blockcheck2? да/нет', 'нет').lower() == 'да': run(['sh', str(ZAPRET / 'blockcheck2.sh')], cwd=ZAPRET)
            elif a == '5' and WINDOWS:
                print('1. Статус  2. Запустить  3. Остановить  4. Перезапустить  5. Включить автозапуск  6. Отключить автозапуск')
                action = ask('Выбор')
                if action == '4':
                    engine.win_task('End', capture_output=True)
                    engine.win_task('Run')
                elif action in ('5', '6'):
                    engine.windows_autostart(action == '5')
                    print('Автозапуск ' + ('включён.' if action == '5' else 'отключён.'))
                elif action in ('1', '2', '3'):
                    engine.win_task({'1': 'Query', '2': 'Run', '3': 'End'}[action])
            elif a == '5':
                print('1. Статус  2. Запустить  3. Остановить  4. Перезапустить  5. Включить автозапуск  6. Отключить автозапуск')
                cmd = {'1':'status', '2':'start', '3':'stop', '4':'restart', '5':'enable', '6':'disable'}.get(ask('Выбор'))
                if cmd: run(['systemctl', '--no-pager', cmd, 'zapret2'])
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e: print(f'Ошибка: {e}')


if __name__ == '__main__':
    try: sys.exit(main())
    except (KeyboardInterrupt, EOFError): print('\nВыход.'); sys.exit(0)
