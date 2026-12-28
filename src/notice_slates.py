"""Placas de aviso que respondem no lugar do canal.

Um painel com o canal fora do ar não devolve erro: entrega um vídeo curto com
"OFFLINE" ou "Stream Not on Air". A Pluto TV fez o mesmo ao encerrar o serviço
em alguns países. O vídeo abre e decodifica, então preflight e ffmpeg
aprovavam. Em 2026-12-27 eram cerca de 540 dos 11.110 publicados.

Só entra aqui placa vista na tela. São dois sinais:

- o caminho do segmento, quando o próprio provedor nomeia o clipe de aviso;
- o primeiro quadro-chave H.264. O painel refaz o empacotamento MPEG-TS a cada
  pedido, e o hash do arquivo muda; o quadro codificado é sempre o mesmo.

Para incluir uma placa nova, passe os primeiros bytes do vídeo por
``keyframe_digest``. Só biblioteca padrão.
"""

from __future__ import annotations

import hashlib
import re

#: Bytes do vídeo que bastam para achar o quadro-chave de uma placa.
HEAD_BYTES = 4096
#: Marca da placa no detalhe da validação, seguida do nome dela.
DETAIL_PREFIX = "notice_slate="

_PACKET = 188
_KEYFRAME_BYTES = 1024
# Nome sem as palavras que ``validation_outcome`` lê como falha transitória.
_KEYFRAMES = {
    "66893092bd3d9565e3fed8b9ac9acfdb79313f393a34d13b302717431e5ad59b": "canal_fora_do_ar",
    "6a17aab21e99b52fa4041d08ae45e8cf08be4c19c38333e399587733bfaaa2e9": "stream_not_on_air",
    # A mesma placa, quando o painel começa pelo segundo trecho do laço.
    "30a4cb76763c36712e86bc117f8c63c85c9b64465b68dde07eca3a766c583978": "stream_not_on_air",
}
_SEGMENT_PATHS = ((re.compile(r"_takedownslates?_", re.I), "servico_encerrado"),)
# Início de um quadro IDR: código de início e NAL do tipo 5.
_IDR = re.compile(b"\x00\x00\x01[\x25\x45\x65]")


def is_mpeg_ts(body: bytes) -> bool:
    return body[:1] == b"G" and body[_PACKET : _PACKET + 1] in (b"G", b"")


def _video_payload(body: bytes) -> bytes:
    """Fluxo elementar do primeiro PID de vídeo, sem os cabeçalhos TS e PES."""
    video_pid = -1
    payload = bytearray()
    for start in range(0, len(body) - _PACKET + 1, _PACKET):
        packet = body[start : start + _PACKET]
        if packet[0] != 0x47:
            break
        control = packet[3] >> 4 & 3
        offset = 5 + packet[4] if control & 2 else 4
        data = packet[offset:]
        if not control & 1 or not data:
            continue
        pid = (packet[1] & 0x1F) << 8 | packet[2]
        if packet[1] & 0x40 and data[:3] == b"\x00\x00\x01" and len(data) > 9:
            if video_pid < 0 and 0xE0 <= data[3] <= 0xEF:
                video_pid = pid
            data = data[9 + data[8] :]
        if pid == video_pid:
            payload += data
    return bytes(payload)


def keyframe_digest(body: bytes) -> str:
    """Hash do começo do primeiro quadro-chave; vazio se ele não coube no trecho."""
    if not is_mpeg_ts(body):
        return ""
    video = _video_payload(body)
    found = _IDR.search(video)
    if found is None or len(video) - found.start() < _KEYFRAME_BYTES:
        return ""
    frame = video[found.start() : found.start() + _KEYFRAME_BYTES]
    return hashlib.sha256(frame).hexdigest()


def slate_in_video(body: bytes) -> str:
    """Nome da placa que o vídeo mostra, ou vazio."""
    return _KEYFRAMES.get(keyframe_digest(body), "")


def slate_in_playlist(text: str) -> str:
    """Nome da placa que a playlist HLS toca, ou vazio."""
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            for pattern, name in _SEGMENT_PATHS:
                if pattern.search(line):
                    return name
    return ""


def is_slate_detail(detail: str) -> bool:
    """A placa é o resultado do último teste, não só do primeiro (``first=``)."""
    return DETAIL_PREFIX in (detail or "").split("first=", 1)[0]
