# nebrains-authz Helm chart

Deploys [oauth2-proxy](https://github.com/oauth2-proxy/oauth2-proxy) and
`nebrains-authz` as siblings and puts [Traefik](https://doc.traefik.io/traefik/)'s
ForwardAuth middleware in front of an existing upstream Service, for an EBRAINS
Keycloak realm. It renders the same stack described in
[docs/deployment.md](../../docs/deployment.md), parameterised.

## Prerequisites

- Traefik as the ingress controller, with its CRDs (`Middleware`).
- An existing **redis** Service (oauth2-proxy session store).
- An existing **upstream** Service (the app being guarded).
- A TLS Secret for the host.
- A Secret with `OAUTH2_PROXY_CLIENT_ID` / `_CLIENT_SECRET` / `_COOKIE_SECRET`
  (reference it via `oauth2Proxy.existingSecret`, or let the chart create one
  from `oauth2Proxy.secret.*`).

## Install

```bash
helm install my-release ./.helm/nebrains-authz \
  --namespace my-namespace \
  --set host=my-host.co \
  --set appPath=/my-app-path \
  --set authPathPrefix=/my-auth-path \
  --set upstream.service=my-service \
  --set oauth2Proxy.existingSecret=my-authz-secret
```

Render locally first: `helm template my-release ./.helm/nebrains-authz -n my-namespace`.

## What it creates

| Resource | Purpose |
| --- | --- |
| ConfigMap | Shared oauth2-proxy + nebrains-authz (+ OTel) env. |
| Deployment/Service `*-oauth2-proxy` | Session + OIDC, auth-only (`static://202`). |
| Deployment/Service `*-authz` | ForwardAuth target on `:8000`. |
| Middleware `*-stripprefix` | Strips `authPathPrefix` before oauth2-proxy. |
| Middleware `*-fwd-auth` | ForwardAuth to nebrains-authz (FQDN address). |
| Ingress `*-auth` | `authPathPrefix` → oauth2-proxy (public). |
| Ingress `*-main` | `appPath` → upstream, gated by `*-fwd-auth`. |
| Secret `*-secret` | Only when `oauth2Proxy.existingSecret` is empty. |
| ConfigMap `*-static` | Only when `authz.forbiddenPage` is set — the overridden 403 page. |

## Key values

See [values.yaml](values.yaml) for the full set. The ones you'll usually set:
`host`, `appPath`, `authPathPrefix`, `upstream.{service,port}`,
`oauth2Proxy.existingSecret`, `authz.allowTeam`, `otel.enabled`.

Login URLs are **derived**: `https://<host><authPathPrefix>/oauth2/callback`
(register it in Keycloak) and `.../oauth2/sign_in`.

## Design notes

This chart bakes in the fixes from the deployment's "Deployment gotchas"
([../../README.md](../../README.md#deployment-gotchas)): the ForwardAuth address
is fully qualified, `NEBRAINS_AUTHZ_SIGNIN_URL` makes authz emit the login `302`
itself (no Traefik `errors` middleware), and the login prefix is handled with
`StripPrefix` rather than repointing oauth2-proxy's proxy prefix.

> **`authz.aud`:** if set, your Keycloak client must add that audience to the
> **access token**, or you get a login ↔ `/authz` redirect loop.

The `403` forbidden page ships in the image and is served by authz on a denied
`/authz` (Traefik relays the non-2xx body verbatim, so no `errors` middleware is
needed). To rebrand it without rebuilding the image, set `authz.forbiddenPage`
to your HTML — the chart mounts it over the app's static dir via
`NEBRAINS_AUTHZ_STATIC_DIR`:

```yaml
authz:
  forbiddenPage: |
    <!doctype html><html><body><h1>No entry</h1></body></html>
```
