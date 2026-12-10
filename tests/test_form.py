"""Автоматичні перевірки форми (ЛР5): python -m pytest -q"""
import pytest

from app import app as flask_app

GOOD = {'name': 'Марія', 'email': 'maria@example.com', 'quantity': '2', 'topic': 'Вебформи'}


@pytest.fixture
def client(tmp_path):
    flask_app.config.update(TESTING=True, SUBMISSIONS=tmp_path / 'subs')
    with flask_app.test_client() as c:
        yield c
    flask_app.config.pop('SUBMISSIONS')


def files(tmp_path):
    d = tmp_path / 'subs'
    return sorted(d.iterdir()) if d.exists() else []


def test_get_empty_form(client):
    r = client.get('/form')
    assert r.status_code == 200 and 'value=""' in r.text


def test_valid_post_redirects_303_and_saves(client, tmp_path):
    r = client.post('/form', data=GOOD)
    assert r.status_code == 303 and r.headers['Location'].startswith('/result?')
    [f] = files(tmp_path)
    assert f.read_text(encoding='utf-8').splitlines()[0] == 'Ім’я: Марія'


@pytest.mark.parametrize('field,value', [
    ('name', ''), ('name', '   '), ('email', 'wrong'), ('email', 'a@b'),
    ('quantity', '0'), ('quantity', '101'), ('quantity', '-1'), ('quantity', '1.5'),
    ('quantity', 'abc'), ('quantity', '0001'), ('topic', 'x' * 201), ('topic', 'a\nb'),
])
def test_invalid_values_422_no_file(client, tmp_path, field, value):
    r = client.post('/form', data={**GOOD, field: value})
    assert r.status_code == 422
    assert files(tmp_path) == []


@pytest.mark.parametrize('q', ['1', '100'])
def test_quantity_bounds_ok(client, q):
    assert client.post('/form', data={**GOOD, 'quantity': q}).status_code == 303


def test_missing_field(client):
    data = dict(GOOD); del data['topic']
    assert client.post('/form', data=data).status_code == 422


def test_values_preserved_and_escaped(client):
    r = client.post('/form', data={**GOOD, 'name': '<b>Марія</b>', 'email': 'bad'})
    assert r.status_code == 422
    assert '&lt;b&gt;Марія&lt;/b&gt;' in r.text and '<b>Марія</b>' not in r.text


def test_two_posts_two_files(client, tmp_path):
    client.post('/form', data=GOOD); client.post('/form', data=GOOD)
    assert len(files(tmp_path)) == 2


def test_storage_failure_500(client, tmp_path):
    blocker = tmp_path / 'plain.txt'; blocker.write_text('x')
    flask_app.config['SUBMISSIONS'] = blocker / 'subs'
    r = client.post('/form', data=GOOD)
    assert r.status_code == 500 and 'Location' not in r.headers
    assert 'value="Марія"' in r.text
