"""Langfuse tracing: off without keys (nothing created), content capture switch, tags."""

import pytest

from app.ai import tracing
from app.ai.prompts import PROMPT_VERSION
from tests.unit.ai.helpers import make_settings

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def reset_client():
    tracing._client = None
    yield
    tracing._client = None


class FakeLangfuse:
    instances: list[dict] = []

    def __init__(self, **kwargs) -> None:
        FakeLangfuse.instances.append(kwargs)

    def flush(self) -> None:
        pass


class FakeHandler:
    def __init__(self, public_key=None) -> None:
        self.public_key = public_key


@pytest.fixture
def fake_langfuse(monkeypatch):
    import langfuse
    import langfuse.langchain

    FakeLangfuse.instances = []
    monkeypatch.setattr(langfuse, "Langfuse", FakeLangfuse)
    monkeypatch.setattr(langfuse.langchain, "CallbackHandler", FakeHandler)
    return FakeLangfuse


def keyed(**overrides):
    return make_settings(langfuse_public_key="pk-lf-FAKE", langfuse_secret_key="sk-lf-FAKE", **overrides)


def test_tracing_is_off_without_keys_and_creates_nothing(fake_langfuse):
    settings = make_settings()
    assert not tracing.tracing_enabled(settings)
    assert tracing.get_callbacks(settings) == []
    assert fake_langfuse.instances == [] and tracing._client is None


def test_tracing_is_off_with_only_one_key_or_when_disabled(fake_langfuse):
    assert not tracing.tracing_enabled(make_settings(langfuse_public_key="pk-lf-FAKE"))
    assert not tracing.tracing_enabled(keyed(langfuse_enabled=False))
    assert tracing.get_callbacks(keyed(langfuse_enabled=False)) == []


def test_tracing_with_keys_returns_the_langchain_handler(fake_langfuse):
    callbacks = tracing.get_callbacks(keyed())
    assert len(callbacks) == 1 and isinstance(callbacks[0], FakeHandler)
    [kwargs] = fake_langfuse.instances
    assert kwargs["mask"] is None and kwargs["base_url"] == "https://cloud.langfuse.com"


def test_content_capture_off_redacts_everything(fake_langfuse):
    tracing.get_callbacks(keyed(langfuse_capture_content=False))
    mask = fake_langfuse.instances[0]["mask"]
    assert mask is tracing.redact_all
    assert mask(data={"messages": ["Member 1, AQI 245"]}) == tracing.REDACTED
    assert mask(data=None) is None


def test_trace_config_tags_prompt_version_role_and_providers(fake_langfuse):
    config = tracing.trace_config(run_name="advice.today", role="advisor", settings=make_settings())
    assert config["callbacks"] == []
    assert f"prompt:{PROMPT_VERSION}" in config["tags"] and "role:advisor" in config["tags"]
    assert "provider_order:groq,gemini,ollama" in config["tags"]
    assert config["metadata"]["langfuse_tags"] == config["tags"]
    # No user identity is ever put on a trace.
    assert not {"langfuse_user_id", "langfuse_session_id"} & set(config["metadata"])


def test_tracing_failure_never_breaks_advice(monkeypatch):
    def boom(_settings):
        raise RuntimeError("langfuse down")

    monkeypatch.setattr(tracing, "_get_client", boom)
    assert tracing.get_callbacks(keyed()) == []
