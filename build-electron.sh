#!/bin/sh
# Сглобява Electron интерфейса: dist/AG03_Controller-<версия>-x86_64.AppImage
#
# Версията е от ag03ctl/__init__.py. Нужни са node и npm; при първо пускане npm изтегля
# Electron и electron-builder (electron/node_modules). Python пакетът ag03ctl (без gui.py)
# влиза в AppImage-а като resources/py; на машината трябва да има python3.
#
#   ./build-electron.sh            # -> dist/AG03_Controller-<версия>-x86_64.AppImage
#   DEST=/друга/папка ./build-electron.sh
#   FORCE=1 ./build-electron.sh    # презаписва и стария GTK AppImage със същото име
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$HERE/ag03ctl/__init__.py")"
[ -n "$VERSION" ] || { echo "Няма версия в ag03ctl/__init__.py" >&2; exit 1; }
NAME="AG03_Controller-$VERSION-x86_64.AppImage"
DEST_DIR="${DEST:-$HERE/dist}"

# Стар GTK AppImage със същото име (около 1 MB) не се презаписва без FORCE=1.
if [ -e "$DEST_DIR/$NAME" ] && [ "${FORCE:-0}" != 1 ] && [ "$(stat -c %s "$DEST_DIR/$NAME")" -lt 20000000 ]; then
    echo "$DEST_DIR/$NAME вече съществува (старият GTK AppImage)." >&2
    echo "Вдигнете версията в ag03ctl/__init__.py, задайте DEST=… или FORCE=1." >&2
    exit 2
fi

cd "$HERE/electron"
[ -x node_modules/.bin/electron-builder ] || npm ci --no-audit --no-fund

# С таван на паметта, ако има systemd (сглобката не бива да задуши машината).
RUN=""
if command -v systemd-run >/dev/null 2>&1 && systemd-run --user --scope -q true 2>/dev/null; then
    RUN="systemd-run --user --scope -q -p MemoryMax=6G -p MemorySwapMax=0"
fi
rm -rf out
$RUN node_modules/.bin/electron-builder --linux AppImage --x64 --publish never \
    -c.extraMetadata.version="$VERSION"

mkdir -p "$DEST_DIR"
# Копие под временно име и после mv: така пуснат в момента AppImage (със същото име) пази стария
# си файл и не се срива, а следващото пускане взема новия.
cp "out/$NAME" "$DEST_DIR/.$NAME.tmp"
chmod +x "$DEST_DIR/.$NAME.tmp"
mv -f "$DEST_DIR/.$NAME.tmp" "$DEST_DIR/$NAME"
echo "$DEST_DIR/$NAME"
