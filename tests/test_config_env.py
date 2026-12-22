"""Boolean / enum settings are parsed one way, and a typo warns and falls back instead of silently flipping a setting (#473)."""
import importlib

import pytest

import config


@pytest.fixture
def reload_config(monkeypatch):
    def _reload(**env):
        for k in ("USE_VISION", "USE_RUNNING_SHOES", "SHOW_WINDOW", "START_NEW_GAME", "IV_PEEK_BEFORE_CATCH", "ENABLE_THINKING", "PER_SAVE_JOURNALS", "SAVE_IN_PLACE",
                  "BATTLE_STYLE", "LEAGUE_LOSS_RULE", "LOG_LEVEL"):
            monkeypatch.delenv(k, raising=False)
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        return importlib.reload(config)
    yield _reload
    monkeypatch.undo()
    importlib.reload(config)


@pytest.mark.parametrize("raw,want", [("1", True), ("true", True), ("TRUE", True), (" Yes ", True), ("on", True), ("0", False), ("false", False), ("No", False), ("off", False)])
def test_every_boolean_accepts_the_same_spellings(reload_config, raw, want):
    c = reload_config(USE_VISION=raw, USE_RUNNING_SHOES=raw, SHOW_WINDOW=raw, START_NEW_GAME=raw, IV_PEEK_BEFORE_CATCH=raw, ENABLE_THINKING=raw, PER_SAVE_JOURNALS=raw, SAVE_IN_PLACE=raw)
    assert (c.USE_VISION, c.USE_RUNNING_SHOES, c.SHOW_WINDOW, c.START_NEW_GAME, c.IV_PEEK_BEFORE_CATCH, c.ENABLE_THINKING, c.PER_SAVE_JOURNALS, c.SAVE_IN_PLACE) == (want,) * 8


def test_the_defaults_when_unset_or_blank(reload_config):
    for c in (reload_config(), reload_config(USE_VISION="", USE_RUNNING_SHOES="  ", SHOW_WINDOW="")):
        assert c.USE_VISION is True and c.USE_RUNNING_SHOES is True and c.SAVE_IN_PLACE is True and c.PER_SAVE_JOURNALS is True
        assert c.SHOW_WINDOW is False and c.START_NEW_GAME is False and c.IV_PEEK_BEFORE_CATCH is False and c.ENABLE_THINKING is False


def test_a_boolean_typo_warns_and_keeps_the_default(reload_config, capsys):
    c = reload_config(USE_VISION="ture", USE_RUNNING_SHOES="nope", SHOW_WINDOW="maybe")
    err = capsys.readouterr().err
    assert c.USE_VISION is True and c.USE_RUNNING_SHOES is True and c.SHOW_WINDOW is False
    assert "USE_VISION='ture'" in err and "USE_RUNNING_SHOES='nope'" in err and "SHOW_WINDOW='maybe'" in err


def test_the_enums_accept_their_values_and_warn_on_a_typo(reload_config, capsys):
    c = reload_config(BATTLE_STYLE="Set", LEAGUE_LOSS_RULE=" WALL ", LOG_LEVEL="debug")
    assert (c.BATTLE_STYLE, c.LEAGUE_LOSS_RULE, c.LOG_LEVEL) == ("set", "wall", "debug")
    capsys.readouterr()
    c = reload_config(BATTLE_STYLE="sett", LEAGUE_LOSS_RULE="wal", LOG_LEVEL="verbose")
    err = capsys.readouterr().err
    assert (c.BATTLE_STYLE, c.LEAGUE_LOSS_RULE, c.LOG_LEVEL) == ("shift", "advise", "events")
    assert "BATTLE_STYLE='sett'" in err and "LEAGUE_LOSS_RULE='wal'" in err and "LOG_LEVEL='verbose'" in err


def test_a_blank_battle_style_still_means_leave_the_saves_own_setting(reload_config):
    assert reload_config(BATTLE_STYLE="").BATTLE_STYLE == ""
    assert reload_config().BATTLE_STYLE == "shift"


# ── the endpoint is classified by its parsed host and printed without credentials (#478) ───────────────────────────

