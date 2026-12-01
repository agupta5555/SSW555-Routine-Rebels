import re
from pathlib import Path

import pytest

import security
from extensions import db
from models import LoginSession

PASSWORD = 'correct-horse-9'


def form_token(client, path, **kwargs):
    page = client.get(path, **kwargs)
    assert page.status_code == 200
    return re.search(rb'name="csrf_token" value="([^"]+)"', page.data)[1].decode()


def register(client, **kwargs):
    token = form_token(client, '/register', **kwargs)
    return client.post('/register', data={
        'csrf_token': token,
        'username': 'alex',
        'password': PASSWORD,
        'confirm_password': PASSWORD,
    }, **kwargs)


def test_browser_forms_require_csrf_and_change_token_at_sign_in(app):
    client = app.test_client()
    guest_token = form_token(client, '/login')
    assert client.post('/login').status_code == 400
    assert client.post('/register', data={'csrf_token': 'incorrect'}).status_code == 400
    assert register(client).location == '/habit-tracker'

    signed_in_token = form_token(client, '/habit-tracker')
    assert signed_in_token != guest_token
    assert client.post('/logout').status_code == 400
    assert client.post('/logout', data={'csrf_token': guest_token}).status_code == 400
    assert client.post('/habit-tracker', data={'name': 'Read'}).status_code == 400
    assert client.post('/habit-tracker', data={
        'name': 'Read', 'csrf_token': signed_in_token,
    }).status_code == 302
    assert client.post('/logout', data={'csrf_token': signed_in_token}).location == '/login'
    assert client.get('/habit-tracker').location == '/login'


def test_logout_revokes_current_browser_session(app):
    first, second = app.test_client(), app.test_client()
    assert register(first).location == '/habit-tracker'
    assert second.post('/login', data={
        'csrf_token': form_token(second, '/login'),
        'username': 'alex', 'password': PASSWORD,
    }).location == '/habit-tracker'
    assert LoginSession.query.count() == 2
    assert first.post('/logout', data={
        'csrf_token': form_token(first, '/habit-tracker'),
    }).status_code == 302
    assert LoginSession.query.count() == 1
    assert first.get('/session/status').json == {'session_version': None}
    assert second.get('/habit-tracker').status_code == 200


@pytest.mark.parametrize('absolute', [False, True])
def test_sessions_expire_and_status_checks_do_not_keep_them_alive(
    habit_client, monkeypatch, absolute,
):
    login_session = LoginSession.query.one()
    now = login_session.created_at
    if absolute:
        now += security.SESSION_MAX_SECONDS - 1
        login_session.last_seen_at = now - 1
        db.session.commit()
    else:
        now += security.SESSION_IDLE_SECONDS - 1
    monkeypatch.setattr(security, 'time', lambda: now)

    initial_status = habit_client.get('/session/status')
    assert initial_status.json['session_version']
    assert initial_status.cache_control.no_store
    now += 1
    assert habit_client.get('/session/status').json == {'session_version': None}
    assert habit_client.get('/habit-tracker').location == '/login'


def test_an_active_request_refreshes_idle_expiration(habit_client, monkeypatch):
    now = LoginSession.query.one().created_at + security.SESSION_IDLE_SECONDS - 1
    monkeypatch.setattr(security, 'time', lambda: now)

    assert habit_client.get('/habit-tracker').status_code == 200
    now += 1
    assert habit_client.get('/habit-tracker').status_code == 200


def test_login_attempts_are_limited_across_browsers_and_recover(app, monkeypatch):
    client = app.test_client()
    assert register(client).location == '/habit-tracker'
    first, second = app.test_client(), app.test_client()
    tokens = [form_token(browser, '/login') for browser in [first, second]]
    now = 100_000
    monkeypatch.setattr(security, 'time', lambda: now)

    for attempt in range(security.LOGIN_ATTEMPTS_PER_ACCOUNT):
        assert first.post('/login', data={
            'csrf_token': tokens[0], 'username': 'alex' if attempt % 2 else 'Alex',
            'password': 'incorrect-password',
        }).status_code == 400
    credentials = {'csrf_token': tokens[1], 'username': 'alex', 'password': PASSWORD}
    limited = second.post('/login', data=credentials)
    assert limited.status_code == 429
    assert limited.headers['Retry-After'] == str(security.LOGIN_WINDOW_SECONDS)
    now += security.LOGIN_WINDOW_SECONDS
    assert second.post('/login', data=credentials).location == '/habit-tracker'


def test_address_limit_applies_across_usernames(client, monkeypatch):
    monkeypatch.setattr(security, 'LOGIN_ATTEMPTS_PER_ADDRESS', 2)
    for name in ('alice', 'bobby'):
        assert client.post('/login', data={'username': name, 'password': PASSWORD}).status_code == 400
    assert client.post('/login', data={'username': 'carly', 'password': PASSWORD}).status_code == 429


def test_https_cookie_and_no_store_on_authenticated_responses(app):
    client = app.test_client()
    https = {'base_url': 'https://localhost'}
    signed_in = register(client, **https)
    cookie = signed_in.headers['Set-Cookie']
    assert cookie.startswith('routine_rebels_session=')
    assert 'Secure' in cookie and 'HttpOnly' in cookie and 'SameSite=Lax' in cookie
    assert signed_in.cache_control.no_store
    for path in ('/habit-tracker', '/habit-tracker/habits', '/settings/privacy'):
        response = client.get(path, **https)
        assert response.status_code == 200
        assert response.cache_control.no_store


def test_secret_is_persistent_per_installation_and_can_be_configured(tmp_path, monkeypatch):
    monkeypatch.delenv('SECRET_KEY', raising=False)
    first = security.load_secret_key(tmp_path / 'first')
    assert security.load_secret_key(tmp_path / 'first') == first
    assert security.load_secret_key(tmp_path / 'second') != first
    assert Path(tmp_path / 'first' / 'session.key').stat().st_mode & 0o077 == 0
    monkeypatch.setenv('SECRET_KEY', 'configured-test-value-for-session-cookie-signing')
    assert security.load_secret_key(tmp_path / 'first').startswith('configured-')
