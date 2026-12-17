from typing import NamedTuple, Any
from dataclasses import dataclass, field
from base64 import b64decode
import json

from httpx import AsyncClient
import jwt
from jwt import PyJWKClient, PyJWTError, PyJWKClientConnectionError

from .exceptions import Unauthenticated
from .config import NEBRAINS_AUTHZ_AUD, NEBRAINS_AUTHZ_IDM_ENDPOINT
from .log import logger


@dataclass
class Team:
    id: str
    name: str
    title: str
    description: str


@dataclass
class Group:
    title: str
    name: str
    description: str
    acceptMembershipRequest: bool


@dataclass
class Identity:
    user: str
    email: str
    groups: set[str]
    realm_roles: set[str]
    client_roles: dict[str, set[str]]  # {client_id: {role, ...}}

    teams_set: set[str]
    idm_groups_set: set[str]

    claims: dict[str, Any] = field(repr=False)  # everything else in the token
    token: str = field(repr=False)

    def has_client_role(self, client_id: str, role: str) -> bool:
        return role in self.client_roles.get(client_id, set())


class EBClientsTuple(NamedTuple):
    iam_client: AsyncClient
    idm_client: AsyncClient
    oauth_client: AsyncClient
    jwt_client: PyJWKClient

    iam_userinfo_endpoint: str
    iam_issuer: str

    @staticmethod
    def _get_username(token: str):
        _header, body, _sig, *_rest = token.split(".")

        body_json = json.loads(
            b64decode(body.encode("utf-8") + b"====").decode("utf-8")
        )
        return body_json["preferred_username"]

    async def get_teams(self, token: str):
        username = self._get_username(token)
        resp = await self.idm_client.get(
            f"{NEBRAINS_AUTHZ_IDM_ENDPOINT}/teams",
            params={"username": username},
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        return [Team(**v) for v in resp.json()]

    async def get_groups(self, token: str):
        username = self._get_username(token)
        resp = await self.idm_client.get(
            f"{NEBRAINS_AUTHZ_IDM_ENDPOINT}/groups",
            params={"username": username},
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        return [Group(**v) for v in resp.json()]


def verify_token(token: str, client_tuple: EBClientsTuple):
    """Check signature, expiry, issuer and audience; return the claims. Blocking (may fetch keys)."""
    try:
        key = client_tuple.jwt_client.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256", "RS384", "RS512", "PS256", "PS384", "PS512",
                        "ES256", "ES384", "ES512", "EdDSA"],
            issuer=client_tuple.iam_issuer,
            audience=NEBRAINS_AUTHZ_AUD,
            options={
                "require": ["exp", "iat", "iss", "sub"],
                "verify_aud": NEBRAINS_AUTHZ_AUD is not None,
            },
            leeway=30,  # tolerate small clock differences between servers
        )
    except PyJWKClientConnectionError:
        raise  # Keycloak unreachable: let it become a 500, never a pass
    except PyJWTError as e:
        logger.warning("verify_token rejected: %s", e)
        raise Unauthenticated(f"invalid token: {e}") from e

    # if claims.get("azp") != KEYCLOAK_CLIENT_ID:
    #     raise Unauthenticated(f"token issued to {claims.get('azp')!r}, not our client")
    if (
        claims.get("typ", "Bearer") != "Bearer"
    ):  # Keycloak marks access tokens typ=Bearer
        logger.warning("verify_token rejected: typ=%r", claims.get("typ"))
        raise Unauthenticated("not an access token")
    return claims
