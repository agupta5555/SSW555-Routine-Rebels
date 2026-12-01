import os
import re
from datetime import date, datetime, timedelta

from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy import insert, inspect, literal, select, text
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError

from extensions import db

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///app.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SESSION_COOKIE_NAME'] = 'routine_rebels_session'
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = os.environ.get('SESSION_COOKIE_SECURE') == '1'

db.init_app(app)

from models import (  # noqa: E402
    DEFAULT_FREQUENCY,
    HABIT_FREQUENCIES,
    PROFILE_VISIBILITIES,
    THEMES,
    WEEKDAYS,
    Category,
    FriendRequest,
    Habit,
    HabitShare,
    User,
    daily_progress,
    friends_leaderboard,
    friends_of,
    search_users,
    shared_habit_progress,
)
from security import (  # noqa: E402
    SessionCookieInterface,
    csrf_token,
    end_authenticated_session,
    load_authenticated_user,
    load_secret_key,
    reserve_login_attempt,
    start_authenticated_session,
    validate_csrf,
)

app.config['SECRET_KEY'] = load_secret_key(app.instance_path)
app.session_interface = SessionCookieInterface()
app.jinja_env.globals['csrf_token'] = csrf_token

HABIT_API_ENDPOINTS = {'list_current_habits', 'view_habit', 'view_completion_history'}
DEFAULT_CATEGORY_NAMES = ('Health', 'Work', 'Other')
BADGE_GOALS = ((1, 'First check-in'), (7, 'Seven check-ins'), (30, 'Thirty check-ins'))


@app.before_request
def prepare_request():
    if request.endpoint in (None, 'static'):
        return
    validate_csrf()
    load_authenticated_user(touch=request.endpoint != 'session_status')
    rule = request.url_rule.rule
    if g.current_user is None and (rule == '/habit-tracker' or rule.startswith('/habit-tracker/')):
        if request.endpoint in HABIT_API_ENDPOINTS and not (
            request.endpoint == 'view_completion_history' and request.args.get('format') == 'html'
        ):
            abort(401, description='Log in to view your habits.')
        return redirect(url_for('login'))


@app.after_request
def prevent_personalized_response_caching(response):
    if request.endpoint != 'static':
        response.cache_control.no_store = True
    return response


@app.route('/')
def home():
    return render_template('home/index.html', page_id='home')

USERNAME_PATTERN = re.compile(r'[A-Za-z0-9_.-]{3,30}')
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def registration_errors(username, password, confirm):
    errors = []
    if not USERNAME_PATTERN.fullmatch(username):
        errors.append('Username must be 3 to 30 letters, numbers, dots, dashes, or underscores.')
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        errors.append(f'Password must be {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters.')
    if password != confirm:
        errors.append('Passwords do not match.')
    return errors


