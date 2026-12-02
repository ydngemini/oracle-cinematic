"""The call event routes moved to call_event_routes.py (external audit 35-02,
slice 12): call telemetry and consent, the ACS webhook and the refused-call
markup, with CallTelemetry and CallConsent.

The routes and models are re-exported from commands_api and served from the
commands router at their old position. Every module-level function the
routes call reaches commands_api through a call-time forwarder, so a patch of
commands_api.<name> still changes what they do.
"""
from __future__ import annotations

import ast
import asyncio
from pathlib import Path

import pytest

import acs_switch
import call_event_routes as cer
import commands_api
import tenancy

BACKEND = Path(__file__).resolve().parents[1]

RE_EXPORTS = ("CallConsent", "CallTelemetry", "acs_webhook", "call_telemetry",
              "record_call_consent", "voice_refused_markup")

ROUTES = (
    ("/api/commands/calls/{call_session_id}/telemetry", "POST", "call_telemetry"),
    ("/api/commands/calls/{call_session_id}/consent", "POST", "record_call_consent"),
    ("/api/commands/webhooks/acs", "POST", "acs_webhook"),
    ("/api/commands/webhooks/{provider_name}/refused", "POST", "voice_refused_markup"),
)

FORWARDED = ("tenant_tx", "require_feature", "negotiation_guidance", "_require_webhook_secret",
             "_handle_incoming_acs_call", "_update_call_session")


@pytest.mark.parametrize("name", RE_EXPORTS)
def test_commands_api_re_exports_the_real_object(name):
    assert getattr(commands_api, name) is getattr(cer, name)


@pytest.mark.parametrize("path,method,name", ROUTES)
def test_the_route_is_served_from_the_commands_router(path, method, name):
    served = {(r.path, m, r.endpoint) for r in commands_api.router.routes
              for m in (getattr(r, "methods", None) or ())}
    assert (path, method, getattr(cer, name)) in served


def test_the_routes_keep_their_position_before_the_acs_socket():
    paths = [r.path for r in commands_api.router.routes]
    acs_socket = paths.index("/api/commands/media/acs")
    assert paths[acs_socket - len(ROUTES):acs_socket] == [p for p, _, _ in ROUTES]


def test_the_route_dependencies_are_the_same_objects():
    routes = {r.path: r for r in commands_api.router.routes if hasattr(r, "dependant")}
    telemetry = routes["/api/commands/calls/{call_session_id}/telemetry"]
    assert [d.call for d in telemetry.dependant.dependencies] == [tenancy.require_context]
    acs = routes["/api/commands/webhooks/acs"]
    assert [d.call for d in acs.dependant.dependencies] == [acs_switch.require_acs_enabled]
    assert routes["/api/commands/webhooks/{provider_name}/refused"].dependant.dependencies == []


@pytest.mark.parametrize("name", FORWARDED)
def test_the_forwarder_reaches_a_commands_api_patch(monkeypatch, name):
    seen: list[tuple] = []

    def stand_in(*args, **kwargs):
        seen.append((args, kwargs))
        return "patched"

    monkeypatch.setattr(commands_api, name, stand_in)
    assert getattr(cer, name)("a", k=1) == "patched"
    assert seen == [(("a",), {"k": 1})]


def test_every_module_level_function_the_routes_call_is_forwarded():
    tree = ast.parse((BACKEND / "call_event_routes.py").read_text())
    routes = [n for n in tree.body if isinstance(n, ast.AsyncFunctionDef)]
    assert {r.name for r in routes} == {"call_telemetry", "record_call_consent", "acs_webhook",
                                        "voice_refused_markup"}
    called: set[str] = set()
    for route in routes:
        local = {a.asname or a.name for n in ast.walk(route)
                 if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        local |= {n.id for n in ast.walk(route) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        # Only the body runs per request; Depends(...) defaults are evaluated
        # once at import, against the same objects as before (checked above).
        called |= {n.func.id for stmt in route.body for n in ast.walk(stmt)
                   if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)} - local
    functions = {n for n in called
                 if callable(getattr(cer, n, None)) and not isinstance(getattr(cer, n), type)}
    assert functions == set(FORWARDED)


def test_the_module_does_not_import_commands_api_at_load_time():
    tree = ast.parse((BACKEND / "call_event_routes.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Import):
            assert all(a.name != "commands_api" for a in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.module != "commands_api"


def test_the_routes_log_to_the_commands_logger():
    assert cer.logger.name == "oracle.commands"


def test_the_acs_webhook_checks_its_secret_through_commands_api(monkeypatch):
    """With ACS on, the webhook's first act is the shared-secret check, which a
    patch of commands_api._require_webhook_secret still replaces."""

    class Checked(Exception):
        pass

    async def secret(_request, env):
        assert env == "ORACLE_ACS_WEBHOOK_SECRET"
        raise Checked

    monkeypatch.setattr(commands_api, "_require_webhook_secret", secret)
    with pytest.raises(Checked):
        asyncio.run(commands_api.acs_webhook(object()))


def test_an_unknown_provider_gets_no_refusal_markup():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as refused:
        asyncio.run(commands_api.voice_refused_markup("acs"))
    assert refused.value.status_code == 404


@pytest.mark.parametrize("route", ("call_telemetry", "record_call_consent"))
def test_the_call_routes_refuse_without_the_automation_feature(monkeypatch, route):
    """Both call routes check the AUTOMATION feature first, before any
    guidance or database work; a patch of commands_api.require_feature (as
    the platform-policy tests do) still reaches them."""
    from platform_policy import Feature
    from tenancy import Role, TenantContext

    class Refused(Exception):
        pass

    checked: list = []

    def require_feature(feature):
        checked.append(feature)
        raise Refused

    def must_not_run(*_a, **_k):
        raise AssertionError("work ran before the feature check")

    monkeypatch.setattr(commands_api, "require_feature", require_feature)
    monkeypatch.setattr(commands_api, "negotiation_guidance", must_not_run)
    monkeypatch.setattr(commands_api, "tenant_tx", must_not_run)
    ctx = TenantContext(agent_id="agent-a", tenant_id="00000000-0000-0000-0000-0000000000aa", role=Role.AGENT)
    if route == "call_telemetry":
        body = commands_api.CallTelemetry(transcript_excerpt="x", counter_offer=1, arv=2, rehab=0)
    else:
        body = commands_api.CallConsent(consent_recorded=True, consent_basis="recorded on the call")
    with pytest.raises(Refused):
        asyncio.run(getattr(commands_api, route)("call-1", body, ctx))
    assert checked == [Feature.AUTOMATION]
