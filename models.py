import json
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction

from sqlalchemy import select, update
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db

PROFILE_VISIBILITIES = ('private', 'friends', 'public')
THEMES = ('light', 'dark')


def _parse_completion_dates(history):
    """Read JSON history and legacy comma-separated dates without rewriting it."""
    history = history or ''
    try:
        dates = json.loads(history)
    except json.JSONDecodeError:
        dates = None
    if isinstance(dates, list):
        return dates
    return [day.strip() for day in history.split(',') if day.strip()]


class Category(db.Model):
    __table_args__ = (db.UniqueConstraint('user_id', 'name'),)

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100, collation='NOCASE'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))


class User(db.Model):
    """US-27: a registered account. Only a salted hash of the password is stored."""
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(30, collation='NOCASE'), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    profile_visibility = db.Column(db.String(10), nullable=False, default='private',
                                   server_default='private')
    theme = db.Column(db.String(10), nullable=False, default='light', server_default='light')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    habits = db.relationship('Habit', back_populates='user')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def can_share_progress_with(self, viewer):
        """US-34/US-35: who may see this user's progress.

        Public profiles are visible to everyone, friends-only profiles to the
        owner and accepted friends, and private profiles to the owner only.
        """
        if self.profile_visibility == 'public':
            return True
        if viewer is None:
            return False
        if viewer.id == self.id:
            return True
        return self.profile_visibility == 'friends' and self.is_friends_with(viewer)

    def is_friends_with(self, other):
        """US-35: True when the two users are connected by an accepted friend request."""
        return FriendRequest.query.filter(
            FriendRequest.status == FRIEND_REQUEST_ACCEPTED,
            ((FriendRequest.sender_id == self.id) & (FriendRequest.receiver_id == other.id))
            | ((FriendRequest.sender_id == other.id) & (FriendRequest.receiver_id == self.id)),
        ).first() is not None

    @property
    def resolved_theme(self):
        """US-40: return a safe saved theme, falling back to light."""
        return self.theme if self.theme in THEMES else 'light'


class LoginSession(db.Model):
    token_hash = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
    created_at = db.Column(db.Integer, nullable=False)
    last_seen_at = db.Column(db.Integer, nullable=False, index=True)


class LoginAttempt(db.Model):
    bucket = db.Column(db.String(64), primary_key=True)
    count = db.Column(db.Integer, nullable=False)
    expires_at = db.Column(db.Integer, nullable=False, index=True)


#: US-32: the states a friend request can be in. Only pending requests can be answered.
FRIEND_REQUEST_PENDING = 'pending'
FRIEND_REQUEST_ACCEPTED = 'accepted'
FRIEND_REQUEST_DECLINED = 'declined'


class FriendRequest(db.Model):
    """US-32: a request from one user to connect with another."""
    __table_args__ = (db.UniqueConstraint('sender_id', 'receiver_id'),)

    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    sender = db.relationship('User', foreign_keys=[sender_id])
    receiver = db.relationship('User', foreign_keys=[receiver_id])
    status = db.Column(db.String(10), nullable=False, default=FRIEND_REQUEST_PENDING,
                       server_default=FRIEND_REQUEST_PENDING)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    responded_at = db.Column(db.DateTime, nullable=True)

    @property
    def is_pending(self):
        return self.status == FRIEND_REQUEST_PENDING

    def respond(self, accept):
        """Accept or decline this request. Returns False if it was already answered."""
        if not self.is_pending:
            return False
        self.status = FRIEND_REQUEST_ACCEPTED if accept else FRIEND_REQUEST_DECLINED
        self.responded_at = datetime.utcnow()
        return True

    def to_dict(self):
        return {
            "id": self.id,
            "from": self.sender.username,
            "to": self.receiver.username,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "responded_at": self.responded_at.isoformat() if self.responded_at else None,
        }


