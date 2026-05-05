"""FreshRSS client retry behavior tests."""

import httpx

from services.freshrss import client


def test_request_with_retry_succeeds_after_transient_connect_error(monkeypatch):
    attempts = {"count": 0}

    def fake_request(method, url, **kwargs):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise httpx.ConnectError("temporary failure")
        return httpx.Response(200, text="Auth=test-token", request=httpx.Request(method, url))

    monkeypatch.setattr(client.httpx, "request", fake_request)

    response = client._request_with_retry("POST", "http://freshrss.local/login", timeout=5)

    assert response.status_code == 200
    assert attempts["count"] == 3


def test_request_with_retry_raises_after_exhausting_retries(monkeypatch):
    attempts = {"count": 0}

    def fake_request(method, url, **kwargs):
        attempts["count"] += 1
        raise httpx.ConnectError("still down")

    monkeypatch.setattr(client.httpx, "request", fake_request)

    try:
        client._request_with_retry("GET", "http://freshrss.local/api", timeout=5)
    except httpx.ConnectError as exc:
        assert str(exc) == "still down"
    else:
        raise AssertionError("expected ConnectError")

    assert attempts["count"] == 3