@pytest.mark.parametrize("url", ["http://localhost:1234/v1", "http://LOCALHOST/v1", "http://127.0.0.1:11434/v1", "http://[::1]:8080/v1", "http://127.1.2.3/v1", "http://lm.localhost/v1"])
def test_loopback_endpoints_are_local(url):
    assert config.is_local_url(url)


@pytest.mark.parametrize("url", ["https://api.openai.com/v1", "https://localhost.run-tunnel.example/v1", "https://api.vendor.com/proxy/localhost", "https://127.0.0.1.evil.example/v1",
                                 "https://openrouter.ai/api/v1?x=localhost", "http://192.168.1.20:1234/v1", "", "not a url"])
def test_everything_else_is_not_local(url):
    assert not config.is_local_url(url)


def test_only_the_host_is_ever_shown():
    assert config.endpoint_host("https://user:s3cret@api.vendor.com:8443/v1?api-key=abc123") == "api.vendor.com"
    assert "s3cret" not in config.endpoint_host("https://user:s3cret@api.vendor.com/v1") and config.endpoint_host("???") == ""


@pytest.mark.parametrize("url,bare", [("http://127.0.0.1:1234", True), ("http://localhost:11434/", True), ("https://api.openai.com", True),
                                      ("http://127.0.0.1:1234/v1", False), ("https://openrouter.ai/api/v1", False), ("", False)])
def test_a_base_url_without_a_path_is_flagged(url, bare):
    import config
    assert config.lacks_api_path(url) is bare


def test_a_bare_base_url_warns_at_startup_without_printing_credentials(reload_config, capsys):
    reload_config(LLM_BASE_URL="http://user:secret@127.0.0.1:1234")
    err = capsys.readouterr().err
    assert "/v1" in err and "127.0.0.1" in err and "secret" not in err
    reload_config(LLM_BASE_URL="http://127.0.0.1:1234/v1")
    assert "has no path" not in capsys.readouterr().err


def test_redact_endpoint_keeps_the_key_and_url_out_of_error_text():
    base = "https://user:s3cret@api.vendor.com:8443/v1?api-key=abc123"
    err = f"Connection error. POST {base}/chat/completions failed; sent Authorization: Bearer sk-live-0123456789"
    out = config.redact_endpoint(err, base, "sk-live-0123456789")
    assert "s3cret" not in out and "abc123" not in out and "sk-live" not in out
    assert "api.vendor.com" in out                                   # the host stays: it is what tells a bug report which provider failed


def test_redact_endpoint_scrubs_other_urls_and_leaves_a_placeholder_key_alone():
    out = config.redact_endpoint("GET https://bob:pw@other.example/x?token=zzz&a=1", "http://127.0.0.1:1234/v1", "lm-studio")
    assert "pw@" not in out and "zzz" not in out and "a=1" in out
    assert config.redact_endpoint("no lm-studio secrets here? yes, lm-studio", "", "lm-studio") == "no lm-studio secrets here? yes, lm-studio"
    assert config.redact_endpoint("", "", "") == ""


# ── OPENAI_API_KEY only ever goes to OpenAI ───────────────────────────────────

@pytest.mark.parametrize("url,ours", [
    ("https://api.openai.com/v1", True), ("https://API.OpenAI.com/v1", True), ("https://eu.api.openai.com/v1", True), ("https://api.openai.com:443/v1", True),
    ("https://api.openai.com.evil.example/v1", False), ("https://proxy.example/api.openai.com/v1", False), ("https://api.openai.com@evil.example/v1", False),
    ("https://evilapi.openai.com.example/v1", False), ("https://notapi.openai.com/v1", False), ("https://x.example/v1?host=api.openai.com", False),
    ("http://api.openai.com/v1", False),                                # in the clear
    ("https://openrouter.ai/api/v1", False), ("http://localhost:1234/v1", False)])
def test_the_openai_key_is_a_fallback_for_openais_own_host_only(reload_config, monkeypatch, capsys, url, ours):
    import dotenv
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)    # the maintainer's .env must not decide this test
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    c = reload_config(LLM_BASE_URL=url, OPENAI_API_KEY="sk-placeholder")
    assert c.is_openai_url(url) is ours
    assert c.LLM_API_KEY == ("sk-placeholder" if ours else "lm-studio")
    assert ("refusing to send that key" in capsys.readouterr().err) is not ours
