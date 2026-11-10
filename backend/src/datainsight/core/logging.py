import logging

logger = logging.getLogger("datainsight")


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def log_startup(app_name: str, app_env: str) -> None:
    """Log non-sensitive startup context; credentials are intentionally excluded."""
    logger.info("application_started name=%s environment=%s", app_name, app_env)
