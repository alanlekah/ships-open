import pytest

from app.ntfy import normalize_server, normalize_topic


def test_topic_ok():
    assert normalize_topic("icon-casino") == "icon-casino"


def test_topic_rejects_url():
    with pytest.raises(ValueError):
        normalize_topic("https://ntfy.sh/icon-casino")


def test_server_allowlist():
    assert normalize_server(None) == "https://ntfy.sh"
    with pytest.raises(ValueError):
        normalize_server("http://127.0.0.1")


def _fake_post(calls, refuse_direct):
    import httpx

    def post(url, **kw):
        calls.append(url)
        if refuse_direct and url.startswith("https://ntfy.sh/"):
            raise httpx.ConnectError("[Errno 101] Network is unreachable")
        return httpx.Response(200, request=httpx.Request("POST", url))

    return post


def test_publish_falls_back_to_the_relay_when_ntfy_refuses_this_host(monkeypatch):
    from app import ntfy

    calls = []
    monkeypatch.setattr(ntfy.httpx, "post", _fake_post(calls, refuse_direct=True))
    monkeypatch.setenv("NTFY_RELAY_URL", "https://relay.example/ntfy-relay/")
    ntfy.publish("icon-casino", "Ship is moving", "body")
    assert calls == [
        "https://ntfy.sh/icon-casino",
        "https://relay.example/ntfy-relay/icon-casino",
    ]


def test_publish_goes_direct_and_without_a_relay_still_raises(monkeypatch):
    import httpx

    from app import ntfy

    calls = []
    monkeypatch.setattr(ntfy.httpx, "post", _fake_post(calls, refuse_direct=False))
    monkeypatch.setenv("NTFY_RELAY_URL", "https://relay.example/ntfy-relay")
    ntfy.publish("icon-casino", "Ship is moving", "body")
    assert calls == ["https://ntfy.sh/icon-casino"]

    monkeypatch.setattr(ntfy.httpx, "post", _fake_post(calls, refuse_direct=True))
    monkeypatch.delenv("NTFY_RELAY_URL")
    with pytest.raises(httpx.ConnectError):
        ntfy.publish("icon-casino", "Ship is moving", "body")


def test_publish_sends_one_copy_via_the_relay_when_rate_limited(monkeypatch):
    import httpx

    from app import ntfy

    calls = []

    def post(url, **kw):
        calls.append(url)
        status = 429 if url.startswith("https://ntfy.sh/") else 200
        return httpx.Response(status, request=httpx.Request("POST", url))

    monkeypatch.setattr(ntfy.httpx, "post", post)
    monkeypatch.setenv("NTFY_RELAY_URL", "https://relay.example/ntfy-relay")
    ntfy.publish("icon-casino", "Ship is moving", "body")
    assert calls == ["https://ntfy.sh/icon-casino", "https://relay.example/ntfy-relay/icon-casino"]


def test_a_rejected_publish_does_not_go_to_the_relay(monkeypatch):
    import httpx

    from app import ntfy

    calls = []

    def post(url, **kw):
        calls.append(url)
        return httpx.Response(400, request=httpx.Request("POST", url))

    monkeypatch.setattr(ntfy.httpx, "post", post)
    monkeypatch.setenv("NTFY_RELAY_URL", "https://relay.example/ntfy-relay")
    with pytest.raises(httpx.HTTPStatusError):
        ntfy.publish("icon-casino", "Ship is moving", "body")
    assert calls == ["https://ntfy.sh/icon-casino"]


def _priority_post(sent, direct_status=429):
    import httpx

    def post(url, headers=None, **kw):
        sent.append(headers["Priority"])
        status = direct_status if url.startswith("https://ntfy.sh/") else 200
        return httpx.Response(status, request=httpx.Request("POST", url))

    return post


def test_publish_never_breaks_through_do_not_disturb(monkeypatch):
    # Priority 4-5 breaks through Do Not Disturb overnight. Alerts stay at the default.
    from app import ntfy

    sent = []
    monkeypatch.setattr(ntfy.httpx, "post", _priority_post(sent))
    monkeypatch.setenv("NTFY_RELAY_URL", "https://relay.example/ntfy-relay")
    ntfy.publish("icon-casino", "Ship is moving", "body")
    for priority in (5, 4, 3, 2, 1):
        ntfy.publish("icon-casino", "Ship is moving", "body", priority=priority)
    # The relay copy carries the same priority as the direct attempt.
    assert sent == ["3", "3", "3", "3", "3", "3", "3", "3", "2", "2", "1", "1"]
    assert ntfy.MAX_PRIORITY == 3


def test_only_an_urgent_publish_goes_out_loud(monkeypatch):
    # Losing the location is the one alert that must be loud.
    from app import ntfy

    sent = []
    monkeypatch.setattr(ntfy.httpx, "post", _priority_post(sent))
    monkeypatch.setenv("NTFY_RELAY_URL", "https://relay.example/ntfy-relay")
    ntfy.publish("icon-casino", "Ship: no location", "body", urgent=True)
    assert sent == ["5", "5"]
    assert ntfy.priority_header(urgent=True) == "5"
    assert ntfy.priority_header(5) == "3"
    assert ntfy.priority_header(4, urgent=False) == "3"


def test_the_ntfy_test_button_stays_under_do_not_disturb(monkeypatch):
    from app import guard, main, ntfy

    guard.reset()
    sent = []
    monkeypatch.setattr(ntfy.httpx, "post", _priority_post(sent, direct_status=200))
    monkeypatch.delenv("NTFY_RELAY_URL", raising=False)
    assert main.ntfy_test(main.TestIn(topic="icon-casino", server="https://ntfy.sh"), owner="anna-browser-0123456789abcdef") == {"ok": True}
    assert sent == ["3"]
