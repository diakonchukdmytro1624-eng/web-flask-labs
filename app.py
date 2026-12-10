"""Flask-застосунок для лабораторних робіт з веб-програмування."""
import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from threading import RLock
from time import time
from uuid import uuid4

import click
from flask import Flask, abort, g, redirect, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
# ЛР10: секрет передається через середовище (у compose — з .env); у коді не зберігається
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY')
if os.environ.get('BEHIND_PROXY') == '1':
    # довіряємо одному проксі (Nginx) для X-Forwarded-For і X-Forwarded-Proto
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024   # обмеження тіла запиту (413)
if os.environ.get('SUBMISSIONS_DIR'):           # для перевірки збою запису
    app.config['SUBMISSIONS'] = os.environ['SUBMISSIONS_DIR']


@app.route("/")
def index():
    return render_template("index.html")


@app.get("/health")
def health():
    # перевірка готовності для healthcheck: без входу й перенаправлень
    return {"status": "ok"}, 200


@app.get("/whoami")
def whoami():
    # навчальна сторінка: що бачить застосунок за проксі (для перевірки ProxyFix)
    return {"remote_addr": request.remote_addr, "scheme": request.scheme,
            "host": request.host, "url_root": request.url_root}, 200


@app.route("/info")
def info():
    # кортеж: (тіло, статус, заголовки)
    return "Це інформаційний маршрут Flask.", 200, {
        "Content-Type": "text/plain; charset=utf-8"
    }


@app.route("/hello/<name>")
def hello(name):
    return render_template("hello.html.j2", name=name)


# ---------------------------------------------------------------- ЛР7: XSS
@app.get("/hello2")
def hello2():
    name = request.args.get("name", "Гість")
    # шаблон .html: Flask вмикає autoescaping автоматично
    return render_template("hello2.html", name=name)


@app.get("/dom-check")
def dom_check():
    """Клієнтське відображення: textContent замість innerHTML; дані через tojson."""
    name = request.args.get("name", "Марія & \"Олег\" </script>")
    return render_template("dom_check.html", name=name)


@app.after_request
def apply_csp(response):
    # дозволено лише зовнішні скрипти з того самого origin; inline-код блокується
    response.headers["Content-Security-Policy"] = "script-src 'self'"
    return response


# ---------------------------------------------------------------- ЛР5: форма
LABELS = {
    'name': 'Ім’я',
    'email': 'Електронна адреса',
    'quantity': 'Кількість учасників',
    'topic': 'Тема участі',
}
LIMITS = {'name': 80, 'email': 254, 'quantity': 3, 'topic': 200}
EMAIL_RE = re.compile(r'[^\s@]+@[^\s@]+\.[^\s@]+')


def validate(values):
    """Повертає словник {поле: повідомлення}; порожній — дані коректні."""
    errors = {}
    for field in LABELS:
        value = values[field]
        if not value:
            errors[field] = 'Поле є обов’язковим.'
        elif len(value) > LIMITS[field]:
            errors[field] = f'Дозволено не більше {LIMITS[field]} символів.'
        elif any(char in value for char in '\r\n'):
            errors[field] = 'Введіть значення одним рядком.'
    if 'email' not in errors and EMAIL_RE.fullmatch(values['email']) is None:
        errors['email'] = 'Перевірте формат електронної адреси.'
    if 'quantity' not in errors:
        number = values['quantity']
        if re.fullmatch(r'[0-9]+', number) is None:
            errors['quantity'] = 'Використовуйте лише цифри від 0 до 9.'
        elif not 1 <= int(number) <= 100:
            errors['quantity'] = 'Допустимий діапазон: від 1 до 100.'
    return errors


def submissions_dir():
    return Path(app.config.get('SUBMISSIONS', Path(app.instance_path) / 'submissions'))


def save_submission(values):
    folder = submissions_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y-%m-%d_%H-%M-%S_%f')
    filename = f'submission_{stamp}_{uuid4().hex}.txt'
    # режим 'x' — створити новий файл, ніколи не перезаписувати наявний
    with (folder / filename).open('x', encoding='utf-8') as output:
        for field, label in LABELS.items():
            output.write(f'{label}: {values[field]}\n')
    return filename


