"""Shared test setup. Runs before any test module is imported.

- Gives the app a JWT secret and puts the server folder on the import path.
- `memdb` is an in-memory MongoDB (mongomock) with the same unique email index the real database has.

Install the test tools once:  pip install -r requirements-dev.txt
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-kithi-tests-0123456789abcdef")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest


@pytest.fixture()
def memdb():
    import mongomock

    from app.database import mongo

    mongo._client = mongomock.MongoClient(tz_aware=True)
    db = mongo.get_db()
    db.users.create_index("email", unique=True)
    return db
