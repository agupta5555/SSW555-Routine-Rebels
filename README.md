# Routine Rebels

[![CI](https://github.com/agupta5555/SSW555-Routine-Rebels/actions/workflows/ci.yml/badge.svg)](https://github.com/agupta5555/SSW555-Routine-Rebels/actions/workflows/ci.yml)

Routine Rebels is a daily routine tracker that helps people record habits,
monitor their progress, and build consistent routines.

## Team

- Aryan Gupta
- Nikunj Patel
- Neil Motiani
- Aarnav Hariramani
- Ayush Kakkar

## Log in (US-28)

Choose **Log in** to sign in with an existing username and password. Valid
credentials start a session and return you to the habit tracker dashboard;
invalid credentials show a single generic error without revealing whether the
username exists. Username matching is case-insensitive, matching account
creation (US-27).

Creating an account signs you in automatically. The habit tracker requires
sign-in and shows your own habits and categories. Existing guest habits stay
in the database without an owner. Categories used by existing account-owned
habits are copied into the respective accounts during the database upgrade.

Regression tests: `uv run pytest tests/test_us28_log_in.py`.

## Profile privacy (US-34)

Signed-in users can choose a **Private** or **Public** profile under
`/settings/privacy`. Profiles always identify the account owner, but habit and
completion totals are shown to other visitors only when the owner chooses
Public. Owners can always review their own progress. New habits created while
signed in are associated with that account for the profile summary.

Regression tests: `uv run pytest tests/test_us34_control_profile_privacy.py`.

## Log out (US-29)

When signed in, choose **Log out** in the desktop or mobile navigation. The
app revokes the current browser session and returns to the login screen.
Sessions expire after 30 minutes of inactivity or 12 hours from sign-in.

Regression tests: `uv run pytest tests/test_us29_log_out.py`.

## Light and dark themes (US-40)

Signed-in users can choose **Light** or **Dark** under `/settings/theme`. The
selection is stored with the account and rendered on the server across the
entire application, so the saved theme returns on the next login without a
light-to-dark flash. Signed-out visitors use the light theme.

Regression tests: `uv run pytest tests/test_us40_change_application_theme.py`.

### Theme screenshots

| Light | Dark |
| --- | --- |
| ![Routine Rebels light theme](docs/screenshots/us40-light-theme.png) | ![Routine Rebels dark theme](docs/screenshots/us40-dark-theme.png) |

## Record a habit completion (US-08)

On the Habit Tracker, choose **Mark complete** for a habit due today. The
completion is saved for the server's current date and the card shows
**Completed today** after reloading. Existing completion history is preserved.
Habits with selected weekdays can only be completed on those days; habits
without a weekday schedule are available every day. Frequency continues to
define the progress/streak period independently of the weekday schedule.

## History after habit edits

Changing a habit's name, frequency, scheduled weekdays, category, or reminder
keeps the same habit and all its recorded completion dates. Previous check-ins
remain visible in recent history and through
`/habit-tracker/habits/<habit_id>/history`, including date-range queries.
Dates outside a newly selected schedule remain in history. Streak calculations
use the current schedule, so changing weekdays can change the displayed streak;
the app does not store earlier versions of schedules. New check-ins use the
current schedule and retain existing completions.

Regression tests: `uv run pytest tests/test_preserve_habit_history.py`.

## Change a habit's schedule (US-21)

Choose new scheduled days for an existing habit and save them to update which
weekdays it is due on going forward. Future check-ins and the dashboard's
"due today" view follow the new schedule immediately. The current streak is
recalculated against the new schedule, and completions recorded outside of it
remain in history.

Regression tests: `uv run pytest tests/test_us21_change_habit_schedule.py`.

## Delete a habit

Choose **Delete habit** on a habit card, then **Delete permanently** on the
confirmation page. **Cancel** returns to the tracker without changing the habit.
Deletion permanently removes the habit, its completion history, and its active
or paused reminder. Other habits and shared categories remain unchanged.

Regression tests: `uv run pytest tests/test_delete_habit.py`.

## Local development

```bash
uv sync --extra dev
uv run flask --app app run
```

Local runs create a private signing key in `instance/session.key`. In an HTTPS
deployment, set `SECRET_KEY` to a randomly generated secret of at least 32
characters and use the same value across workers. Set `SESSION_COOKIE_SECURE=1`
if TLS terminates at a reverse proxy and Flask receives an HTTP request.

Login allows up to five attempts per username and source address and up to
30 total attempts per address in a 15-minute window. In a proxied deployment,
configure the server to pass the client address from trusted proxies only.

Run the same checks used by CI:

```bash
uv run ruff check .
uv run pytest -v
```

## Daily completions

Use **Mark complete** beside a habit to record today's completion. The button
shows **Completed today** afterward. Repeated submissions record the date only
once; simultaneous submissions preserve existing history. Completion dates use
the server's local calendar day and are stored as a JSON list in `completed_dates`.

US-09 regression tests: `uv run pytest tests/test_us09_duplicate_completions.py`.

## Today's habits (US-12)

Choose **Today** on the Habit Tracker (`/habit-tracker?view=today`) to see
habits scheduled for the server's current weekday. Habits without a weekday
schedule remain available every day. Frequency defines the progress/streak
period independently of the weekday schedule. The view recalculates on each
request, including after schedule changes or day rollover. **All habits**
returns to the full list for managing schedules; the default view stays the
full list.

## Remove a friend

Open a friend's profile and choose **Remove friend**. The relationship disappears
from both users' friends lists, and friends-only profile progress is no longer
visible to the removed friend. Habit shares between the two users are removed in
both directions, including completion records attached to those shares; owned
habits and their completion history remain intact. Public profiles remain public.

`POST /friends/<user_id>/remove` requires login and an accepted friendship.
It returns JSON by default; the profile form redirects back to the profile.
Unrelated friendships and habit shares are preserved.

Regression tests: `uv run pytest tests/test_remove_friend.py`.

## Friends leaderboard

While logged in, choose **Leaderboard** in the desktop or mobile navigation, or
open `/leaderboard`. You and accepted friends whose profile visibility is
`friends` or `public` are included; private friends and non-friends are excluded.

Choose **Completion rate** (default) or **Completed check-ins**, and the last
**7 days** (default) or **30 days**, including today. The leaderboard aggregates
scheduled check-ins across each user's owned habits using the same calculation
as the weekly summary. Each habit counts only from its creation date; duplicate,
future, out-of-window, and unscheduled completions do not count. The saved current
schedule applies to the entire window. Weekly and monthly habits follow that
same scheduled-day calculation. Joined habit shares are not included.

Completion rate is total completed scheduled check-ins divided by total scheduled
check-ins. No scheduled check-ins yields a ranking score of zero and an explicit
empty-data label. Exact scores determine ranks, while percentages display one
decimal place. Equal scores share competition ranks (1, 1, 3), with alphabetical
username order within ties. Privacy changes and friend removal take effect on
the next page load. Query parameters are `metric=completion_rate|completed` and
`days=7|30`; unsupported values return 400.

Regression tests: `uv run pytest tests/test_leaderboard.py`.
