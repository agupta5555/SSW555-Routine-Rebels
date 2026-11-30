"""Leaderboard rankings, selection, and progress privacy."""
import json
from datetime import date, datetime, timedelta

import pytest

from extensions import db
from models import FriendRequest, Habit, User, friends_leaderboard

TODAY = date(2026, 11, 30)


def person(name, visibility='friends'):
    user = User(username=name, password_hash='unused', profile_visibility=visibility)
    db.session.add(user)
    db.session.flush()
    return user


def habit(user, offsets, **fields):
    row = Habit(user=user, name='Practice', created_at=datetime(2026, 1, 1),
                completed_dates=json.dumps([(TODAY - timedelta(days=n)).isoformat()
                                           for n in offsets]), **fields)
    db.session.add(row)
    return row


def connect(first, second, status='accepted'):
    db.session.add(FriendRequest(sender=first, receiver=second, status=status))


def login(client, user):
    db.session.commit()
    with client.session_transaction() as session:
        session['user_id'] = user.id


def test_selected_measure_changes_rankings(client):
    me, friend = person('me'), person('friend')
    connect(friend, me)
    habit(me, [0], scheduled_days='Mon')
    habit(friend, [0, 1, 2])
    db.session.commit()
    rows = friends_leaderboard(me, TODAY)
    assert [(r['username'], r['completed'], r['scheduled'], r['rank']) for r in rows] == [
        ('me', 1, 1, 1), ('friend', 3, 7, 2)]
    rows = friends_leaderboard(me, TODAY, metric='completed')
    assert [r['username'] for r in rows] == ['friend', 'me']


def test_schedules_creation_and_window_boundaries(client):
    me = person('me')
    habit(me, [0, 0, 1, 6, 7, -1], scheduled_days='Mon,Tue')
    recent = habit(me, [0, 1, 2])
    recent.created_at = datetime.combine(TODAY - timedelta(days=1), datetime.min.time())
    future = habit(me, [-1])
    future.created_at = datetime.combine(TODAY + timedelta(days=1), datetime.min.time())
    db.session.commit()
    row = friends_leaderboard(me, TODAY)[0]
    assert (row['completed'], row['scheduled'], row['completion_rate']) == (4, 4, 100)
    assert friends_leaderboard(me, TODAY, days=30)[0]['scheduled'] > 4


def test_privacy_and_only_accepted_friends(client):
    me = person('me', 'private')
    visible = person('visible')
    public = person('public', 'public')
    hidden = person('hidden', 'private')
    pending = person('pending')
    stranger = person('stranger', 'public')
    connect(me, visible)
    connect(public, me)
    connect(me, hidden)
    connect(me, pending, 'pending')
    habit(stranger, [0])
    db.session.commit()
    assert {r['username'] for r in friends_leaderboard(me, TODAY)} == {'me', 'visible', 'public'}
    visible.profile_visibility = 'private'
    db.session.commit()
    assert 'visible' not in {r['username'] for r in friends_leaderboard(me, TODAY)}


def test_ties_are_stable_and_have_competition_ranks(client):
    me, alice, bob, empty = [person(name) for name in ('me', 'alice', 'bob', 'empty')]
    for friend in (alice, bob, empty):
        connect(me, friend)
    habit(alice, [0, 1])
    habit(bob, [0, 1])
    habit(me, [0])
    db.session.commit()
    rows = friends_leaderboard(me, TODAY)
    assert [(r['username'], r['rank']) for r in rows] == [
        ('alice', 1), ('bob', 1), ('me', 3), ('empty', 4)]


def test_exact_rates_rank_before_display_rounding(client):
    me, friend = person('aaa'), person('zzz')
    connect(me, friend)
    # 1/3000 and 1/2999 both display as 0.0%, but the latter ranks first.
    for i in range(100):
        habit(me, [0] if i == 0 else [])
        row = habit(friend, [0] if i == 0 else [])
        if i == 99:
            row.created_at = datetime.combine(TODAY - timedelta(days=28), datetime.min.time())
    db.session.commit()
    rows = friends_leaderboard(me, TODAY, days=30)
    assert [r['username'] for r in rows] == ['zzz', 'aaa']
    assert rows[0]['completion_rate'] == rows[1]['completion_rate']
    assert [r['rank'] for r in rows] == [1, 2]


def test_page_controls_empty_state_and_navigation(client):
    assert client.get('/leaderboard').status_code == 401
    me = person('me')
    login(client, me)
    page = client.get('/leaderboard?metric=completed&days=30')
    assert page.status_code == 200
    assert b'No friends are sharing' in page.data
    assert b'(you)' in page.data
    assert b'value="completed" selected' in page.data
    assert b'value="30" selected' in page.data
    assert client.get('/').data.count(b'href="/leaderboard"') == 2


@pytest.mark.parametrize('query', ['metric=unknown', 'days=0', 'days=90', 'days=nope'])
def test_invalid_controls(client, query):
    login(client, person('me'))
    assert client.get('/leaderboard?' + query).status_code == 400


def test_removed_friend_leaves_leaderboard(client):
    me, friend = person('me'), person('friend')
    connect(me, friend)
    login(client, me)
    assert len(friends_leaderboard(me, TODAY)) == 2
    assert client.post(f'/friends/{friend.id}/remove').status_code == 200
    assert len(friends_leaderboard(me, TODAY)) == 1
