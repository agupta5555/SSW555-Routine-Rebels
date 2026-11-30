"""
US-35: View a Friend's Progress

As a user, I want to view my friend's shared habit progress so that we can
motivate each other.
"""

import json
from datetime import date, timedelta

import pytest

from extensions import db
from models import FriendRequest, Habit, User

PASSWORD = 'correct-horse-9'
TODAY = date.today()


def add_user(username, visibility='friends'):
    user = User(username=username, profile_visibility=visibility)
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.commit()
    return user


def befriend(first, second, status='accepted'):
    db.session.add(FriendRequest(sender_id=first.id, receiver_id=second.id, status=status))
    db.session.commit()


def add_habit(owner, name, days=()):
    habit = Habit(name=name, user_id=owner.id,
                  completed_dates=json.dumps([day.isoformat() for day in days]))
    db.session.add(habit)
    db.session.commit()
    return habit


def login(client, username):
    client.post('/login', data={'username': username, 'password': PASSWORD})


@pytest.fixture
def neil_and_alex(client):
    neil = add_user('neil')
    alex = add_user('alex')
    login(client, 'neil')
    return neil, alex


def test_us35_friend_sees_shared_progress_on_profile(client, neil_and_alex):
    """AC: A friend who shares progress shows it on their profile."""
    neil, alex = neil_and_alex
    befriend(neil, alex)
    add_habit(alex, 'Run', [TODAY - timedelta(days=2), TODAY - timedelta(days=1), TODAY])
    add_habit(alex, 'Read', [TODAY - timedelta(days=3)])

    page = client.get('/profile/alex').data.decode()

    assert 'data-testid="habit-progress"' in page
    assert 'Run' in page and '3 day streak' in page
    assert 'Read' in page and '0 day streak' in page
    assert page.count('Done today') == 1
    assert 'data-testid="friend-badge"' in page


def test_us35_friendship_works_in_either_direction(client, neil_and_alex):
    neil, alex = neil_and_alex
    befriend(alex, neil)
    add_habit(alex, 'Run', [TODAY])

    assert 'data-testid="habit-progress"' in client.get('/profile/alex').data.decode()


@pytest.mark.parametrize('status', ['pending', 'declined'])
def test_us35_non_friends_cannot_see_friends_only_progress(client, neil_and_alex, status):
    neil, alex = neil_and_alex
    befriend(neil, alex, status=status)
    add_habit(alex, 'Run', [TODAY])

    page = client.get('/profile/alex').data.decode()

    assert 'Progress is private' in page
    assert 'Run' not in page


def test_us35_strangers_and_logged_out_visitors_cannot_see_friends_only_progress(client):
    alex = add_user('alex')
    add_user('sam')
    add_habit(alex, 'Run', [TODAY])

    assert 'Progress is private' in client.get('/profile/alex').data.decode()
    login(client, 'sam')
    assert 'Progress is private' in client.get('/profile/alex').data.decode()


def test_us35_private_profile_stays_hidden_from_friends(client, neil_and_alex):
    """Risk: privacy settings still apply between friends."""
    neil, alex = neil_and_alex
    alex.profile_visibility = 'private'
    db.session.commit()
    befriend(neil, alex)
    add_habit(alex, 'Run', [TODAY])

    page = client.get('/profile/alex').data.decode()

    assert 'Progress is private' in page
    assert 'Run' not in page


def test_us35_public_profiles_still_show_progress_to_everyone(client):
    alex = add_user('alex', visibility='public')
    add_habit(alex, 'Run', [TODAY])

    assert 'data-testid="habit-progress"' in client.get('/profile/alex').data.decode()


def test_us35_owner_always_sees_own_progress(client):
    neil = add_user('neil')
    add_habit(neil, 'Run', [TODAY])
    login(client, 'neil')

    page = client.get('/profile/neil').data.decode()

    assert 'data-testid="habit-progress"' in page
    assert 'data-testid="friend-badge"' not in page


def test_us35_only_the_friends_own_habits_are_shown(client, neil_and_alex):
    neil, alex = neil_and_alex
    befriend(neil, alex)
    add_habit(alex, 'Run')
    add_habit(neil, 'Secret journal')

    page = client.get('/profile/alex').data.decode()

    assert 'Run' in page
    assert 'Secret journal' not in page


def test_us35_friends_only_can_be_chosen_in_privacy_settings(client):
    add_user('neil', visibility='private')
    login(client, 'neil')

    assert 'value="friends"' in client.get('/settings/privacy').data.decode()
    response = client.post('/settings/privacy', data={'profile_visibility': 'friends'})

    assert response.status_code == 302
    assert User.query.filter_by(username='neil').one().profile_visibility == 'friends'


def test_us35_is_friends_with_unit(app):
    neil = add_user('neil')
    alex = add_user('alex')
    sam = add_user('sam')
    befriend(neil, alex)
    befriend(neil, sam, status='pending')

    assert neil.is_friends_with(alex) and alex.is_friends_with(neil)
    assert not neil.is_friends_with(sam)
    assert alex.can_share_progress_with(neil)
    assert not sam.can_share_progress_with(neil)
    assert not alex.can_share_progress_with(None)
