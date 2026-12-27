"""Contratos isolados para a mutação do pipeline e das rotas do Control Room."""

from unittest.mock import Mock, call

import control_room_server as server
import iptv_pipeline as pipeline
import runtime_settings


def test_host_boundary():
    blocked = {"teste.invalid"}
    assert pipeline.is_host_blocked("teste.invalid", blocked)
    assert pipeline.is_host_blocked("a.b.teste.invalid", blocked)
    assert not pipeline.is_host_blocked("outroteste.invalid", blocked)
    assert not pipeline.is_host_blocked("teste.invalid.a", blocked)


def test_playlist_separator():
    for attrs in [
        '"a,b"',
        'logo="a' + chr(92) * 3 + '",b"',
        "-1",
        r'logo="a\",b"',
        r'logo="a\\"',
        'grupo="a,b"',
        "",
    ]:
        assert pipeline._split_extinf_body(attrs + ",A,B") == (attrs, "A,B")
    assert pipeline._split_extinf_body('a="b,c"') == ('a="b,c"', "")


def test_calendar_fallback():
    assert runtime_settings.job_calendars(
        {"STREAMWORKS_CADENCE_DAILY": "8h", "STREAMWORKS_CADENCE_FULL": "inválido"}
    ) == {
        "daily": ("*-*-* 04,12,20:00", False),
        "full": ("Wed *-*-* 12:00", True),
        "vod": ("Sun *-*-* 12:00", True),
    }


def test_transcode_repeated_damage():
    assert server._count_damage_markers("") == 0
    assert server._count_damage_markers("Last message repeated 8 times\nOK") == 0
    assert (
        server._count_damage_markers(
            "Corrupt data\nLast message repeated 12 times\nNo frame!\nok\nLast message repeated 2 times"
        )
        == 14
    )


def test_mutating_routes(monkeypatch):
    control = Mock(return_value=False)
    device = Mock(return_value=True)
    monkeypatch.setattr(server, "_authorized_control", control)
    monkeypatch.setattr(server, "_device_authorized", device)
    handler = object()
    assert server._authorized_mutation(handler, "/api/state") is True
    assert server._authorized_mutation(handler, "/api/preferences") is True
    control.assert_not_called()
    assert server._authorized_mutation(handler, "/api/stop") is False
    device.assert_called_once_with(handler, "preferences")
    device.return_value = False
    assert server._authorized_mutation(handler, "/api/preferences") is False
    control.return_value = True
    assert server._authorized_mutation(handler, "/api/preferences") is True
    assert control.call_args_list == [call(handler)] * 3


def test_sources_input():
    validate = server._validate_sources_text
    valid = "  # nota\n  \n A | HTTPS://teste.invalid\nB|http://b.invalid|grupo|nota"
    assert validate(valid) is None
    assert (
        validate(valid + "\nsem")
        == "linha 5: formato invalido, esperado nome|url|grupo|notas"
    )
    assert validate("  |http://a.invalid") == "linha 1: nome vazio"
    assert (
        validate("A|xhttps://a.invalid")
        == "linha 1: url deve comecar com http:// ou https://"
    )


def test_conditional_get(monkeypatch):
    cors, cookie = Mock(), Mock()
    monkeypatch.setattr(server, "_send_cors_headers", cors)
    monkeypatch.setattr(server, "_set_control_cookie", cookie)
    etag = '"abc"'
    for header in ("", '"abcd"', '"ABC"', 'X/"abc"', 'W/"a"'):
        handler = Mock(headers={"If-None-Match": header})
        assert server.not_modified_response(handler, etag) is False
        assert not handler.mock_calls
    assert server.not_modified_response(Mock(spec=[]), etag) is False
    for header, cache in [
        ("*", None),
        ('"a", W/ "abc" ', "private"),
        (etag, None),
        ('"a",W/"abc"', None),
    ]:
        handler = Mock(headers={"If-None-Match": header})
        assert server.not_modified_response(handler, etag, cache) is True
        expected = [call.send_response(304), call.send_header("ETag", etag)]
        if cache:
            expected.append(call.send_header("Cache-Control", cache))
        assert handler.mock_calls == [*expected, call.end_headers()]
        cors.assert_called_with(handler)
        cookie.assert_called_with(handler)


def test_device_scope(monkeypatch, tmp_path):
    verify = Mock(return_value={})
    monkeypatch.setattr(server.device_tokens, "verify", verify)
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)
    assert server._device_authorized(Mock(spec=[]), "catalog") is False
    assert (
        server._device_authorized(
            Mock(headers={"Authorization": "Basic teste"}), "catalog"
        )
        is False
    )
    verify.assert_not_called()
    handler = Mock(headers={"Authorization": "Bearer teste"})
    assert server._device_authorized(handler, "catalog") is True
    verify.assert_called_once_with(tmp_path, "teste", "catalog")
    verify.return_value = None
    assert server._device_authorized(handler, "addons") is False
    verify.side_effect = OSError
    assert server._device_authorized(handler, "catalog") is False


def test_canonical_etag():
    import hashlib

    expected = hashlib.sha256('{"a":"ação","b":2}'.encode()).hexdigest()
    assert server._json_etag({"b": 2, "a": "ação"}) == f'"{expected}"'


def test_job_exports(monkeypatch, tmp_path):
    values = runtime_settings._values(
        {"env": {"STREAMWORKS_CADENCE_DAILY": "8h", "INVALID": "1"}}
    )
    assert values == {"STREAMWORKS_CADENCE_DAILY": "8h"}
    environment = Mock(return_value={**values, "LABEL": "A B"})
    monkeypatch.setattr(runtime_settings, "job_environment", environment)
    assert (
        runtime_settings.shell_exports(tmp_path)
        == "export STREAMWORKS_CADENCE_DAILY=8h\nexport LABEL='A B'\n"
    )
    environment.assert_called_once_with(tmp_path)
