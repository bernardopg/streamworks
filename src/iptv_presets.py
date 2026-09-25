"""Shared validation presets; network and decoder concurrency are independent.

Sweet-spot presets (calibrados nos runs 2026-09-03/05 e recalibrados nos
runs 2026-09-04/09):
- ``sweet-full`` (32w/14s): 24/16 ficou 2h48m–2h59m nas fulls de 09-07/09-08
  sem ganho de válidos sobre o overpowered quando o cache é semeado. 32
  workers elevam o inflight a 128 (abaixo dos 224 do overpowered, que rodou
  2x sem OOM nem colapso de DNS) e 14s de timeout cortam a cauda do 16s sem
  perder os lentos que o timeout adaptativo já fail-fast a 12s.
- ``sweet-daily`` (16w/18s): o 24s esticava a cauda dos ~2k timeouts/run dos
  dailies da tarde (2h16m–3h45m) sem recuperar válidos; 18s mantém o teto de
  64 inflight do thorough. O timeout de 60s do overnight não agrega nada
  sobre 30s (probe ffmpeg tetado em IPTV_ACTIVE_PROBE_TIMEOUT=30s).
"""

VALIDATION_PRESETS: dict[str, dict[str, int]] = {
    "fast": {"workers": 64, "timeout": 5},
    "turbo": {"workers": 96, "timeout": 4},
    "max": {"workers": 128, "timeout": 4},
    "overpowered": {"workers": 56, "timeout": 12},
    "moderate": {"workers": 32, "timeout": 15},
    "balanced": {"workers": 12, "timeout": 20},
    "thorough": {"workers": 16, "timeout": 30},
    "overnight": {"workers": 8, "timeout": 60},
    "tor": {"workers": 8, "timeout": 30},
    "sweet-full": {"workers": 32, "timeout": 14},
    "sweet-daily": {"workers": 16, "timeout": 18},
}
DEFAULT_FULL_PRESET = "sweet-full"
# Um preset para tudo: daily agendado, /trigger e /full. Em 2026-09-23 o
# sweet-full publicou 18.208 streams contra 10.884 do sweet-daily no mesmo dia.
DEFAULT_PIPELINE_PRESET = DEFAULT_FULL_PRESET

# Texto da aba Validar do Hub. Descreve para que cada preset serve, não os
# números (workers/timeout), que a UI já mostra ao lado.
PRESET_DESCRIPTIONS: dict[str, str] = {
    "fast": "Checagem rápida da lista atual. Timeout curto: servidores lentos "
    "saem como inválidos.",
    "turbo": "Mais paralelismo que o rápido. Bom com banda sobrando e poucos "
    "hosts lentos.",
    "max": "Paralelismo máximo. Pode saturar DNS e roteador; use só em rede forte.",
    "overpowered": "Perfil pesado das fulls antigas: muita concorrência e "
    "timeout médio.",
    "moderate": "Meio-termo entre velocidade e tolerância a servidores lentos.",
    "balanced": "Pouca concorrência e timeout folgado. Poupa a rede às custas "
    "de tempo.",
    "thorough": "Validação cuidadosa: recupera streams lentos, mas demora mais.",
    "overnight": "Para rodar de madrugada: timeout longo e baixa concorrência.",
    "tor": "Valida pelo proxy SOCKS do Tor configurado em Configurações. "
    "Lento por natureza.",
    "sweet-full": "Padrão do daily, do /trigger e da full semanal: melhor "
    "relação válidos/tempo medida.",
    "sweet-daily": "Versão leve do sweet-full: menos workers e timeout maior, "
    "segura a cauda de timeouts da tarde.",
}
