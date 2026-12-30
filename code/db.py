"""PostgreSQL connection factory. No other database or JSON persistence is used."""
from pathlib import Path
import os
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'vendor'))
import psycopg2
from psycopg2.extras import RealDictCursor

DEFAULT_DATABASE_URL = 'postgresql://douban_app@127.0.0.1:55439/new_douban'


def connect(database_url=None):
    """Return a transaction-capable connection whose cursors yield dictionaries."""
    return psycopg2.connect(
        database_url or os.environ.get('DATABASE_URL', DEFAULT_DATABASE_URL),
        cursor_factory=RealDictCursor,
        connect_timeout=5,
        application_name='new_douban',
    )
