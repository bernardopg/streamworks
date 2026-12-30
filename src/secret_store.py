"""Credenciais locais. Só metadados saem pela API e pela auditoria."""

from __future__ import annotations

import os
from pathlib import Path

import runtime_config

FILE_NAME = "runtime_secrets.json"
CONTROL = "IPTV_CONTROL_TOKEN"
CATALOG = "IPTV_CATALOG_READ_TOKENS"
SECRETS = {
    "TELEGRAM_BOT_TOKEN": (
        "Bot do Telegram",
        "Token do bot de operação e alertas.",
        "immediate",
    ),
    "TMDB_API_TOKEN": (
        "TMDB",
        "Token de leitura das fichas de filmes e séries.",
        "next_run",
    ),
    "PLAYLIST_TOKEN": (
        "Playlist",
        "Sincronize a credencial no gateway externo e recrie o serviço.",
        "restart",
    ),
    "TRAKT_CLIENT_ID": (
        "Trakt: Client ID",
        "Identificador do aplicativo que você cria na sua conta do Trakt.",
        "immediate",
    ),
    "TRAKT_CLIENT_SECRET": (
        "Trakt: Client Secret",
        "Segredo do mesmo aplicativo. Deixe ausente se o Trakt não deu um.",
        "immediate",
    ),
    "SIMKL_CLIENT_ID": (
        "SIMKL: Client ID",
        "Identificador do aplicativo que você cria na sua conta do SIMKL.",
        "immediate",
    ),
    # ADD-07: contas debrid do usuário, também no cartão da tela de Addons.
    **{
        key: (name, f"Chave de API da conta {name}, para tocar torrents.", "immediate")
        for key, name in (
            ("REALDEBRID_API_KEY", "Real-Debrid"),
            ("ALLDEBRID_API_KEY", "AllDebrid"),
            ("PREMIUMIZE_API_KEY", "Premiumize"),
            ("TORBOX_API_KEY", "TorBox"),
        )
    },
    # ADD-21: endereço, e não senha, mas diz onde fica uma máquina da rede.
    "ACESTREAM_ENGINE_URL": (
        "Motor AceStream",
        "Endereço do seu motor AceStream, como http://maquina:6878.",
        "immediate",
    ),
    CATALOG: ("Catálogo", "Tokens de leitura separados por vírgula.", "immediate"),
    CONTROL: (
        "Controle",
        "A troca invalida a credencial anterior. Guarde o novo token.",
        "immediate",
    ),
}


def path_for(config_dir: Path) -> Path:
    # O publicador replica config/ inteira para outro host. Credenciais ficam
    # no volume data/ local, fora tanto do rsync de config quanto do Git.
    return config_dir.parent / "data" / FILE_NAME


def hub_owns_control() -> bool:
    """O Hub desktop sorteia o token a cada início e o passa ao backend.

    Um token gravado aqui venceria o do Electron no próximo início e trancaria
    o app fora do próprio backend. ``IPTV_BOOT_ID`` só existe nesse caso.
    """
    return bool(os.environ.get("IPTV_BOOT_ID", "").strip())


def overrides(config_dir: Path) -> dict[str, str]:
    raw = runtime_config.read(path_for(config_dir))
    ignored = {CONTROL} if hub_owns_control() else set()
    return {
        key: item["value"]
        for key, item in raw.items()
        if key in SECRETS
        and key not in ignored
        and isinstance(item, dict)
        and isinstance(item.get("value"), str)
        and item["value"]
    }


def get(config_dir: Path, key: str, fallback: str = "") -> str:
    return overrides(config_dir).get(key, os.environ.get(key, fallback))


def describe(config_dir: Path, key: str) -> dict:
    label, help_text, apply = SECRETS[key]
    item = runtime_config.read(path_for(config_dir)).get(key)
    source = (
        "ui"
        if isinstance(item, dict) and item.get("value")
        else "env"
        if os.environ.get(key, "").strip()
        else ""
    )
    return dict(
        key=key,
        label=label,
        help=help_text,
        defined=bool(source),
        source=source,
        updated_at=item.get("updated_at", "") if isinstance(item, dict) else "",
        revocable=key != CONTROL and source == "ui",
        apply=apply,
    )


def change(config_dir: Path, data: dict) -> dict:
    key = data.get("key")
    action = data.get("action")
    if (
        not isinstance(key, str)
        or key not in SECRETS
        or action not in ("set", "revoke")
    ):
        return {"ok": False, "error": "Chave ou ação inválida."}
    if action == "revoke" and key == CONTROL:
        return {
            "ok": False,
            "error": "Para preservar o acesso, troque o token de controle em vez de revogá-lo.",
        }
    if key == CONTROL and hub_owns_control():
        return {
            "ok": False,
            "error": "O Hub desktop gera o token de controle a cada início; não há o que trocar.",
        }
    value = data.get("value", "") if action == "set" else ""
    if action == "set" and (
        not isinstance(value, str)
        or not value.isascii()
        or not value.isprintable()
        or not value.strip()
        or len(value) > 4096
        or any(not part.strip() for part in value.split(","))
    ):
        return {
            "ok": False,
            "error": "Informe uma credencial válida, sem quebras de linha.",
        }
    path = path_for(config_dir)
    with runtime_config.locked(config_dir):
        raw = runtime_config.read(path, strict=True)
        runtime_config.write(
            path,
            {**raw, key: {"value": value.strip(), "updated_at": runtime_config.now()}},
        )
        return {"ok": True, "secret": describe(config_dir, key)}
