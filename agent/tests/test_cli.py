from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI

from hospital_agent.cli import _create_chat_model


def test_local_ollama_uses_native_api_with_larger_context() -> None:
    model = _create_chat_model(
        "qwen3.8:27b",
        "http://localhost:11434/v1",
        "local",
    )

    assert isinstance(model, ChatOllama)
    assert model.base_url == "http://localhost:11434"
    assert model.num_ctx == 16_384


def test_other_openai_compatible_endpoints_keep_existing_client() -> None:
    model = _create_chat_model(
        "test-model",
        "https://api.example.test/v1",
        "test-key",
    )

    assert isinstance(model, ChatOpenAI)
    assert model.openai_api_base == "https://api.example.test/v1"
