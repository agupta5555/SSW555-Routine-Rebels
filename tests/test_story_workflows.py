from datetime import date, datetime, time, timedelta

from extensions import db
from models import WEEKDAYS, Habit


def create_habit(client, name, **fields):
    response = client.post('/habit-tracker', data={'name': name, **fields})
    assert response.status_code == 302
    return Habit.query.filter_by(name=name).one()


def test_default_categories_can_be_used_and_filtered_in_the_browser(habit_client):
    first = create_habit(habit_client, 'Walk outdoors', category_id='default:Health')
    second = create_habit(habit_client, 'Lift weights', category_id='default:Health')
    create_habit(habit_client, 'Answer emails', category_id='default:Work')
    assert first.category_id == second.category_id
    page = habit_client.get(f'/habit-tracker?view=today&category={first.category_id}').data
    assert b'Filter by category' in page
    assert f'value="{first.category_id}" selected'.encode() in page
    assert b'Walk outdoors' in page and b'Lift weights' in page
    assert b'Answer emails' not in page


def test_daily_progress_updates_and_excludes_habits_due_on_other_days(habit_client):
    today = date.today()
    first = create_habit(habit_client, 'Walk outdoors')
    create_habit(habit_client, 'Lift weights')
    other_day = create_habit(habit_client, 'Answer emails')
    other_day.scheduled_days = WEEKDAYS[(today.weekday() + 1) % 7]
    db.session.commit()
    assert b'0 of 2 habits done' in habit_client.get('/habit-tracker').data

    response = habit_client.post(f'/habit-tracker/{first.id}/complete', follow_redirects=True)
    assert b'1 of 2 habits done' in response.data
    assert b'50%' in response.data
    assert b'100% this day' in response.data
    assert b'1 day streak' in response.data


def test_frequency_progress_and_streak_count_completed_periods():
    monday = date(2026, 11, 16)
    weekly = Habit(frequency='weekly', scheduled_days='Mon,Wed',
                   completed_dates='2026-11-09,2026-11-11,2026-11-16')
    assert weekly.current_streak(monday) == 2
    assert weekly.period_progress(monday) == 100
    assert weekly.current_streak(monday + timedelta(weeks=1)) == 2
    assert weekly.period_progress(monday + timedelta(weeks=1)) == 0
    assert weekly.current_streak(monday + timedelta(weeks=2)) == 0

    monthly = Habit(frequency='monthly', completed_dates='2026-10-04,2026-10-10,2026-11-01')
    assert monthly.current_streak(monday) == 2
    assert monthly.period_progress(monday) == 100


def test_history_in_browser_and_weekly_summary_refresh_after_backfill(habit_client):
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    past_week = monday - timedelta(weeks=1)
    habit = create_habit(habit_client, 'Journal')
    habit.created_at = datetime.combine(past_week, time(12))
    db.session.commit()
    for offset in (0, 2):
        day = past_week + timedelta(days=offset)
        assert habit_client.post(f'/habit-tracker/{habit.id}/check-in', data={
            'completed_on': day.isoformat(),
        }).status_code == 302

    dashboard = habit_client.get('/habit-tracker').data
    path = f'/habit-tracker/habits/{habit.id}/history?format=html'
    assert path.encode() in dashboard
    page = habit_client.get(path + f'&start={past_week}&end={past_week}').data
    assert f'datetime="{past_week}"'.encode() in page
    assert f'datetime="{past_week + timedelta(days=2)}"'.encode() not in page
    summary = habit_client.get(f'/habit-tracker/weekly-summary?week_start={past_week}').data
    assert b'data-testid="weekly-completed">2<' in summary
    assert b'2 of 7 scheduled check-ins completed' in summary


def test_reminder_can_be_changed_paused_and_restored_from_dashboard(habit_client):
    habit = create_habit(habit_client, 'Journal')
    path = f'/habit-tracker/{habit.id}/reminder'
    for reminder_time in ('09:00', '18:00'):
        result = habit_client.post(path, data={'reminder_time': reminder_time}, follow_redirects=True)
        assert f'Reminder set for {reminder_time}'.encode() in result.data
        assert (path + '/off').encode() in result.data
    result = habit_client.post(path + '/off', follow_redirects=True)
    assert b'Reminder set for' not in result.data
    assert (path + '/on').encode() in result.data
    result = habit_client.post(path + '/on', follow_redirects=True)
    assert b'Reminder set for 18:00' in result.data


def test_badges_track_unique_check_ins_and_update_after_corrections(habit_client):
    habit = create_habit(habit_client, 'Read')
    path = '/habit-tracker/badges'
    initial = habit_client.get(path)
    assert initial.cache_control.no_store
    assert b'0 recorded check-ins' in initial.data
    for days_ago in range(7):
        day = (date.today() - timedelta(days=days_ago)).isoformat()
        habit_client.post(f'/habit-tracker/{habit.id}/check-in', data={'completed_on': day})
    habit_client.post(f'/habit-tracker/{habit.id}/complete')
    page = habit_client.get(path).data
    assert b'7 recorded check-ins' in page
    assert page.count(b'>Earned</p>') == 2
    habit_client.post(f'/habit-tracker/{habit.id}/completions/remove', data={
        'completed_on': date.today().isoformat(),
    })
    assert habit_client.get(path).data.count(b'>Earned</p>') == 1
