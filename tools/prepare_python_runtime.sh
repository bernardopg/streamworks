#!/bin/sh
set -eu

ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
CACHE_DIR="$ROOT/build/python-runtime"
ARCHIVE_NAME="cpython-3.11.15+20260623-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
ARCHIVE="$CACHE_DIR/$ARCHIVE_NAME"
RUNTIME="$CACHE_DIR/python"
MARKER="$RUNTIME/.streamworks-runtime-sha256"
URL="https://github.com/astral-sh/python-build-standalone/releases/download/20260623/$ARCHIVE_NAME"
EXPECTED_SHA256="0604cd029b142dc223e131f17f5941c0c8d2d5074997c8178b515b19eea2a6c2"
RUNTIME_REQUIREMENTS="$ROOT/requirements-runtime.txt"
RUNTIME_RECIPE_VERSION=3

for command_name in sha256sum tar mktemp; do
  command -v "$command_name" >/dev/null 2>&1 || {
    echo "dependência ausente para preparar o runtime Python: $command_name" >&2
    exit 1
  }
done

if [ ! -f "$RUNTIME_REQUIREMENTS" ]; then
  echo "dependências do runtime não encontradas: $RUNTIME_REQUIREMENTS" >&2
  exit 1
fi

REQUIREMENTS_SHA256=$(sha256sum "$RUNTIME_REQUIREMENTS" | awk '{print $1}')
RUNTIME_MARKER="$EXPECTED_SHA256:$RUNTIME_RECIPE_VERSION:$REQUIREMENTS_SHA256"

mkdir -p "$CACHE_DIR"
TMP_DIR=$(mktemp -d "$CACHE_DIR/.extract.XXXXXX")
TMP_ARCHIVE=""

cleanup() {
  rm -rf "$TMP_DIR"
  if [ -n "$TMP_ARCHIVE" ]; then
    rm -f "$TMP_ARCHIVE"
  fi
}
trap cleanup EXIT HUP INT TERM

checksum_matches() {
  [ -f "$1" ] && [ "$(sha256sum "$1" | awk '{print $1}')" = "$EXPECTED_SHA256" ]
}

if [ -x "$RUNTIME/bin/python3" ] && [ -f "$MARKER" ] &&
  [ "$(sed -n '1p' "$MARKER")" = "$RUNTIME_MARKER" ]; then
  echo "runtime Python portátil já está pronto: $RUNTIME"
  exit 0
fi

if ! checksum_matches "$ARCHIVE"; then
  rm -f "$ARCHIVE"
  TMP_ARCHIVE=$(mktemp "$CACHE_DIR/.download.XXXXXX")
  echo "baixando runtime Python portátil: $ARCHIVE_NAME"
  if command -v curl >/dev/null 2>&1; then
    curl --fail --location --retry 3 --output "$TMP_ARCHIVE" "$URL"
  elif command -v wget >/dev/null 2>&1; then
    wget --tries=3 --output-document="$TMP_ARCHIVE" "$URL"
  else
    echo "dependência ausente para baixar o runtime Python: curl ou wget" >&2
    exit 1
  fi

  if ! checksum_matches "$TMP_ARCHIVE"; then
    echo "checksum SHA-256 inválido para $ARCHIVE_NAME" >&2
    exit 1
  fi
  mv "$TMP_ARCHIVE" "$ARCHIVE"
  TMP_ARCHIVE=""
fi

tar -xzf "$ARCHIVE" -C "$TMP_DIR"
if [ ! -x "$TMP_DIR/python/bin/python3" ]; then
  echo "arquivo de runtime inválido: python/bin/python3 não encontrado" >&2
  exit 1
fi

# Instala as dependências com o próprio CPython portátil. Isso garante que
# wheels com extensões nativas (aiohttp, multidict, yarl etc.) sejam compatíveis
# com a versão e ABI realmente embarcadas, independentemente do Python do host.
"$TMP_DIR/python/bin/python3" -m ensurepip --upgrade
PIP_DISABLE_PIP_VERSION_CHECK=1 \
  "$TMP_DIR/python/bin/python3" -m pip install \
  --no-cache-dir \
  --no-compile \
  --require-hashes \
  --requirement "$RUNTIME_REQUIREMENTS"

# Remove SDK, testes, gerenciadores e ferramentas de desenvolvimento sem apagar
# as dependências de produção instaladas acima.
rm -rf \
  "$TMP_DIR/python/include" \
  "$TMP_DIR/python/share" \
  "$TMP_DIR/python/lib/pkgconfig" \
  "$TMP_DIR/python/lib/python3.11/config-3.11-x86_64-linux-gnu" \
  "$TMP_DIR/python/lib/python3.11/ensurepip" \
  "$TMP_DIR/python/lib/python3.11/idlelib" \
  "$TMP_DIR/python/lib/python3.11/lib2to3" \
  "$TMP_DIR/python/lib/python3.11/test" \
  "$TMP_DIR/python/lib/python3.11/tkinter" \
  "$TMP_DIR/python/lib/python3.11/turtledemo" \
  "$TMP_DIR/python/lib/python3.11/venv" \
  "$TMP_DIR/python/lib/itcl"* \
  "$TMP_DIR/python/lib/tcl"* \
  "$TMP_DIR/python/lib/thread"* \
  "$TMP_DIR/python/lib/tk"*
rm -f \
  "$TMP_DIR/python/bin/2to3"* \
  "$TMP_DIR/python/bin/idle3"* \
  "$TMP_DIR/python/bin/pip"* \
  "$TMP_DIR/python/bin/pydoc3"* \
  "$TMP_DIR/python/bin/python3-config" \
  "$TMP_DIR/python/bin/python3.11-config" \
  "$TMP_DIR/python/lib/libpython3.11.a" \
  "$TMP_DIR/python/lib/libtcl"* \
  "$TMP_DIR/python/lib/libtk"* \
  "$TMP_DIR/python/lib/python3.11/lib-dynload/_tkinter"*.so
find "$TMP_DIR/python/lib/python3.11/site-packages" -mindepth 1 -maxdepth 1 \
  \( -name 'pip' -o -name 'pip-*.dist-info' \
  -o -name 'setuptools' -o -name 'setuptools-*.dist-info' \
  -o -name 'wheel' -o -name 'wheel-*.dist-info' \) \
  -exec rm -rf {} +
find "$TMP_DIR/python/lib/python3.11" -type d -name __pycache__ -prune -exec rm -rf {} +

"$TMP_DIR/python/bin/python3" -c \
  'import aiohttp, aiosignal, multidict, yarl; print("runtime Python validado: aiohttp", aiohttp.__version__)'

printf '%s\n' "$RUNTIME_MARKER" > "$TMP_DIR/python/.streamworks-runtime-sha256"

# A extração acontece fora do destino final; o runtime só se torna visível
# depois de estar completo e validado.
rm -rf "$RUNTIME"
mv "$TMP_DIR/python" "$RUNTIME"

echo "runtime Python portátil pronto: $RUNTIME"
