#!/usr/bin/env bash
# Notificador Telegram com confirmação da Bot API e auditoria local.
# Uso: notify_telegram.sh --success|--error|--warn|--info "Título" "Corpo"
#      notify_telegram.sh --file /caminho/arquivo
set -euo pipefail

ENV_FILE="${STREAMWORKS_ENV_FILE:-/opt/streamworks/.env}"
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi
# O token trocado pela UI vence o .env, como no bot (src/secret_store.py).
SW_SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/src"
SW_CONFIG="${STREAMWORKS_ROOT:-/opt/streamworks}/config"
UI_TOKEN="$(PYTHONPATH="$SW_SRC" python3 - "$SW_CONFIG" 2>/dev/null <<'PY' || true
import sys
from pathlib import Path

import secret_store

print(secret_store.overrides(Path(sys.argv[1])).get("TELEGRAM_BOT_TOKEN", ""))
PY
)"
if [ -n "$UI_TOKEN" ]; then
  export TELEGRAM_BOT_TOKEN="$UI_TOKEN"
fi

: "${TELEGRAM_BOT_TOKEN:?TELEGRAM_BOT_TOKEN ausente em $ENV_FILE}"
: "${TELEGRAM_CHAT_ID:?TELEGRAM_CHAT_ID ausente em $ENV_FILE}"

# Eventos operacionais identificados por run_id:event_type passam sempre pela
# outbox. Assim a reserva, o envio e o ledger de entregas usam a mesma chave
# tanto no caminho saudável quanto no retry; a chamada direta antiga só fica
# para scripts legados sem chave semântica.
if [ -n "${STREAMWORKS_TELEGRAM_EVENT_KEY:-}" ]; then
  OUTBOX="$(dirname "${BASH_SOURCE[0]}")/telegram_outbox.py"
  case "${1:-}" in
    --success) MODE="success"; TITLE="${2:-Sucesso}"; BODY="${3:-}" ;;
    --error)   MODE="error";   TITLE="${2:-Erro}";    BODY="${3:-}" ;;
    --warn)    MODE="warn";    TITLE="${2:-Aviso}";   BODY="${3:-}" ;;
    --info)    MODE="info";    TITLE="${2:-Info}";    BODY="${3:-}" ;;
    --file)    exec python3 "$OUTBOX" file "${2:?--file exige caminho}" ;;
    *)         MODE="info"; TITLE=""; BODY="${1:-}" ;;
  esac
  exec python3 "$OUTBOX" "$MODE" "$TITLE" "$BODY"
fi

API_BASE="${STREAMWORKS_TELEGRAM_API_BASE:-https://api.telegram.org}"
API="${API_BASE%/}/bot${TELEGRAM_BOT_TOKEN}"
SENT_LOG="${STREAMWORKS_TELEGRAM_LOG:-/opt/streamworks/logs/telegram-sent.log}"
umask 077
mkdir -p "$(dirname "$SENT_LOG")"
touch "$SENT_LOG"
chmod 600 "$SENT_LOG"

_registra() {
  printf '%s | %s\n' "$(date -Is)" "$(printf '%s' "$1" | tr '\n' ' ')" \
    >>"$SENT_LOG" 2>/dev/null || true
}

_api_aceitou() {
  local status="$1" response="$2"
  python3 - "$status" "$response" <<'PY'
import json
import sys

try:
    status = int(sys.argv[1])
    with open(sys.argv[2], encoding="utf-8") as handle:
        payload = json.load(handle)
except (OSError, ValueError, json.JSONDecodeError):
    raise SystemExit(1)
raise SystemExit(0 if 200 <= status < 300 and payload.get("ok") is True else 1)
PY
}

_api_description() {
  python3 - "$1" <<'PY'
import json
import sys
try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        value = json.load(handle).get("description", "resposta inválida")
except (OSError, json.JSONDecodeError):
    value = "resposta inválida"
print(str(value).replace("\n", " ")[:240])
PY
}

_queue_retry() {
  local kind="$1" audit="$2"
  local mode="warn" title="Notificação pendente"
  if [ "$kind" = "arquivo" ]; then mode="file"; title="$audit"; audit=""; fi
  STREAMWORKS_TELEGRAM_DEFER=1 python3 "$(dirname "${BASH_SOURCE[0]}")/telegram_outbox.py" \
    "$mode" "$title" "$audit" || echo "ERRO: não foi possível persistir notificação Telegram" >&2
}

_post() {
  local kind="$1" audit="$2"
  shift 2
  local response status description
  response="$(mktemp)"
  if ! status="$(curl -sS --max-time 120 -o "$response" -w '%{http_code}' "$@")"; then
    rm -f "$response"
    _registra "falha ${kind} transporte"
    _queue_retry "$kind" "$audit"
    echo "Telegram indisponível durante envio de ${kind}" >&2
    return 1
  fi
  if ! _api_aceitou "$status" "$response"; then
    description="$(_api_description "$response")"
    rm -f "$response"
    _registra "falha ${kind} http=${status}: ${description}"
    _queue_retry "$kind" "$audit"
    echo "Telegram recusou ${kind} (HTTP ${status}): ${description}" >&2
    return 1
  fi
  rm -f "$response"
  _registra "aceito ${kind}: ${audit}"
}

_mode=""
_file=""
case "${1:-}" in
  --success) _emoji="✅"; _title="${2:-Sucesso}"; _body="${3:-}" ;;
  --error)   _emoji="❌"; _title="${2:-Erro}";    _body="${3:-}" ;;
  --warn)    _emoji="⚠️"; _title="${2:-Aviso}";   _body="${3:-}" ;;
  --info)    _emoji="ℹ️";  _title="${2:-Info}";    _body="${3:-}" ;;
  --file)    _file="${2:?--file exige caminho}" ;;
  *)         _emoji="💬"; _title=""; _body="${1:-}" ;;
esac

if [ -n "$_file" ]; then
  if [ ! -f "$_file" ]; then
    echo "arquivo não encontrado: $_file" >&2
    exit 1
  fi
  _post "arquivo" "${_file}" -X POST "${API}/sendDocument" \
    -F "chat_id=${TELEGRAM_CHAT_ID}" -F "document=@${_file}"
  exit $?
fi

mensagem="$(python3 - "$_emoji" "$_title" "$_body" <<'PY'
import html
import sys
emoji, title, body = sys.argv[1:]
# Limita antes do escape para nunca cortar entidade HTML nem a tag do título.
body = body[:3700]
if title:
    # ``quote=False``: o texto não vai em atributo, e o Telegram mostrava o
    # apóstrofo escapado como ``&#x27;`` (AUD-50).
    print(f"{html.escape(emoji, quote=False)} <b>{html.escape(title[:200], quote=False)}</b>" +
          (f"\n\n{html.escape(body, quote=False)}" if body else ""))
else:
    print(f"{html.escape(emoji, quote=False)} {html.escape(body, quote=False)}")
PY
)"

payload="$(python3 - "$TELEGRAM_CHAT_ID" "$mensagem" <<'PY'
import json
import sys
print(json.dumps({
    "chat_id": sys.argv[1],
    "text": sys.argv[2],
    "parse_mode": "HTML",
    "disable_web_page_preview": True,
}, ensure_ascii=False))
PY
)"

_post "texto" "${_emoji} ${_title}: ${_body}" -X POST "${API}/sendMessage" \
  -H "Content-Type: application/json" -d "$payload"
