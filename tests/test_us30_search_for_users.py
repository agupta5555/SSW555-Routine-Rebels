"""
US-30: Search for Users

As a user, I want to search for other users by username so that I can find
people I know.
"""

import re

import pytest

from extensions import db
from models import FriendRequest, User, search_users

PASSWORD = 'correct-horse-9'


def add_user(username, visibility='public'):
    user = User(username=username, profile_visibility=visibility)
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.commit()
    return user


def login(client, username):
    return client.post('/login', data={'username': username, 'password': PASSWORD})


def search(client, query):
    return client.get('/users/search', query_string={'q': query})


def result_names(response):
    return re.findall(r'href="/profile/([^"]+)"', response.data.decode())


@pytest.fixture
def searcher(client):
    user = add_user('neil')
    login(client, 'neil')
    return user


def test_us30_matching_users_are_displayed(client, searcher):
    """AC: Searching another user's username displays matching users."""
    add_user('alex')
    add_user('alexandra')
    add_user('sam')

    response = search(client, 'alex')

    assert response.status_code == 200
    assert result_names(response) == ['alex', 'alexandra']
    assert '2 results for “alex”' in response.data.decode()


def test_us30_search_is_case_insensitive_and_partial(client, searcher):
    add_user('JordanLee')

    assert result_names(search(client, 'danl')) == ['JordanLee']


def test_us30_exact_match_is_listed_first(client, searcher):
    add_user('alexis')
    add_user('alex')

    assert result_names(search(client, 'ALEX')) == ['alex', 'alexis']


def test_us30_results_link_to_profiles(client, searcher):
    add_user('alex')

    assert 'href="/profile/alex"' in search(client, 'alex').data.decode()


def test_us30_searcher_is_not_in_results(client, searcher):
    assert result_names(search(client, 'neil')) == []


def test_us30_no_matches_shows_message(client, searcher):
    add_user('alex')

    response = search(client, 'zzz')

    assert result_names(response) == []
    assert 'No users match that username.' in response.data.decode()


def test_us30_blank_search_shows_form_without_results(client, searcher):
    add_user('alex')

    response = search(client, '   ')

    assert response.status_code == 200
    assert result_names(response) == []
    assert 'data-testid="search-summary"' not in response.data.decode()


def test_us30_private_profiles_need_the_exact_username(client, searcher):
    """Risk: privacy settings restrict which users appear."""
    add_user('casey', visibility='private')

    assert result_names(search(client, 'cas')) == []
    exact = search(client, 'Casey')
    assert result_names(exact) == ['casey']
    assert 'Private' in exact.data.decode()


def test_us30_wildcards_are_matched_literally(client, searcher):
    add_user('a_b')
    add_user('axb')

    assert result_names(search(client, '_')) == ['a_b']
    assert result_names(search(client, '%')) == []


def test_us30_friends_are_marked(client, searcher):
    alex = add_user('alex')
    add_user('alexis')
    db.session.add(FriendRequest(sender_id=searcher.id, receiver_id=alex.id, status='accepted'))
    db.session.commit()

    page = search(client, 'alex').data.decode()

    assert page.count('>Friend<') == 1


def test_us30_results_are_limited(app):
    searcher = add_user('neil')
    for number in range(25):
        add_user(f'user{number:02d}')

    assert len(search_users('user', searcher)) == 20


def test_us30_search_requires_login(client):
    response = search(client, 'alex')

    assert response.status_code == 302
    assert response.headers['Location'].endswith('/login')


def test_us30_find_people_link_only_shows_when_logged_in(client):
    assert 'href="/users/search"' not in client.get('/login').data.decode()
    add_user('neil')
    login(client, 'neil')
    assert 'href="/users/search"' in client.get('/habit-tracker').data.decode()