@app.route('/form', methods=['GET', 'POST'])
def form():
    values = {field: '' for field in LABELS}
    errors = {}
    if request.method == 'POST':
        values = {field: request.form.get(field, '').strip() for field in LABELS}
        errors = validate(values)
        if not errors:
            try:
                filename = save_submission(values)
            except OSError:
                app.logger.exception('Не вдалося зберегти відправлення')
                errors['_storage'] = 'Не вдалося зберегти дані. Спробуйте пізніше.'
                return render_template('form.html', values=values,
                                       errors=errors, labels=LABELS), 500
            # PRG: 303 See Other -> GET /result
            return redirect(url_for('result', filename=filename, **values), code=303)
    status = 422 if errors else 200
    return render_template('form.html', values=values, errors=errors,
                           labels=LABELS), status


@app.get('/result')
def result():
    values = {field: request.args.get(field, '') for field in LABELS}
    filename = request.args.get('filename', '')
    return render_template('result.html', values=values, filename=filename,
                           labels=LABELS)


# ------------------------------------------------------- ЛР6: SQLite (points.db)
# Схема наданої БД:
#   student(id, name)            course(id, title, semester)
#   points(id, id_course -> course.id, id_student -> student.id, value)
# ЛР9: каталог даних задається DATA_DIR (у контейнері — змонтований том).
# Без DATA_DIR локально використовується points.db поруч із кодом.
DATA_DIR = os.getenv('DATA_DIR')
if DATA_DIR:
    storage_dir = Path(DATA_DIR).resolve()
    storage_dir.mkdir(parents=True, exist_ok=True)
    app.config['DATABASE'] = str(storage_dir / 'app.sqlite3')
    app.config.setdefault('SUBMISSIONS', str(storage_dir / 'submissions'))
else:
    app.config['DATABASE'] = str(Path(app.root_path) / 'points.db')
if os.getenv('DATABASE'):                         # явний шлях має пріоритет
    app.config['DATABASE'] = os.environ['DATABASE']


def get_db():
    if 'db' not in g:
        path = Path(app.config['DATABASE']).resolve()
        options = {'isolation_level': 'DEFERRED'}
        if hasattr(sqlite3, 'LEGACY_TRANSACTION_CONTROL'):
            options['autocommit'] = sqlite3.LEGACY_TRANSACTION_CONTROL
        # mode=rw: лише наявний файл, помилка шляху не створить порожню БД
        db = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, **options)
        try:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys = ON')
        except Exception:
            db.close()
            raise
        g.db = db
    return g.db


@app.cli.command('init-db')
def init_db():
    """Недеструктивна ініціалізація: створює відсутні таблиці й додає
    навчальні дані лише тоді, коли таблиця student порожня."""
    path = Path(app.config['DATABASE'])
    db = sqlite3.connect(path)
    try:
        root = Path(app.root_path) / 'db'
        with db:
            db.executescript((root / 'schema.sql').read_text(encoding='utf-8'))
            if db.execute('SELECT COUNT(*) FROM student').fetchone()[0] == 0:
                db.executescript((root / 'seed.sql').read_text(encoding='utf-8'))
                click.echo('Схему створено, навчальні дані додано.')
            else:
                click.echo('Таблиці вже містять дані — нічого не змінено.')
        counts = {t: db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
                  for t in ('student', 'course', 'points', 'users')}
        click.echo(f'{path}: {counts}')
    finally:
        db.close()


