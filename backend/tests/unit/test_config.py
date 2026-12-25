from app.config import Settings


def test_render_url_sets_the_public_url_and_trusted_host(monkeypatch):
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://twiggy.example")
    settings = Settings(_env_file=None, database_url="postgresql://unused")
    assert settings.public_base_url == "https://twiggy.example"
    assert "twiggy.example" in settings.trusted_hosts
