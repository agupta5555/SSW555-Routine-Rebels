"""
Pytest configuration and fixtures for testing.

This module provides shared fixtures used across all test files:
- app: Flask application instance with test configuration
- client: Flask test client for making HTTP requests
"""

import re

import pytest
from flask import session
from flask.testing import FlaskClient
from sqlalchemy import create_engine

from app import app as flask_app
from extensions import db
from models import User
from security import start_authenticated_session


class CSRFClient(FlaskClient):
    def post(self, *args, **kwargs):
        with self.session_transaction() as cookie:
            token = cookie.get('csrf_token')
        if token is None:
            page = self.get('/login').get_data(as_text=True)
            token = re.search(r'name="csrf_token" value="([^"]+)"', page)[1]
        headers = kwargs.setdefault('headers', {})
        headers.setdefault('X-CSRF-Token', token)
        return super().post(*args, **kwargs)

    def login_as(self, user):
        with self.session_transaction() as cookie, self.application.test_request_context():
            session.update(cookie)
            start_authenticated_session(user)
            cookie.clear()
            cookie.update(session)


@pytest.fixture
def app(tmp_path):
    """
    Create and configure a Flask application instance for testing.

    Uses a temporary SQLite database that is created fresh for each test
    and cleaned up after the test completes.

    Args:
        tmp_path: pytest fixture providing a temporary directory path

    Yields:
        Flask application configured for testing
    """
    db_path = tmp_path / "test.db"
    flask_app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{db_path}",
        SQLALCHEMY_ENGINE_OPTIONS={"connect_args": {"check_same_thread": False}},
    )

    with flask_app.app_context():
        db.session.remove()
        engines = db.engines
        original_engine = engines[None]
        test_engine = create_engine(f"sqlite:///{db_path}",
                                    connect_args={"check_same_thread": False})
        engines[None] = test_engine
        db.create_all()
        try:
            yield flask_app
        finally:
            db.session.remove()
            db.drop_all()
            engines[None] = original_engine
            test_engine.dispose()


@pytest.fixture
def client(app):
    """
    Create a Flask test client for making HTTP requests in tests.

    Args:
        app: Flask application fixture

    Returns:
        Flask test client instance
    """
    return CSRFClient(app, app.response_class)


@pytest.fixture
def habit_owner(app):
    owner = User(username='habit-owner', password_hash='unused')
    db.session.add(owner)
    db.session.commit()
    return owner


@pytest.fixture
def habit_client(client, habit_owner):
    client.login_as(habit_owner)
    return client
