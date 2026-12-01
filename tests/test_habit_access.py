from sqlalchemy import text

from app import init_db
from extensions import db
from models import Category, Habit, User


def make_accounts():
    first = User(username='alex', password_hash='unused')
    second = User(username='sam', password_hash='unused')
    db.session.add_all([first, second])
    db.session.commit()
    return first, second


def test_tracker_requires_login_and_lists_only_the_current_accounts_habits(client):
    first, second = make_accounts()
    db.session.add_all([
        Habit(name='Alex owns this', user=first),
        Habit(name='Sam owns this', user=second),
        Habit(name='Legacy guest habit'),
    ])
    db.session.commit()
    assert client.get('/habit-tracker').location == '/login'
    assert client.get('/habit-tracker/weekly-summary').location == '/login'
    assert client.get('/habit-tracker/habits').status_code == 401
    assert client.post('/habit-tracker', data={'name': 'Guest creation'}).location == '/login'
    assert client.post('/habit-tracker/categories', data={'name': 'Guest category'}).location == '/login'
    assert Habit.query.count() == 3
    assert Category.query.count() == 0

    client.login_as(first)
    for endpoint in ('/habit-tracker', '/habit-tracker?view=today', '/habit-tracker/weekly-summary'):
        result = client.get(endpoint)
        assert result.status_code == 200
        assert b'Alex owns this' in result.data
        assert b'Sam owns this' not in result.data
        assert b'Legacy guest habit' not in result.data
    result = client.get('/habit-tracker/habits').json
    assert [habit['name'] for habit in result['habits']] == ['Alex owns this']


def test_other_accounts_and_guests_cannot_read_or_change_a_habit(client):
    first, second = make_accounts()
    habit = Habit(name='Private habit', user=first)
    guest_habit = Habit(name='Legacy guest habit')
    db.session.add_all([habit, guest_habit])
    db.session.commit()
    habit_id = habit.id

    assert client.get(f'/habit-tracker/habits/{habit_id}').status_code == 401
    assert client.post(f'/habit-tracker/{habit_id}/delete', data={
        'confirm': 'delete',
    }).location == '/login'
    client.login_as(second)
    for habit_to_check in (habit_id, guest_habit.id):
        details_path = f'/habit-tracker/habits/{habit_to_check}'
        for suffix in ('', '/history', '/calendar'):
            assert client.get(details_path + suffix).status_code == 404
        habit_path = f'/habit-tracker/{habit_to_check}'
        assert client.get(habit_path + '/delete').status_code == 404
        for action in (
            'delete', 'edit', 'complete', 'completions/remove', 'check-in', 'category',
            'reminder', 'reminder/off', 'reminder/on', 'schedule', 'grace-day',
        ):
            response = client.post(habit_path + '/' + action, data={'confirm': 'delete'})
            assert response.status_code == 404
    assert Habit.query.count() == 2
    assert db.session.get(Habit, habit_id).completed_dates is None


def test_categories_are_private_and_names_can_be_reused_across_accounts(client):
    first, second = make_accounts()
    client.login_as(first)
    assert client.post('/habit-tracker/categories', data={'name': 'Training'}).status_code == 302
    first_category = Category.query.one()

    client.login_as(second)
    assert b'>Training</option>' not in client.get('/habit-tracker').data
    assert client.get('/habit-tracker/habits?category=training').status_code == 400
    assert client.get(f'/habit-tracker/habits?category={first_category.id}').status_code == 400
    assert client.post('/habit-tracker', data={
        'name': 'Walk', 'category_id': first_category.id,
    }).status_code == 400

    assert client.post('/habit-tracker/categories', data={'name': 'training'}).status_code == 302
    assert client.post('/habit-tracker/categories', data={'name': 'TRAINING'}).status_code == 400
    second_category = Category.query.filter_by(user_id=second.id).one()
    assert client.post('/habit-tracker', data={
        'name': 'Walk', 'category_id': second_category.id,
    }).status_code == 302
    assert Habit.query.one().category_id == second_category.id
    assert client.post(f'/habit-tracker/{Habit.query.one().id}/category', data={
        'category_id': first_category.id,
    }).status_code == 400
    assert Habit.query.one().category_id == second_category.id


def test_legacy_categories_are_migrated_to_their_habit_owners(app):
    first, second = make_accounts()
    with db.engine.begin() as connection:
        connection.exec_driver_sql('DROP TABLE category')
        connection.exec_driver_sql("""
            CREATE TABLE category (id INTEGER PRIMARY KEY, name TEXT COLLATE NOCASE UNIQUE NOT NULL)
        """)
        connection.exec_driver_sql("INSERT INTO category VALUES (1, 'Health'), (2, 'Unused')")
        connection.execute(text("""
            INSERT INTO habit (name, category_id, user_id)
            VALUES ('Alex habit', 1, :first), ('Sam habit', 1, :second), ('Guest habit', 1, NULL)
        """), {'first': first.id, 'second': second.id})

    init_db()
    init_db()
    for account, name in ((first, 'Alex habit'), (second, 'Sam habit')):
        habit = Habit.query.filter_by(name=name).one()
        assert habit.category.user_id == account.id
        assert habit.category.name == 'Health'
    guest = Habit.query.filter_by(name='Guest habit').one()
    assert guest.user_id is None and guest.category_id == 1
    assert db.session.get(Category, 2).name == 'Unused'
    assert db.session.get(Category, 2).user_id is None
    assert Category.query.count() == 4
