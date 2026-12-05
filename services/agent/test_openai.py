"""Luna integration: mocked HTTP only; no real credentials or requests."""
import json

import httpx
import pytest

import brain
import main
from providers import DEFAULT_OPENAI_MODEL, OpenAIProvider, ProviderError
import trial_models
from test_providers import response, swap, wire_call


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv("AGENT_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    # Individual-adapter tests isolate Luna; ordered fallback has dedicated tests.
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


def client_for(steps, seen):
    steps = iter(steps)

    def handle(request):
        assert str(request.url) == "https://api.openai.com/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-only"
        seen.append(json.loads(request.content))
        step = next(steps)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, int):
            return httpx.Response(step, json={"error": "private-provider-payload"})
        return httpx.Response(200, json=step)

    return httpx.Client(transport=httpx.MockTransport(handle))


@pytest.mark.parametrize("language", ["en", "ko"])
def test_luna_tool_roundtrip(language):
    fixture = json.loads(trial_models.FIXTURE.read_bytes())
    case = fixture["cases"][1]
    seen, metrics = [], {}
    reply = "Try the museum." if language == "en" else "박물관으로 바꿔 볼까요?"
    client = client_for([
        response([wire_call("find_places", {"indoor": True}, "find")]),
        response([wire_call("check_hours", {"poi_id": "museum", "day": "2026-11-21", "start": "10:00"}, "hours")]),
        response([wire_call("answer", {"reply": reply, "proposal": swap()})]),
    ], seen)
    out = brain.model_turn(trial_models.trial_request(case, language), trial_models.TrialData(fixture, case),
                           OpenAIProvider(client=client), metrics=metrics)
    assert out["reply"] == reply and out["proposal"] == swap()
    assert seen[0]["model"] == DEFAULT_OPENAI_MODEL
    assert seen[0]["reasoning_effort"] == "none"
    assert seen[0]["tool_choice"] == "required" and seen[0]["parallel_tool_calls"] is False
    assert seen[0]["max_completion_tokens"] == 16_384
    assert seen[1]["messages"][-1]["tool_call_id"] == "find"
    assert metrics["usage"]["total_tokens"] == 75


@pytest.mark.parametrize("failure", [401, 404, 429, 503, httpx.ReadTimeout("private-provider-payload")])
def test_luna_failure_uses_rules_when_backups_are_unconfigured(monkeypatch, failure):
    fixture = json.loads(trial_models.FIXTURE.read_bytes())
    monkeypatch.setattr(brain, "TripData", lambda _: trial_models.TrialData(fixture, {}))
    seen = []
    out = brain.turn(trial_models.trial_request(fixture["cases"][1], "en"),
                     client=client_for([failure], seen))
    assert len(seen) == 1  # No hidden retry or unconfigured provider request.
    assert out["tool_calls"][0]["name"] == "provider_error"
    assert "rules" in [c["name"] for c in out["tool_calls"]]
    assert "private-provider-payload" not in json.dumps(out)
    assert "other-provider-key" not in json.dumps(out)


@pytest.mark.parametrize("body", [{}, response([]),
    {"choices": [{"finish_reason": "length", "message": {"content": "partial"}}]},
    response([wire_call("answer", {}) | {"function": {"name": "answer", "arguments": "bad-json"}}]),
])
def test_luna_rejects_malformed_or_truncated_output(body):
    provider = OpenAIProvider(client=client_for([body], []))
    provider.start("System", "Prompt", [])
    with pytest.raises(ProviderError):
        provider.complete(2)


def test_luna_http_route_and_validation(monkeypatch):
    from fastapi.testclient import TestClient
    fixture = json.loads(trial_models.FIXTURE.read_bytes())
    monkeypatch.setattr(brain, "TripData", lambda _: trial_models.TrialData(fixture, {}))
    transport = client_for([response([wire_call("answer", {"reply": "Try this", "proposal": swap("invented")})])], [])
    monkeypatch.setattr(brain, "OpenAIProvider", lambda model, client=None: OpenAIProvider(model, client=transport))
    out = TestClient(main.app).post("/agent/turn", json=trial_models.trial_request(fixture["cases"][1], "en"))
    assert out.status_code == 200
    assert out.json()["proposal"] is None


def test_luna_health_and_key_isolation(monkeypatch):
    assert main.health() == {"ok": True, "brain": "openai", "provider": "openai", "model": DEFAULT_OPENAI_MODEL}
    monkeypatch.setenv("OPENAI_MODEL", "custom-test-model")
    assert main.health()["model"] == "custom-test-model"
    monkeypatch.delenv("OPENAI_API_KEY")
    assert main.health()["brain"] == "rules"
    assert not brain.provider_settings()["gemini_backup"]


def test_luna_trial_dry_run_and_missing_key(tmp_path, monkeypatch):
    output = tmp_path / "luna.json"
    assert trial_models.main(["--openai", "--case", "rain", "--language", "en", "--output", str(output)]) == 0
    report = json.loads(output.read_bytes())
    assert report["settings"]["providers"] == {DEFAULT_OPENAI_MODEL: "openai"}
    assert report["settings"]["reasoning_effort"] == {DEFAULT_OPENAI_MODEL: "none"}
    assert report["settings"]["max_completion_tokens"] == {DEFAULT_OPENAI_MODEL: 16_384}
    assert len(report["records"]) == 1 and report["records"][0]["status"] == "not_run"
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(SystemExit) as error:
        trial_models.main(["--openai", "--live", "--output", str(tmp_path / "live.json")])
    assert error.value.code == 2


def test_luna_live_trial_uses_openai_without_groq_key(tmp_path, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(trial_models, "OpenAIProvider", lambda model: OpenAIProvider(
        model, client=client_for([response([wire_call("answer", {"reply": "Ready"})])], [])))
    output = tmp_path / "mock-live.json"
    assert trial_models.main(["--openai", "--live", "--case", "rain", "--language", "en",
                              "--output", str(output)]) == 0
    assert json.loads(output.read_bytes())["records"][0]["status"] == "answered"