@app.teardown_appcontext
def close_db(error=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()


ECTS_ORDER = ['A', 'B', 'C', 'D', 'E', 'FX', 'F', 'INVALID']
ECTS_CASE = """
    CASE
        WHEN p.value IS NULL OR typeof(p.value) <> 'integer'
             OR p.value < 0 OR p.value > 100 THEN 'INVALID'
        WHEN p.value >= 90 THEN 'A'
        WHEN p.value >= 82 THEN 'B'
        WHEN p.value >= 75 THEN 'C'
        WHEN p.value >= 64 THEN 'D'
        WHEN p.value >= 60 THEN 'E'
        WHEN p.value >= 35 THEN 'FX'
        ELSE 'F'
    END"""
ECTS_SORT = """CASE c.ects WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3
    WHEN 'D' THEN 4 WHEN 'E' THEN 5 WHEN 'FX' THEN 6 WHEN 'F' THEN 7 ELSE 8 END"""

GRADES_SQL = """
    SELECT p.id, s.id AS student_id, s.name AS student_name,
           c.id AS course_id, c.title AS course_title, c.semester, p.value
    FROM points AS p
    JOIN student AS s ON s.id = p.id_student
    JOIN course AS c ON c.id = p.id_course
"""


@app.get('/grades')
def grades_list():
    rows = get_db().execute(
        GRADES_SQL + ' ORDER BY s.name, s.id, c.semester, c.title, p.id'
    ).fetchall()
    return render_template('grades.html', grades=rows)


@app.get('/students')
def students_list():
    rows = get_db().execute(
        'SELECT id, name FROM student ORDER BY name, id').fetchall()
    return render_template('students.html', students=rows)


@app.get('/students/<int:student_id>/grades')
def student_grades(student_id):
    db = get_db()
    student = db.execute('SELECT id, name FROM student WHERE id = ?',
                         (student_id,)).fetchone()
    if student is None:
        abort(404)
    rows = db.execute(GRADES_SQL + """
        WHERE p.id_student = ?
        ORDER BY c.semester, c.title, p.id""", (student_id,)).fetchall()
    return render_template('student_grades.html', student=student, grades=rows)


@app.get('/subjects')
def subjects_list():
    rows = get_db().execute(
        'SELECT id, title, semester FROM course ORDER BY semester, title, id'
    ).fetchall()
    return render_template('subjects.html', subjects=rows)


@app.get('/subjects/<int:subject_id>/rating')
def subject_rating(subject_id):
    db = get_db()
    subject = db.execute('SELECT id, title, semester FROM course WHERE id = ?',
                         (subject_id,)).fetchone()
    if subject is None:
        abort(404)
    rows = db.execute("""
        SELECT p.id, s.id AS student_id, s.name AS student_name, p.value
        FROM points AS p
        JOIN student AS s ON s.id = p.id_student
        WHERE p.id_course = ?
        ORDER BY p.value DESC, s.name, s.id, p.id""", (subject_id,)).fetchall()
    return render_template('subject_rating.html', subject=subject, grades=rows)


@app.get('/stats/average')
def stats_average():
    rows = get_db().execute("""
        SELECT c.id, c.title, c.semester,
               ROUND(AVG(p.value), 2) AS average_score,
               COUNT(p.id) AS grade_count
        FROM course AS c
        LEFT JOIN points AS p ON p.id_course = c.id
        GROUP BY c.id, c.title, c.semester
        ORDER BY c.semester, c.title, c.id""").fetchall()
    return render_template('stats_average.html', rows=rows)


def pivot(rows, key_fields):
    """Згортає рядки (ключ..., ects, grade_count) у таблицю з усіма категоріями."""
    table = {}
    for row in rows:
        key = tuple(row[f] for f in key_fields)
        entry = table.setdefault(key, {'key': dict(zip(key_fields, key)),
                                       'counts': dict.fromkeys(ECTS_ORDER, 0)})
        entry['counts'][row['ects']] = row['grade_count']
    result = list(table.values())
    for entry in result:
        entry['total'] = sum(entry['counts'].values())
    return result


@app.get('/stats/ects/subjects')
def stats_ects_subjects():
    rows = get_db().execute(f"""
        WITH classified AS (
            SELECT p.id_course, p.id_student, {ECTS_CASE} AS ects FROM points AS p
        )
        SELECT d.id, d.title, d.semester, c.ects, COUNT(*) AS grade_count
        FROM classified AS c
        JOIN course AS d ON d.id = c.id_course
        GROUP BY d.id, d.title, d.semester, c.ects
        ORDER BY d.semester, d.title, d.id, {ECTS_SORT}""").fetchall()
    return render_template('stats_ects.html', mode='subjects',
                           table=pivot(rows, ('id', 'title', 'semester')),
                           categories=ECTS_ORDER)


@app.get('/stats/ects/students')
def stats_ects_students():
    rows = get_db().execute(f"""
        WITH classified AS (
            SELECT p.id_student, d.semester, {ECTS_CASE} AS ects
            FROM points AS p JOIN course AS d ON d.id = p.id_course
        )
        SELECT s.id, s.name, c.semester, c.ects, COUNT(*) AS grade_count
        FROM classified AS c
        JOIN student AS s ON s.id = c.id_student
        GROUP BY s.id, s.name, c.semester, c.ects
        ORDER BY s.name, s.id, c.semester, {ECTS_SORT}""").fetchall()
    return render_template('stats_ects.html', mode='students',
                           table=pivot(rows, ('id', 'name', 'semester')),
                           categories=ECTS_ORDER)


# ------------------------------------------- ЛР8: сесії в пам'яті, вхід, CSRF
COOKIE_NAME = "session_id"
SESSION_TTL = int(os.environ.get("SESSION_TTL", 30 * 60))   # абсолютний тайм-аут, с
sessions = {}            # sid -> {"user_id", "csrf_token", "expires_at"}
sessions_lock = RLock()
# Лише для локального навчального HTTP; для HTTPS задайте SESSION_COOKIE_SECURE=1.
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE") == "1"


def create_session(user_id=None):
    sid = secrets.token_urlsafe(32)
    state = {
        "user_id": user_id,
        "csrf_token": secrets.token_urlsafe(32),
        "expires_at": time() + SESSION_TTL,
    }
    with sessions_lock:
        sessions[sid] = state
    return sid, state.copy()


def remove_session(sid):
    with sessions_lock:
        sessions.pop(sid, None)


def set_session_cookie(response, sid):
    response.set_cookie(
        COOKIE_NAME, sid, max_age=SESSION_TTL, httponly=True,
        secure=app.config["SESSION_COOKIE_SECURE"], samesite="Lax", path="/",
    )


@app.before_request
def load_current_user():
    g.sid = request.cookies.get(COOKIE_NAME)
    g.auth_session = None
    g.user = None
    now = time()
    with sessions_lock:
        expired = [sid for sid, state in sessions.items() if state["expires_at"] <= now]
        for sid in expired:
            sessions.pop(sid, None)
        state = sessions.get(g.sid)
        if state is not None:
            g.auth_session = state.copy()
    if g.auth_session and g.auth_session["user_id"] is not None:
        g.user = get_db().execute(
            "SELECT id, username FROM users WHERE id = ?",
            (g.auth_session["user_id"],),
        ).fetchone()
        if g.user is None:
            remove_session(g.sid)
            g.auth_session = None


@app.context_processor
def session_template_data():
    return {"csrf_token": (g.auth_session["csrf_token"] if g.get("auth_session") else "")}


@app.after_request
def prevent_sensitive_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def require_csrf():
    token = request.form.get("csrf_token", "")
    if (not g.auth_session or not token or not token.isascii()
            or not secrets.compare_digest(token, g.auth_session["csrf_token"])):
        abort(403)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login"), code=303)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            require_csrf()
        return view(*args, **kwargs)
    return wrapped


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        new_sid = None
        if g.auth_session is None:
            new_sid, g.auth_session = create_session()     # анонімна сесія для CSRF
        response = app.make_response(render_template("login.html", error=None))
        if new_sid:
            set_session_cookie(response, new_sid)
        return response
    require_csrf()
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    user = get_db().execute(
        "SELECT id, username, password_hash FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    if (not username or not password or user is None
            or not check_password_hash(user["password_hash"], password)):
        return render_template("login.html", error="Неправильний логін або пароль"), 401
    remove_session(g.sid)                                 # протидія session fixation
    sid, _ = create_session(user["id"])
    response = redirect(url_for("index"), code=303)
    set_session_cookie(response, sid)
    return response


@app.post("/logout")
@login_required
def logout():
    remove_session(g.sid)
    response = redirect(url_for("index"), code=303)
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True,
                           secure=app.config["SESSION_COOKIE_SECURE"], samesite="Lax")
    return response


