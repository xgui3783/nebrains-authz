"""Central logging for nebrains-authz.

Import the shared ``logger`` anywhere (``from .log import logger``) and call
``configure_logging()`` once at startup (done in the app lifespan). The level is
set by ``NEBRAINS_AUTHZ_LOG_LEVEL`` (default ``INFO``).

Records propagate to the root logger on purpose: that is where
``opentelemetry-instrument`` attaches its OTLP log handler, so propagation is
what lets our logs be forwarded (e.g. to Loki) when OTel is enabled.
"""

import logging

from .config import NEBRAINS_AUTHZ_LOG_LEVEL

logger = logging.getLogger("nebrains_authz")

_configured = False


def configure_logging() -> None:
    """Set our level and ensure records reach stdout (and any OTLP handler).

    Idempotent. We keep ``propagate = True`` so records flow to the root logger,
    where both our stdout handler and the OTLP log handler installed by
    ``opentelemetry-instrument`` live. uvicorn configures its own loggers but not
    the root logger, so we add the stdout handler to root ourselves — without
    lowering the root level, so noisy third-party INFO logs stay quiet while our
    records (gated by our own level) still print.
    """
    global _configured
    if _configured:
        return
    _configured = True

    logger.setLevel(NEBRAINS_AUTHZ_LOG_LEVEL)
    logger.propagate = True

    root = logging.getLogger()
    if not any(getattr(h, "_nebrains_authz", False) for h in root.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        )
        handler._nebrains_authz = True  # mark so we don't add a duplicate
        root.addHandler(handler)
