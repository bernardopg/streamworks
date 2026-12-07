#!/usr/bin/env bash
# Script rápido para desenvolvimento Android com hot reload
# Uso: ./dev-quick.sh [install|logs|restart|status]

set -euo pipefail

# Pacote do build debug (applicationIdSuffix ".debug"); o release é
# com.streamworks.android e convive com ele no aparelho.
APP_ID="com.streamworks.android.debug"

case "${1:-help}" in
  install)
    echo "Instalando app..."
    ./gradlew installDebug --no-daemon
    # Sem isto o ART verifica as classes em tempo de execução a cada arranque:
    # medido no moto g7, o arranque a frio cai de ~3,4 s para ~1,2 s e o jank de
    # ~4,5% para ~1,2%. Cada `adb install` descarta a compilação; repetir sempre.
    echo "Pré-compilando dex (dexopt)..."
    adb shell cmd package compile -m speed -f "$APP_ID"
    adb shell am start -n "$APP_ID"/com.streamworks.android.MainActivity
    echo "App instalado e iniciado!"
    ;;
  logs)
    echo "Monitorando logs (Ctrl+C para sair)..."
    adb logcat | grep -E "Streamworks|AndroidRuntime|FATAL"
    ;;
  restart)
    echo "Reiniciando app..."
    adb shell am force-stop "$APP_ID"
    adb shell am start -n "$APP_ID"/com.streamworks.android.MainActivity
    echo "App reiniciado!"
    ;;
  status)
    echo "=== Status do dispositivo ==="
    adb devices
    echo ""
    echo "=== Versão instalada ==="
    adb shell dumpsys package "$APP_ID" | grep versionName || echo "App não instalado"
    echo ""
    echo "=== Uso de memória ==="
    adb shell dumpsys meminfo "$APP_ID" | grep -E "TOTAL|Activities" || echo "App não está rodando"
    echo ""
    echo "=== Estado do dexopt (status=run-from-apk significa arranque lento) ==="
    adb shell dumpsys package dexopt | grep -A2 "\[$APP_ID\]" | grep "status=" || true
    ;;
  bench)
    echo "=== Arranque a frio e jank (3 execuções) ==="
    for _ in 1 2 3; do
      adb shell am force-stop "$APP_ID"
      sleep 2
      adb shell am start -W -n "$APP_ID"/com.streamworks.android.MainActivity | grep TotalTime
      sleep 10
      adb shell dumpsys gfxinfo "$APP_ID" |
        grep -E "Janky frames:|99th percentile"
    done
    ;;
  clean)
    echo "Limpando dados do app..."
    adb shell pm clear "$APP_ID"
    echo "Dados limpos!"
    ;;
  *)
    echo "Uso: $0 {install|logs|restart|status|bench|clean}"
    echo ""
    echo "Comandos:"
    echo "  install  - Build, instala, pré-compila e inicia o app"
    echo "  logs     - Monitora logs em tempo real"
    echo "  restart  - Force stop e reinicia o app"
    echo "  status   - Mostra status do dispositivo, app e dexopt"
    echo "  bench    - Mede arranque a frio e jank (3 execuções)"
    echo "  clean    - Limpa todos os dados do app"
    exit 1
    ;;
esac
