"""
US-18: Filter Habits by Category
Owner: Aryan Gupta

As a user, I want to filter my habits by category so that I can focus on a
specific type of goal.
"""

from datetime import date, datetime

from extensions import db
from models import WEEKDAYS, Category, Habit


def make_category(habit_owner, name):
    category = Category(user_id=habit_owner.id, name=name)
    db.session.add(category)
    db.session.commit()
    return category


def add_habit(habit_owner, name, category=None, **fields):
    habit = Habit(user_id=habit_owner.id, name=name, category=category, **fields)
    db.session.add(habit)
    db.session.commit()
    return habit


def setup_habits(habit_owner):
    health, work = make_category(habit_owner, "Health"), make_category(habit_owner, "Work")
    add_habit(habit_owner, "Drink water", health)
    add_habit(habit_owner, "Go to the gym", health)
    add_habit(habit_owner, "Answer emails", work)
    add_habit(habit_owner, "Call home")
    return health, work


def names(habit_client, **params):
    data = habit_client.get("/habit-tracker/habits", query_string=params).get_json()
    return sorted(habit["name"] for habit in data["habits"])


def test_us18_selecting_a_category_shows_only_its_habits(habit_owner, habit_client):
    """AC: When I select a category, only habits in that category are shown."""
    health, work = setup_habits(habit_owner)

    assert names(habit_client, category=health.id) == ["Drink water", "Go to the gym"]
    assert names(habit_client, category=work.id) == ["Answer emails"]


def test_us18_dashboard_shows_only_the_selected_categorys_habits(habit_owner, habit_client):
    """AC: The habit tracker page shows only habits in the selected category."""
    health, _ = setup_habits(habit_owner)

    page = habit_client.get("/habit-tracker", query_string={"category": health.id})

    assert page.status_code == 200
    assert b"Drink water" in page.data and b"Go to the gym" in page.data
    assert b"Answer emails" not in page.data
    assert b"Call home" not in page.data


def test_us18_no_category_selected_shows_every_habit(habit_owner, habit_client):
    setup_habits(habit_owner)

    assert names(habit_client) == ["Answer emails", "Call home", "Drink water", "Go to the gym"]
    assert names(habit_client, category="all") == names(habit_client)
    page = habit_client.get("/habit-tracker").data
    assert all(name in page for name in (b"Drink water", b"Answer emails", b"Call home"))


def test_us18_category_can_be_chosen_by_name_in_any_letter_case(habit_owner, habit_client):
    setup_habits(habit_owner)

    assert names(habit_client, category="health") == ["Drink water", "Go to the gym"]
    assert names(habit_client, category="WORK") == ["Answer emails"]


def test_us18_can_show_habits_without_a_category(habit_owner, habit_client):
    setup_habits(habit_owner)

    assert names(habit_client, category="none") == ["Call home"]


def test_us18_response_says_which_category_was_selected(habit_owner, habit_client):
    health, _ = setup_habits(habit_owner)

    data = habit_client.get("/habit-tracker/habits", query_string={"category": health.id}).get_json()

    assert (data["category"], data["count"]) == ("Health", 2)
    assert all(habit["category"] == "Health" for habit in data["habits"])


def test_us18_category_with_no_habits_shows_an_empty_list(habit_owner, habit_client):
    setup_habits(habit_owner)
    empty = make_category(habit_owner, "Hobbies")

    data = habit_client.get("/habit-tracker/habits", query_string={"category": empty.id}).get_json()

    assert data["habits"] == [] and data["count"] == 0
    assert habit_client.get("/habit-tracker", query_string={"category": empty.id}).status_code == 200


def test_us18_filtered_habits_stay_newest_first(habit_owner, habit_client):
    health = make_category(habit_owner, "Health")
    add_habit(habit_owner, "Older", health, created_at=datetime(2026, 1, 1))
    add_habit(habit_owner, "Newer", health, created_at=datetime(2026, 2, 1))

    data = habit_client.get("/habit-tracker/habits", query_string={"category": "Health"}).get_json()

    assert [habit["name"] for habit in data["habits"]] == ["Newer", "Older"]


def test_us18_filter_combines_with_todays_view(habit_owner, habit_client):
    health = make_category(habit_owner, "Health")
    today = WEEKDAYS[date.today().weekday()]
    other_day = WEEKDAYS[(date.today().weekday() + 1) % 7]
    add_habit(habit_owner, "Due today", health, scheduled_days=today)
    add_habit(habit_owner, "Due another day", health, scheduled_days=other_day)
    add_habit(habit_owner, "Other category today", make_category(habit_owner, "Work"), scheduled_days=today)

    page = habit_client.get("/habit-tracker", query_string={"category": health.id, "view": "today"})

    assert b"Due today" in page.data
    assert b"Due another day" not in page.data
    assert b"Other category today" not in page.data


def test_us18_changing_a_habits_category_moves_it_to_the_new_filter(habit_owner, habit_client):
    health, work = setup_habits(habit_owner)
    habit = Habit.query.filter_by(name="Drink water").one()

    habit_client.post(f"/habit-tracker/{habit.id}/category", data={"category_id": work.id})

    assert "Drink water" in names(habit_client, category=work.id)
    assert "Drink water" not in names(habit_client, category=health.id)


def test_us18_unknown_category_is_rejected(habit_owner, habit_client):
    setup_habits(habit_owner)

    for bad in ("999", "Nonexistent"):
        assert habit_client.get("/habit-tracker/habits", query_string={"category": bad}).status_code == 400
        assert habit_client.get("/habit-tracker", query_string={"category": bad}).status_code == 400


def test_us18_filtering_does_not_change_any_habits(habit_owner, habit_client):
    """AC: Filtering only changes what is shown (read-only)."""
    health, _ = setup_habits(habit_owner)
    before = sorted((habit.name, habit.category_id) for habit in Habit.query.all())

    habit_client.get("/habit-tracker/habits", query_string={"category": health.id})
    habit_client.get("/habit-tracker", query_string={"category": "none"})

    assert sorted((habit.name, habit.category_id) for habit in Habit.query.all()) == before
