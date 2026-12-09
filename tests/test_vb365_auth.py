"""Unit tests for VB365 token refresh/fallback behavior (no network)."""
import pytest
import httpx

from tractorbeeam365 import vb365 as V


def _reset_token():
    V._token["access"] = None
    V._token["refresh"] = None
    V._token["expires_at"] = 0.0


def test_dead_refresh_token_dropped_even_if_password_fallback_also_fails(monkeypatch):
    """When the refresh grant fails (expired refresh token) and the password
    fallback in the same call ALSO fails (e.g. it collides with the token
    endpoint's 1/1s quota), the dead refresh token must still be dropped.
    Otherwise every future call keeps retrying the same known-dead refresh
    token before the password grant, doubling /v8/token traffic and
    perpetuating the quota collision indefinitely."""
    _reset_token()
    V._token["access"] = "stale-access"
    V._token["refresh"] = "dead-refresh"
    V._token["expires_at"] = 0.0  # force a refresh attempt

    calls = []

    def fake_post(url, data=None, headers=None):
        calls.append(data["grant_type"])
        request = httpx.Request("POST", url)
        # Both the refresh grant and the password fallback fail this round
        # (simulating the refresh-token-expired + quota-collision scenario).
        return httpx.Response(429, request=request, text="quota exceeded")

    monkeypatch.setattr(V._client, "post", fake_post)

    with pytest.raises(httpx.HTTPStatusError):
        V.ensure_token()

    assert calls == ["refresh_token", "password"]
    # The dead refresh token must be cleared even though the whole call failed,
    # so the next call doesn't retry it.
    assert V._token["refresh"] is None

    # Next call: token endpoint recovers. Only ONE request (password grant)
    # should be needed -- not a wasted refresh-grant retry first.
    calls.clear()

    def fake_post_recovered(url, data=None, headers=None):
        calls.append(data["grant_type"])
        request = httpx.Request("POST", url)
        return httpx.Response(
            200, request=request,
            json={"access_token": "new-access", "refresh_token": "new-refresh",
                  "expires_in": 3600},
        )

    monkeypatch.setattr(V._client, "post", fake_post_recovered)
    V.ensure_token()

    assert calls == ["password"]
    assert V._token["access"] == "new-access"
    assert V._token["refresh"] == "new-refresh"


def test_successful_refresh_skips_password_grant(monkeypatch):
    """A valid, non-expired refresh token should be used as-is without
    falling back to the password grant."""
    _reset_token()
    V._token["access"] = "stale-access"
    V._token["refresh"] = "good-refresh"
    V._token["expires_at"] = 0.0

    calls = []

    def fake_post(url, data=None, headers=None):
        calls.append(data["grant_type"])
        request = httpx.Request("POST", url)
        return httpx.Response(
            200, request=request,
            json={"access_token": "refreshed-access", "refresh_token": "good-refresh",
                  "expires_in": 3600},
        )

    monkeypatch.setattr(V._client, "post", fake_post)
    V.ensure_token()

    assert calls == ["refresh_token"]
    assert V._token["access"] == "refreshed-access"
