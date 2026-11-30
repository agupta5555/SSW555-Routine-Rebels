"""
US-37: View Shared Habit Progress
Owner: Aryan Gupta

As a user, I want to see progress on a shared habit so that my friend and I
know how consistently we are completing it.
"""

import json
from datetime import date, datetime, timedelta

from extensions import db
from models import FriendRequest, Habit, HabitShare, User

TODAY = date.today()


def days_ago(*numbers):
    return [(TODAY - timedelta(days=n)).isoformat() for n in numbers]


def make_user(username):
    user = User(username=username)
    user.set_password("correct-horse-9")
    db.session.add(user)
    db.session.commit()
    return user


def make_friends(first, second):
    db.session.add(FriendRequest(sender=first, receiver=second, status="accepted"))
    db.session.commit()


def make_shared_habit(owner, friend, owner_days=(), friend_days=(), **fields):
    habit = Habit(name="Morning run", user=owner, created_at=datetime(2026, 1, 1),
                  completed_dates=json.dumps(list(owner_days)), **fields)
    db.session.add(habit)
    db.session.flush()
    share = HabitShare(habit=habit, user=friend, completed_dates=json.dumps(list(friend_days)))
    db.session.add(share)
    db.session.commit()
    return habit, share


def setup(**fields):
    aryan, neil = make_user("aryan"), make_user("neil")
    make_friends(aryan, neil)
    habit, share = make_shared_habit(aryan, neil, **fields)
    return aryan, neil, habit, share


def log_in_as(client, user):
    with client.session_transaction() as session:
        session["user_id"] = user.id


def progress(client, habit_id, **params):
    return client.get(f"/shared-habits/{habit_id}/progress", query_string=params)


def by_name(data):
    return {person["username"]: person for person in data["participants"]}


def test_us37_owner_completion_is_reflected_in_shared_progress(client):
    """AC: When I complete the shared habit, the shared progress updates."""
    aryan, neil, habit, _ = setup()
    log_in_as(client, aryan)

    response = client.post(f"/shared-habits/{habit.id}/complete")

    assert response.status_code == 200
    people = by_name(response.get_json())
    assert people["aryan"]["completed_today"] is True
    assert people["aryan"]["completed"] == 1
    assert people["neil"]["completed_today"] is False


def test_us37_friend_completion_is_reflected_in_shared_progress(client):
    """AC: When my friend completes it, the shared progress updates too."""
    aryan, neil, habit, share = setup()
    log_in_as(client, neil)

    client.post(f"/shared-habits/{habit.id}/complete")

    log_in_as(client, aryan)
    people = by_name(progress(client, habit.id).get_json())
    assert people["neil"]["completed_today"] is True
    assert people["neil"]["completed"] == 1
    assert people["aryan"]["completed"] == 0


def test_us37_owner_completion_from_the_dashboard_also_counts(client):
    """The existing complete button and shared progress use the same history."""
    aryan, neil, habit, _ = setup()
    client.post(f"/habit-tracker/{habit.id}/complete")

    log_in_as(client, neil)
    assert by_name(progress(client, habit.id).get_json())["aryan"]["completed_today"] is True


def test_us37_both_friends_see_the_same_progress(client):
    aryan, neil, habit, _ = setup(owner_days=days_ago(0, 1, 2), friend_days=days_ago(1, 3))

    log_in_as(client, aryan)
    owner_view = progress(client, habit.id).get_json()
    log_in_as(client, neil)
    friend_view = progress(client, habit.id).get_json()

    assert owner_view == friend_view


def test_us37_progress_shows_how_consistently_each_person_completes_it(client):
    """DoD: Shared progress counts each person's completions over the period."""
    aryan, neil, habit, _ = setup(owner_days=days_ago(0, 1, 2, 3, 4, 5, 6),
                                  friend_days=days_ago(0, 2, 4, 6, 10))
    log_in_as(client, aryan)

    data = progress(client, habit.id).get_json()
    people = by_name(data)

    assert data["days"] == 7 and data["scheduled_days"] == 7
    assert (people["aryan"]["completed"], people["aryan"]["completion_rate"]) == (7, 100)
    assert (people["neil"]["completed"], people["neil"]["completion_rate"]) == (4, 57)
    assert (data["completed_together"], data["together_rate"]) == (4, 57)
    assert people["aryan"]["role"] == "owner" and people["neil"]["role"] == "friend"


