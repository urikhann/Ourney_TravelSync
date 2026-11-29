"""Default Luna -> Qwen -> Gemini -> rules, using fake transports only."""
import json

import httpx
import pytest

import brain
import main
import providers
import trial_models
from providers import OpenAIProvider, GroqProvider, ProviderError
from test_providers import response, wire_call


@pytest.fixture
def chain(monkeypatch):
    monkeypatch.delenv("AGENT_PROVIDER", raising=False)
    for name in ("OPENAI", "GROQ", "GEMINI"):
        monkeypatch.setenv(name + "_API_KEY", name.lower() + "-test-key")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setattr(providers.time, "sleep", lambda _: None)
    fixture = json.loads(trial_models.FIXTURE.read_bytes())
    monkeypatch.setattr(brain, "TripData", lambda _: trial_models.TrialData(fixture, {}))
    return trial_models.trial_request(fixture["cases"][1], "en")


def transport_chain(monkeypatch, statuses, seen):
    def handle(request):
        name = "openai" if request.url.host == "api.openai.com" else "groq"
        assert request.url.host in ("api.openai.com", "api.groq.com")
        assert request.headers["Authorization"] == f"Bearer {name}-test-key"
        payload = json.loads(request.content)
        assert payload["model"] == (providers.DEFAULT_OPENAI_MODEL if name == "openai" else providers.DEFAULT_GROQ_MODEL)
        seen.append(name)
        code = statuses.get(name, 200)
        return httpx.Response(code, json=response([wire_call("answer", {"reply": name + " answered"})])
                              if code == 200 else {"error": "sensitive-payload-never-echo"})
    transport = httpx.Client(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(brain, "OpenAIProvider", lambda model, client=None: OpenAIProvider(model, client=transport))
    monkeypatch.setattr(brain, "GroqProvider", lambda model, client=None, retries=0: GroqProvider(model, client=transport, retries=retries))

    def gemini(req, data, client=None, *, started=None):
        seen.append("gemini")
        if statuses.get("gemini", 200) != 200:
            raise ProviderError(statuses["gemini"])
        return {"reply": "gemini answered", "tool_calls": [], "proposal": None, "needs_clarification": False}
    monkeypatch.setattr(brain, "gemini_with_fallback", gemini)


@pytest.mark.parametrize("statuses,expected,answer", [
    ({}, ["openai"], "openai answered"),
    ({"openai": 401}, ["openai", "groq"], "groq answered"),
    ({"openai": 429}, ["openai", "groq"], "groq answered"),
    ({"openai": 503}, ["openai", "groq"], "groq answered"),
    ({"openai": 503, "groq": 401}, ["openai", "groq", "gemini"], "gemini answered"),
    ({"openai": 503, "groq": 429}, ["openai"] + ["groq"] * 6 + ["gemini"], "gemini answered"),
])
def test_default_provider_order_and_credential_isolation(chain, monkeypatch, statuses, expected, answer):
    seen = []
    transport_chain(monkeypatch, statuses, seen)
    out = brain.turn(chain)
    assert out["reply"] == answer
    assert seen == expected
    if expected[-1] != "openai":
        assert out["tool_calls"][0] == {"name": "model", "summary":
            "Used Groq backup" if expected[-1] == "groq" else "Used Gemini backup"}
    assert "sensitive-payload-never-echo" not in json.dumps(out)
    assert "-test-key" not in json.dumps(out)


@pytest.mark.parametrize("keys,expected", [
    (("groq", "gemini"), ["groq"]), (("gemini",), ["gemini"]),
    (("openai", "gemini"), ["openai", "gemini"]),
])
def test_missing_keys_are_skipped_and_health_reports_first_available(chain, monkeypatch, keys, expected):
    for name in ("openai", "groq", "gemini"):
        if name not in keys:
            monkeypatch.delenv(name.upper() + "_API_KEY")
    seen = []
    transport_chain(monkeypatch, {"openai": 503}, seen)
    assert main.health()["provider"] == "openai"
    assert main.health()["brain"] == keys[0]
    assert brain.turn(chain)["reply"] == expected[-1] + " answered"
    assert seen == expected


def test_all_models_failed_returns_sanitized_local_rules(chain, monkeypatch, caplog):
    seen = []
    transport_chain(monkeypatch, {"openai": 503, "groq": 401, "gemini": 429}, seen)
    out = brain.turn(chain)
    assert seen == ["openai", "groq", "gemini"]
    assert out["tool_calls"][0]["name"] == "provider_error"
    assert "rules" in [c["name"] for c in out["tool_calls"]]
    assert "sensitive-payload-never-echo" not in json.dumps(out) + caplog.text
    assert "-test-key" not in json.dumps(out) + caplog.text


def test_chain_shares_one_deadline_and_reserves_backup_time(chain, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(brain.time, "monotonic", lambda: now[0])
    budgets, seen = [], []
    class SlowProvider:
        model = "fake"
        def __init__(self, name): self.name = name
        def start(self, *args): pass
        def complete(self, timeout):
            seen.append(self.name)
            budgets.append(timeout)
            now[0] += timeout
            raise TimeoutError("sensitive-timeout")
        def add_results(self, results): pass
    monkeypatch.setattr(brain, "OpenAIProvider", lambda *args, **kwargs: SlowProvider("openai"))
    monkeypatch.setattr(brain, "GroqProvider", lambda *args, **kwargs: SlowProvider("groq"))
    def gemini(req, data, client=None, *, started=None):
        seen.append("gemini")
        budgets.append(brain.DEADLINE_SECONDS - (now[0] - started))
        now[0] = started + brain.DEADLINE_SECONDS
        raise TimeoutError("sensitive-timeout")
    monkeypatch.setattr(brain, "gemini_with_fallback", gemini)
    out = brain.turn(chain)
    assert seen == ["openai", "groq", "gemini"]
    assert budgets == [90, 60, 30] and now[0] == 180
    assert "rules" in [c["name"] for c in out["tool_calls"]]


def test_exhausted_global_budget_never_starts_another_provider(chain, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(brain.time, "monotonic", lambda: now[0])
    class DeadlineProvider:
        model = "fake"
        def start(self, *args): pass
        def complete(self, timeout):
            now[0] = brain.DEADLINE_SECONDS
            raise TimeoutError()
        def add_results(self, results): pass
    monkeypatch.setattr(brain, "OpenAIProvider", lambda *args, **kwargs: DeadlineProvider())
    def forbidden(*args, **kwargs):
        pytest.fail("No backup may start after the shared deadline")
    monkeypatch.setattr(brain, "GroqProvider", forbidden)
    monkeypatch.setattr(brain, "gemini_with_fallback", forbidden)
    assert brain.turn(chain)["tool_calls"][0]["name"] == "provider_error"


def test_explicit_rules_never_constructs_a_model(chain, monkeypatch):
    monkeypatch.setenv("AGENT_PROVIDER", "rules")
    def forbidden(*args, **kwargs):
        pytest.fail("Rules mode must bypass all model providers")
    monkeypatch.setattr(brain, "OpenAIProvider", forbidden)
    monkeypatch.setattr(brain, "GroqProvider", forbidden)
    monkeypatch.setattr(brain, "gemini_with_fallback", forbidden)
    assert main.health()["brain"] == "rules"
    assert brain.turn(chain)["tool_calls"][0]["name"] == "rules"
