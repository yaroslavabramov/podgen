from concurrent.futures import ThreadPoolExecutor
from threading import Event

from podgen.web.service.traffic import Bucket, Traffic, TrafficLimits

from .browser import client, login, prefix


def test_login_and_action_bursts_are_separate_and_forwarded_headers_are_not_identity(platform, issuer):
    with client(platform) as browser:
        platform.state.traffic.logins = Bucket(1, 60)
        me = login(browser, issuer)
        denied = browser.get("/api/auth/login", headers={"X-Forwarded-For": "10.0.0.11"})
        assert denied.status_code == 429 and denied.headers.get("Retry-After")
        assert denied.headers["cache-control"] == "no-store"
        assert browser.get("/api/session").status_code == 200
        platform.state.traffic.mutations = Bucket(1, 60)
        base = prefix(me) + "/shows"
        assert browser.post(base, json={}).status_code == 422
        other = browser.post(base, json={})
        assert other.status_code == 429 and other.json()["code"] == "request_rate_limited"
        assert browser.get(base).status_code == 200
        assert browser.post("/api/auth/logout").status_code == 204


def test_slow_playback_leaves_capacity_for_interactive_requests(platform, issuer, monkeypatch):
    from uuid import uuid4

    from fastapi.responses import Response

    from podgen.web import playback

    started, resume = Event(), Event()

    def slow(*args):
        started.set()
        assert resume.wait(8)
        return Response(b"requested", media_type="audio/wav")

    monkeypatch.setattr(playback, "episode", slow)
    platform.state.traffic.limits = TrafficLimits(concurrent_requests=2, concurrent_media=1)
    with client(platform) as browser, ThreadPoolExecutor(1) as threads:
        root = prefix(login(browser, issuer))
        path = root + "/episodes/" + str(uuid4()) + "/audio?revision=0"
        future = threads.submit(browser.get, path)
        try:
            assert started.wait(5)
            retry = browser.get(path)
            assert retry.status_code == 503 and retry.headers.get("Retry-After")
            assert browser.get(path.replace("/audio?", "/media?")).status_code == 503
            assert browser.get(root + "/session").status_code == 200
        finally:
            resume.set()
        assert future.result().content == b"requested"
        assert browser.get(path).status_code == 200
        assert platform.state.traffic.active == platform.state.traffic.media == 0


def test_limits_refill_and_are_bounded_across_ipv6_rotation(monkeypatch):
    now = 1.0
    monkeypatch.setattr("podgen.web.service.traffic.monotonic", lambda: now)
    guard = Traffic(TrafficLimits(requests_per_second=1))

    def enter(client):
        return guard.enter(dict(path="/api/session", client=(client, 443)), media=False)

    assert enter("2001:db8::1") is None
    assert enter("2001:db8::2") is None
    assert enter("2001:db8::3") == ("request_rate_limited", 429)
    now += 1
    assert enter("2001:db8::3") is None
    assert enter("2001:db8::4") == ("request_rate_limited", 429)
    bucket = Bucket(1, 60, keys=8)
    for key in range(80):
        assert bucket.consume(key)
    assert not bucket.consume(79) and not bucket.consume(72)
    assert bucket.consume(70)
