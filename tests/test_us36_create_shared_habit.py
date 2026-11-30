from extensions import db
from models import FriendRequest, Habit, HabitShare, User


def test_shared_habit_appears_for_both_friends(app, client):
    owner, friend, outsider = [
        User(username=name, password_hash='unused') for name in ('alice', 'bob', 'carl')
    ]
    db.session.add_all([owner, friend, outsider])
    db.session.flush()
    db.session.add_all([
        FriendRequest(sender_id=friend.id, receiver_id=owner.id, status='accepted'),
        FriendRequest(sender_id=outsider.id, receiver_id=owner.id),
    ])
    db.session.commit()

    path = '/shared-habits/manage'
    assert client.post(path).location == '/login'
    with client.session_transaction() as session:
        session['user_id'] = owner.id
    assert b'Create a shared habit' in client.get(path).data
    assert client.post(path, data={'name': 'Walk', 'friend_id': outsider.id}).status_code == 403
    assert client.post(path, data={'name': ' ', 'friend_id': friend.id}).status_code == 400
    assert Habit.query.count() == 0
    response = client.post(path, data={'name': 'Walk after lunch', 'friend_id': friend.id},
                           follow_redirects=True)
    assert response.status_code == 200
    assert b'Walk after lunch' in response.data
    habit = Habit.query.one()
    assert habit.user_id == owner.id
    assert HabitShare.query.one().user_id == friend.id
    assert client.get('/shared-habits').json['habits'][0]['habit_id'] == habit.id

    with client.session_transaction() as session:
        session['user_id'] = friend.id
    assert b'Walk after lunch' in client.get(path).data
    assert client.get('/shared-habits').json['habits'][0]['habit_id'] == habit.id

    with client.session_transaction() as session:
        session['user_id'] = outsider.id
    assert b'Walk after lunch' not in client.get(path).data
    assert client.get('/shared-habits').json['count'] == 0
