from app.config import Settings


def test_empty_env_values_fall_back_to_defaults(monkeypatch):
    for key, value in {"OPENAI_MODEL": "", "MOCK_MODE": "", "AI_PROVIDER": "", "OPENAI_API_KEY": ""}.items():
        monkeypatch.setenv(key, value)
    s = Settings(_env_file=None)
    assert s.openai_model == "gpt-4o-mini" and s.mock_mode is False and s.ai_provider == "openai"
    assert s.effective_mode == "mock" and "No OPENAI_API_KEY" in s.mock_reason


def test_live_mode_requires_key_and_no_mock_flag(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("MOCK_MODE", "false")
    monkeypatch.setenv("AI_PROVIDER", "openai")
    assert Settings(_env_file=None).effective_mode == "openai"
    monkeypatch.setenv("MOCK_MODE", "true")
    assert Settings(_env_file=None).effective_mode == "mock"
