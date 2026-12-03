#!/usr/bin/env bash
# Dimash: подготовка облачной сессии Claude Code (запуск с телефона, claude.ai/code).
# Ставит только то, чего нет. Можно запускать сколько угодно раз.
# Использование: bash cloud_setup.sh [2d3d|8bit|blender|all]
set -e
STYLE="${1:-all}"
say(){ echo "[dimash] $*"; }
APT=""
command -v ffmpeg >/dev/null || APT="$APT ffmpeg"
if [ "$STYLE" = blender ] || [ "$STYLE" = all ]; then
  ldconfig -p 2>/dev/null | grep -q 'libEGL.so.1' || APT="$APT libegl1 libgl1 libgles2 libegl-mesa0 libgl1-mesa-dri"
fi
if [ -n "$APT" ]; then
  say "apt:$APT"
  apt-get install -y -q $APT >/dev/null 2>&1 || { apt-get update -q >/dev/null 2>&1; apt-get install -y -q $APT >/dev/null; }
fi
python3 -c "import numpy, PIL" 2>/dev/null || { say "numpy pillow"; pip install -q numpy pillow; }
python3 -c "import faster_whisper" 2>/dev/null || { say "faster-whisper"; pip install -q faster-whisper || true; }

if [ "$STYLE" = blender ] || [ "$STYLE" = all ]; then
  # Сайт blender.org в облаке закрыт, поэтому Blender ставится модулем bpy из PyPI (нужен Python 3.11).
  if ! /opt/bpyenv/bin/python -c "import bpy" 2>/dev/null; then
    command -v uv >/dev/null || export PATH="$HOME/.local/bin:$PATH"
    command -v uv >/dev/null || pip install -q uv
    say "bpy 4.5 (Blender как модуль Python), 1-3 мин"
    uv venv -q -p 3.11 /opt/bpyenv
    VIRTUAL_ENV=/opt/bpyenv uv pip install -q "bpy==4.5.*" numpy
  fi
  # Обёртка: команда `blender -b -P build.py -- ...` работает как на компьютере.
  cat > /usr/local/bin/blender <<'SH'
#!/usr/bin/env bash
s=""; rest=()
while [ $# -gt 0 ]; do
  case "$1" in
    -b|--background) shift;;
    -P|--python) s="$2"; shift 2;;
    --version|-v) exec /opt/bpyenv/bin/python -c "import bpy;print('Blender',bpy.app.version_string)";;
    --) rest+=("$@"); break;;
    *) shift;;
  esac
done
exec /opt/bpyenv/bin/python "$s" "${rest[@]}"
SH
  chmod +x /usr/local/bin/blender
  say "$(blender --version)"
fi

if [ "$STYLE" = 2d3d ] || [ "$STYLE" = 8bit ] || [ "$STYLE" = all ]; then
  [ -x /opt/pw-browsers/chromium ] && say "Chromium: /opt/pw-browsers/chromium (export CHROME_PATH=/opt/pw-browsers/chromium GL=swangle)"
  command -v node >/dev/null && say "node $(node -v)"
fi
say "готово"