@app.cli.command("create-user")
@click.option("--username", prompt="Логін")
@click.password_option(prompt="Пароль", confirmation_prompt="Повторіть пароль")
def create_user(username, password):
    """Створює обліковий запис (пароль зберігається як scrypt-хеш)."""
    username = username.strip()
    if not username or not password:
        raise click.UsageError("Перевірте логін і пароль")
    password_hash = generate_password_hash(password, method="scrypt")
    assert check_password_hash(password_hash, password)
    db = get_db()
    db.execute("""CREATE TABLE IF NOT EXISTS users (
                      id INTEGER PRIMARY KEY,
                      username TEXT NOT NULL UNIQUE,
                      password_hash TEXT NOT NULL)""")
    try:
        db.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)",
                   (username, password_hash))
        db.commit()
    except Exception:
        db.rollback()
        raise
    click.echo(f"Створено користувача {username}")


# ------------------------------------------- ЛР6: створення/редагування/видалення
def grade_form_page(values, error=None, status=200, grade_id=None):
    db = get_db()
    students = db.execute('SELECT id, name FROM student ORDER BY name, id').fetchall()
    subjects = db.execute(
        'SELECT id, title, semester FROM course ORDER BY semester, title, id'
    ).fetchall()
    return render_template('grade_form.html', students=students, subjects=subjects,
                           values=values, error=error, grade_id=grade_id), status


