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
   - `403` — authenticated but forbidden.

Anything unexpected — a crash, a timeout, or Keycloak being unreachable — becomes a `500`, and nginx refuses the request. It never fails open.

Requires oauth2-proxy running with `--set-xauthrequest` and `--pass-access-token`.

## Install

```bash
pip install -r requirements.txt
```

## Usage

Run the app with uvicorn (the module uses relative imports, so run it as a package from the parent directory):

```bash
uvicorn nebrains_authz.main:app --host 0.0.0.0 --port 8080
```

Two endpoints are exposed:

- `GET /authz` — the endpoint nginx points `auth_request` at.
- `GET /healthz` — returns `{"ok": true}`.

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
    # ... proxy_pass to your upstream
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
| `KEYCLOAK_CLIENT_ID` | Keycloak client ID for oauth2-proxy; checked against the token's `azp`. **Required.** | — |
| `KEYCLOAK_AUDIENCE` | Optionally require this `aud` claim. | unset |
| `NEBRAINS_AUTHZ_OAUTH_ENDPOINT` | oauth2-proxy base URL. | `http://oauth2-proxy:4180` |
| `NEBRAINS_AUTHZ_IAM_ENDPOINT` | EBRAINS IAM (Keycloak) realm URL. | `https://iam.ebrains.eu/auth/realms/hbp` |
| `NEBRAINS_AUTHZ_IDM_ENDPOINT` | EBRAINS IDM URL (Teams / Groups lookup). | `https://idm.ebrains.eu` |
| `NEBRAINS_AUTHZ_AUD` | Expected token audience for JWT verification. | unset |
| `NEBRAINS_AUTHZ_ALLOW_TEAM` | Comma-separated EBRAINS Teams allowed access. | empty |
| `NEBRAINS_AUTHZ_ALLOW_GROUP` | Comma-separated EBRAINS IDM Groups allowed access. | empty |
| `NEBRAINS_AUTHZ_TIMEOUT` | HTTP timeout (seconds) for upstream calls. | `2.0` |
| `NEBRAINS_AUTHZ_REDIS` | Redis connection URL. | `redis://localhost:6379` |

## Project layout

- [main.py](main.py) — FastAPI app, the `/authz` and `/healthz` endpoints, and `authorize()`.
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
