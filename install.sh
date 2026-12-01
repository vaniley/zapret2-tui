#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo 'Запустите установщик с sudo.' >&2
    exit 1
fi

if [ "$(uname -s)" != Linux ] || [ ! -d /run/systemd/system ]; then
    echo 'Требуется Linux с запущенным systemd.' >&2
    exit 1
fi

command -v python3 >/dev/null || {
    echo 'Установите python3 через пакетный менеджер.' >&2
    exit 1
}

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ ! -f "$source_dir/zapret2-tui.py" ] || [ ! -f "$source_dir/engine.py" ]; then
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    curl -fsSL --retry 3 https://github.com/vaniley/zapret2-tui/releases/latest/download/zapret2-tui-linux.tar.gz -o "$tmp/release.tar.gz"
    tar -xzf "$tmp/release.tar.gz" -C "$tmp"
    source_dir="$tmp/zapret2-tui-linux"
fi

install -d /usr/local/lib/zapret2-tui
install -m 755 "$source_dir/zapret2-tui.py" /usr/local/lib/zapret2-tui/zapret2-tui
install -m 644 "$source_dir/engine.py" /usr/local/lib/zapret2-tui/engine.py
ln -sfn /usr/local/lib/zapret2-tui/zapret2-tui /usr/local/bin/zapret2-tui

echo 'Меню установлено. Повторный запуск — sudo zapret2-tui'
if ( : </dev/tty ) 2>/dev/null; then
    /usr/local/bin/zapret2-tui </dev/tty
fi