def test_us37_progress_includes_each_persons_streak(client):
    aryan, neil, habit, _ = setup(owner_days=days_ago(0, 1, 2), friend_days=days_ago(0, 2))
    log_in_as(client, neil)

    people = by_name(progress(client, habit.id).get_json())

    assert people["aryan"]["current_streak"] == 3
    assert people["neil"]["current_streak"] == 1


def test_us37_period_can_be_changed(client):
    aryan, neil, habit, _ = setup(owner_days=days_ago(0, 10, 20))
    log_in_as(client, aryan)

    week = progress(client, habit.id).get_json()
    month = progress(client, habit.id, days=30).get_json()

    assert by_name(week)["aryan"]["completed"] == 1
    assert (month["scheduled_days"], by_name(month)["aryan"]["completed"]) == (30, 3)


def test_us37_only_scheduled_days_count(client):
    scheduled = (TODAY - timedelta(days=n) for n in range(7))
    weekday = TODAY.strftime("%a")
    aryan, neil, habit, _ = setup(scheduled_days=weekday, owner_days=days_ago(0, 1))
    log_in_as(client, aryan)

    data = progress(client, habit.id).get_json()

    assert data["scheduled_days"] == len([day for day in scheduled if day.strftime("%a") == weekday])
    assert by_name(data)["aryan"]["completed"] == 1


def test_us37_completing_twice_in_one_day_counts_once(client):
    aryan, neil, habit, share = setup()
    log_in_as(client, neil)

    client.post(f"/shared-habits/{habit.id}/complete")
    data = client.post(f"/shared-habits/{habit.id}/complete").get_json()

    assert by_name(data)["neil"]["completed"] == 1
    assert json.loads(db.session.get(HabitShare, share.id).completed_dates) == days_ago(0)


def test_us37_friend_completion_does_not_change_owners_history(client):
    aryan, neil, habit, _ = setup()
    log_in_as(client, neil)

    client.post(f"/shared-habits/{habit.id}/complete")

    assert db.session.get(Habit, habit.id).completed_dates_list == []


def test_us37_cannot_complete_on_an_unscheduled_day(client):
    other_day = [day for day in ("Mon", "Tue") if day != TODAY.strftime("%a")][0]
    aryan, neil, habit, _ = setup(scheduled_days=other_day)
    log_in_as(client, neil)

    assert client.post(f"/shared-habits/{habit.id}/complete").status_code == 400


def test_us37_shared_habits_are_listed_for_both_friends(client):
    aryan, neil, habit, _ = setup()
    db.session.add(Habit(name="Not shared", user=aryan))
    db.session.commit()
    assert Habit.query.count() == 2

    log_in_as(client, aryan)
    owner_list = client.get("/shared-habits").get_json()
    log_in_as(client, neil)
    friend_list = client.get("/shared-habits").get_json()

    assert [item["name"] for item in owner_list["habits"]] == ["Morning run"]
    assert [item["name"] for item in friend_list["habits"]] == ["Morning run"]


def test_us37_only_people_sharing_the_habit_can_see_it(client):
    aryan, neil, habit, _ = setup()
    log_in_as(client, make_user("ayush"))

    assert progress(client, habit.id).status_code == 403
    assert client.post(f"/shared-habits/{habit.id}/complete").status_code == 403


def test_us37_must_be_logged_in(client):
    aryan, neil, habit, _ = setup()

    assert progress(client, habit.id).status_code == 401
    assert client.post(f"/shared-habits/{habit.id}/complete").status_code == 401
    assert client.get("/shared-habits").status_code == 401


def test_us37_unshared_or_missing_habits_return_404(client):
    aryan = make_user("aryan")
    solo = Habit(name="Solo habit", user=aryan)
    db.session.add(solo)
    db.session.commit()
    log_in_as(client, aryan)

    assert progress(client, solo.id).status_code == 404
    assert progress(client, 999).status_code == 404


def test_us37_invalid_period_is_rejected(client):
    aryan, neil, habit, _ = setup()
    log_in_as(client, aryan)

    for bad in ("0", "91", "week", "-3"):
        assert progress(client, habit.id, days=bad).status_code == 400


def test_us37_deleting_a_shared_habit_removes_its_shares(client):
    aryan, neil, habit, _ = setup()

    db.session.delete(db.session.get(Habit, habit.id))
    db.session.commit()

    assert HabitShare.query.count() == 0
