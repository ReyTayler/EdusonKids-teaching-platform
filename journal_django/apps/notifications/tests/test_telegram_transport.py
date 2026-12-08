"""Тесты транспорта: разбор ответов Telegram. Сеть замокана."""
from __future__ import annotations

from unittest.mock import patch

import requests
from django.test import override_settings

from apps.notifications import telegram


class _Resp:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict:
        return self._payload


@override_settings(TELEGRAM_BOT_TOKEN='tkn')
def test_ok_response():
    with patch('apps.notifications.telegram.requests.post',
               return_value=_Resp(200, {'ok': True})):
        result = telegram.send_message(chat_id=1, text='привет')
    assert result.ok is True
    assert result.blocked is False


@override_settings(TELEGRAM_BOT_TOKEN='tkn')
def test_blocked_by_user_is_permanent():
    payload = {'ok': False, 'error_code': 403,
               'description': 'Forbidden: bot was blocked by the user'}
    with patch('apps.notifications.telegram.requests.post',
               return_value=_Resp(403, payload)):
        result = telegram.send_message(chat_id=1, text='привет')
    assert result.ok is False
    assert result.blocked is True
    assert result.retry_after is None


@override_settings(TELEGRAM_BOT_TOKEN='tkn')
def test_chat_not_found_is_permanent():
    payload = {'ok': False, 'error_code': 400, 'description': 'Bad Request: chat not found'}
    with patch('apps.notifications.telegram.requests.post',
               return_value=_Resp(400, payload)):
        result = telegram.send_message(chat_id=1, text='привет')
    assert result.blocked is True


@override_settings(TELEGRAM_BOT_TOKEN='tkn')
def test_rate_limit_reports_retry_after():
    payload = {'ok': False, 'error_code': 429, 'description': 'Too Many Requests',
               'parameters': {'retry_after': 7}}
    with patch('apps.notifications.telegram.requests.post',
               return_value=_Resp(429, payload)):
        result = telegram.send_message(chat_id=1, text='привет')
    assert result.ok is False
    assert result.blocked is False
    assert result.retry_after == 7


@override_settings(TELEGRAM_BOT_TOKEN='tkn')
def test_network_error_is_temporary():
    import requests as rq
    with patch('apps.notifications.telegram.requests.post',
               side_effect=rq.ConnectionError('boom')):
        result = telegram.send_message(chat_id=1, text='привет')
    assert result.ok is False
    assert result.blocked is False
    assert result.retry_after is None
    assert 'boom' in result.error


@override_settings(TELEGRAM_BOT_TOKEN='')
def test_missing_token_does_not_call_network():
    with patch('apps.notifications.telegram.requests.post') as post:
        result = telegram.send_message(chat_id=1, text='привет')
    post.assert_not_called()
    assert result.ok is False
    assert result.blocked is False


@override_settings(TELEGRAM_BOT_TOKEN='secret-token')
def test_network_error_does_not_expose_token():
    error = requests.ConnectTimeout('Max retries exceeded with url: /botsecret-token/sendMessage')
    with patch('apps.notifications.telegram.requests.post', side_effect=error):
        result = telegram.send_message(chat_id=1, text='привет')
    assert result.ok is False
    assert 'secret-token' not in result.error


@override_settings(TELEGRAM_BOT_TOKEN='tkn', TELEGRAM_API_BASE='https://relay.example/')
def test_custom_api_base_is_used():
    with patch('apps.notifications.telegram.requests.post',
               return_value=_Resp(200, {'ok': True})) as post:
        telegram.send_message(chat_id=1, text='привет')
    assert post.call_args.args[0] == 'https://relay.example/bottkn/sendMessage'


@override_settings(TELEGRAM_BOT_TOKEN='fake-test-token')
def test_proxy_environment_reaches_requests_adapter():
    """Настоящая подготовка Requests, без сокета и без Telegram."""
    import os
    from requests.adapters import BaseAdapter
    from requests.models import Response

    class CaptureAdapter(BaseAdapter):
        def send(self, request, **kwargs):
            assert kwargs['proxies']['https'] == 'http://proxy.invalid:10809'
            assert kwargs['timeout'] == telegram.TIMEOUT_SECONDS
            response = Response()
            response.status_code = 200
            response._content = b'{"ok": true}'
            return response

        def close(self):
            pass

    with patch.dict(os.environ, {'HTTPS_PROXY': 'http://proxy.invalid:10809',
                                 'NO_PROXY': 'localhost,127.0.0.1'}, clear=True):
        with requests.Session() as session:
            session.mount('https://', CaptureAdapter())
            with patch('apps.notifications.telegram.requests.post', session.post):
                assert telegram.send_message(chat_id=1, text='synthetic').ok


@override_settings(TELEGRAM_BOT_TOKEN='fake-test-token')
def test_proxy_failures_remain_temporary_and_mask_token():
    for error_type in (requests.exceptions.ProxyError, requests.exceptions.InvalidProxyURL,
                       requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout):
        with patch('apps.notifications.telegram.requests.post',
                   side_effect=error_type('proxy failure /botfake-test-token/sendMessage')):
            result = telegram.send_message(chat_id=1, text='synthetic')
        assert not result.ok and not result.blocked
        assert result.retry_after is None
        assert 'fake-test-token' not in result.error