def friends_of(user):
    """US-32: users connected to ``user`` through an accepted friend request."""
    accepted = FriendRequest.query.filter(
        FriendRequest.status == FRIEND_REQUEST_ACCEPTED,
        (FriendRequest.sender_id == user.id) | (FriendRequest.receiver_id == user.id),
    ).all()
    return sorted((request.receiver if request.sender_id == user.id else request.sender
                   for request in accepted), key=lambda friend: friend.username.lower())

USER_SEARCH_LIMIT = 20


def friends_leaderboard(viewer, today, days=7, metric='completion_rate'):
    """Rank visible friends and the viewer by scheduled check-ins in an inclusive window.

    Exact rates determine ranking; rounding is for display only. Equal scores
    share a competition rank, with usernames providing stable display order.
    """
    start = today - timedelta(days=days - 1)
    people = {person.id: person for person in [viewer, *friends_of(viewer)]
              if person.can_share_progress_with(viewer)}
    rows = []
    for person in people.values():
        totals = {'scheduled': 0, 'completed': 0}
        for habit in Habit.query.filter_by(user_id=person.id).all():
            progress = habit.progress_between(start, today)
            for key in totals:
                totals[key] += progress[key]
        rate = Fraction(totals['completed'], totals['scheduled']) if totals['scheduled'] else Fraction(0)
        rows.append({'username': person.username, 'is_you': person.id == viewer.id,
                     **totals, 'completion_rate': round(100 * rate, 1),
                     '_score': rate if metric == 'completion_rate' else totals['completed']})
    rows.sort(key=lambda row: (-row['_score'], row['username'].lower()))
    previous = None
    rank = 0
    for position, row in enumerate(rows, 1):
        score = row.pop('_score')
        if score != previous:
            rank = position
        row['rank'] = rank
        previous = score
    return rows


def search_users(query, searcher):
    """US-30: users whose username matches ``query``, excluding ``searcher``.

    Public profiles match on any part of the username. Private profiles are
    only returned for an exact (case-insensitive) username, so friends can
    still find them but strangers cannot browse them. Exact matches come first.
    """
    query = (query or '').strip()
    if not query:
        return []
    escaped = query.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    exact = db.func.lower(User.username) == query.lower()
    partial = User.username.ilike(f'%{escaped}%', escape='\\')
    matches = User.query.filter(
        User.id != searcher.id,
        exact | (partial & (User.profile_visibility == 'public')),
    ).all()
    matches.sort(key=lambda user: (user.username.lower() != query.lower(),
                                   user.username.lower()))
    return matches[:USER_SEARCH_LIMIT]


#: Canonical order used whenever scheduled days are saved or displayed.
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# How often a habit is meant to be completed, mapped to the period used for
# streak and progress calculations.
HABIT_FREQUENCIES = {'daily': 'day', 'weekly': 'week', 'monthly': 'month'}
DEFAULT_FREQUENCY = 'daily'


def period_start(day, period):
    if period == 'week':
        return day - timedelta(days=day.weekday())
    if period == 'month':
        return day.replace(day=1)
    return day


def daily_progress(habits, today):
    due = [habit for habit in habits if habit.is_scheduled_on(today)]
    done = sum(habit.completed_on(today) for habit in due)
    return {'done': done, 'total': len(due), 'percent': round(100 * done / len(due)) if due else 0}


