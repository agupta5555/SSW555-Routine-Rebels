"""
US-18: Filter Habits by Category
Owner: Aryan Gupta

As a user, I want to filter my habits by category so that I can focus on a
specific type of goal.
"""

from datetime import date, datetime

from extensions import db
from models import WEEKDAYS, Category, Habit


def make_category(name):
    category = Category(name=name)
    db.session.add(category)
    db.session.commit()
    return category


def add_habit(name, category=None, **fields):
    habit = Habit(name=name, category=category, **fields)
    db.session.add(habit)
    db.session.commit()
    return habit


def setup_habits():
    health, work = make_category("Health"), make_category("Work")
    add_habit("Drink water", health)
    add_habit("Go to the gym", health)
    add_habit("Answer emails", work)
    add_habit("Call home")
    return health, work


def names(client, **params):
    data = client.get("/habit-tracker/habits", query_string=params).get_json()
    return sorted(habit["name"] for habit in data["habits"])


def test_us18_selecting_a_category_shows_only_its_habits(client):
    """AC: When I select a category, only habits in that category are shown."""
    health, work = setup_habits()

    assert names(client, category=health.id) == ["Drink water", "Go to the gym"]
    assert names(client, category=work.id) == ["Answer emails"]


def test_us18_dashboard_shows_only_the_selected_categorys_habits(client):
    """AC: The habit tracker page shows only habits in the selected category."""
    health, _ = setup_habits()

    page = client.get("/habit-tracker", query_string={"category": health.id})

    assert page.status_code == 200
    assert b"Drink water" in page.data and b"Go to the gym" in page.data
    assert b"Answer emails" not in page.data
    assert b"Call home" not in page.data


def test_us18_no_category_selected_shows_every_habit(client):
    setup_habits()

    assert names(client) == ["Answer emails", "Call home", "Drink water", "Go to the gym"]
    assert names(client, category="all") == names(client)
    page = client.get("/habit-tracker").data
    assert all(name in page for name in (b"Drink water", b"Answer emails", b"Call home"))


def test_us18_category_can_be_chosen_by_name_in_any_letter_case(client):
    setup_habits()

    assert names(client, category="health") == ["Drink water", "Go to the gym"]
    assert names(client, category="WORK") == ["Answer emails"]


def test_us18_can_show_habits_without_a_category(client):
    setup_habits()

    assert names(client, category="none") == ["Call home"]


def test_us18_response_says_which_category_was_selected(client):
    health, _ = setup_habits()

    data = client.get("/habit-tracker/habits", query_string={"category": health.id}).get_json()

    assert (data["category"], data["count"]) == ("Health", 2)
    assert all(habit["category"] == "Health" for habit in data["habits"])


def test_us18_category_with_no_habits_shows_an_empty_list(client):
    setup_habits()
    empty = make_category("Hobbies")

    data = client.get("/habit-tracker/habits", query_string={"category": empty.id}).get_json()

    assert data["habits"] == [] and data["count"] == 0
    assert client.get("/habit-tracker", query_string={"category": empty.id}).status_code == 200


def test_us18_filtered_habits_stay_newest_first(client):
    health = make_category("Health")
    add_habit("Older", health, created_at=datetime(2026, 1, 1))
    add_habit("Newer", health, created_at=datetime(2026, 2, 1))

    data = client.get("/habit-tracker/habits", query_string={"category": "Health"}).get_json()

    assert [habit["name"] for habit in data["habits"]] == ["Newer", "Older"]


def test_us18_filter_combines_with_todays_view(client):
    health = make_category("Health")
    today = WEEKDAYS[date.today().weekday()]
    other_day = WEEKDAYS[(date.today().weekday() + 1) % 7]
    add_habit("Due today", health, scheduled_days=today)
    add_habit("Due another day", health, scheduled_days=other_day)
    add_habit("Other category today", make_category("Work"), scheduled_days=today)

    page = client.get("/habit-tracker", query_string={"category": health.id, "view": "today"})

    assert b"Due today" in page.data
    assert b"Due another day" not in page.data
    assert b"Other category today" not in page.data


def test_us18_changing_a_habits_category_moves_it_to_the_new_filter(client):
    health, work = setup_habits()
    habit = Habit.query.filter_by(name="Drink water").one()

    client.post(f"/habit-tracker/{habit.id}/category", data={"category_id": work.id})

    assert "Drink water" in names(client, category=work.id)
    assert "Drink water" not in names(client, category=health.id)


def test_us18_unknown_category_is_rejected(client):
    setup_habits()

    for bad in ("999", "Nonexistent"):
        assert client.get("/habit-tracker/habits", query_string={"category": bad}).status_code == 400
        assert client.get("/habit-tracker", query_string={"category": bad}).status_code == 400


def test_us18_filtering_does_not_change_any_habits(client):
    """AC: Filtering only changes what is shown (read-only)."""
    health, _ = setup_habits()
    before = sorted((habit.name, habit.category_id) for habit in Habit.query.all())

    client.get("/habit-tracker/habits", query_string={"category": health.id})
    client.get("/habit-tracker", query_string={"category": "none"})

    assert sorted((habit.name, habit.category_id) for habit in Habit.query.all()) == before
