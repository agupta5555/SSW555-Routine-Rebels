"""
US-23: Turn Off a Reminder
Owner: Aryan Gupta

As a user, I want to turn off a habit's reminder so that I stop getting
reminded, without deleting the habit or losing the reminder time I chose.
"""

from extensions import db
from models import Habit


def add_habit(habit_owner, **fields):
    habit = Habit(user_id=habit_owner.id, name="Go to the gym", **fields)
    db.session.add(habit)
    db.session.commit()
    return habit


def turn_off(habit_client, habit_id, **kwargs):
    return habit_client.post(f"/habit-tracker/{habit_id}/reminder/off", **kwargs)


def turn_on(habit_client, habit_id, **kwargs):
    return habit_client.post(f"/habit-tracker/{habit_id}/reminder/on", **kwargs)


def test_us23_turning_off_a_reminder_stops_it(habit_owner, habit_client):
    """AC: After I turn a reminder off, the habit no longer has an active reminder."""
    habit = add_habit(habit_owner, reminder_time="18:00")

    response = turn_off(habit_client, habit.id)

    assert response.status_code == 302
    stored = db.session.get(Habit, habit.id)
    assert stored.reminder_time is None
    assert stored.reminder_on is False


def test_us23_turned_off_reminder_is_not_shown_on_dashboard(habit_owner, habit_client):
    habit = add_habit(habit_owner, reminder_time="18:00")

    page = turn_off(habit_client, habit.id, follow_redirects=True)

    assert page.status_code == 200
    assert b"Go to the gym" in page.data
    assert b"Reminder set for 18:00" not in page.data


def test_us23_turning_off_keeps_the_habit_and_its_details(habit_owner, habit_client):
    """AC: Turning off a reminder doesn't delete or change the habit."""
    habit = add_habit(habit_owner, description="Workout", reminder_time="18:00", scheduled_days="Mon,Wed")

    turn_off(habit_client, habit.id)

    stored = db.session.get(Habit, habit.id)
    assert (stored.name, stored.description, stored.scheduled_days) == (
        "Go to the gym", "Workout", "Mon,Wed")
    assert Habit.query.count() == 1


def test_us23_reminder_can_be_turned_back_on_with_the_same_time(habit_owner, habit_client):
    """AC: Turning the reminder back on restores the time I had chosen."""
    habit = add_habit(habit_owner, reminder_time="18:00")
    turn_off(habit_client, habit.id)

    response = turn_on(habit_client, habit.id, follow_redirects=True)

    assert response.status_code == 200
    assert db.session.get(Habit, habit.id).reminder_time == "18:00"
    assert b"Reminder set for 18:00" in response.data


def test_us23_turning_off_twice_is_harmless(habit_owner, habit_client):
    habit = add_habit(habit_owner, reminder_time="07:30")

    turn_off(habit_client, habit.id)
    turn_off(habit_client, habit.id)
    turn_on(habit_client, habit.id)

    assert db.session.get(Habit, habit.id).reminder_time == "07:30"


def test_us23_turning_on_without_a_saved_reminder_is_rejected(habit_owner, habit_client):
    habit = add_habit(habit_owner)

    assert turn_on(habit_client, habit.id).status_code == 400
    assert db.session.get(Habit, habit.id).reminder_time is None


def test_us23_setting_a_new_time_replaces_a_turned_off_reminder(habit_owner, habit_client):
    habit = add_habit(habit_owner, reminder_time="18:00")
    turn_off(habit_client, habit.id)

    habit_client.post(f"/habit-tracker/{habit.id}/reminder", data={"reminder_time": "09:15"})

    stored = db.session.get(Habit, habit.id)
    assert stored.reminder_time == "09:15"
    assert stored.paused_reminder_time is None


def test_us23_reminder_status_is_included_in_habit_details(habit_owner, habit_client):
    habit = add_habit(habit_owner, reminder_time="18:00")
    assert habit_client.get(f"/habit-tracker/habits/{habit.id}").get_json()["reminder_on"] is True

    turn_off(habit_client, habit.id)

    data = habit_client.get(f"/habit-tracker/habits/{habit.id}").get_json()
    assert data["reminder_on"] is False
    assert data["reminder_time"] is None


def test_us23_missing_habit_returns_404(habit_client):
    assert turn_off(habit_client, 999).status_code == 404
    assert turn_on(habit_client, 999).status_code == 404
