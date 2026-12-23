#!/bin/sh
# Входът на AppImage-а (слага го build/after-pack.cjs на мястото на изпълнимия файл на Electron).
# Командите на ag03ctl (info, show, set, switch, meters, preset, dump, serve, --help) отиват
# направо в Python, без графичния интерфейс; всичко останало пуска Electron.
# AppRun може да сложи --no-sandbox пред аргументите: той се пропуска при търсенето на командата
# и не се подава на Python. --demo може да е и преди командата (--demo show), и след нея.
HERE="$(dirname "$(readlink -f "$0")")"
for a in "$@"; do
  case "$a" in
    --demo|--no-sandbox) continue ;;
    info|show|set|switch|meters|preset|dump|serve|-h|--help)
      for b do
        shift
        [ "$b" = --no-sandbox ] || set -- "$@" "$b"
      done
      export PYTHONPATH="$HERE/resources/py${PYTHONPATH:+:$PYTHONPATH}"
      exec python3 -B -s -m ag03ctl "$@" ;;
  esac
  break
done
exec "$HERE/@BIN@" "$@"
