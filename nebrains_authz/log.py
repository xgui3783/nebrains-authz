"""Central logging for nebrains-authz.

Import the shared ``logger`` anywhere (``from .log import logger``) and call
``configure_logging()`` once at startup (done in the app lifespan). The level is
set by ``NEBRAINS_AUTHZ_LOG_LEVEL`` (default ``INFO``).
"""

import logging

from .config import NEBRAINS_AUTHZ_LOG_LEVEL

logger = logging.getLogger("nebrains_authz")

_configured = False


def configure_logging() -> None:
    """Give our logger a handler so it prints under uvicorn or standalone.

    Idempotent. When running under uvicorn we reuse its handler (so our lines
    share the server's format); otherwise we attach a plain stream handler.
    """
    global _configured
    if _configured:
        return
    _configured = True

    logger.setLevel(NEBRAINS_AUTHZ_LOG_LEVEL)

    uvicorn_error = logging.getLogger("uvicorn.error")
    if uvicorn_error.handlers:
        logger.handlers = uvicorn_error.handlers
    else:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        )
        logger.addHandler(handler)

    # Our logger owns its output; don't double-log through the root logger.
    logger.propagate = False
