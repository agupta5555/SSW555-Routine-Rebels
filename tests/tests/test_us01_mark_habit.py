"""
US-08 and US-14: Record a completion and view the current streak.

As a busy student, I want to mark a habit as done for the day so that I
can see my progress and stay motivated to keep my streak going.
"""

from extensions import db
from models import Habit


def test_marking_habit_complete_updates_current_streak(habit_owner, habit_client):
    """AC: Marking a habit done increments its streak count."""
    # Arrange
    habit = Habit(user_id=habit_owner.id, name="Drink water", description="Hydration")
    db.session.add(habit)
    db.session.commit()

    # Act
    response = habit_client.post(f"/habit-tracker/{habit.id}/complete", follow_redirects=True)

    # Assert
    stored = db.session.get(Habit, habit.id)
    assert stored.current_streak() == 1
    assert stored.completed_today is True
    assert b'1 day streak' in response.data
