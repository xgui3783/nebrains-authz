"""
Custom authorization service for nginx auth_request, with Keycloak access tokens.

nginx sends a body-less subrequest for every incoming request. We:
  1. ask oauth2-proxy whether there is a valid session, and get the Keycloak
     access token from it (X-Auth-Request-Access-Token),
  2. verify that JWT against Keycloak's signing keys (JWKS) and read its claims,
  3. apply our own rules and answer 200 (allow), 401 (not logged in -> nginx
     sends to login) or 403 (forbidden).
Anything else, including our own crash or timeout, makes nginx refuse the request.

Requires oauth2-proxy with --set-xauthrequest and --pass-access-token.
"""

import asyncio
from contextlib import asynccontextmanager, AsyncExitStack
from typing import Annotated
from urllib.parse import quote

from httpx import AsyncClient
import jwt
from fastapi import FastAPI, Request, Response, Depends
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from .exceptions import Unauthenticated
from .config import (
    NEBRAINS_AUTHZ_OAUTH_ENDPOINT,
    NEBRAINS_AUTHZ_IAM_ENDPOINT,
    NEBRAINS_AUTHZ_IDM_ENDPOINT,
    NEBRAINS_AUTHZ_ALLOW_TEAM,
    NEBRAINS_AUTHZ_ALLOW_GROUP,
    NEBRAINS_AUTHZ_TIMEOUT,
    NEBRAINS_AUTHZ_REDIS,
    NEBRAINS_AUTHZ_SIGNIN_URL,
    NEBRAINS_AUTHZ_STATIC_DIR,
)
from .const import Identity, EBClientsTuple, verify_token
from .log import logger, configure_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Build the long-lived EBRAINS clients once, tear them down at shutdown."""
    configure_logging()
    async with AsyncExitStack() as stack:
        iam_client = await stack.enter_async_context(
            AsyncClient(
                base_url=NEBRAINS_AUTHZ_IAM_ENDPOINT, timeout=NEBRAINS_AUTHZ_TIMEOUT
            )
        )
        resp = await iam_client.get("/.well-known/openid-configuration")
        resp.raise_for_status()
        openid_config_json = resp.json()
        userinfo_endpoint = openid_config_json["userinfo_endpoint"]
        jwks_uri = openid_config_json["jwks_uri"]
        issuer = openid_config_json["issuer"]
        

        idm_client = await stack.enter_async_context(
            AsyncClient(
                base_url=NEBRAINS_AUTHZ_IDM_ENDPOINT, timeout=NEBRAINS_AUTHZ_TIMEOUT
            )
        )

        oauth_client = await stack.enter_async_context(
            AsyncClient(
                base_url=NEBRAINS_AUTHZ_OAUTH_ENDPOINT, timeout=NEBRAINS_AUTHZ_TIMEOUT
            )
        )
        app.state.eb_clients = EBClientsTuple(
            iam_client=iam_client,
            idm_client=idm_client,
            oauth_client=oauth_client,
            jwt_client=jwt.PyJWKClient(jwks_uri, cache_keys=True, lifespan=300, timeout=NEBRAINS_AUTHZ_TIMEOUT),
            iam_userinfo_endpoint=userinfo_endpoint,
            iam_issuer=issuer,
            
        )
        yield


app = FastAPI(lifespan=lifespan)


def forbidden_response() -> FileResponse:
    """The branded 403 page. Traefik relays this non-2xx body verbatim to the
    client; nginx can serve it via `error_page 403 /forbidden`."""
    return FileResponse(NEBRAINS_AUTHZ_STATIC_DIR / "forbidden.html", status_code=403)


def eb_clients(request: Request) -> EBClientsTuple:
    return request.app.state.eb_clients


EBClientsDep = Annotated[EBClientsTuple, Depends(eb_clients)]


async def authenticate(request: Request, client_tuple: EBClientsDep) -> tuple[Identity, list[str]]:
    """Ask oauth2-proxy about the session, then verify its access token."""
    headers = {}
    for name in (
        "cookie",
        "authorization",
    ):  # session cookie, or bearer token if enabled
        if name in request.headers:
            headers[name] = request.headers[name]
    
    oauth_client = client_tuple.oauth_client

    r = await oauth_client.get("/oauth2/auth", headers=headers)
    if r.status_code in (401, 403):
        raise Unauthenticated("no session")
    r.raise_for_status()  # anything unexpected -> 500 -> nginx denies

    token = r.headers.get("x-auth-request-access-token")
    if not token:
        # oauth2-proxy is missing --pass-access-token: a setup error, not the user's fault.
        raise RuntimeError(
            "oauth2-proxy sent no access token; enable --pass-access-token"
        )
    claims, teams, idm_groups = await asyncio.gather(
        run_in_threadpool(verify_token, token, client_tuple),
        client_tuple.get_teams(token),
        client_tuple.get_groups(token),
    )

    groups = claims.get("groups") or []  # needs a "Group Membership" mapper in Keycloak
    return (
        Identity(
            user=claims.get("preferred_username") or claims["sub"],
            email=claims.get("email", ""),
            groups={
                g.lstrip("/") for g in groups
            },  # "/admins" -> "admins" if full path is on
            realm_roles=set(claims.get("realm_access", {}).get("roles", [])),
            client_roles={
                cid: set(v.get("roles", []))
                for cid, v in claims.get("resource_access", {}).items()
            },
            claims=claims,
            token=token,
            teams_set=set([t.name for t in teams]),
            idm_groups_set=set([g.name for g in idm_groups]),
        ),
        r.headers.get_list("set-cookie"),
    )


def authorize(who: Identity, method: str, path: str) -> bool:
    """Your custom logic goes here. Deny by default.

    `who` carries realm roles, client roles, groups and every raw claim, plus whatever
    you look up yourself (DB, other services) for record-level rules.
    """
    
    if NEBRAINS_AUTHZ_ALLOW_TEAM & who.teams_set:
        return True
    
    if NEBRAINS_AUTHZ_ALLOW_GROUP & who.idm_groups_set:
        return True
        
    return False


@app.get("/authz")
async def authz(request: Request, client_tuple: EBClientsDep) -> Response:
    try:
        who, cookies = await authenticate(request, client_tuple)
        logger.debug("authenticated: %s", who.user)
    except Unauthenticated as e:
        logger.debug("unauthenticated: %s", e)
        # Traefik mode
        if NEBRAINS_AUTHZ_SIGNIN_URL:
            rd = (f'{request.headers.get("x-forwarded-proto","https")}://'
                  f'{request.headers.get("x-forwarded-host","")}'
                  f'{request.headers.get("x-forwarded-uri","/")}')
            loc = f"{NEBRAINS_AUTHZ_SIGNIN_URL}?rd={quote(rd, safe='')}"
            return Response(status_code=302, headers={"Location": loc})
        return Response(status_code=401)

    method = request.headers.get("x-original-method", "")
    path = request.headers.get("x-original-path", "")
    if not authorize(who, method, path):
        logger.info("not authorized %s", who.user)
        return forbidden_response()
    
    logger.info("authorized %s", who.user)

    resp = Response(status_code=200)
    resp.headers["X-User"] = who.user
    resp.headers["X-Email"] = who.email
    resp.headers["X-Groups"] = ",".join(sorted(who.groups))
    resp.headers["X-Roles"] = ",".join(sorted(who.realm_roles))
    for c in cookies:  # refreshed session cookie, if oauth2-proxy issued one
        resp.headers.append("Set-Cookie", c)
    return resp


@app.get("/forbidden")
async def forbidden() -> FileResponse:
    """Static 403 page, served e.g. via nginx `error_page 403 /forbidden`."""
    return forbidden_response()


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}