def read_grade_form(db):
    """Семестр у наданій БД зберігається в course, тому у формі його немає."""
    try:
        student_id = int(request.form.get('student_id', ''))
        course_id = int(request.form.get('course_id', ''))
        value = int(request.form.get('value', ''))
    except ValueError:
        raise ValueError('Усі поля мають містити цілі числа.') from None
    if not 0 <= value <= 100:
        raise ValueError('Оцінка має бути від 0 до 100.')
    if db.execute('SELECT id FROM student WHERE id = ?', (student_id,)).fetchone() is None:
        raise ValueError('Обраного студента не існує.')
    if db.execute('SELECT id FROM course WHERE id = ?', (course_id,)).fetchone() is None:
        raise ValueError('Обраної дисципліни не існує.')
    return course_id, student_id, value


@app.route('/grades/new', methods=['GET', 'POST'])
@login_required
def grade_create():
    if request.method == 'GET':
        return grade_form_page({})
    db = get_db()
    try:
        data = read_grade_form(db)
    except ValueError as error:
        return grade_form_page(request.form, str(error), 400)
    try:
        with db:   # commit при успіху, rollback при винятку
            cursor = db.execute(
                'INSERT INTO points (id_course, id_student, value) VALUES (?, ?, ?)',
                data)
            new_id = cursor.lastrowid
    except sqlite3.IntegrityError:
        return grade_form_page(request.form, 'Запис порушує обмеження бази даних.', 400)
    app.logger.info('Створено оцінку id=%s', new_id)
    return redirect(url_for('student_grades', student_id=data[1]), code=303)


@app.route('/grades/<int:grade_id>/edit', methods=['GET', 'POST'])
@login_required
def grade_edit(grade_id):
    db = get_db()
    grade = db.execute('SELECT id, id_student AS student_id, id_course AS course_id, '
                       'value FROM points WHERE id = ?', (grade_id,)).fetchone()
    if grade is None:
        abort(404)
    if request.method == 'GET':
        return grade_form_page(dict(grade), grade_id=grade_id)
    try:
        data = read_grade_form(db)
    except ValueError as error:
        return grade_form_page(request.form, str(error), 400, grade_id=grade_id)
    try:
        with db:
            cursor = db.execute(
                'UPDATE points SET id_course = ?, id_student = ?, value = ? WHERE id = ?',
                (*data, grade_id))
            if cursor.rowcount != 1:
                abort(404)
    except sqlite3.IntegrityError:
        return grade_form_page(request.form, 'Зміни порушують обмеження бази даних.',
                               400, grade_id=grade_id)
    return redirect(url_for('student_grades', student_id=data[1]), code=303)


@app.route('/grades/<int:grade_id>/delete', methods=['GET', 'POST'])
@login_required
def grade_delete(grade_id):
    db = get_db()
    grade = db.execute(GRADES_SQL + ' WHERE p.id = ?', (grade_id,)).fetchone()
    if grade is None:
        abort(404)
    if request.method == 'GET':
        return render_template('grade_delete.html', grade=grade)
    try:
        with db:
            cursor = db.execute('DELETE FROM points WHERE id = ?', (grade_id,))
            if cursor.rowcount != 1:
                abort(404)
    except sqlite3.IntegrityError:
        abort(409, description='Видалення порушує зв’язки між даними.')
    return redirect(url_for('student_grades', student_id=grade['student_id']), code=303)


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    if not 1 <= port <= 65535:
        raise ValueError("PORT має належати діапазону 1–65535")
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
