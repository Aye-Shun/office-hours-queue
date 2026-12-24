"""Settings, all from environment variables."""

import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def usable_address(url):
    """Hosted databases hand out addresses made for other drivers. This makes one work here."""
    parts = urlsplit(url)
    # asyncpg passes options it doesn't know to the server, which refuses them.
    options = [(name, value) for name, value in parse_qsl(parts.query) if name != "channel_binding"]
    # Neon's pooled address drops LISTEN without an error. The same name without "-pooler" is the direct one.
    host = parts.netloc.replace("-pooler.", ".") if parts.netloc.endswith(".neon.tech") else parts.netloc
    return urlunsplit(parts._replace(netloc=host, query=urlencode(options)))


DATABASE_URL = usable_address(
    os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres").strip()
)
REQUESTS_PER_MINUTE = int(os.environ.get("REQUESTS_PER_MINUTE", 600))
QUEUES_PER_HOUR = int(os.environ.get("QUEUES_PER_HOUR", 20))
MOST_SCREENS = int(os.environ.get("MOST_SCREENS", 500))
ADDRESS_HEADER = os.environ.get("ADDRESS_HEADER")

# 0 keeps queues until a helper deletes them.
DELETE_AFTER_HOURS = int(os.environ.get("DELETE_AFTER_HOURS", 0))
