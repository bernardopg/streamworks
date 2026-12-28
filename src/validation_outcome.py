"""Classificação única do resultado da validação (AUD-20).

O resultado de cada URL é ``(ok, detail)``: o ``detail`` é o texto curto que o
validate grava e que cache, catálogo, cofre e relatórios leem. Até 2026-12-15
cada leitor tinha a própria regra sobre esse texto: o validate dizia
``dead_http`` onde o índice de canais dizia ``http``, ``transient`` onde ele
dizia ``timeout``, e o gate da full combinava outros números. O mesmo run
saía com três totais de "transitório".

Este módulo é a definição única. Quem precisa saber se uma URL foi testada,
se a falha é transitória, qual a classe dela ou por que ela saiu do catálogo
pergunta aqui:

- ``is_untested_skip``: o stream não chegou a ser testado (prefiltro, circuito
  aberto, DRM sem player, descanso no cofre);
- ``is_transient``: a falha merece retry; é "não sei", não "morto";
- ``classify``: a classe operacional (``functional``, ``not_tested``,
  ``transient``, ``dead_http``, ``notice_slate``...);
- ``loss_reason``: o motivo da perda no índice de canais e no funil do país,
  derivado da classe, com o descanso no cofre separado;
- ``transient_total``: o total de transitórios de um relatório de validação.

Só biblioteca padrão: o índice, o funil e o gate importam sem carregar o
pipeline.
"""

from __future__ import annotations

from collections.abc import Mapping

from notice_slates import is_slate_detail

#: Prefixos do detalhe de um stream que não foi testado no run.
SKIP_PREFIXES = (
    "[host-prefilter]",
    "[circuit-breaker]",
    "[unsupported-drm]",
    "[vault]",
)
#: Prefixo do stream que descansa no cofre (rejeitado em runs anteriores).
VAULT_PREFIX = "[vault]"

#: Falha de conexão: o host não respondeu. Um ``http=404`` prova que ele vive;
#: um ``timeout`` ou ``=000`` prova o oposto. Alimenta o circuito por host.
HOST_DOWN_MARKERS = (
    "timeout",
    "timed out",
    "=000",
    "exception:",
    "connection",
    "refused",
    "failed to resolve",
    "name or service not known",
    "network is unreachable",
    "no route to host",
    "server disconnected",
)

#: Respostas que pedem nova tentativa: o servidor está ocupado, não o stream morto.
TRANSIENT_MARKERS = (
    "http=429",
    "http=500",
    "http=502",
    "http=503",
    "http=504",
    "rate_limit",
    "rate-limited",
    "http_5xx",
    "transient",
)

#: Classes que não são perda do stream: funciona, não foi testado ou é DRM.
NOT_A_LOSS = frozenset({"functional", "not_tested", "unsupported_drm"})

#: Saúde de URL no índice de canais que conta como "funcionando": o publicado
#: (``functional``), com ou sem risco (``at_risk``).
INDEX_WORKING = frozenset({"ok", "instavel"})

#: Motivo de perda de quem descansa no cofre.
VAULT_REASON = "cofre"

#: Pulos que tiveram um teste fresco inconclusivo antes (2ª passagem com o
#: circuito aberto, AUD-03): entram no total de transitórios, nunca como falha.
RETRY_NOT_TESTED = ("retry_circuit",)


def is_host_down(detail: str) -> bool:
    """O detalhe mostra falha de conexão (host inacessível), não resposta HTTP."""
    lowered = (detail or "").lower()
    return any(marker in lowered for marker in HOST_DOWN_MARKERS)


def is_untested_skip(detail: str) -> bool:
    """O stream não chegou a ser testado no run.

    Vale para o prefiltro por host, o circuito aberto, o DRM sem player e o
    descanso no cofre. A histerese, o catálogo (``skipped``) e o relatório
    (``not_tested``) usam esta mesma regra.
    """
    text = detail or ""
    return text.startswith(SKIP_PREFIXES) or "failure=skipped_host" in text


def is_transient(detail: str) -> bool:
    """A falha merece uma nova tentativa: host fora do ar, 5xx ou 429.

    4xx, autenticação e conteúdo inválido são vereditos definitivos.
    """
    lowered = (detail or "").lower()
    if any(marker in lowered for marker in HOST_DOWN_MARKERS):
        return True
    return any(marker in lowered for marker in TRANSIENT_MARKERS)


