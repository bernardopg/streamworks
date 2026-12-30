#!/bin/sh
# Pasta que todas as instâncias do app enxergam. O /tmp é próprio de cada
# `flatpak run`: sem isto, um link streamworks:// abriria um segundo Hub sobre o
# mesmo perfil, em vez de avisar o que já está aberto. O backend usa o cache em
# disco (apps/hub/src/main/flatpak.ts).
export TMPDIR="$XDG_RUNTIME_DIR/app/$FLATPAK_ID"
exec zypak-wrapper /app/streamworks-hub/streamworks-hub "$@"
