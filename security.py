import os
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
from secrets import token_urlsafe
from tempfile import NamedTemporaryFile
from time import time

from flask import abort, g, has_request_context, request, session
from flask.sessions import SecureCookieSessionInterface
from sqlalchemy import delete, or_, select, text, update
from sqlalchemy.dialects.sqlite import insert

from extensions import db
from models import LoginAttempt, LoginSession, User

SESSION_IDLE_SECONDS = 30 * 60
SESSION_MAX_SECONDS = 12 * 60 * 60
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_ATTEMPTS_PER_ACCOUNT = 5
LOGIN_ATTEMPTS_PER_ADDRESS = 30


def load_secret_key(instance_path):
    configured = os.environ.get('SECRET_KEY')
    if configured:
        if len(configured) < 32:
            raise RuntimeError('SECRET_KEY must be at least 32 characters.')
        return configured

    key_path = Path(instance_path) / 'session.key'
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if not key_path.exists():
        # Publish the complete file atomically, even if multiple workers start together.
        with NamedTemporaryFile(dir=key_path.parent, mode='w', encoding='ascii') as candidate:
            candidate.write(token_urlsafe(48))
            candidate.flush()
            try:
                os.link(candidate.name, key_path)
            except FileExistsError:
                pass
    key = key_path.read_text(encoding='ascii').strip()
    if len(key) < 32:
        raise RuntimeError('The session key in the instance directory is incomplete.')
    return key


class SessionCookieInterface(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):
        return super().get_cookie_secure(app) or (has_request_context() and request.is_secure)


def csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = token_urlsafe(32)
    return session['csrf_token']


def validate_csrf():
    if request.method in {'GET', 'HEAD', 'OPTIONS'}:
        return
    expected = session.get('csrf_token')
    supplied = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token')
    if not expected or not supplied or not compare_digest(expected.encode(), supplied.encode()):
        abort(400, description='The form has expired. Reload the page and try again.')


def digest(value):
    return sha256(value.encode()).hexdigest()


def browser_session_key():
    token = session.get('login_token')
    return digest(token) if token else None


def start_authenticated_session(user):
    now = int(time())
    user_id = user.id
    token = token_urlsafe(32)
    previous_key = browser_session_key()
    with db.engine.begin() as connection:
        connection.execute(delete(LoginSession).where(or_(
            LoginSession.token_hash == previous_key,
            LoginSession.last_seen_at <= now - SESSION_IDLE_SECONDS,
            LoginSession.created_at <= now - SESSION_MAX_SECONDS,
        )))
        connection.execute(insert(LoginSession).values(
            token_hash=digest(token), user_id=user_id, created_at=now, last_seen_at=now,
        ))
    session.clear()
    session['login_token'] = token


def end_authenticated_session():
    key = browser_session_key()
    if key is not None:
        with db.engine.begin() as connection:
            connection.execute(delete(LoginSession).where(LoginSession.token_hash == key))
    session.clear()


def load_authenticated_user(touch=True):
    g.current_user = None
    g.login_session_version = None
    key = browser_session_key()
    if key is None:
        return

    now = int(time())
    active_session = (
        LoginSession.token_hash == key,
        LoginSession.last_seen_at > now - SESSION_IDLE_SECONDS,
        LoginSession.created_at > now - SESSION_MAX_SECONDS,
    )
    row = db.session.execute(
        select(User, LoginSession.last_seen_at)
        .join(LoginSession, LoginSession.user_id == User.id)
        .where(*active_session)
    ).one_or_none()
    if row is None:
        session.clear()
        return

    user, last_seen_at = row
    if touch and last_seen_at < now:
        with db.engine.begin() as connection:
            result = connection.execute(
                update(LoginSession).where(*active_session, LoginSession.last_seen_at < now)
                .values(last_seen_at=now)
            )
        # Another request may already have updated this session or logged out.
        if not result.rowcount and not db.session.scalar(
            select(LoginSession.token_hash).where(*active_session)
        ):
            session.clear()
            return
    g.current_user = user
    g.login_session_version = digest(f'page:{key}')


def reserve_login_attempt(username):
    """Reserve an attempt atomically across workers. Return seconds to wait if limited."""
    now = int(time())
    address = request.remote_addr or ''
    limits = {
        digest(f'address:{address}'): LOGIN_ATTEMPTS_PER_ADDRESS,
        digest(f'account:{address}:{username.lower()}'): LOGIN_ATTEMPTS_PER_ACCOUNT,
    }
    attempts = LoginAttempt.__table__
    with db.engine.begin() as connection:
        connection.execute(text('BEGIN IMMEDIATE'))
        connection.execute(delete(attempts).where(attempts.c.expires_at <= now))
        existing = connection.execute(select(attempts).where(attempts.c.bucket.in_(limits)))
        retry_after = max(
            (row.expires_at - now for row in existing if row.count >= limits[row.bucket]),
            default=0,
        )
        if retry_after:
            return retry_after
        connection.execute(
            insert(attempts).on_conflict_do_update(
                index_elements=[attempts.c.bucket],
                set_={'count': attempts.c.count + 1},
            ),
            [{'bucket': bucket, 'count': 1, 'expires_at': now + LOGIN_WINDOW_SECONDS}
             for bucket in limits],
        )
    return 0
