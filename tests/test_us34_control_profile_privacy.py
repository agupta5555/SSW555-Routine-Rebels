"""US-34: Control Profile Privacy."""

import pytest
from sqlalchemy import inspect, text

from extensions import db
from models import Habit, User

PASSWORD = 'correct-horse-9'


def register(client, username):
    return client.post('/register', data={
        'username': username,
        'password': PASSWORD,
        'confirm_password': PASSWORD,
    })


def login(client, username):
    return client.post('/login', data={'username': username, 'password': PASSWORD})


@pytest.mark.parametrize('visibility,viewer_kind,expected', [
    ('private', 'owner', True),
    ('private', 'other', False),
    ('private', 'anonymous', False),
    ('public', 'other', True),
    ('public', 'anonymous', True),
])
def test_us34_profile_permission_rule_unit(app, visibility, viewer_kind, expected):
    """Unit: the model enforces public access while always allowing the owner."""
    owner = User(username='owner', password_hash='not-used', profile_visibility=visibility)
    other = User(username='other', password_hash='not-used')
    db.session.add_all([owner, other])
    db.session.commit()
    viewers = {'owner': owner, 'other': other, 'anonymous': None}

    assert owner.can_share_progress_with(viewers[viewer_kind]) is expected


def test_us34_privacy_settings_require_login(client):
    response = client.get('/settings/privacy')

    assert response.status_code == 302
    assert response.location == '/login'


def test_us34_user_can_save_and_revisit_privacy_setting(client):
    register(client, 'owner')
    login(client, 'owner')

    response = client.post('/settings/privacy', data={
        'profile_visibility': 'public',
    }, follow_redirects=True)

    assert response.status_code == 200
    assert b'Privacy settings saved.' in response.data
    assert b'value="public"' in response.data
    assert User.query.filter_by(username='owner').one().profile_visibility == 'public'


def test_us34_invalid_privacy_value_is_rejected(client):
    register(client, 'owner')
    login(client, 'owner')

    response = client.post('/settings/privacy', data={
        'profile_visibility': 'friends-only',
    })

    assert response.status_code == 400
    assert b'Choose private, friends only, or public' in response.data
    assert User.query.filter_by(username='owner').one().profile_visibility == 'private'


def test_us34_private_progress_is_hidden_from_another_user(client):
    register(client, 'owner')
    register(client, 'viewer')
    login(client, 'owner')
    client.post('/habit-tracker', data={'name': 'Private meditation'})
    habit = Habit.query.filter_by(name='Private meditation').one()
    assert habit.user.username == 'owner'

    login(client, 'viewer')
    response = client.get('/profile/owner')

    assert response.status_code == 200
    assert b'Progress is private' in response.data
    assert b'Private meditation' not in response.data
    assert b'Total completions' not in response.data


def test_us34_public_progress_is_visible_to_another_user(client):
    register(client, 'owner')
    register(client, 'viewer')
    login(client, 'owner')
    client.post('/settings/privacy', data={'profile_visibility': 'public'})
    client.post('/habit-tracker', data={'name': 'Meditate'})
    habit = Habit.query.filter_by(name='Meditate').one()
    habit.completed_dates = '["2026-11-20", "2026-11-21"]'
    db.session.commit()

    login(client, 'viewer')
    response = client.get('/profile/owner')

    assert response.status_code == 200
    assert b'Progress is private' not in response.data
    assert b'>1</p>' in response.data
    assert b'>2</p>' in response.data
    assert b'Total completions' in response.data


def test_us34_owner_can_always_view_private_progress(client):
    register(client, 'owner')
    login(client, 'owner')
    client.post('/habit-tracker', data={'name': 'Read'})

    response = client.get('/profile/owner')

    assert response.status_code == 200
    assert b'Progress is private' not in response.data
    assert b'>1</p>' in response.data
    assert b'Habits' in response.data


def test_us34_unknown_profile_returns_not_found(client):
    assert client.get('/profile/missing-user').status_code == 404


def test_us34_init_db_migrates_existing_user_and_habit_tables(app):
    """Integration: existing installs receive both columns without losing tables."""
    from app import init_db

    db.session.remove()
    Habit.__table__.drop(db.engine)
    User.__table__.drop(db.engine)
    with db.engine.begin() as connection:
        connection.execute(text(
            'CREATE TABLE user (id INTEGER PRIMARY KEY, username VARCHAR(30) NOT NULL, '
            'password_hash VARCHAR(255) NOT NULL, created_at DATETIME)'
        ))
        connection.execute(text(
            'CREATE TABLE habit (id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL)'
        ))

    init_db()

    inspector = inspect(db.engine)
    user_columns = {column['name'] for column in inspector.get_columns('user')}
    habit_columns = {column['name'] for column in inspector.get_columns('habit')}
    assert 'profile_visibility' in user_columns
    assert 'user_id' in habit_columns