class Habit(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True, index=True)
    user = db.relationship('User', back_populates='habits')
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text)
    category_id = db.Column(db.Integer, db.ForeignKey("category.id"), nullable=True)
    category = db.relationship("Category")
    # Stored in 24-hour HH:MM format so it can be used directly by time inputs.
    reminder_time = db.Column(db.String(5), nullable=True)
    # US-23: a turned-off reminder keeps its time here so it can be turned back on.
    paused_reminder_time = db.Column(db.String(5), nullable=True)
    frequency = db.Column(db.String(10), nullable=False, default=DEFAULT_FREQUENCY,
                          server_default=DEFAULT_FREQUENCY)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    completed_dates = db.Column(db.Text)
    # Comma-separated subset of WEEKDAYS. Empty/None means no schedule has been set yet.
    scheduled_days = db.Column(db.Text)
    # US-07: when on, one missed day per calendar week (Mon-Sun) does not break
    # the habit's streak.
    grace_day_enabled = db.Column(db.Boolean, nullable=False, default=False,
                                  server_default='0')
    # US-37: friends this habit is shared with; deleting the habit removes the shares.
    shares = db.relationship('HabitShare', back_populates='habit',
                             cascade='all, delete-orphan')

    @property
    def scheduled_days_list(self):
        if not self.scheduled_days:
            return []
        return self.scheduled_days.split(",")

    def to_dict(self):
        """US-11: this habit's current details as plain data for the view endpoints."""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "category": self.category.name if self.category else None,
            "frequency": self.frequency,
            "reminder_time": self.reminder_time,
            "reminder_on": self.reminder_on,
            "scheduled_days": self.scheduled_days_list,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    @property
    def reminder_on(self):
        """US-23: True while the habit has an active reminder."""
        return self.reminder_time is not None

    def turn_off_reminder(self):
        """US-23: stop the reminder but remember its time."""
        if self.reminder_time:
            self.paused_reminder_time = self.reminder_time
            self.reminder_time = None

    def turn_on_reminder(self):
        """US-23: restore a turned-off reminder. Returns False if there is none to restore."""
        if self.reminder_time:
            return True
        if not self.paused_reminder_time:
            return False
        self.reminder_time = self.paused_reminder_time
        self.paused_reminder_time = None
        return True

    @property
    def frequency_period(self):
        """The period a single completion covers, e.g. 'week' for a weekly habit."""
        return HABIT_FREQUENCIES.get(self.frequency or DEFAULT_FREQUENCY, 'day')

    @property
    def created_on(self):
        if self.created_at is None:
            return None
        created = self.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return created.astimezone().date()

    @property
    def completed_today(self):
        return self.completed_on(date.today())

    def completed_on(self, day):
        return day.isoformat() in _parse_completion_dates(self.completed_dates)

    def period_progress(self, today):
        """A single eligible check-in fulfills the current frequency period."""
        start = period_start(today, self.frequency_period)
        return 100 if any(
            start <= day <= today and self.is_scheduled_on(day) for day in self.completed_dates_list
        ) else 0

    def mark_complete(self, day):
        """Record a day once, retrying if another request changes the history.

        Comparing the stored value in the UPDATE prevents concurrent requests
        from adding duplicates or overwriting another day's completion.
        """
        day_string = day.isoformat()
        while True:
            previous = db.session.execute(
                select(Habit.completed_dates).where(Habit.id == self.id)
            ).scalar_one()
            dates = _parse_completion_dates(previous)
            if day_string in dates:
                return False
            result = db.session.execute(
                update(Habit)
                .where(Habit.id == self.id, Habit.completed_dates == previous)
                .values(completed_dates=json.dumps([*dates, day_string]))
                .execution_options(synchronize_session=False)
            )
            if result.rowcount == 1:
                db.session.commit()
                db.session.expire(self, ['completed_dates'])
                return True
            db.session.rollback()

    def remove_completion(self, day):
        """US-25: remove a completed day, retrying if another request changes the history.

        Returns False when ``day`` was not marked complete. Uses the same
        compare-and-swap UPDATE as ``mark_complete`` so concurrent requests
        cannot overwrite each other.
        """
        day_string = day.isoformat()
        while True:
            previous = db.session.execute(
                select(Habit.completed_dates).where(Habit.id == self.id)
            ).scalar_one()
            dates = _parse_completion_dates(previous)
            if day_string not in dates:
                return False
            result = db.session.execute(
                update(Habit)
                .where(Habit.id == self.id, Habit.completed_dates == previous)
                .values(completed_dates=json.dumps([d for d in dates if d != day_string]))
                .execution_options(synchronize_session=False)
            )
            if result.rowcount == 1:
                db.session.commit()
                db.session.expire(self, ['completed_dates'])
                return True
            db.session.rollback()

    @property
    def completed_dates_list(self):
        """Completion dates as date objects (JSON or legacy comma-separated history)."""
        return valid_completion_dates(self.completed_dates)

    def streak_status(self, today=None, completed_dates=None):
        """Return the current streak and dates covered by weekly grace."""
        today = today or date.today()
        dates = self.completed_dates_list if completed_dates is None else completed_dates
        period = self.frequency_period
        if period != 'day':
            done = {period_start(day, period) for day in dates
                    if day <= today and self.is_scheduled_on(day)}
            current = period_start(today, period)
            if current not in done and current > date.min:
                current = period_start(current - timedelta(days=1), period)
            streak = 0
            while current in done:
                streak += 1
                if current == date.min:
                    break
                current = period_start(current - timedelta(days=1), period)
            return streak, []
        return calculate_streak_status(
            dates, today,
            grace_day=self.grace_day_enabled, scheduled_days=self.scheduled_days_list)

    def current_streak(self, today=None):
        return self.streak_status(today)[0]

    def is_scheduled_on(self, day):
        """True if ``day`` is one of the habit's scheduled weekdays (any day when unscheduled)."""
        scheduled = self.scheduled_days_list
        return not scheduled or WEEKDAYS[day.weekday()] in scheduled

    @property
    def recent_completions(self):
        """The five most recent completion dates, newest first."""
        return sorted(set(self.completed_dates_list), reverse=True)[:5]


    def completion_history(self, start=None, end=None):
        """Every recorded day, newest first, optionally limited to a date range.

        History is independent of the current schedule: editing a habit must
        not hide completions that fall outside its new scheduled weekdays.
        """
        return sorted(
            {day for day in self.completed_dates_list
             if (start is None or day >= start) and (end is None or day <= end)},
            reverse=True)

    def progress_between(self, start, end):
        """US-19: scheduled and completed occurrences in an inclusive range."""
        created_on = self.created_on or start
        first_day = max(start, created_on)
        if first_day > end:
            return {'scheduled': 0, 'completed': 0}

        scheduled_dates = {
            first_day + timedelta(days=offset)
            for offset in range((end - first_day).days + 1)
            if self.is_scheduled_on(first_day + timedelta(days=offset))
        }
        completed = scheduled_dates.intersection(self.completed_dates_list)
        return {'scheduled': len(scheduled_dates), 'completed': len(completed)}

    def calendar_days(self, as_of=None, number_of_days=30):
        """US-17: classify consecutive days for the habit calendar.

        Completed days take precedence even if an older schedule has since
        changed. A scheduled day is only missed after it has ended; the current
        day remains available for completion.
        """
        as_of = as_of or date.today()
        completions = set(self.completed_dates_list)
        created_on = self.created_on
        first_day = as_of - timedelta(days=number_of_days - 1)
        days = []
        for offset in range(number_of_days):
            day = first_day + timedelta(days=offset)
            if day in completions:
                status = 'completed'
            elif (created_on and day < created_on) or not self.is_scheduled_on(day):
                status = 'not-scheduled'
            elif day < as_of:
                status = 'missed'
            else:
                status = 'scheduled'
            days.append({'date': day, 'status': status})
        return days


