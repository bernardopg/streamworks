"""O transcode de último recurso repara vídeo corrompido em vez de copiá-lo.

`-c:v copy` existe para poupar CPU e está certo quando o defeito é só de áudio.
Mas o transcode só é alcançado depois que hls.js e o relay MPEG-TS falharam: se
a origem entrega H.264 quebrado, copiar propaga o mesmo defeito e o Chromium
recusa de novo (`bufferAppendError` no MSE, `MEDIA_ERR_DECODE` no <video>). Foi
o que manteve o Sport TV + FHD sem tocar em nenhum caminho.
"""

from __future__ import annotations

import subprocess

import control_room_server as crs

# stderr real do Sport TV + FHD durante a janela de diagnóstico.
STDERR_QUEBRADO = "\n".join(
    [
        "[h264 @ 0x561ac12da580] mmco: unref short failure",
        "    Last message repeated 1 times",
        "[h264 @ 0x561ac12da580] number of reference frames (0+5) exceeds max "
        "(4; probably corrupt input), discarding one",
        "[h264 @ 0x561ac12da580] mmco: unref short failure",
        "    Last message repeated 1 times",
    ]
)

# stderr dos canais saudáveis (Sport TV 02 FHD, Premiere 01 Clubes FHD).
STDERR_SAUDAVEL = "\n".join(
    [
        "[hls @ 0x55] Opening 'http://origem.test/seg_1.ts' for reading",
        "[hls @ 0x55] Opening 'http://origem.test/seg_2.ts' for reading",
    ]
)


class _Runtime:
    """Runtime que devolve um stderr fixo para o diagnóstico."""

    def __init__(self, stderr: str = "", *, explode: Exception | None = None) -> None:
        self.stderr = stderr
        self.explode = explode
        self.calls: list[list[str]] = []

    def find_binary(self, name: str) -> str:
        return f"/usr/bin/{name}"

    def run(self, cmd, **_kwargs):
        self.calls.append(list(cmd))
        if self.explode:
            raise self.explode
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr=self.stderr)


def test_conta_queixas_expandindo_o_resumo_do_ffmpeg():
    # 2 'mmco' + 2 repetições + 1 'exceeds max'.
    assert crs._count_damage_markers(STDERR_QUEBRADO) == 5
    assert crs._count_damage_markers(STDERR_SAUDAVEL) == 0


def test_repeticao_so_conta_quando_segue_uma_queixa():
    """'Last message repeated' após linha inofensiva não é dano de vídeo."""
    ruido = "[hls @ 0x55] Opening 'seg.ts'\nLast message repeated 90 times"
    assert crs._count_damage_markers(ruido) == 0


def test_origem_quebrada_e_marcada_para_recodificacao():
    runtime = _Runtime(STDERR_QUEBRADO)
    assert (
        crs._video_bitstream_is_damaged(
            "/usr/bin/ffmpeg", "http://origem.test/live.m3u8", runtime=runtime
        )
        is True
    )
    # O diagnóstico não pode gravar arquivo nem rodar indefinidamente.
    cmd = runtime.calls[0]
    assert cmd[-3:] == ["-f", "null", "-"]
    assert "-t" in cmd


def test_origem_saudavel_mantem_o_caminho_barato():
    runtime = _Runtime(STDERR_SAUDAVEL)
    assert (
        crs._video_bitstream_is_damaged(
            "/usr/bin/ffmpeg", "http://origem.test/live.m3u8", runtime=runtime
        )
        is False
    )


def test_queixa_isolada_nao_dispara_recodificacao_de_1080p():
    runtime = _Runtime("[h264 @ 0x1] mmco: unref short failure")
    assert (
        crs._video_bitstream_is_damaged(
            "/usr/bin/ffmpeg", "http://origem.test/live.m3u8", runtime=runtime
        )
        is False
    )


def test_diagnostico_que_falha_nao_bloqueia_o_fallback():
    """Timeout ou ffmpeg ausente devolve o caminho barato, nunca uma exceção."""
    for erro in (subprocess.TimeoutExpired("ffmpeg", 16), OSError("sem ffmpeg")):
        runtime = _Runtime(explode=erro)
        assert (
            crs._video_bitstream_is_damaged(
                "/usr/bin/ffmpeg", "http://origem.test/live.m3u8", runtime=runtime
            )
            is False
        )


def test_sessao_de_transcode_recodifica_video_quando_a_origem_esta_quebrada(
    tmp_path, monkeypatch
):
    """Regressão de ponta a ponta: H.264 danificado vira libx264, não copy."""
    monkeypatch.setattr(crs, "TRANSCODE_HLS_DIR", tmp_path / "hls")
    monkeypatch.setattr(crs, "_probe_codecs", lambda *_a, **_k: ("h264", "aac"))
    lancados: list[list[str]] = []

    class _Popen:
        def __init__(self, cmd, **_kwargs) -> None:
            lancados.append(list(cmd))
            self.pid = 4242

        def poll(self):
            return None

    monkeypatch.setattr(crs.subprocess, "Popen", _Popen)

    for danificado, esperado in ((True, "libx264"), (False, "copy")):
        lancados.clear()
        crs._transcode_sessions.clear()
        monkeypatch.setattr(
            crs, "_video_bitstream_is_damaged", lambda *_a, **_k: danificado
        )
        crs._get_or_start_transcode_session(
            "/usr/bin/ffmpeg", f"http://origem.test/{danificado}.m3u8"
        )
        cmd = lancados[0]
        assert cmd[cmd.index("-c:v") + 1] == esperado
        # O áudio já era AAC: recodificar sem motivo custaria CPU à toa.
        assert cmd[cmd.index("-c:a") + 1] == "copy"
