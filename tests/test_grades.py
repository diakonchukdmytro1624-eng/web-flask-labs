"""Перевірки ЛР6 на копії points.db: python -m pytest -q"""
import shutil
import sqlite3
from pathlib import Path

import pytest

from app import app as flask_app

ORIG = Path(__file__).resolve().parent.parent / 'points.db'


@pytest.fixture
def db_path(tmp_path):
    p = tmp_path / 'points.db'
    shutil.copy(ORIG, p)
    return p


import re

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


class AuthClient:
    """test_client з виконаним входом; POST автоматично отримує CSRF-токен."""

    def __init__(self, c):
        self.c = c
        token = CSRF_RE.search(c.get('/login').text).group(1)
        r = c.post('/login', data={'csrf_token': token, 'username': 'teacher',
                                   'password': 'Vchytel-2026'})
        assert r.status_code == 303
        self.token = CSRF_RE.search(c.get('/grades/new').text).group(1)

    def get(self, *a, **kw):
        return self.c.get(*a, **kw)

    def post(self, url, data=None, **kw):
        return self.c.post(url, data={**(data or {}), 'csrf_token': self.token}, **kw)


@pytest.fixture
def client(db_path):
    old = flask_app.config['DATABASE']
    flask_app.config.update(TESTING=True, DATABASE=str(db_path))
    with flask_app.test_client() as c:
        yield AuthClient(c)
    flask_app.config['DATABASE'] = old


def q(db_path, sql, *args):
    with sqlite3.connect(db_path) as con:
        return con.execute(sql, args).fetchall()


@pytest.mark.parametrize('url', ['/grades', '/students', '/students/1/grades', '/subjects',
                                 '/subjects/1/rating', '/stats/average',
                                 '/stats/ects/subjects', '/stats/ects/students'])
def test_pages_ok(client, url):
    assert client.get(url).status_code == 200


@pytest.mark.parametrize('url', ['/students/999/grades', '/subjects/999/rating',
                                 '/grades/999/edit', '/grades/999/delete'])
def test_not_found(client, url):
    assert client.get(url).status_code == 404


def test_create_prg(client, db_path):
    before = q(db_path, 'SELECT COUNT(*) FROM points')[0][0]
    r = client.post('/grades/new', data={'student_id': 1, 'course_id': 2, 'value': 100})
    assert r.status_code == 303 and r.headers['Location'] == '/students/1/grades'
    assert q(db_path, 'SELECT COUNT(*) FROM points')[0][0] == before + 1


@pytest.mark.parametrize('data', [
    {'student_id': 1, 'course_id': 2, 'value': ''},
    {'student_id': 1, 'course_id': 2, 'value': 'abc'},
    {'student_id': 1, 'course_id': 2, 'value': '-1'},
    {'student_id': 1, 'course_id': 2, 'value': '101'},
    {'student_id': 1, 'course_id': 2, 'value': '1.5'},
    {'student_id': 999, 'course_id': 2, 'value': '50'},
    {'student_id': 1, 'course_id': 999, 'value': '50'},
    {'student_id': '1 OR 1=1', 'course_id': 2, 'value': '50'},
])
def test_create_invalid(client, db_path, data):
    before = q(db_path, 'SELECT COUNT(*) FROM points')[0][0]
    assert client.post('/grades/new', data=data).status_code == 400
    assert q(db_path, 'SELECT COUNT(*) FROM points')[0][0] == before


@pytest.mark.parametrize('value', ['0', '100'])
def test_bounds_accepted(client, value):
    assert client.post('/grades/new', data={'student_id': 2, 'course_id': 3,
                                            'value': value}).status_code == 303


def test_edit_all_fields(client, db_path):
    r = client.post('/grades/1/edit', data={'student_id': 4, 'course_id': 7, 'value': 61})
    assert r.status_code == 303
    assert q(db_path, 'SELECT id_course, id_student, value FROM points WHERE id=1') == [(7, 4, 61)]
    assert q(db_path, 'SELECT COUNT(*) FROM points')[0][0] == 31


def test_delete_confirm_and_cancel(client, db_path):
    assert client.get('/grades/2/delete').status_code == 200
    assert q(db_path, 'SELECT COUNT(*) FROM points WHERE id=2')[0][0] == 1
    r = client.post('/grades/2/delete')
    assert r.status_code == 303
    assert q(db_path, 'SELECT COUNT(*) FROM points WHERE id=2')[0][0] == 0


def test_student_without_grades(client, db_path):
    q(db_path, "INSERT INTO student(name) VALUES ('Тестовий Студент')")
    sid = q(db_path, "SELECT id FROM student WHERE name='Тестовий Студент'")[0][0]
    assert 'ще немає оцінок' in client.get(f'/students/{sid}/grades').text


def test_subject_without_grades_no_fake_zero(client, db_path):
    q(db_path, "INSERT INTO course(title, semester) VALUES ('Порожня дисципліна', 8)")
    text = client.get('/stats/average').text
    i = text.index('Порожня дисципліна')
    assert 'Оцінок немає' in text[i:i + 200]


@pytest.mark.parametrize('score,cat', [(34, 'F'), (35, 'FX'), (59, 'FX'), (60, 'E'),
                                       (63, 'E'), (64, 'D'), (74, 'D'), (75, 'C'),
                                       (81, 'C'), (82, 'B'), (89, 'B'), (90, 'A'),
                                       (0, 'F'), (100, 'A')])
def test_ects_boundaries(client, db_path, score, cat):
    q(db_path, "INSERT INTO course(title, semester) VALUES ('Межі ECTS', 9)")
    cid = q(db_path, "SELECT id FROM course WHERE title='Межі ECTS'")[0][0]
    q(db_path, 'INSERT INTO points(id_course, id_student, value) VALUES (?, 1, ?)', cid, score)
    from app import ECTS_ORDER, pivot  # noqa: F401
    with flask_app.app_context():
        from app import get_db, ECTS_CASE
        got = get_db().execute(f'SELECT {ECTS_CASE} FROM points AS p WHERE id_course = ?',
                               (cid,)).fetchone()[0]
    assert got == cat


def test_ects_totals_match(client, db_path):
    from app import ECTS_CASE
    with flask_app.app_context():
        from app import get_db
        rows = get_db().execute(f'SELECT {ECTS_CASE} AS e FROM points AS p').fetchall()
    assert len(rows) == q(db_path, 'SELECT COUNT(*) FROM points')[0][0]


def test_missing_db_not_created(client, tmp_path):
    missing = tmp_path / 'nope.db'
    flask_app.config['DATABASE'] = str(missing)
    flask_app.config['PROPAGATE_EXCEPTIONS'] = False
    assert client.get('/grades').status_code == 500
    assert not missing.exists()
    flask_app.config['PROPAGATE_EXCEPTIONS'] = None
