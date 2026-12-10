"""Перевірки ЛР7: екранування та CSP у підсумковій версії."""
import shutil
from pathlib import Path

import pytest

from app import app as flask_app

ROOT = Path(__file__).resolve().parent.parent
PAYLOAD = "<script>alert('Марія');</script>"


@pytest.fixture
def client(tmp_path):
    db = tmp_path / 'xss.db'
    shutil.copy(ROOT / 'points_xss.db', db)
    old = flask_app.config['DATABASE']
    flask_app.config.update(TESTING=True, DATABASE=str(db))
    with flask_app.test_client() as c:
        yield c
    flask_app.config['DATABASE'] = old


def test_reflected_escaped(client):
    r = client.get('/hello2', query_string={'name': PAYLOAD})
    assert '<script>alert' not in r.text
    assert '&lt;script&gt;alert(&#39;Марія&#39;);&lt;/script&gt;' in r.text


def test_stored_escaped(client):
    r = client.get('/students')
    assert "<script>alert('XSS')</script>" not in r.text
    assert '&lt;script&gt;alert(&#39;XSS&#39;)&lt;/script&gt;' in r.text


@pytest.mark.parametrize('url', ['/', '/hello2', '/students', '/grades', '/form', '/dom-check'])
def test_csp_header(client, url):
    assert client.get(url).headers['Content-Security-Policy'] == "script-src 'self'"


def test_tojson_safe(client):
    r = client.get('/dom-check', query_string={'name': '</script><script>alert(1)</script>'})
    data = r.text.split('id="name-data" type="application/json">')[1].split('</script>')[0]
    assert '<' not in data and '\\u003c/script\\u003e' in data


def test_no_safe_filter_in_templates():
    for t in (ROOT / 'templates').glob('*.html'):
        assert '|safe' not in t.read_text(encoding='utf-8'), t.name
