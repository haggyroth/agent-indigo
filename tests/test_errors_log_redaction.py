"""logs/errors.log gets pasted into bug reports: the endpoint's key and URL must not be in it."""
import main


def test_the_errors_log_holds_no_endpoint_secrets(tmp_path, monkeypatch):
    log = tmp_path / "errors.log"
    monkeypatch.setattr(main, "ERRORS_LOG", log)
    monkeypatch.setattr(main, "LLM_BASE_URL", "https://user:s3cret@api.vendor.com/v1?api-key=abc123")
    monkeypatch.setattr(main, "LLM_API_KEY", "sk-live-0123456789")
    try:
        raise RuntimeError("POST https://user:s3cret@api.vendor.com/v1?api-key=abc123/chat failed, key sk-live-0123456789")
    except RuntimeError as e:
        main._log_exception(e)
    text = log.read_text()
    assert "RuntimeError" in text and "api.vendor.com" in text and "Traceback" in text
    assert "s3cret" not in text and "abc123" not in text and "sk-live" not in text