@app.route('/register', methods=['GET', 'POST'])
def register():
    """US-27: create an account with a username and a securely hashed password."""
    if request.method == 'GET':
        return render_template('auth/register.html', page_id='register')

    username = request.form.get('username', '').strip()
    password = request.form.get('password', '')
    errors = registration_errors(username, password, request.form.get('confirm_password', ''))
    if not errors:
        user = User(username=username)
        user.set_password(password)
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            errors.append('That username is already taken.')
    if errors:
        return render_template('auth/register.html', page_id='register',
                               errors=errors, username=username), 400

    start_authenticated_session(user)
    flash(f'Account created for {username}.')
    return redirect(url_for('habit_tracker'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    """US-28: log in to an existing account to access saved habits and progress."""
    if request.method == 'GET':
        return render_template('auth/login.html', page_id='login')

    username = request.form.get('username', '').strip()
    password = request.form.get('password', '')
    retry_after = reserve_login_attempt(username[:30])
    if retry_after:
        return render_template(
            'auth/login.html', page_id='login', username=username[:30],
            errors=['Too many login attempts. Please wait and try again.'],
        ), 429, {'Retry-After': str(retry_after)}
    user = (User.query.filter_by(username=username).first()
            if USERNAME_PATTERN.fullmatch(username) and len(password) <= MAX_PASSWORD_LENGTH else None)
    if user is None or not user.check_password(password):
        return render_template('auth/login.html', page_id='login',
                               errors=['Invalid username or password.'],
                               username=username), 400

    start_authenticated_session(user)
    flash(f'Logged in as {user.username}.')
    return redirect(url_for('habit_tracker'))


@app.route('/logout', methods=['POST'])
def logout():
    """US-29: end the current browser session and return to the login screen."""
    end_authenticated_session()
    flash('You have been logged out.')
    return redirect(url_for('login'))


def logged_in_user():
    return g.current_user


@app.get('/session/status')
def session_status():
    return jsonify(session_version=g.login_session_version)


@app.route('/settings/privacy', methods=['GET', 'POST'])
def privacy_settings():
    """US-34: let a signed-in user control who can see profile progress."""
    user = logged_in_user()
    if user is None:
        return redirect(url_for('login'))

    if request.method == 'POST':
        visibility = request.form.get('profile_visibility', '').strip().lower()
        if visibility not in PROFILE_VISIBILITIES:
            return render_template(
                'settings/privacy.html', page_id='privacy-settings', user=user,
                visibilities=PROFILE_VISIBILITIES,
                errors=['Choose private, friends only, or public profile visibility.'],
            ), 400
        user.profile_visibility = visibility
        db.session.commit()
        flash('Privacy settings saved.')
        return redirect(url_for('privacy_settings'))

    return render_template(
        'settings/privacy.html', page_id='privacy-settings', user=user,
        visibilities=PROFILE_VISIBILITIES,
    )


@app.context_processor
def inject_account_context():
    """Use the resolved account for navigation and the active theme."""
    user = logged_in_user()
    return {
        'current_user': user,
        'active_theme': user.resolved_theme if user else 'light',
        'login_session_version': g.login_session_version,
    }


@app.route('/settings/theme', methods=['GET', 'POST'])
def theme_settings():
    """US-40: save a signed-in user's light or dark application theme."""
    user = logged_in_user()
    if user is None:
        return redirect(url_for('login'))

    if request.method == 'POST':
        theme = request.form.get('theme', '').strip().lower()
        if theme not in THEMES:
            return render_template(
                'settings/theme.html', page_id='theme-settings', user=user,
                themes=THEMES, errors=['Choose either the light or dark theme.'],
            ), 400
        user.theme = theme
        db.session.commit()
        flash(f'{theme.title()} theme saved.')
        return redirect(url_for('theme_settings'))

    return render_template(
        'settings/theme.html', page_id='theme-settings', user=user, themes=THEMES,
    )


@app.route('/users/search')
def search_for_users():
    """US-30: find other users by username so you can connect with people you know."""
    user = logged_in_user()
    if user is None:
        return redirect(url_for('login'))
    query = request.args.get('q', '').strip()[:30]
    results = search_users(query, user)
    friends = friends_of(user)
    friend_ids = {friend.id for friend in friends}
    relationships = FriendRequest.query.filter(
        (FriendRequest.sender_id == user.id) | (FriendRequest.receiver_id == user.id),
    ).all()
    request_statuses = {
        row.receiver_id if row.sender_id == user.id else row.sender_id: row.status
        for row in relationships
    }
    return render_template('users/search.html', page_id='user-search', query=query,
                           results=results, friends=friends, friend_ids=friend_ids,
                           request_statuses=request_statuses)


@app.route('/profile/<username>')
def view_profile(username):
    """US-34: enforce the owner's privacy choice whenever a profile is viewed."""
    profile_user = User.query.filter_by(username=username).first_or_404()
    viewer = logged_in_user()
    can_view_progress = profile_user.can_share_progress_with(viewer)
    progress = None
    habit_progress = []
    if can_view_progress:
        habits = Habit.query.filter_by(user_id=profile_user.id).order_by(Habit.name).all()
        today = date.today()
        progress = {
            'habits': len(habits),
            'completions': sum(len(habit.completed_dates_list) for habit in habits),
            'completed_today': sum(habit.completed_on(today) for habit in habits),
        }
        # US-35: per-habit progress so friends can motivate each other.
        habit_progress = [{
            'name': habit.name,
            'frequency': habit.frequency,
            'period': habit.frequency_period,
            'streak': habit.current_streak(today),
            'completed_today': habit.completed_on(today),
        } for habit in habits]
    is_friend = (viewer is not None and viewer.id != profile_user.id
                 and profile_user.is_friends_with(viewer))
    return render_template(
        'profile/view.html', page_id='profile', profile_user=profile_user,
        can_view_progress=can_view_progress, progress=progress,
        habit_progress=habit_progress, is_friend=is_friend,
    )


@app.route('/habit-tracker', methods=['GET', 'POST'])
def habit_tracker():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        description = request.form.get('description', '').strip()
        if not name:
            flash('Enter a name for your habit.')
            return redirect(url_for('habit_tracker'))
        if len(name) > 100:
            abort(400, description='Habit name must contain 1 to 100 characters.')
        frequency = selected_frequency()
        habit = Habit(name=name, description=description or None, user=logged_in_user(),
                      category=selected_category(), frequency=frequency)
        db.session.add(habit)
        db.session.commit()

        return redirect(url_for('habit_tracker'))

    category_filter = selected_category_filter()
    habits = habits_in_category(category_filter).order_by(Habit.created_at.desc()).all()
    dashboard_view = request.args.get('view', 'all')
    if dashboard_view not in ('all', 'today'):
        abort(400, description='View must be all or today.')
    today = date.today()
    due_habits = [habit for habit in habits if habit.is_scheduled_on(today)]
    if dashboard_view == 'today':
        habits = due_habits
    categories = owned_categories().order_by(Category.name).all()
    saved_category_names = {category.name.lower() for category in categories}
    category_value = category_filter if isinstance(category_filter, str) else (
        str(category_filter.id) if category_filter else None
    )
    return render_template('apps/habit_tracker/index.html', page_id='habit-tracker', habits=habits,
                           dashboard_view=dashboard_view, today=today,
                           category_value=category_value, categories=categories,
                           default_categories=[name for name in DEFAULT_CATEGORY_NAMES
                                               if name.lower() not in saved_category_names],
                           progress=daily_progress(due_habits, today),
                           frequencies=HABIT_FREQUENCIES,
                           due_today_ids={habit.id for habit in due_habits})


def habit_dashboard_redirect():
    return redirect(url_for(
        'habit_tracker',
        view='today' if request.form.get('view') == 'today' else None,
        category=request.form.get('dashboard_category') or None,
    ))


@app.route('/habit-tracker/<int:habit_id>/complete', methods=['POST'])
def complete_habit(habit_id):
    """Record a due habit's completion for today and return to the dashboard."""
    habit = owned_habit_or_404(habit_id)
    today = date.today()
    if not habit.is_scheduled_on(today):
        abort(400, description='This habit is not scheduled for today.')
    habit.mark_complete(today)
    return habit_dashboard_redirect()


@app.route('/habit-tracker/<int:habit_id>/completions/remove', methods=['POST'])
def remove_completion(habit_id):
    """US-25: remove a completion that was entered by mistake."""
    habit = owned_habit_or_404(habit_id)
    try:
        completed_on = date.fromisoformat(request.form.get('completed_on', '').strip())
    except ValueError:
        abort(400, description='Completion date must use the YYYY-MM-DD format.')
    if not habit.remove_completion(completed_on):
        abort(400, description='That date is not marked complete.')
    return habit_dashboard_redirect()


@app.route('/habit-tracker/habits')
def list_current_habits():
    """US-11: all current habits, newest first.

    US-18: an optional ``category`` (id, name, or ``none``) shows only that category's habits.
    """
    category_filter = selected_category_filter()
    habits = habits_in_category(category_filter).order_by(Habit.created_at.desc()).all()
    response = {'count': len(habits), 'habits': [habit.to_dict() for habit in habits]}
    if category_filter is not None:
        response['category'] = describe_category_filter(category_filter)
    return jsonify(response)


UNCATEGORIZED = 'none'


def owned_habits():
    return Habit.query.filter_by(user_id=logged_in_user().id)


def owned_habit_or_404(habit_id):
    if habit_id > 2**63 - 1:
        abort(404)
    return owned_habits().filter_by(id=habit_id).first_or_404()


def owned_categories():
    return Category.query.filter_by(user_id=logged_in_user().id)


def owned_category_by_id(value):
    try:
        category_id = int(value)
    except ValueError:
        return None
    if 1 <= category_id <= 2**63 - 1:
        return owned_categories().filter_by(id=category_id).first()
    return None


def selected_category_filter():
    """US-18: the category chosen with ``?category=``.

    Returns None for all habits, UNCATEGORIZED for habits without a category, or a
    Category, looked up by id or by name (any letter case). 400 if it doesn't exist.
    """
    value = request.args.get('category', '').strip()
    if not value or value.lower() == 'all':
        return None
    if value.lower() == UNCATEGORIZED:
        return UNCATEGORIZED
    if value.isdigit():
        category = owned_category_by_id(value)
    else:
        category = owned_categories().filter_by(name=value).first()
    if category is None:
        abort(400, description='Choose an existing category to filter by.')
    return category


def habits_in_category(category_filter):
    """US-18: a habit query limited to the chosen category (all habits when None)."""
    query = owned_habits()
    if category_filter == UNCATEGORIZED:
        return query.filter(Habit.category_id.is_(None))
    if category_filter is not None:
        return query.filter(Habit.category_id == category_filter.id)
    return query


def describe_category_filter(category_filter):
    if category_filter == UNCATEGORIZED:
        return UNCATEGORIZED
    return category_filter.name


@app.route('/habit-tracker/habits/<int:habit_id>')
def view_habit(habit_id):
    """US-11: the full details of one current habit."""
    habit = owned_habit_or_404(habit_id)
    return jsonify(habit.to_dict())


def history_date_arg(name):
    value = request.args.get(name, '').strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        abort(400, description=f'{name} must use the YYYY-MM-DD format.')


@app.route('/habit-tracker/habits/<int:habit_id>/history')
def view_completion_history(habit_id):
    """US-16: a habit's completion history, newest first.

    Optional ``start`` and ``end`` query parameters (YYYY-MM-DD) limit the range.
    """
    habit = owned_habit_or_404(habit_id)
    start, end = history_date_arg('start'), history_date_arg('end')
    if start and end and start > end:
        abort(400, description='start must be on or before end.')
    completions = habit.completion_history(start, end)
    if request.args.get('format') == 'html':
        return render_template('apps/habit_tracker/history.html', habit=habit,
                               completions=completions, start=start, end=end)
    return jsonify(
        habit_id=habit.id,
        name=habit.name,
        total_completions=len(completions),
        current_streak=habit.current_streak(),
        completions=[day.isoformat() for day in completions],
    )


@app.get('/habit-tracker/badges')
def view_badges():
    """US-39: show completion milestones for the signed-in account."""
    today = date.today()
    histories = [
        *owned_habits().all(),
        *HabitShare.query.filter_by(user_id=logged_in_user().id).all(),
    ]
    total = sum(len({day for day in item.completed_dates_list if day <= today}) for item in histories)
    return render_template('apps/habit_tracker/badges.html', total=total, goals=BADGE_GOALS)


@app.route('/habit-tracker/weekly-summary')
def view_weekly_summary():
    """US-19: summarize scheduled habit completion for a calendar week."""
    today = date.today()
    current_week_start = today - timedelta(days=today.weekday())
    week_start = history_date_arg('week_start') or current_week_start
    if week_start.weekday() != 0:
        abort(400, description='week_start must be a Monday.')
    if week_start > current_week_start:
        abort(400, description='week_start cannot be in the future.')

    week_end = week_start + timedelta(days=6)
    through = min(week_end, today)
    rows = []
    totals = {'scheduled': 0, 'completed': 0}
    for habit in owned_habits().order_by(Habit.created_at.desc()).all():
        progress = habit.progress_between(week_start, through)
        percentage = round(progress['completed'] * 100 / progress['scheduled']) \
            if progress['scheduled'] else 0
        rows.append({'habit': habit, **progress, 'percentage': percentage})
        totals['scheduled'] += progress['scheduled']
        totals['completed'] += progress['completed']
    total_percentage = round(totals['completed'] * 100 / totals['scheduled']) \
        if totals['scheduled'] else 0

    return render_template(
        'apps/habit_tracker/weekly_summary.html',
        page_id='habit-tracker',
        rows=rows,
        totals=totals,
        total_percentage=total_percentage,
        week_start=week_start,
        through=through,
        previous_week_start=week_start - timedelta(days=7),
        next_week_start=(week_start + timedelta(days=7)
                         if week_start < current_week_start else None),
    )


@app.route('/habit-tracker/habits/<int:habit_id>/calendar')
def view_habit_calendar(habit_id):
    """US-17: show the last 30 days of one habit as a visual calendar."""
    habit = owned_habit_or_404(habit_id)
    calendar_days = habit.calendar_days(date.today())
    return render_template(
        'apps/habit_tracker/calendar.html',
        page_id='habit-tracker',
        habit=habit,
        calendar_days=calendar_days,
        leading_blanks=range(calendar_days[0]['date'].weekday()),
    )



def selected_frequency():
    frequency = request.form.get('frequency', '').strip().lower() or DEFAULT_FREQUENCY
    if frequency not in HABIT_FREQUENCIES:
        abort(400, description='Frequency must be daily, weekly, or monthly.')
    return frequency


def selected_category():
    category_id = request.form.get('category_id', '').strip()
    if not category_id:
        return None
    if category_id.startswith('default:'):
        name = category_id.removeprefix('default:')
        if name not in DEFAULT_CATEGORY_NAMES:
            abort(400, description='Select an existing category.')
        db.session.execute(sqlite_insert(Category).values(
            name=name, user_id=logged_in_user().id,
        ).on_conflict_do_nothing(index_elements=['user_id', 'name']))
        return owned_categories().filter_by(name=name).one()
    category = owned_category_by_id(category_id)
    if category is None:
        abort(400, description='Select an existing category.')
    return category


@app.route('/habit-tracker/categories', methods=['POST'])
def create_category():
    name = request.form.get('name', '').strip()
    if not name or len(name) > 100:
        abort(400, description='Category name must contain 1 to 100 characters.')
    db.session.add(Category(name=name, user_id=logged_in_user().id))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(400, description='A category with that name already exists.')
    return redirect(url_for('habit_tracker'))


@app.route('/habit-tracker/<int:habit_id>/edit', methods=['POST'])
def edit_habit(habit_id):
    """Update an existing habit's name, description, and frequency."""
    habit = owned_habit_or_404(habit_id)

    name = request.form.get('name', '').strip()
    if not name or len(name) > 100:
        abort(400, description='Habit name must contain 1 to 100 characters.')
    frequency = selected_frequency() if 'frequency' in request.form else habit.frequency

    habit.name = name
    if 'description' in request.form:
        habit.description = request.form['description'].strip() or None
    habit.frequency = frequency
    db.session.commit()
    return redirect(url_for('habit_tracker'))


@app.route('/habit-tracker/<int:habit_id>/delete', methods=['GET', 'POST'])
def delete_habit(habit_id):
    """Confirm before permanently removing a habit, its history, and reminders."""
    habit = owned_habit_or_404(habit_id)
    if request.method == 'POST':
        if request.form.get('confirm') != 'delete':
            abort(400, description='Confirm deletion before removing this habit.')
        db.session.delete(habit)
        db.session.commit()
        return redirect(url_for('habit_tracker'))
    return render_template('apps/habit_tracker/delete.html',
                           page_id='habit-tracker', habit=habit)


@app.route('/habit-tracker/<int:habit_id>/category', methods=['POST'])
def update_habit_category(habit_id):
    habit = owned_habit_or_404(habit_id)
    habit.category = selected_category()
    db.session.commit()
    return redirect(url_for('habit_tracker'))


@app.route('/habit-tracker/<int:habit_id>/reminder', methods=['POST'])
def update_habit_reminder(habit_id):
    """Attach, update, or remove an optional reminder from an existing habit."""
    habit = owned_habit_or_404(habit_id)

    reminder_time = request.form.get('reminder_time', '').strip()
    if reminder_time:
        try:
            reminder_time = datetime.strptime(reminder_time, '%H:%M').strftime('%H:%M')
        except ValueError:
            abort(400, description='Reminder time must use the HH:MM format.')

    habit.reminder_time = reminder_time or None
    if reminder_time:
        # A newly chosen time replaces any reminder that was turned off.
        habit.paused_reminder_time = None
    db.session.commit()
    return redirect(url_for('habit_tracker'))


@app.route('/habit-tracker/<int:habit_id>/reminder/off', methods=['POST'])
def turn_off_reminder(habit_id):
    """US-23: turn a habit's reminder off without losing its time."""
    habit = owned_habit_or_404(habit_id)
    habit.turn_off_reminder()
    db.session.commit()
    return redirect(url_for('habit_tracker'))


@app.route('/habit-tracker/<int:habit_id>/reminder/on', methods=['POST'])
def turn_on_reminder(habit_id):
    """US-23: turn a previously turned-off reminder back on."""
    habit = owned_habit_or_404(habit_id)
    if not habit.turn_on_reminder():
        abort(400, description='This habit has no reminder to turn back on.')
    db.session.commit()
    return redirect(url_for('habit_tracker'))


@app.route('/habit-tracker/<int:habit_id>/schedule', methods=['POST'])
def update_habit_schedule(habit_id):
    """Set which days of the week an existing habit is scheduled for."""
    habit = owned_habit_or_404(habit_id)

    selected_days = request.form.getlist('days')
    if not selected_days or any(day not in WEEKDAYS for day in selected_days):
        abort(400, description='Select at least one valid day of the week.')

    habit.scheduled_days = ','.join(day for day in WEEKDAYS if day in selected_days)
    db.session.commit()
    return redirect(url_for('habit_tracker'))

@app.route('/habit-tracker/<int:habit_id>/check-in', methods=['POST'])
def log_check_in(habit_id):
    """Record a completion for today or back-fill one for a missed past date."""
    habit = owned_habit_or_404(habit_id)

    try:
        completed_on = date.fromisoformat(request.form.get('completed_on', '').strip())
    except ValueError:
        abort(400, description='Check-in date must use the YYYY-MM-DD format.')
    if completed_on > date.today():
        abort(400, description='Check-ins cannot be logged for future dates.')
    if not habit.is_scheduled_on(completed_on):
        abort(400, description='Check-ins can only be logged for scheduled days.')

    habit.mark_complete(completed_on)
    return habit_dashboard_redirect()


@app.route('/habit-tracker/<int:habit_id>/grace-day', methods=['POST'])
def update_habit_grace_day(habit_id):
    """Turn the weekly grace day on or off for an existing habit."""
    habit = owned_habit_or_404(habit_id)
    habit.grace_day_enabled = request.form.get('enabled') == 'on'
    db.session.commit()
    return redirect(url_for('habit_tracker'))


def require_logged_in_user():
    """The user stored in the session by /login, or a 401 if nobody is logged in."""
    user = logged_in_user()
    if user is None:
        abort(401, description='Log in to manage friend requests.')
    return user


@app.post('/friends/requests/send/<int:receiver_id>')
def send_friend_request(receiver_id):
    """US-31: send a pending request to another account."""
    sender = require_logged_in_user()
    if receiver_id == sender.id:
        abort(400, description='Choose another user.')
    receiver = db.get_or_404(User, receiver_id)
    existing = select(FriendRequest.id).where(
        ((FriendRequest.sender_id == sender.id) & (FriendRequest.receiver_id == receiver.id))
        | ((FriendRequest.sender_id == receiver.id) & (FriendRequest.receiver_id == sender.id)),
    )
    # Check both directions in the same write so crossed requests cannot both win.
    result = db.session.execute(insert(FriendRequest.__table__).from_select(
        ['sender_id', 'receiver_id'],
        select(literal(sender.id), literal(receiver.id)).where(~existing.exists()),
    ))
    if not result.rowcount:
        db.session.rollback()
        abort(409, description='A friend request already exists between these users.')
    db.session.commit()
    flash(f'Friend request sent to {receiver.username}.')
    return redirect(url_for('search_for_users', q=receiver.username))


@app.get('/friends/inbox')
def friend_request_inbox():
    user = require_logged_in_user()
    return render_template('friends/inbox.html', pending=pending_friend_requests(user))


def pending_friend_requests(user):
    return (FriendRequest.query
            .filter_by(receiver_id=user.id, status='pending')
            .order_by(FriendRequest.created_at.desc(), FriendRequest.id.desc())
            .all())


@app.route('/friends/requests')
def list_friend_requests():
    """US-32: the logged-in user's pending incoming friend requests, newest first."""
    user = require_logged_in_user()
    pending = pending_friend_requests(user)
    return jsonify(count=len(pending), requests=[request.to_dict() for request in pending])


def respond_to_friend_request(request_id, accept):
    user = require_logged_in_user()
    friend_request = db.session.get(FriendRequest, request_id)
    if friend_request is None:
        abort(404)
    if friend_request.receiver_id != user.id:
        abort(403, description='Only the person who received this request can answer it.')
    if not friend_request.respond(accept):
        abort(409, description=f'This request was already {friend_request.status}.')
    db.session.commit()
    if request.form.get('from_inbox') == '1':
        return redirect(url_for('friend_request_inbox'))
    return jsonify(friend_request.to_dict())


@app.route('/friends/requests/<int:request_id>/accept', methods=['POST'])
def accept_friend_request(request_id):
    """US-32: accept a pending friend request so the two users are connected."""
    return respond_to_friend_request(request_id, accept=True)


@app.route('/friends/requests/<int:request_id>/decline', methods=['POST'])
def decline_friend_request(request_id):
    """US-32: decline a pending friend request; the users stay unconnected."""
    return respond_to_friend_request(request_id, accept=False)


@app.route('/leaderboard')
def view_leaderboard():
    """Compare the logged-in user's consistency with friends sharing progress."""
    user = require_logged_in_user()
    metric = request.args.get('metric', 'completion_rate')
    days = request.args.get('days', '7')
    if metric not in ('completion_rate', 'completed') or days not in ('7', '30'):
        abort(400, description='Choose completion_rate or completed and a 7 or 30 day window.')
    days = int(days)
    today = date.today()
    rows = friends_leaderboard(user, today, days, metric)
    return render_template('friends/leaderboard.html', page_id='leaderboard', rows=rows,
                           metric=metric, days=days, start=today - timedelta(days=days - 1),
                           end=today)


@app.route('/friends')
def list_friends():
    """US-32: everyone the logged-in user is connected with."""
    user = require_logged_in_user()
    friends = friends_of(user)
    return jsonify(count=len(friends), friends=[friend.username for friend in friends])

SHARED_PROGRESS_MAX_DAYS = 90


@app.route('/friends/<int:friend_id>/remove', methods=['POST'])
def remove_friend(friend_id):
    """Remove a friendship and revoke habit shares in both directions."""
    user = require_logged_in_user()
    db.session.execute(text("BEGIN IMMEDIATE"))
    relationships = FriendRequest.query.filter(
        ((FriendRequest.sender_id == user.id) & (FriendRequest.receiver_id == friend_id))
        | ((FriendRequest.sender_id == friend_id) & (FriendRequest.receiver_id == user.id)),
    ).all()
    if friend_id == user.id or not any(row.status == 'accepted' for row in relationships):
        db.session.rollback()
        abort(404, description='Friend relationship not found.')
    shares = HabitShare.query.join(Habit).filter(
        ((Habit.user_id == user.id) & (HabitShare.user_id == friend_id))
        | ((Habit.user_id == friend_id) & (HabitShare.user_id == user.id)),
    ).all()
    for share in shares:
        db.session.delete(share)
    # Remove reverse requests too, so an old pending request cannot restore access.
    for relationship in relationships:
        db.session.delete(relationship)
    db.session.commit()
    if request.form.get('redirect') == 'profile':
        friend = db.session.get(User, friend_id)
        flash('Friend removed.', 'success')
        return redirect(url_for('view_profile', username=friend.username))
    return jsonify(removed=True, friend_id=friend_id)


def shared_habit_for(user, habit_id):
    """US-37: the shared habit ``user`` takes part in, and their share (None for the owner).

    404 if the habit doesn't exist or isn't shared; 403 if ``user`` isn't part of it.
    """
    habit = db.session.get(Habit, habit_id)
    if habit is None or not habit.shares:
        abort(404)
    if habit.user_id == user.id:
        return habit, None
    share = next((share for share in habit.shares if share.user_id == user.id), None)
    if share is None:
        abort(403, description='Only the people sharing this habit can see its progress.')
    return habit, share


def progress_days_arg():
    value = request.args.get('days', '7').strip()
    if not value.isdecimal() or len(value) > 2 or not 1 <= int(value) <= SHARED_PROGRESS_MAX_DAYS:
        abort(400, description=f'days must be a whole number from 1 to {SHARED_PROGRESS_MAX_DAYS}.')
    return int(value)


def shared_habits_for(user):
    owned = Habit.query.filter(Habit.user_id == user.id, Habit.shares.any()).all()
    joined = [share.habit for share in HabitShare.query.filter_by(user_id=user.id).all()]
    return sorted({habit.id: habit for habit in owned + joined}.values(),
                  key=lambda habit: habit.name.lower())


@app.route('/shared-habits')
def list_shared_habits():
    """US-37: every shared habit the logged-in user owns or was shared, with this week's progress."""
    habits = shared_habits_for(require_logged_in_user())
    today = date.today()
    return jsonify(count=len(habits),
                   habits=[shared_habit_progress(habit, today) for habit in habits])


@app.route('/shared-habits/manage', methods=['GET', 'POST'])
def manage_shared_habits():
    """US-36: create one habit linked to its owner and an accepted friend."""
    user = logged_in_user()
    if user is None:
        return redirect(url_for('login'))
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        description = request.form.get('description', '').strip()
        if not name or len(name) > 100:
            abort(400, description='Habit name must contain 1 to 100 characters.')
        friend_id = request.form.get('friend_id', type=int)
        if friend_id is None:
            abort(400, description='Select a friend.')
        frequency = selected_frequency()
        # Serialize the friendship check with removal, which also revokes habit shares.
        db.session.execute(text('BEGIN IMMEDIATE'))
        friend = db.session.get(User, friend_id)
        if friend is None or friend.id == user.id or not user.is_friends_with(friend):
            db.session.rollback()
            abort(403, description='Choose a user you are friends with.')
        habit = Habit(name=name, description=description or None, frequency=frequency, user_id=user.id)
        habit.shares.append(HabitShare(user=friend))
        db.session.add(habit)
        db.session.commit()
        flash('Shared habit created.')
        return redirect(url_for('manage_shared_habits'))

    return render_template('apps/habit_tracker/shared.html', habits=shared_habits_for(user),
                           friends=friends_of(user), frequencies=HABIT_FREQUENCIES)


@app.route('/shared-habits/<int:habit_id>/progress')
def view_shared_habit_progress(habit_id):
    """US-37: progress on a shared habit for everyone sharing it.

    Optional ``days`` (1-90, default 7) sets how far back to look.
    """
    user = require_logged_in_user()
    habit, _ = shared_habit_for(user, habit_id)
    return jsonify(shared_habit_progress(habit, date.today(), progress_days_arg()))


@app.get('/shared-habits/<int:habit_id>')
def view_shared_habit_page(habit_id):
    user = logged_in_user()
    if user is None:
        return redirect(url_for('login'))
    habit, share = shared_habit_for(user, habit_id)
    today = date.today()
    days = progress_days_arg()
    return render_template(
        'apps/habit_tracker/shared_progress.html', habit=habit,
        progress=shared_habit_progress(habit, today, days),
        completed_today=today in set((share or habit).completed_dates_list),
        due_today=habit.is_scheduled_on(today),
    )


@app.route('/shared-habits/<int:habit_id>/complete', methods=['POST'])
def complete_shared_habit(habit_id):
    """US-37: record today's completion for whoever is logged in, owner or friend,
    and return the updated shared progress."""
    user = require_logged_in_user()
    habit, share = shared_habit_for(user, habit_id)
    days = progress_days_arg() if request.form.get('from_progress') == '1' else None
    today = date.today()
    if not habit.is_scheduled_on(today):
        abort(400, description='This habit is not scheduled for today.')
    (share or habit).mark_complete(today)
    if days is not None:
        return redirect(url_for('view_shared_habit_page', habit_id=habit_id, days=days))
    return jsonify(shared_habit_progress(habit, today))


def migrate_category_ownership(connection):
    columns = inspect(connection).get_columns('category')
    if 'user_id' in {column['name'] for column in columns}:
        return
    # Rebuild the table to replace global uniqueness with per-account uniqueness.
    connection.exec_driver_sql("""
        CREATE TABLE category_with_owner (
            id INTEGER PRIMARY KEY,
            name VARCHAR(100) COLLATE NOCASE NOT NULL,
            user_id INTEGER REFERENCES user(id),
            UNIQUE (user_id, name)
        )
    """)
    connection.exec_driver_sql("""
        INSERT INTO category_with_owner (id, name)
        SELECT id, name FROM category
    """)
    connection.exec_driver_sql("""
        INSERT INTO category_with_owner (name, user_id)
        SELECT DISTINCT category.name, habit.user_id
        FROM category JOIN habit ON habit.category_id = category.id
        WHERE habit.user_id IS NOT NULL
    """)
    connection.exec_driver_sql("""
        UPDATE habit
        SET category_id = (
            SELECT owned.id
            FROM category AS legacy JOIN category_with_owner AS owned
                ON owned.name = legacy.name AND owned.user_id = habit.user_id
            WHERE legacy.id = habit.category_id
        )
        WHERE user_id IS NOT NULL AND category_id IS NOT NULL
    """)
    connection.exec_driver_sql('DROP TABLE category')
    connection.exec_driver_sql('ALTER TABLE category_with_owner RENAME TO category')


def init_db():
    with app.app_context(), db.engine.connect() as connection:
        foreign_keys_enabled = connection.exec_driver_sql('PRAGMA foreign_keys').scalar()
        if foreign_keys_enabled:
            connection.exec_driver_sql('PRAGMA foreign_keys = OFF')
        try:
            connection.exec_driver_sql('BEGIN IMMEDIATE')
            db.metadata.create_all(connection)
            habit_columns = {column['name'] for column in inspect(connection).get_columns('habit')}
            user_columns = {column['name'] for column in inspect(connection).get_columns('user')}
            if 'profile_visibility' not in user_columns:
                connection.execute(text(
                    "ALTER TABLE user ADD COLUMN profile_visibility VARCHAR(10) "
                    "NOT NULL DEFAULT 'private'"
                ))
            if 'user_id' not in habit_columns:
                connection.execute(text(
                    'ALTER TABLE habit ADD COLUMN user_id INTEGER REFERENCES user(id)'
                ))
            if 'theme' not in user_columns:
                connection.execute(text(
                    "ALTER TABLE user ADD COLUMN theme VARCHAR(10) NOT NULL DEFAULT 'light'"
                ))
            if 'category_id' not in habit_columns:
                connection.execute(text(
                    'ALTER TABLE habit ADD COLUMN category_id INTEGER REFERENCES category(id)'
                ))
            if 'frequency' not in habit_columns:
                connection.execute(text(
                    "ALTER TABLE habit ADD COLUMN frequency VARCHAR(10) NOT NULL DEFAULT 'daily'"
                ))
            if 'scheduled_days' not in habit_columns:
                connection.execute(text('ALTER TABLE habit ADD COLUMN scheduled_days TEXT'))
            if 'grace_day_enabled' not in habit_columns:
                connection.execute(text(
                    'ALTER TABLE habit ADD COLUMN grace_day_enabled BOOLEAN NOT NULL DEFAULT 0'
                ))
            if 'paused_reminder_time' not in habit_columns:
                connection.execute(text(
                    'ALTER TABLE habit ADD COLUMN paused_reminder_time VARCHAR(5)'
                ))
            connection.exec_driver_sql('CREATE INDEX IF NOT EXISTS ix_habit_user_id ON habit (user_id)')
            migrate_category_ownership(connection)
            connection.commit()
        finally:
            connection.rollback()
            if foreign_keys_enabled:
                connection.exec_driver_sql('PRAGMA foreign_keys = ON')


# Called at import time so the schema exists under `flask run` too, not just
# `python app.py` — `flask run` imports this module without ever reaching
# the __main__ block below.
init_db()

if __name__ == '__main__':
    app.run()
