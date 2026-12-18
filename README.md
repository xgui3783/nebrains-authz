# nebrains-authz

A small authorization service for the nginx [`auth_request`](https://nginx.org/en/docs/http/ngx_http_auth_request_module.html) module, backed by [oauth2-proxy](https://github.com/oauth2-proxy/oauth2-proxy) and an EBRAINS Keycloak realm.

> ⚠️ Unofficial. The `ne-` prefix is a deliberate wink: _not-ebrains_. This is not affiliated with or endorsed by EBRAINS.

## How it works

nginx issues a body-less subrequest to this service for every incoming request. For each one, the service:

1. asks oauth2-proxy whether a valid session exists and pulls the Keycloak access token out of it (`X-Auth-Request-Access-Token`),
2. verifies that JWT against Keycloak's signing keys (JWKS) and reads its claims,
3. enriches the identity with EBRAINS Teams and IDM Groups for the user,
4. applies your rules and answers:
   - `200` — allow (with `X-User`, `X-Email`, `X-Groups`, `X-Roles` set for the upstream),
   - `401` — no session, so nginx redirects to login,
   - `403` — authenticated but forbidden; the response body is the branded [forbidden page](nebrains_authz/static/forbidden.html).

Anything unexpected — a crash, a timeout, or Keycloak being unreachable — becomes a `500`, and nginx refuses the request. It never fails open.

Requires oauth2-proxy running with `--set-xauthrequest` and `--pass-access-token`.

## Deploying

For full stacks with oauth2-proxy as a sibling, see [docs/deployment.md](docs/deployment.md):

- [Docker Compose](docs/deployment.md#docker-compose) — redis, oauth2-proxy, nebrains-authz and nginx.
- [Kubernetes](docs/deployment.md#kubernetes) — sibling deployments behind the ingress-nginx controller.

For Kubernetes with [Traefik](https://doc.traefik.io/traefik/) as the ingress controller, a Helm chart that wires up oauth2-proxy, nebrains-authz, the Traefik middlewares and the ingresses lives at [.helm/nebrains-authz](.helm/nebrains-authz/) — see its [README](.helm/nebrains-authz/README.md).

## Deployment gotchas

Hard-won lessons from a path-based Traefik + EBRAINS Keycloak deployment. Most
of these fail in ways that look like something else, so they're worth knowing up
front.

- **`pyjwt` needs the `crypto` extra.** Without `cryptography`, PyJWT can only do
  HMAC; RS256/ES/PS/EdDSA verification fails with `RS256 requires 'cryptography'
  to be installed`, which surfaces as a silent `401`/`302` (token rejected). The
  dependency is declared as `pyjwt[crypto]` — keep it that way.
- **Traefik `forwardAuth` needs a fully-qualified address.** A bare
  `http://nebrains-authz:8000/authz` resolves in *Traefik's* namespace, not
  yours → the call never lands and every request is a bare `500`. Use
  `http://<svc>.<namespace>.svc.cluster.local:8000/authz`.
- **Traefik can't redirect a `401` to login the way nginx does.** Its `errors`
  middleware serves the login page's body but keeps the original `401` status,
  so the browser won't follow the `Location`. Set `NEBRAINS_AUTHZ_SIGNIN_URL` so
  the service returns a real `302` itself (Traefik relays non-2xx verbatim) and
  drop the `errors` middleware. nginx is unaffected (`error_page 401` adopts the
  handler's status).
- **oauth2-proxy's proxy prefix is effectively fixed at `/oauth2`.** This service
  calls the hardcoded `/oauth2/auth`, so don't repoint `OAUTH2_PROXY_PROXY_PREFIX`.
  To serve the login endpoints under a sub-path, route the external path to
  oauth2-proxy and strip the prefix (Traefik `StripPrefix`) so it still sees
  `/oauth2/*` internally.
- **EBRAINS tokens don't carry your `client_id` as the audience.** They carry the
  realm's shared resource audiences, so oauth2-proxy's callback fails with
  `audience … does not match`. Either add the audiences to
  `OAUTH2_PROXY_OIDC_EXTRA_AUDIENCES`, or (cleaner) add a Keycloak **Audience**
  mapper that injects your `client_id`.
- **`NEBRAINS_AUTHZ_AUD` is checked against the _access_ token.** If you set it,
  the Keycloak Audience mapper must add your `client_id` to the **access token**
  (not just the ID token), otherwise `verify_token` rejects every token → a
  login ↔ `/authz` **redirect loop** (`ERR_TOO_MANY_REDIRECTS`). A `/authz` that
  returns `302` for an already-valid session is the tell-tale.
- **`SameSite=lax` on the session cookie** is required — the OIDC callback is a
  cross-site top-level navigation from the IdP, and `strict` would drop the cookie.
- **ConfigMap env changes don't reach running pods.** After editing, `kubectl
  rollout restart` the affected deployment.
- **Watch for a cached `301`.** If a prior `permanent` redirect ever served the
  app's path, browsers cache it; test from a fresh/incognito session, and make
  sure no other ingress claims the same host+path.

## Install

```bash
pip install -r requirements.txt
```

## Usage

Run the app with uvicorn (the module uses relative imports, so run it as a package from the parent directory):

```bash
uvicorn nebrains_authz.main:app --host 0.0.0.0 --port 8080
```

Three endpoints are exposed:

- `GET /authz` — the endpoint nginx points `auth_request` at. On a forbidden request it answers `403` with the branded forbidden page as the body.
- `GET /forbidden` — the standalone `403` page (same body, `403` status). Useful as an nginx `error_page` target, or anywhere you want to serve the page directly.
- `GET /healthz` — returns `{"ok": true}`.

The forbidden page lives at [nebrains_authz/static/forbidden.html](nebrains_authz/static/forbidden.html); drop in replacement HTML (and any images under `static/`) to customise it. Behind **Traefik**, the `403` page just works — Traefik relays the non-2xx `/authz` body verbatim. Behind **nginx**, `auth_request` discards the subrequest body, so wire the page in with `error_page` (below).

### nginx

```nginx
location = /authz {
    internal;
    proxy_pass              http://nebrains-authz:8080/authz;
    proxy_pass_request_body off;
    proxy_set_header        Content-Length "";
    proxy_set_header        X-Original-Method $request_method;
    proxy_set_header        X-Original-Path   $request_uri;
}

location / {
    auth_request        /authz;
    auth_request_set    $user   $upstream_http_x_user;
    auth_request_set    $email  $upstream_http_x_email;
    proxy_set_header    X-User  $user;
    proxy_set_header    X-Email $email;
    error_page          403 /forbidden;   # auth_request drops the subrequest body; serve the page here
    # ... proxy_pass to your upstream
}

# The branded 403 page, served from this service.
location = /forbidden {
    internal;
    proxy_pass http://nebrains-authz:8080/forbidden;
}
```

### oauth2-proxy

A minimal auth-only configuration (nginx does the proxying):

```yaml
image: quay.io/oauth2-proxy/oauth2-proxy:latest
environment:
    OAUTH2_PROXY_HTTP_ADDRESS: "0.0.0.0:4180"
    OAUTH2_PROXY_REVERSE_PROXY: "true"
    OAUTH2_PROXY_PROVIDER: "keycloak-oidc"
    OAUTH2_PROXY_OIDC_ISSUER_URL: "${KEYCLOAK_ISSUER}"
    OAUTH2_PROXY_SET_XAUTHREQUEST: "true"     # emits X-Auth-Request-User/Email/Groups
    OAUTH2_PROXY_PASS_ACCESS_TOKEN: "true"    # + X-Auth-Request-Access-Token for authz
    OAUTH2_PROXY_COOKIE_REFRESH: "4m"         # renew before Keycloak's 5-min default token lifetime
    OAUTH2_PROXY_SESSION_STORE_TYPE: "redis"  # tokens make cookie sessions too large
    OAUTH2_PROXY_REDIS_CONNECTION_URL: "redis://redis:6379"
    OAUTH2_PROXY_UPSTREAMS: "static://202"    # auth-only mode; nginx does the proxying
    OAUTH2_PROXY_SKIP_PROVIDER_BUTTON: "true"
    OAUTH2_PROXY_COOKIE_SECURE: "true"
    OAUTH2_PROXY_COOKIE_SAMESITE: "lax"       # required because EBRAINS IAM is hosted elsewhere
    OAUTH2_PROXY_REDIRECT_URL: "https://${PUBLIC_HOST}/oauth2/callback"
```

## Writing your rules

Authorization lives in `authorize()` in [main.py](main.py). It denies by default; the supplied identity carries realm roles, client roles, Keycloak groups, EBRAINS Teams and IDM Groups, plus every raw claim, so you can add record-level logic as needed.

```python
def authorize(who: Identity, method: str, path: str) -> bool:
    if NEBRAINS_AUTHZ_ALLOW_TEAM & who.teams_set:
        return True
    if NEBRAINS_AUTHZ_ALLOW_GROUP & who.idm_groups_set:
        return True
    return False
```

## Configuration

All configuration is via environment variables.

| Variable | Purpose | Default |
| --- | --- | --- |
| `NEBRAINS_AUTHZ_OAUTH_ENDPOINT` | oauth2-proxy base URL. | `http://oauth2-proxy:4180` |
| `NEBRAINS_AUTHZ_IAM_ENDPOINT` | EBRAINS IAM (Keycloak) realm URL. | `https://iam.ebrains.eu/auth/realms/hbp` |
| `NEBRAINS_AUTHZ_IDM_ENDPOINT` | EBRAINS IDM URL (Teams / Groups lookup). | `https://idm.ebrains.eu` |
| `NEBRAINS_AUTHZ_AUD` | Expected token audience for JWT verification. | unset |
| `NEBRAINS_AUTHZ_ALLOW_TEAM` | Comma-separated EBRAINS Teams allowed access. | empty |
| `NEBRAINS_AUTHZ_ALLOW_GROUP` | Comma-separated EBRAINS IDM Groups allowed access. | empty |
| `NEBRAINS_AUTHZ_TIMEOUT` | HTTP timeout (seconds) for upstream calls. | `2.0` |
| `NEBRAINS_AUTHZ_REDIS` | Redis connection URL. | `redis://localhost:6379` |
| `NEBRAINS_AUTHZ_SIGNIN_URL` | If set, an unauthenticated `/authz` returns a `302` to this login URL (with `?rd=<original>`) instead of `401`. Needed behind Traefik, whose `errors` middleware can't turn a `401` into a redirect. Leave unset for nginx (which redirects via `error_page 401`). | unset |
| `NEBRAINS_AUTHZ_LOG_LEVEL` | Log level for the `nebrains_authz` logger. | `INFO` |

## Project layout

- [main.py](main.py) — FastAPI app, the `/authz`, `/forbidden` and `/healthz` endpoints, and `authorize()`.
- [static/](nebrains_authz/static/) — static resources served by the app, including the `403` [forbidden.html](nebrains_authz/static/forbidden.html).
- [const.py](const.py) — `Identity`, the EBRAINS client bundle, Teams/Groups lookups and JWT verification.
- [config.py](config.py) — environment-variable configuration.
- [exceptions.py](exceptions.py) — the `Unauthenticated` exception.

## Development

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## License

[MIT](LICENSE)
