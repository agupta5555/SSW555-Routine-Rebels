from extensions import db
from models import User


def test_search_send_and_receive_friend_request(app, client):
    sender = User(username='alice', password_hash='unused')
    receiver = User(username='bob', password_hash='unused')
    db.session.add_all([sender, receiver])
    db.session.commit()

    endpoint = f'/friends/requests/send/{receiver.id}'
    assert client.post(endpoint).status_code == 401
    with client.session_transaction() as session:
        session['user_id'] = sender.id
    assert b'Send friend request' in client.get('/users/search?q=bob').data
    assert client.post(f'/friends/requests/send/{sender.id}').status_code == 400
    assert client.post('/friends/requests/send/999').status_code == 404
    response = client.post(endpoint, follow_redirects=True)
    assert b'Request pending' in response.data
    assert client.post(endpoint).status_code == 409
    assert client.get('/friends/requests').json['count'] == 0

    with client.session_transaction() as session:
        session['user_id'] = receiver.id
    assert client.post(f'/friends/requests/send/{sender.id}').status_code == 409
    requests = client.get('/friends/requests').json['requests']
    assert [(row['from'], row['status']) for row in requests] == [('alice', 'pending')]
    assert b'alice' in client.get('/friends/inbox').data
    response = client.post(f"/friends/requests/{requests[0]['id']}/accept",
                           data={'from_inbox': '1'}, follow_redirects=True)
    assert b'No pending requests' in response.data
    assert client.get('/friends').json['friends'] == ['alice']
