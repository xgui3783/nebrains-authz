import os
from pathlib import Path

NEBRAINS_AUTHZ_OAUTH_ENDPOINT = os.getenv("NEBRAINS_AUTHZ_OAUTH_ENDPOINT", "http://oauth2-proxy:4180")

# Directory served for static assets (the 403 page, images, ...). Defaults to
# the one shipped in the package; override to point at a mounted directory
# (e.g. a Helm ConfigMap) to customise the pages without rebuilding the image.
NEBRAINS_AUTHZ_STATIC_DIR = Path(
    os.getenv("NEBRAINS_AUTHZ_STATIC_DIR") or (Path(__file__).parent / "static")
)

NEBRAINS_AUTHZ_AUD = os.getenv("NEBRAINS_AUTHZ_AUD")
NEBRAINS_AUTHZ_IAM_ENDPOINT = os.getenv("NEBRAINS_AUTHZ_IAM_ENDPOINT", "https://iam.ebrains.eu/auth/realms/hbp")
NEBRAINS_AUTHZ_IDM_ENDPOINT = os.getenv("NEBRAINS_AUTHZ_IDM_ENDPOINT", "https://idm.ebrains.eu")

NEBRAINS_AUTHZ_ALLOW_TEAM = set(os.getenv("NEBRAINS_AUTHZ_ALLOW_TEAM", "").split(","))
NEBRAINS_AUTHZ_ALLOW_GROUP = set(os.getenv("NEBRAINS_AUTHZ_ALLOW_GROUP", "").split(","))

# not supported yet
# NEBRAINS_AUTHZ_ALLOW_UNIT = set(os.getenv("NEBRAINS_AUTHZ_ALLOW_UNIT", "").split(","))

NEBRAINS_AUTHZ_TIMEOUT = float(os.getenv("NEBRAINS_AUTHZ_TIMEOUT", 2.0))

NEBRAINS_AUTHZ_REDIS = os.getenv("NEBRAINS_AUTHZ_REDIS", "redis://localhost:6379")

NEBRAINS_AUTHZ_SIGNIN_URL = os.getenv("NEBRAINS_AUTHZ_SIGNIN_URL")

NEBRAINS_AUTHZ_LOG_LEVEL = os.getenv("NEBRAINS_AUTHZ_LOG_LEVEL", "INFO").upper()