def valid_completion_dates(history):
    dates = []
    for value in _parse_completion_dates(history):
        try:
            dates.append(date.fromisoformat(value))
        except (TypeError, ValueError):
            continue
    return dates


def calculate_streak_status(completed_dates, today, grace_day=False, scheduled_days=None):
    """Use one grace day per Mon-Sun week, considering only scheduled days.

    Grace covers the earliest missed scheduled day in each week. Today is not
    missed until it has ended. Grace preserves a streak without increasing it.
    Future completions are ignored and history is never changed.
    """
    scheduled = set(scheduled_days or WEEKDAYS)
    done = {day for day in completed_dates
            if day <= today and WEEKDAYS[day.weekday()] in scheduled}
    if not done:
        return 0, []
    day = min(done)
    streak = 0
    used_weeks = set()
    grace_dates = []
    while day <= today:
        if WEEKDAYS[day.weekday()] in scheduled:
            if day in done:
                streak += 1
            elif day < today:
                week = tuple(day.isocalendar())[:2]
                if grace_day and week not in used_weeks:
                    used_weeks.add(week)
                    grace_dates.append(day)
                else:
                    streak = 0
        day += timedelta(days=1)
    return streak, grace_dates


def calculate_streak(completed_dates, today, grace_day=False, scheduled_days=None):
    """Count completed scheduled days in the current streak."""
    return calculate_streak_status(completed_dates, today, grace_day, scheduled_days)[0]


