# Deployment

This guide shows two ways to run `nebrains-authz` alongside
[oauth2-proxy](https://github.com/oauth2-proxy/oauth2-proxy):

- [Docker Compose](#docker-compose) — oauth2-proxy as a sibling service.
- [Kubernetes](#kubernetes) — oauth2-proxy as a sibling deployment, fronted by
  [Traefik](https://doc.traefik.io/traefik/) and its ForwardAuth middleware.

In both, `nebrains-authz` never fronts traffic itself. nginx does the proxying
and issues an `auth_request` subrequest to `nebrains-authz` for every request;
`nebrains-authz` in turn asks oauth2-proxy about the session. The published
image is `ghcr.io/xgui3783/nebrains-authz:latest` and listens on port **8000**.

## The pieces

| Component | Role |
| --- | --- |
| **nginx** | Fronts traffic, proxies to the upstream app, gates every request on `auth_request`. |
| **nebrains-authz** | Answers the `auth_request` with `200` / `401` / `403` and sets `X-User`, `X-Email`, `X-Groups`, `X-Roles`. |
| **oauth2-proxy** | Owns the OIDC flow against EBRAINS Keycloak, holds the session, and exposes `/oauth2/auth` + the login endpoints. |
| **redis** | Session store for oauth2-proxy (access tokens make cookie sessions too large). |
| **upstream** | Your actual app. It only ever sees requests nginx has already authorized. |

### Request flow

```
                              ┌──────────────┐
                        (3)   │ nebrains-    │  (4)  ┌──────────────┐
                    ┌────────▶│ authz /authz │──────▶│ oauth2-proxy │
                    │         └──────────────┘       │ /oauth2/auth │
                    │ auth_request        ▲          └──────┬───────┘
  (1)        ┌──────┴──────┐              │ 200/401/403     │ (5) session?
 user ──────▶│    nginx    │──────────────┘                ▼
             └──────┬──────┘                            ┌───────┐
                    │ (2) 200 → proxy_pass              │ redis │
                    ▼         401 → /oauth2/sign_in     └───────┘
             ┌─────────────┐
             │  upstream   │
             └─────────────┘
```

1. User hits nginx.
2. nginx fires `auth_request` at `nebrains-authz`.
3. `nebrains-authz` calls oauth2-proxy's `/oauth2/auth` with the request's cookies.
4. oauth2-proxy answers from the session in redis, returning the access token.
5. `nebrains-authz` verifies the token, applies its rules, and answers nginx:
   - `200` → nginx proxies to the upstream with the identity headers set,
   - `401` → nginx redirects the browser to `/oauth2/sign_in` (login),
   - `403` → authenticated but forbidden.

## Configuration common to both

oauth2-proxy needs a Keycloak client plus a cookie secret. Keep these out of
the manifests:

| Variable | Notes |
| --- | --- |
| `OAUTH2_PROXY_CLIENT_ID` | Keycloak client ID. |
| `OAUTH2_PROXY_CLIENT_SECRET` | Keycloak client secret. |
| `OAUTH2_PROXY_COOKIE_SECRET` | 32 random bytes, base64url. Generate with `python -c "import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"`. |

`nebrains-authz` itself is configured through the `NEBRAINS_AUTHZ_*` variables
documented in the [README](../README.md#configuration). The only one it
strictly needs pointed at a sibling is `NEBRAINS_AUTHZ_OAUTH_ENDPOINT` (the
oauth2-proxy base URL); set `NEBRAINS_AUTHZ_ALLOW_TEAM` / `NEBRAINS_AUTHZ_ALLOW_GROUP`
to control who gets in.

---

## Docker Compose

A full stack: redis, oauth2-proxy, nebrains-authz, nginx, and an example
upstream. Put the secrets in a `.env` file next to the compose file
(`PUBLIC_HOST`, `KEYCLOAK_ISSUER`, `OAUTH2_PROXY_CLIENT_ID`,
`OAUTH2_PROXY_CLIENT_SECRET`, `OAUTH2_PROXY_COOKIE_SECRET`).

```yaml
# docker-compose.yml
services:
  redis:
    image: redis:7-alpine
    restart: unless-stopped

  oauth2-proxy:
    image: quay.io/oauth2-proxy/oauth2-proxy:latest
    restart: unless-stopped
    depends_on:
      - redis
    environment:
      OAUTH2_PROXY_HTTP_ADDRESS: "0.0.0.0:4180"
      OAUTH2_PROXY_REVERSE_PROXY: "true"
      OAUTH2_PROXY_PROVIDER: "keycloak-oidc"
      OAUTH2_PROXY_OIDC_ISSUER_URL: "${KEYCLOAK_ISSUER}"
      OAUTH2_PROXY_CLIENT_ID: "${OAUTH2_PROXY_CLIENT_ID}"
      OAUTH2_PROXY_CLIENT_SECRET: "${OAUTH2_PROXY_CLIENT_SECRET}"
      OAUTH2_PROXY_COOKIE_SECRET: "${OAUTH2_PROXY_COOKIE_SECRET}"
      OAUTH2_PROXY_EMAIL_DOMAINS: "*"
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

  nebrains-authz:
    image: ghcr.io/xgui3783/nebrains-authz:latest
    restart: unless-stopped
    depends_on:
      - oauth2-proxy
    environment:
      NEBRAINS_AUTHZ_OAUTH_ENDPOINT: "http://oauth2-proxy:4180"
      NEBRAINS_AUTHZ_ALLOW_TEAM: "my-team"
      NEBRAINS_AUTHZ_ALLOW_GROUP: "my-group"
      OTEL_SDK_DISABLED: "true"                 # drop to enable OpenTelemetry
      # NEBRAINS_AUTHZ_AUD: "my-client"         # set to verify the token audience

  upstream:
    image: traefik/whoami            # stand-in for your real app
    restart: unless-stopped

  nginx:
    image: nginx:1.27-alpine
    restart: unless-stopped
    depends_on:
      - oauth2-proxy
      - nebrains-authz
      - upstream
    ports:
      - "443:443"
      - "80:80"
    volumes:
      - ./nginx.conf:/etc/nginx/conf.d/default.conf:ro
      - ./certs:/etc/nginx/certs:ro   # server cert + key for ${PUBLIC_HOST}
```

The matching nginx config. Note the two extra `location`s compared to the
README snippet: `/oauth2/` proxies the login endpoints to oauth2-proxy, and
`error_page 401` turns the authz service's `401` into a login redirect.

```nginx
# nginx.conf
server {
    listen 443 ssl;
    server_name _;

    ssl_certificate     /etc/nginx/certs/fullchain.pem;
    ssl_certificate_key /etc/nginx/certs/privkey.pem;

    # oauth2-proxy's login / callback / sign-in endpoints.
    location /oauth2/ {
        proxy_pass       http://oauth2-proxy:4180;
        proxy_set_header Host             $host;
        proxy_set_header X-Real-IP        $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host $host;
    }

    # The internal auth_request target.
    location = /authz {
        internal;
        proxy_pass              http://nebrains-authz:8000/authz;
        proxy_pass_request_body off;
        proxy_set_header        Content-Length "";
        proxy_set_header        X-Original-Method $request_method;
        proxy_set_header        X-Original-Path   $request_uri;
    }

    location / {
        auth_request        /authz;

        # 401 from the authz service -> send the browser to login.
        error_page 401 = /oauth2/sign_in;

        auth_request_set    $user   $upstream_http_x_user;
        auth_request_set    $email  $upstream_http_x_email;
        auth_request_set    $groups $upstream_http_x_groups;
        auth_request_set    $roles  $upstream_http_x_roles;

        proxy_set_header    X-User   $user;
        proxy_set_header    X-Email  $email;
        proxy_set_header    X-Groups $groups;
        proxy_set_header    X-Roles  $roles;

        proxy_pass http://upstream:80;
    }
}
```

Bring it up:

```bash
docker compose up -d
```

---

## Kubernetes

Here `nebrains-authz` and oauth2-proxy are sibling Deployments, and
[Traefik](https://doc.traefik.io/traefik/) plays nginx's role through its
[ForwardAuth](https://doc.traefik.io/traefik/middlewares/http/forwardauth/)
middleware. No standalone nginx pod is needed. This assumes Traefik is installed
as your ingress controller with its CRDs (`IngressRoute`, `Middleware`).

### Secret

A shared opaque Secret, with keys named after the env vars so it can be
consumed with `envFrom`:

```bash
kubectl create secret generic authz-secret \
  --from-literal=OAUTH2_PROXY_CLIENT_ID="$OAUTH2_PROXY_CLIENT_ID" \
  --from-literal=OAUTH2_PROXY_CLIENT_SECRET="$OAUTH2_PROXY_CLIENT_SECRET" \
  --from-literal=OAUTH2_PROXY_COOKIE_SECRET="$(python -c 'import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
```

### Redis

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: redis
spec:
  replicas: 1
  selector:
    matchLabels:
      app: redis
  template:
    metadata:
      labels:
        app: redis
    spec:
      containers:
        - name: redis
          image: redis:7-alpine
          ports:
            - containerPort: 6379
---
apiVersion: v1
kind: Service
metadata:
  name: redis
spec:
  selector:
    app: redis
  ports:
    - port: 6379
      targetPort: 6379
```

### Shared ConfigMap

Both deployments draw their non-secret settings from one ConfigMap — the
`OAUTH2_PROXY_` and `NEBRAINS_AUTHZ_` prefixes keep the two sets apart, and each
container ignores the keys meant for the other. Only oauth2-proxy's three
credentials stay in the Secret.

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: authz-config
data:
  # oauth2-proxy
  OAUTH2_PROXY_HTTP_ADDRESS: "0.0.0.0:4180"
  OAUTH2_PROXY_REVERSE_PROXY: "true"
  OAUTH2_PROXY_PROVIDER: "keycloak-oidc"
  OAUTH2_PROXY_OIDC_ISSUER_URL: "https://iam.ebrains.eu/auth/realms/hbp"
  OAUTH2_PROXY_EMAIL_DOMAINS: "*"
  OAUTH2_PROXY_SET_XAUTHREQUEST: "true"
  OAUTH2_PROXY_PASS_ACCESS_TOKEN: "true"
  OAUTH2_PROXY_COOKIE_REFRESH: "4m"
  OAUTH2_PROXY_SESSION_STORE_TYPE: "redis"
  OAUTH2_PROXY_REDIS_CONNECTION_URL: "redis://redis:6379"
  OAUTH2_PROXY_UPSTREAMS: "static://202"
  OAUTH2_PROXY_SKIP_PROVIDER_BUTTON: "true"
  OAUTH2_PROXY_COOKIE_SECURE: "true"
  OAUTH2_PROXY_COOKIE_SAMESITE: "lax"
  OAUTH2_PROXY_REDIRECT_URL: "https://app.example.org/oauth2/callback"
  # nebrains-authz
  NEBRAINS_AUTHZ_OAUTH_ENDPOINT: "http://oauth2-proxy:4180"
  # Traefik can't turn a 401 into a login redirect, so nebrains-authz issues the
  # 302 to login itself (see "Middleware" below). nginx leaves this unset.
  NEBRAINS_AUTHZ_SIGNIN_URL: "https://app.example.org/oauth2/sign_in"
  NEBRAINS_AUTHZ_ALLOW_TEAM: "my-team"
  NEBRAINS_AUTHZ_ALLOW_GROUP: "my-group"
  OTEL_SDK_DISABLED: "true"
```

### oauth2-proxy

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: oauth2-proxy
spec:
  replicas: 1
  selector:
    matchLabels:
      app: oauth2-proxy
  template:
    metadata:
      labels:
        app: oauth2-proxy
    spec:
      containers:
        - name: oauth2-proxy
          image: quay.io/oauth2-proxy/oauth2-proxy:latest
          ports:
            - containerPort: 4180
          envFrom:
            - configMapRef:
                name: authz-config
            - secretRef:
                name: authz-secret
---
apiVersion: v1
kind: Service
metadata:
  name: oauth2-proxy
spec:
  selector:
    app: oauth2-proxy
  ports:
    - port: 4180
      targetPort: 4180
```

### nebrains-authz

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: nebrains-authz
spec:
  replicas: 2
  selector:
    matchLabels:
      app: nebrains-authz
  template:
    metadata:
      labels:
        app: nebrains-authz
    spec:
      containers:
        - name: nebrains-authz
          image: ghcr.io/xgui3783/nebrains-authz:latest
          ports:
            - containerPort: 8000
          envFrom:
            - configMapRef:
                name: authz-config
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8000
          livenessProbe:
            httpGet:
              path: /healthz
              port: 8000
---
apiVersion: v1
kind: Service
metadata:
  name: nebrains-authz
spec:
  selector:
    app: nebrains-authz
  ports:
    - port: 8000
      targetPort: 8000
```

### Middleware

A single Traefik `ForwardAuth` middleware points at `nebrains-authz`.
`authRequestHeaders` forwards the session cookie so it can reach oauth2-proxy;
`authResponseHeaders` copies the identity headers — and the refreshed session
cookie — from a `200` onto the request to the upstream.

Unlike the nginx setup there is **no** `errors` middleware turning a `401` into a
login redirect. Traefik's `errors` middleware serves the login page's body but
keeps the original `401` status, which a browser won't follow. Instead,
`NEBRAINS_AUTHZ_SIGNIN_URL` (set above) makes `nebrains-authz` return the `302`
to login itself — Traefik relays that non-2xx response verbatim. A `403` is still
returned as-is, so a forbidden user is not bounced to login.

```yaml
apiVersion: traefik.io/v1alpha1
kind: Middleware
metadata:
  name: forward-auth
spec:
  forwardAuth:
    # Fully qualify the address: Traefik resolves it from *its own* namespace, so
    # a bare `nebrains-authz` would fail to resolve. Adjust the namespace.
    address: http://nebrains-authz.default.svc.cluster.local:8000/authz
    authRequestHeaders:
      - Cookie
      - Authorization
    authResponseHeaders:
      - X-User
      - X-Email
      - X-Groups
      - X-Roles
      - Set-Cookie
```

### Ingress

Two standard `Ingress`es share the host. The first sends the `/oauth2/` login
endpoints straight to oauth2-proxy. The second guards everything else, attaching
the `forward-auth` middleware through the `router.middlewares` annotation.

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: oauth2-proxy
  annotations:
    traefik.ingress.kubernetes.io/router.entrypoints: websecure
    traefik.ingress.kubernetes.io/router.tls.certresolver: letsencrypt
spec:
  rules:
    - host: app.example.org
      http:
        paths:
          - path: /oauth2
            pathType: Prefix
            backend:
              service:
                name: oauth2-proxy
                port:
                  number: 4180
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: app
  annotations:
    traefik.ingress.kubernetes.io/router.entrypoints: websecure
    traefik.ingress.kubernetes.io/router.tls.certresolver: letsencrypt
    traefik.ingress.kubernetes.io/router.middlewares: default-forward-auth@kubernetescrd
spec:
  rules:
    - host: app.example.org
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: upstream
                port:
                  number: 80
```

> `authRequestHeaders` forwards the request's `Cookie` to `nebrains-authz` so it
> can hand it to oauth2-proxy; `authResponseHeaders` passes `X-User` / `X-Email` /
> `X-Groups` / `X-Roles` (and `Set-Cookie`, for the refreshed session) through to
> the upstream. The `router.middlewares` value is `<namespace>-<name>@kubernetescrd`
> — adjust `default` if the `Middleware` (and the `address` namespace above) live
> elsewhere. Swap the `certresolver` annotation for your own TLS setup. More
> specific paths win, so `/oauth2` is matched ahead of `/`.
>
> Traefik sends `X-Forwarded-Method` / `X-Forwarded-Uri` (not the
> `X-Original-*` headers nginx uses). `authorize()` ignores method and path by
> default, so this works as-is; read those headers in the app if you add
> path-based rules.
