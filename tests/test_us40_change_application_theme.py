"""US-40: Change Application Theme."""

import pytest
from sqlalchemy import inspect, text

from extensions import db
from models import User

PASSWORD = 'correct-horse-9'


def register(client, username='nikunj'):
    return client.post('/register', data={
        'username': username,
        'password': PASSWORD,
        'confirm_password': PASSWORD,
    })


def login(client, username='nikunj'):
    return client.post('/login', data={'username': username, 'password': PASSWORD})


@pytest.mark.parametrize('saved_theme,expected', [
    ('light', 'light'),
    ('dark', 'dark'),
    ('unexpected', 'light'),
])
def test_us40_user_resolves_saved_theme_safely_unit(app, saved_theme, expected):
    """Unit: only supported stored values can become the rendered theme."""
    user = User(username='nikunj', password_hash='not-used', theme=saved_theme)

    assert user.resolved_theme == expected


def test_us40_theme_settings_require_login(client):
    response = client.get('/settings/theme')

    assert response.status_code == 302
    assert response.location == '/login'


def test_us40_new_accounts_default_to_light_theme(client):
    register(client)
    login(client)

    response = client.get('/settings/theme')

    assert User.query.one().theme == 'light'
    assert b'data-theme="light"' in response.data
    assert b'value="light"' in response.data


def test_us40_user_can_select_dark_theme_across_the_app(client):
    register(client)
    login(client)

    response = client.post('/settings/theme', data={'theme': 'dark'}, follow_redirects=True)

    assert response.status_code == 200
    assert b'Dark theme saved.' in response.data
    assert b'data-theme="dark"' in response.data
    assert User.query.one().theme == 'dark'
    assert b'data-theme="dark"' in client.get('/habit-tracker').data
    assert b'data-theme="dark"' in client.get('/').data


def test_us40_dark_theme_remains_after_signing_in_again(client):
    """AC: the account theme is restored after the browser session ends."""
    register(client)
    login(client)
    client.post('/settings/theme', data={'theme': 'dark'})
    with client.session_transaction() as flask_session:
        flask_session.clear()

    signed_out_page = client.get('/')
    assert b'data-theme="light"' in signed_out_page.data

    response = login(client)
    assert response.status_code == 302
    assert b'data-theme="dark"' in client.get('/habit-tracker').data


def test_us40_user_can_switch_back_to_light_theme(client):
    register(client)
    login(client)
    client.post('/settings/theme', data={'theme': 'dark'})

    response = client.post('/settings/theme', data={'theme': 'light'}, follow_redirects=True)

    assert response.status_code == 200
    assert b'Light theme saved.' in response.data
    assert b'data-theme="light"' in response.data
    assert User.query.one().theme == 'light'


def test_us40_invalid_theme_is_rejected_without_changing_preference(client):
    register(client)
    login(client)

    response = client.post('/settings/theme', data={'theme': 'sepia'})

    assert response.status_code == 400
    assert b'Choose either the light or dark theme.' in response.data
    assert User.query.one().theme == 'light'
    assert b'data-theme="light"' in response.data


def test_us40_theme_navigation_is_only_shown_when_logged_in(client):
    assert b'href="/settings/theme"' not in client.get('/').data

    register(client)
    login(client)
    page = client.get('/').data

    assert page.count(b'href="/settings/theme"') == 2


def test_us40_init_db_adds_theme_to_existing_user_table(app):
    """Integration: existing accounts receive a light default during migration."""
    from app import init_db

    db.session.remove()
    User.__table__.drop(db.engine)
    with db.engine.begin() as connection:
        connection.execute(text(
            'CREATE TABLE user (id INTEGER PRIMARY KEY, username VARCHAR(30) NOT NULL, '
            'password_hash VARCHAR(255) NOT NULL, created_at DATETIME)'
        ))
        connection.execute(text(
            "INSERT INTO user (id, username, password_hash) VALUES (1, 'legacy', 'hash')"
        ))

    init_db()

    columns = {column['name'] for column in inspect(db.engine).get_columns('user')}
    saved_theme = db.session.execute(text('SELECT theme FROM user WHERE id = 1')).scalar_one()
    assert 'theme' in columns
    assert saved_theme == 'light'