class HabitShare(db.Model):
    """US-37: a habit shared with a friend, who records their own completions."""
    __table_args__ = (db.UniqueConstraint('habit_id', 'user_id'),)

    id = db.Column(db.Integer, primary_key=True)
    habit_id = db.Column(db.Integer, db.ForeignKey('habit.id'), nullable=False)
    habit = db.relationship('Habit', back_populates='shares')
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    user = db.relationship('User')
    # The friend's completion days, stored like Habit.completed_dates (JSON list).
    completed_dates = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def completed_dates_list(self):
        return valid_completion_dates(self.completed_dates)

    def mark_complete(self, day):
        """Record a day once for this friend, retrying if another request changes it."""
        day_string = day.isoformat()
        while True:
            previous = db.session.execute(
                select(HabitShare.completed_dates).where(HabitShare.id == self.id)
            ).scalar_one()
            dates = _parse_completion_dates(previous)
            if day_string in dates:
                return False
            result = db.session.execute(
                update(HabitShare)
                .where(HabitShare.id == self.id, HabitShare.completed_dates == previous)
                .values(completed_dates=json.dumps([*dates, day_string]))
                .execution_options(synchronize_session=False)
            )
            if result.rowcount == 1:
                db.session.commit()
                db.session.expire(self, ['completed_dates'])
                return True
            db.session.rollback()


def shared_habit_participants(habit):
    """US-37: (user, completion dates) for the owner and every friend sharing ``habit``."""
    participants = []
    if habit.user is not None:
        participants.append((habit.user, habit.completed_dates_list))
    participants.extend((share.user, share.completed_dates_list) for share in habit.shares)
    return participants


def shared_habit_progress(habit, today, days=7):
    """US-37: each participant's progress over the last ``days`` days, plus how often
    everyone completed the habit on the same day. Only scheduled days count."""
    start = today - timedelta(days=days - 1)
    created_on = habit.created_on or start
    first_day = max(start, created_on)
    scheduled = [first_day + timedelta(days=offset)
                 for offset in range((today - first_day).days + 1)
                 if habit.is_scheduled_on(first_day + timedelta(days=offset))]

    def rate(count):
        return round(100 * count / len(scheduled)) if scheduled else 0

    people = []
    completed_sets = []
    for user, dates in shared_habit_participants(habit):
        done = set(dates)
        completed = [day for day in scheduled if day in done]
        completed_sets.append(done)
        people.append({
            "username": user.username,
            "role": "owner" if user.id == habit.user_id else "friend",
            "completed": len(completed),
            "completion_rate": rate(len(completed)),
            "current_streak": habit.streak_status(today, completed_dates=dates)[0],
            "completed_today": today in done,
        })
    together = [day for day in scheduled if all(day in done for done in completed_sets)]
    return {
        "habit_id": habit.id,
        "name": habit.name,
        "days": days,
        "start": first_day.isoformat(),
        "end": today.isoformat(),
        "scheduled_days": len(scheduled),
        "participants": people,
        "completed_together": len(together),
        "together_rate": rate(len(together)),
    }
