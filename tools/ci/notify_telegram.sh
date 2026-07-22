#!/usr/bin/env bash
# Notificador Telegram para o pipeline StreamWorks.
# Uso:
#   notify_telegram.sh "Mensagem simples"
#   notify_telegram.sh --success "Título" "Corpo"
#   notify_telegram.sh --error "Título" "Detalhes"
#   notify_telegram.sh --file /opt/streamworks/data/reports/2026-07-13/dashboard.html
#
# Credenciais são lidas de /opt/streamworks/.env (TELEGRAM_BOT_TOKEN e
# TELEGRAM_CHAT_ID). Não há fallback hardcoded — segurança primeiro.

set -euo pipefail

ENV_FILE="${STREAMWORKS_ENV_FILE:-/opt/streamworks/.env}"
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$ENV_FILE"
  set +a
fi

: "${TELEGRAM_BOT_TOKEN:?TELEGRAM_BOT_TOKEN ausente em $ENV_FILE}"
: "${TELEGRAM_CHAT_ID:?TELEGRAM_CHAT_ID ausente em $ENV_FILE}"

API="https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}"

# Auditoria local: a Bot API não expõe histórico do que o bot enviou, então
# cada envio é registrado aqui com timestamp.
SENT_LOG="${STREAMWORKS_TELEGRAM_LOG:-/opt/streamworks/logs/telegram-sent.log}"

_registra_envio() {
  # single-line no log: quebras viram "\n" literais
  printf '%s | %s\n' "$(date -Is)" "$(printf '%s' "$1" | tr '\n' ' ')" \
    >> "$SENT_LOG" 2>/dev/null || true
}

_mode="Markdown"
_file=""
case "${1:-}" in
  --success) _emoji="✅"; _title="${2:-Sucesso}"; _body="${3:-}";;
  --error)   _emoji="❌"; _title="${2:-Erro}";    _body="${3:-}";;
  --warn)    _emoji="⚠️"; _title="${2:-Aviso}";   _body="${3:-}";;
  --info)    _emoji="ℹ️";  _title="${2:-Info}";    _body="${3:-}";;
  --file)    _file="${2:?--file exige caminho}"; shift 2;;
  *)         _emoji="💬"; _title=""; _body="${1:-}";;
esac

_envia_texto() {
  local texto="$1"
  _registra_envio "texto: ${texto}"
  curl -sS --max-time 30 -X POST "${API}/sendMessage" \
    -H "Content-Type: application/json" \
    -d "$(python3 -c "import json,sys; print(json.dumps({'chat_id': int('${TELEGRAM_CHAT_ID}'), 'text': sys.argv[1], 'parse_mode': 'Markdown', 'disable_web_page_preview': True}, ensure_ascii=False))" "$texto")" \
    >/dev/null
}

_envia_arquivo() {
  local arquivo="$1"
  _registra_envio "arquivo: ${arquivo}"
  curl -sS --max-time 120 -X POST "${API}/sendDocument" \
    -F "chat_id=${TELEGRAM_CHAT_ID}" \
    -F "document=@${arquivo}" \
    >/dev/null
}

if [ -n "$_file" ]; then
  if [ -f "$_file" ]; then
    _envia_arquivo "$_file"
  else
    echo "arquivo não encontrado: $_file" >&2
    exit 1
  fi
  exit 0
fi

# Monta a mensagem em Markdown (limite ~4096 chars — truncamos por segurança).
if [ -n "$_title" ]; then
  mensagem="${_emoji} *${_title}*"
  [ -n "$_body" ] && mensagem="${mensagem}

${_body}"
else
  mensagem="${_emoji} ${_body}"
fi

# Trunca em 4000 chars para deixar margem do Markdown.
if [ "${#mensagem}" -gt 4000 ]; then
  mensagem="${mensagem:0:3990}…"
fi

_envia_texto "$mensagem"