def is_inconclusive(detail: str) -> bool:
    """A falha não permite concluir que o stream morreu.

    É o transitório mais o pulo pelo circuito do host: a histerese segura no
    publicado quem caiu assim. Até 2026-12-15 a histerese tinha lista própria
    e não via ``http_5xx``, ``rate-limited`` nem ``transient``, que o validate
    já tratava como transitórios.
    """
    text = detail or ""
    return (
        is_transient(text)
        or "[circuit-breaker]" in text
        or "skipped_host" in text.lower()
    )


def classify(ok: bool, detail: str, *, drm: bool = False) -> str:
    """Classe operacional estável do resultado; o detalhe bruto fica no relatório.

    ``drm`` diz se a entrada declara DRM (``entry_uses_drm`` no pipeline).
    """
    lowered = (detail or "").casefold()
    if ok:
        return "functional"
    if drm or "unsupported-drm" in lowered:
        return "unsupported_drm"
    if is_untested_skip(detail):
        return "not_tested"
    if is_slate_detail(detail):
        # O servidor respondeu com um vídeo de aviso no lugar do canal.
        return "notice_slate"
    if is_transient(detail):
        return "transient"
    if "401" in lowered:
        return "auth_required"
    if "403" in lowered:
        return "headers_or_geo_blocked"
    if "451" in lowered or "geo" in lowered:
        return "geo_blocked"
    if (
        "content_invalid" in lowered
        or "invalid hls" in lowered
        or "html response" in lowered
    ):
        return "content_invalid"
    if "segment_http=4" in lowered:
        # AUD-05: o manifesto respondeu; 4xx só no segmento não prova morte.
        # Vem antes de ``dead_http`` porque ``segment_http=404`` contém
        # ``http=404`` e levava a URL ao descanso definitivo do cofre.
        return "segment_4xx"
    if any(marker in lowered for marker in ("http=404", "http=410", "http_4xx")):
        return "dead_http"
    if any(
        marker in lowered for marker in ("ffmpeg", "invalid data", "decoder", "codec")
    ):
        return "decoder_failure"
    return "other_failure"


def catalog_status(ok: bool, detail: str) -> str:
    """Status gravado no catálogo: ``ok``, ``failed`` ou ``skipped``."""
    if ok:
        return "ok"
    return "skipped" if is_untested_skip(detail) else "failed"


def loss_reason(detail: str) -> str:
    """Por que a URL saiu do publicado, com a mesma classe do validate.

    O descanso no cofre vira ``cofre``, porque o índice o mostra à parte
    ("Descansando no cofre"); o resto é a classe de ``classify``.
    """
    if (detail or "").startswith(VAULT_PREFIX):
        return VAULT_REASON
    return classify(False, detail)


def _count(mapping: object, key: str) -> int:
    if not isinstance(mapping, Mapping):
        return 0
    try:
        return int(mapping.get(key, 0) or 0)
    except (TypeError, ValueError):
        return 0


def transient_total(validation: Mapping[str, object]) -> int:
    """Transitórios sem veredito num relatório de validação.

    É a classe ``transient`` de ``failure_classes`` (o que terminou o run sem
    veredito) mais os pulos da 2ª passagem que tiveram um teste fresco
    inconclusivo (``retry_circuit``). ``transient_unresolved`` conta só o que
    foi adiado para a 2ª passagem, então nunca passa deste total; relatório
    antigo sem ``failure_classes`` cai nele.
    """
    reasons = validation.get("not_tested_reasons")
    classified = _count(validation.get("failure_classes"), "transient") + sum(
        _count(reasons, key) for key in RETRY_NOT_TESTED
    )
    return max(classified, _count(validation, "transient_unresolved"))


def ok_agreement(
    validation: Mapping[str, object], index_health: Mapping[str, object]
) -> dict[str, int]:
    """Publicado pelo validate contra URLs funcionando no índice, do mesmo run.

    ``index_health`` é a contagem por URL de cada saúde do índice, antes de
    juntar as cópias do mesmo stream num card. As duas contas usam a mesma
    definição de "ok", então a diferença é zero quando nada se perdeu.
    """
    published = _count(validation, "published")
    working = sum(_count(index_health, health) for health in sorted(INDEX_WORKING))
    return {
        "validate_publicadas": published,
        "indice_funcionando": working,
        "diferenca": working - published,
    }
