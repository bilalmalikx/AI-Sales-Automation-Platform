"""Local inference must never reuse the cloud endpoint/key or a cloud model tag."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def config(**extra):
    return Settings(
        _env_file=None,
        AI_PROVIDER="ollama",
        OPENAI_API_KEY="private-cloud-key",
        OLLAMA_MODEL="llama3.2:3b",
        **extra,
    )


def test_ollama_selects_local_endpoint_and_dummy_key():
    value = config(OLLAMA_BASE_URL="http://localhost:11434/v1")
    assert value.LLM_BASE_URL == "http://localhost:11434/v1"
    assert value.OPENAI_MODEL == "llama3.2:3b"
    assert value.OPENAI_API_KEY == "ollama"


def test_docker_can_reach_host_ollama():
    assert config(OLLAMA_BASE_URL="http://host.docker.internal:11434/v1").LLM_BASE_URL.startswith(
        "http://host.docker.internal"
    )


@pytest.mark.parametrize(
    "url",
    ["https://api.groq.com/openai/v1", "https://ollama.com/v1", "http://untrusted.example/v1"],
)
def test_remote_ollama_endpoints_rejected(url):
    with pytest.raises(ValidationError, match="local HTTP endpoint"):
        config(OLLAMA_BASE_URL=url)


def test_cloud_tagged_assistant_rejected():
    with pytest.raises(ValidationError, match="Cloud-tagged"):
        config(ASSISTANT_MODEL="deepseek-v4-flash:cloud")


@pytest.mark.parametrize(
    "plan,expected",
    [
        ({"step": "read", "resource": "leads"}, "workspace_data"),
        (
            {
                "step": "propose",
                "kind": "create_campaign",
                "parameters_json": '{"name":"QA","audience":"UK","offer":"Mobile app"}',
            },
            "propose_action",
        ),
        (
            {
                "step": "answer",
                "title": "Workspace update",
                "summary": "Review the facts.",
                "highlights": ["Human review first"],
            },
            None,
        ),
    ],
)
def test_structured_local_plans_use_same_guarded_tools(client, plan, expected):
    import json

    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

    from app.agents.sales_assistant import ollama_turn

    class Model:
        def bind(self, **kwargs):
            assert kwargs["response_format"]["type"] == "json_schema"
            return self

        async def ainvoke(self, messages):
            return AIMessage(content=json.dumps(plan))

    reply = client.portal.call(
        ollama_turn,
        Model(),
        [SystemMessage(content="Action schemas: {}"), HumanMessage(content="Show my workspace")],
    )
    if expected:
        assert reply.tool_calls[0]["name"] == expected
    else:
        assert json.loads(reply.content)["title"] == "Workspace update"


def test_local_inference_has_zero_cloud_api_cost(monkeypatch):
    from app.core.config import settings
    from app.services.llm import LLMService

    monkeypatch.setattr(settings, "AI_PROVIDER", "ollama")
    service = object.__new__(LLMService)
    service.model_name = "skilledhat-llama3.2:3b"
    assert service.estimate_cost(10000, 2000) == 0
