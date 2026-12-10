"""Перевірки ЛР8: сесії в пам'яті, вхід, CSRF, контроль доступу."""
import re
import shutil
import sqlite3
import time
from pathlib import Path

import pytest

import app as appmod
from app import app as flask_app

ROOT = Path(__file__).resolve().parent.parent
CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
GOOD = {'student_id': 1, 'course_id': 2, 'value': 77}


@pytest.fixture
def db_path(tmp_path):
    p = tmp_path / 'points.db'
    shutil.copy(ROOT / 'points.db', p)
    old = flask_app.config['DATABASE']
    flask_app.config.update(TESTING=True, DATABASE=str(p))
    appmod.sessions.clear()
    yield p
    flask_app.config['DATABASE'] = old


def count(p):
    with sqlite3.connect(p) as con:
        return con.execute('SELECT COUNT(*), SUM(value) FROM points').fetchone()


def sid_of(c):
    ck = c.get_cookie('session_id')
    return ck.value if ck else None


def login(c, username='teacher', password='Vchytel-2026'):
    token = CSRF_RE.search(c.get('/login').text).group(1)
    return c.post('/login', data={'csrf_token': token, 'username': username, 'password': password})


def token_of(c):
    return CSRF_RE.search(c.get('/grades/new').text).group(1)


@pytest.mark.parametrize('method,url', [('get', '/grades/new'), ('get', '/grades/1/edit'),
                                        ('get', '/grades/1/delete'), ('post', '/grades/new'),
                                        ('post', '/grades/1/edit'), ('post', '/grades/1/delete')])
def test_anonymous_redirected(db_path, method, url):
    before = count(db_path)
    with flask_app.test_client() as c:
        r = getattr(c, method)(url, data=GOOD if method == 'post' else None)
    assert r.status_code == 303 and r.headers['Location'] == '/login'
    assert count(db_path) == before


def test_get_logout_405(db_path):
    with flask_app.test_client() as c:
        assert c.get('/logout').status_code == 405


@pytest.mark.parametrize('username,password', [('nobody', 'x'), ('teacher', 'wrong'),
                                               ('teacher', ''), ('', ''),
                                               ("teacher' OR '1'='1", "' OR '1'='1")])
def test_login_rejected(db_path, username, password):
    with flask_app.test_client() as c:
        r = login(c, username, password)
        assert r.status_code == 401 and 'Неправильний логін або пароль' in r.text
        assert c.get('/grades/new').status_code == 303


def test_login_rotates_sid_and_cookie_attrs(db_path):
    with flask_app.test_client() as c:
        c.get('/login')
        anon = sid_of(c)
        r = login(c)
        assert r.status_code == 303
        cookie = r.headers['Set-Cookie']
        assert 'HttpOnly' in cookie and 'SameSite=Lax' in cookie and 'Path=/' in cookie
        new = sid_of(c)
        assert new != anon and 'teacher' not in cookie and 'scrypt' not in cookie
        assert c.get('/grades/new').status_code == 200
    other = flask_app.test_client()
    if True:
        other.set_cookie('session_id', anon)
        assert other.get('/grades/new').status_code == 303


def test_tampered_and_deleted_cookie(db_path):
    with flask_app.test_client() as c:
        login(c)
        sid = sid_of(c)
        c.set_cookie('session_id', sid[:-1] + ('A' if sid[-1] != 'A' else 'B'))
        assert c.get('/grades/new').status_code == 303
        c.delete_cookie('session_id')
        assert c.get('/grades/new').status_code == 303
        assert sid in appmod.sessions          # серверний запис залишився


def test_logout_invalidates_copy(db_path):
    with flask_app.test_client() as c:
        login(c)
        sid, tok = sid_of(c), token_of(c)
        r = c.post('/logout', data={'csrf_token': tok})
        assert r.status_code == 303 and sid not in appmod.sessions
    thief = flask_app.test_client()
    if True:
        thief.set_cookie('session_id', sid)
        assert thief.get('/grades/new').status_code == 303


def test_expiry(db_path, monkeypatch):
    monkeypatch.setattr(appmod, 'SESSION_TTL', 1)
    with flask_app.test_client() as c:
        login(c)
        assert c.get('/grades/new').status_code == 200
        time.sleep(1.2)
        assert c.get('/grades/new').status_code == 303


def test_restart_clears_sessions(db_path):
    with flask_app.test_client() as c:
        login(c)
        appmod.sessions.clear()                  # еквівалент перезапуску процесу
        assert c.get('/grades/new').status_code == 303


@pytest.mark.parametrize('token', [None, 'wrong', 'other', 'юнікод'])
def test_csrf_rejected(db_path, token):
    c, c2 = flask_app.test_client(), flask_app.test_client()
    if True:
        login(c)
        login(c2, 'editor', 'Redaktor-2026')
        data = dict(GOOD)
        if token == 'other':
            data['csrf_token'] = token_of(c2)
        elif token:
            data['csrf_token'] = token
        before = count(db_path)
        assert c.post('/grades/new', data=data).status_code == 403
        assert c.post('/grades/1/delete', data=data).status_code == 403
        assert count(db_path) == before
        assert c.post('/grades/new', data={**GOOD, 'csrf_token': token_of(c)}).status_code == 303


def test_login_without_csrf_403(db_path):
    with flask_app.test_client() as c:
        c.get('/login')
        r = c.post('/login', data={'username': 'teacher', 'password': 'Vchytel-2026'})
        assert r.status_code == 403


def test_two_independent_sessions(db_path):
    a, b = flask_app.test_client(), flask_app.test_client()
    if True:
        login(a)
        login(b, 'Олена', 'Olena-2026')
        assert sid_of(a) != sid_of(b)
        assert 'Користувач: teacher' in a.get('/').text
        assert 'Користувач: Олена' in b.get('/').text
        a.post('/logout', data={'csrf_token': token_of(a)})
        assert a.get('/grades/new').status_code == 303
        assert b.get('/grades/new').status_code == 200


def test_missing_grade_after_login(db_path):
    with flask_app.test_client() as c:
        login(c)
        assert c.get('/grades/999/edit').status_code == 404


def test_no_store(db_path):
    with flask_app.test_client() as c:
        assert c.get('/grades').headers['Cache-Control'] == 'no-store'


def test_hashes_salted():
    from werkzeug.security import check_password_hash, generate_password_hash
    h1, h2 = (generate_password_hash('same', method='scrypt') for _ in range(2))
    assert h1 != h2 and check_password_hash(h1, 'same') and check_password_hash(h2, 'same')
