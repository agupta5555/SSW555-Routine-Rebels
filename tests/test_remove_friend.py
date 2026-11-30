"""Removing a friend revokes the relationship and progress access."""

import pytest

from extensions import db
from models import FriendRequest, Habit, HabitShare, User


def login_as(client, user):
    with client.session_transaction() as session:
        session['user_id'] = user.id


@pytest.fixture
def people(client):
    users = [User(username=name, password_hash='unused', profile_visibility='friends')
             for name in ('alex', 'sam', 'other')]
    db.session.add_all(users)
    db.session.commit()
    return users


@pytest.mark.parametrize('reverse', [False, True])
def test_removal_revokes_both_lists_and_profile_access(client, people, reverse):
    alex, sam, other = people
    sender, receiver = (sam, alex) if reverse else (alex, sam)
    db.session.add(FriendRequest(sender=sender, receiver=receiver, status='accepted'))
    db.session.add(FriendRequest(sender=alex, receiver=other, status='accepted'))
    db.session.add(Habit(user=alex, name='Secret run'))
    db.session.commit()
    login_as(client, sam)
    assert b'Secret run' in client.get('/profile/alex').data
    login_as(client, alex)
    assert b'Remove friend' in client.get('/profile/sam').data

    response = client.post(f'/friends/{sam.id}/remove')

    assert response.status_code == 200
    assert not alex.is_friends_with(sam)
    assert not sam.is_friends_with(alex)
    assert client.get('/friends').get_json()['friends'] == ['other']
    assert b'Remove friend' not in client.get('/profile/sam').data
    login_as(client, sam)
    assert client.get('/friends').get_json()['friends'] == []
    assert b'Secret run' not in client.get('/profile/alex').data


def test_removal_revokes_habit_shares_both_ways_and_keeps_other_shares(client, people):
    alex, sam, other = people
    db.session.add(FriendRequest(sender=alex, receiver=sam, status='accepted'))
    db.session.add(FriendRequest(sender=sam, receiver=alex, status='pending'))
    first = Habit(user=alex, name='Run', completed_dates='["2026-01-01"]')
    second = Habit(user=sam, name='Read')
    db.session.add_all([first, second])
    db.session.flush()
    db.session.add_all([HabitShare(habit=first, user=sam),
                        HabitShare(habit=first, user=other),
                        HabitShare(habit=second, user=alex)])
    db.session.commit()
    login_as(client, alex)

    client.post(f'/friends/{sam.id}/remove')

    assert FriendRequest.query.count() == 0
    assert HabitShare.query.one().user_id == other.id
    assert first.completed_dates == '["2026-01-01"]'
    login_as(client, sam)
    assert client.get(f'/shared-habits/{first.id}/progress').status_code == 403
    assert client.post(f'/shared-habits/{first.id}/complete').status_code == 403
    assert client.get('/shared-habits').get_json()['count'] == 0
    login_as(client, other)
    assert client.get(f'/shared-habits/{first.id}/progress').status_code == 200


@pytest.mark.parametrize('status', ['pending', 'declined'])
def test_non_friend_cannot_be_removed(client, people, status):
    alex, sam, _ = people
    db.session.add(FriendRequest(sender=alex, receiver=sam, status=status))
    db.session.commit()
    login_as(client, alex)
    assert client.post(f'/friends/{sam.id}/remove').status_code == 404
    assert FriendRequest.query.one().status == status


def test_requires_login_and_cannot_remove_others_relationship(client, people):
    alex, sam, other = people
    db.session.add(FriendRequest(sender=alex, receiver=sam, status='accepted'))
    db.session.commit()
    assert client.post(f'/friends/{sam.id}/remove').status_code == 401
    login_as(client, other)
    assert client.post(f'/friends/{sam.id}/remove').status_code == 404
    assert alex.is_friends_with(sam)
    assert client.post(f'/friends/{other.id}/remove').status_code == 404
    assert client.post('/friends/99999/remove').status_code == 404
    assert client.get(f'/friends/{sam.id}/remove').status_code == 405


def test_profile_form_redirect_and_repeat_removal(client, people):
    alex, sam, _ = people
    db.session.add(FriendRequest(sender=alex, receiver=sam, status='accepted'))
    db.session.commit()
    login_as(client, alex)
    response = client.post(f'/friends/{sam.id}/remove', data={'redirect': 'profile'},
                           follow_redirects=True)
    assert response.status_code == 200
    assert b'Remove friend' not in response.data
    assert client.post(f'/friends/{sam.id}/remove').status_code == 404
