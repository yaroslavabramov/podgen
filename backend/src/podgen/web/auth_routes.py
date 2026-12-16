"""Account creation and session endpoints on the one configured browser origin."""

from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import RedirectResponse

from . import views
from .bundles import Installer
from .context import LOGIN_COOKIE, SESSION_COOKIE, Scope, workspace_read
from .funding import Balance, control
from .identity import memberships, sessions
from .identity.access import LoginRequired
from .identity.memberships import Member, MemberChange


def _redirect(url, cookie, secret, ttl):
    response = RedirectResponse(url, status_code=303)
    response.set_cookie(cookie, secret, max_age=ttl, path="/", secure=True, httponly=True, samesite="lax")
    return response


def _clear(response, cookie):
    response.delete_cookie(cookie, path="/", secure=True, httponly=True, samesite="lax")


def accounts():
    router = APIRouter(prefix="/api", tags=["Accounts"])

    @router.get("/auth/login", status_code=303, response_class=RedirectResponse)
    def login(request: Request):
        services = request.app.state
        url, cookie = services.identity.begin(services.database)
        return _redirect(url, LOGIN_COOKIE, cookie, sessions.ATTEMPT_SECONDS)

    @router.get("/auth/callback", status_code=303, response_class=RedirectResponse)
    def callback(request: Request, state: str, code: str | None = None, iss: str | None = None):
        params = request.query_params
        if any(len(params.getlist(key)) > 1 for key in ("code", "state", "iss")):
            raise LoginRequired()
        services = request.app.state
        config = services.config
        identity = services.identity.finish(
            services.database,
            request.cookies.get(LOGIN_COOKIE),
            state,
            code if "error" not in params else None,
            issuer=iss,
        )

        def provision(tx, project, actor):
            if config.registration != "open" and identity.subject not in config.approved_subjects:
                raise PermissionError
            install = Installer(services.database, services.objects, config.bundle, config.bundle_hash)
            install(tx, project, actor)

        secret = sessions.sign_in(
            services.database, identity, provision, previous=request.cookies.get(SESSION_COOKIE)
        )
        response = _redirect("/", SESSION_COOKIE, secret, sessions.SESSION_SECONDS)
        _clear(response, LOGIN_COOKIE)
        return response

    @router.get("/session", response_model=views.Session)
    def session(request: Request):
        return sessions.describe(request.app.state.database, request.cookies.get(SESSION_COOKIE))

    @router.post("/auth/logout", status_code=204, response_class=Response)
    def logout(request: Request, everywhere: bool = False):
        sessions.logout(
            request.app.state.database, request.cookies.get(SESSION_COOKIE), everywhere=everywhere
        )
        response = Response(status_code=204)
        _clear(response, SESSION_COOKIE)
        _clear(response, LOGIN_COOKIE)
        return response

    return router


def workspaces():
    router = APIRouter(tags=["Workspace"])

    @router.get("/session", response_model=views.WorkspaceSession)
    def workspace_session(request: Request):
        with workspace_read(request, presets=True) as (ctx, tx):
            grant = ctx.store.grant
            enabled = control.current(tx)["enabled"]
        available = bool(ctx.config.presets)
        return dict(
            spending_paused=not enabled,
            presets_available=available,
            account_id=grant.account_id,
            project_id=grant.project_id,
            role=grant.role,
            can_spend=grant.can_spend,
            revision=grant.revision,
            paid_actions=ctx.config.enable_paid_actions and grant.can_spend and enabled,
            paid_previews=ctx.config.enable_paid_previews and grant.can_spend and enabled and available,
            presets=[preset.hosted(ctx.store.funding.policy) for preset in ctx.config.presets.values()],
        )

    @router.get("/members", response_model=views.Members)
    def list_members(ctx: Scope, after: UUID | None = None):
        return memberships.members(ctx.store, after=after)

    @router.put("/members/{account_id}", response_model=Member)
    def change_member(ctx: Scope, account_id: UUID, body: MemberChange):
        """Use revision zero for a new member. A null role withdraws access."""
        return memberships.change(ctx.store, account_id, body)

    @router.get("/funding", response_model=Balance)
    def balance(request: Request, before: int | None = Query(default=None, ge=0, lt=2**63)):
        with workspace_read(request, spend=True) as (ctx, tx):
            return ctx.store.funding.balance(tx, ctx.store.project, before=before)

    return router
