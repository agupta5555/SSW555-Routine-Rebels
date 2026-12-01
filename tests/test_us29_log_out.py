"""US-29: Log Out.

As a logged-in user, I want to log out of my account so that another person
cannot access my information.
"""

from flask import session

from app import logout

PASSWORD = 'correct-horse-9'


def register_and_login(client, username='nikunj'):
    client.post('/register', data={
        'username': username,
        'password': PASSWORD,
        'confirm_password': PASSWORD,
    })
    return client.post('/login', data={'username': username, 'password': PASSWORD})


def test_us29_logout_view_clears_the_session_unit(app):
    """Unit: the view removes all existing session data before redirecting."""
    with app.test_request_context('/logout', method='POST'):
        session['login_token'] = 'stale session'
        session['temporary_preference'] = 'private'

        response = logout()

        assert dict(session) == {'_flashes': [('message', 'You have been logged out.')]}
        assert response.status_code == 302
        assert response.location == '/login'


def test_us29_logged_in_user_can_log_out_and_return_to_login(client):
    """Integration AC: choosing logout ends the session and shows the login screen."""
    register_and_login(client)

    response = client.post('/logout', follow_redirects=True)

    assert response.status_code == 200
    assert b'You have been logged out.' in response.data
    assert b'>Log in</h2>' in response.data
    assert b'action="/logout"' not in response.data
    assert b'href="/register"' in response.data
    with client.session_transaction() as flask_session:
        assert 'login_token' not in flask_session
    assert client.get('/settings/privacy').location == '/login'


def test_us29_logout_is_post_only(client):
    response = client.get('/logout')

    assert response.status_code == 405


def test_us29_logout_is_safe_when_the_session_has_already_ended(client):
    response = client.post('/logout')

    assert response.status_code == 302
    assert response.location == '/login'


def test_us29_navigation_shows_logout_only_for_logged_in_users(client):
    anonymous_page = client.get('/').data.decode()

    assert 'action="/logout"' not in anonymous_page
    assert 'href="/login"' in anonymous_page

    register_and_login(client)
    logged_in_page = client.get('/habit-tracker').data.decode()

    assert logged_in_page.count('action="/logout"') == 2
    assert 'href="/login"' not in logged_in_page


def test_us29_missing_account_clears_stale_session(client):
    with client.session_transaction() as flask_session:
        flask_session['login_token'] = 'stale session'

    assert client.get('/friends').status_code == 401
    with client.session_transaction() as flask_session:
        assert not flask_session
    assert b'action="/logout"' not in client.get('/').data
