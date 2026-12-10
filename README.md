# web-flask-labs

Лабораторні роботи 4–10 з дисципліни «Веб-програмування» (Flask, SQLite, безпека, Docker).
Кожна лабораторна — окремий коміт і тег `lab4` … `lab10`; застосунок розвивається поступово.

## Запуск

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python simple_server.py          # ЛР4, частина 1: http://127.0.0.1:8000/
flask --app app run --debug      # Flask: http://127.0.0.1:5000/
```

## ЛР4 — маршрути

`simple_server.py` (порт 8000): `/`, `/test`, `/info` → 200, `text/plain; charset=utf-8`; інші шляхи → 404.
У консоль виводяться метод, ціль запиту (`self.path`) і заголовки.

| Маршрут Flask (порт 5000) | Відповідь |
|---|---|
| `/` | HTML-рядок `<h1>Вітаємо у Flask!</h1>` |
| `/info` | кортеж `(тіло, 200, {"Content-Type": "text/plain; charset=utf-8"})` |
| `/hello/<name>` | шаблон `templates/hello.html.j2` з `{% autoescape true %}` |
| `/missing` та інші | 404 Not Found |

## ЛР5 — форма `/form`

Реєстрація на навчальний захід. Усі поля обов'язкові.

| Поле (`name`) | Тип | Перевірка на сервері |
|---|---|---|
| `name` — Ім'я | text | не порожнє після `strip()`, ≤ 80 символів, один рядок |
| `email` — Електронна адреса | email | ≤ 254, `re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+')` |
| `quantity` — Кількість учасників | number | лише цифри `[0-9]+`, ≤ 3 символи, діапазон 1–100 |
| `topic` — Тема участі | textarea | ≤ 200 символів, один рядок |

- помилки → **422** і повторний показ форми зі збереженими значеннями;
- успіх → запис у `instance/submissions/submission_<UTC-час з мікросекундами>_<uuid>.txt` (режим `x`, UTF-8) і **303** на `/result?...` (PRG);
- помилка запису → **500**, поля збережено, перенаправлення немає (перевірка: `SUBMISSIONS_DIR=/шлях/всередині/файлу flask --app app run`);
- тіло запиту обмежено 16 КіБ (`MAX_CONTENT_LENGTH`, інакше 413).

Автоматичні перевірки: `pip install -r requirements-dev.txt && python -m pytest -q`.

## ЛР6 — SQLite (`points.db`)

Надана викладачем база `points.db` лежить поруч з `app.py` (робоча копія; інший шлях — змінна `DATABASE`).
З'єднання відкривається з `?mode=rw` (відсутній файл не створюється) і `PRAGMA foreign_keys = ON`.

Схема: `student(id, name)`, `course(id, title, semester)`, `points(id, id_course → course.id, id_student → student.id, value)`.
Семестр зберігається в дисципліні (`course.semester`).

| Маршрут | Призначення |
|---|---|
| `/grades` | усі оцінки (JOIN трьох таблиць) |
| `/students`, `/students/<id>/grades` | список студентів, оцінки студента (404 для неіснуючого) |
| `/subjects`, `/subjects/<id>/rating` | дисципліни, рейтинг за балом |
| `/stats/average` | середній бал і кількість оцінок (LEFT JOIN) |
| `/stats/ects/subjects`, `/stats/ects/students` | розподіл ECTS за дисциплінами / за студентами й семестрами |
| `/grades/new`, `/grades/<id>/edit`, `/grades/<id>/delete` | створення, редагування, видалення з підтвердженням (POST → 303 → GET) |

Шкала ECTS: A 90–100, B 82–89, C 75–81, D 64–74, E 60–63, FX 35–59, F 0–34.

## ЛР7 — XSS

- `/hello2?name=…` — ім'я з query-параметра; підсумковий шаблон `hello2.html` з автоматичним екрануванням.
- Навчальні вразливі стани збережено в історії Git (коміти з позначкою «навчальний вразливий варіант»): `.j2` без екранування та `|safe`.
- `@app.after_request` додає `Content-Security-Policy: script-src 'self'`; дозволений зовнішній скрипт — `static/check.js`.
- `/dom-check` — `textContent` замість `innerHTML` (`static/dom-check.js`) і передавання значення через `{{ name|tojson }}` (`static/read-name.js`).
- `points_xss.db` — копія навчальної БД із синтетичним маркером у імені студента id=2 (створено `python tools/add_xss_marker.py points_xss.db 2`).
  Запуск із нею: `DATABASE=points_xss.db flask --app app run`, сторінка `/students`.

## ЛР8 — сесії, вхід, авторизація

- До `points.db` додано таблицю `users(id, username UNIQUE, password_hash)`; паролі — scrypt-хеші (`werkzeug.security`).
- Навчальні облікові записи (лише для локальної перевірки): `teacher` / `Vchytel-2026`, `editor` / `Redaktor-2026`, `Олена` / `Olena-2026`.
  Новий користувач: `flask --app app create-user`.
- Сесії зберігаються в пам'яті процесу (`sessions` + `RLock`), ідентифікатор — `secrets.token_urlsafe(32)`, cookie `session_id` з `HttpOnly`, `SameSite=Lax`, `Path=/`; абсолютний тайм-аут 30 хв (`SESSION_TTL`).
- `/login` (анонімна сесія для CSRF, нова сесія після входу, 401 при помилці), `POST /logout`, `@login_required` на `/grades/new`, `/grades/<id>/edit`, `/grades/<id>/delete`, CSRF-токен у кожній POST-формі, `Cache-Control: no-store`.
- Для HTTPS: `SESSION_COOKIE_SECURE=1`. Запускати одним процесом: після перезапуску всі сесії зникають.

## ЛР9 — контейнер Docker

```bash
docker build -f Dockerfile -t flask-app:lab9 .
# без доступу до Docker Hub базовий образ можна підмінити:
#   docker build --build-arg BASE_IMAGE=<локальний образ з Python 3.12> -t flask-app:lab9 .

# 1) порт за замовчуванням (5000 -> 5000)
docker run -d --name flask-default -p 127.0.0.1:5000:5000 flask-app:lab9

# 2) змінений порт і постійні дані (хост 5001 -> контейнер 8080)
mkdir -p data
docker run -d --name flask-data -e PORT=8080 -e DATA_DIR=/app/data \
  -p 127.0.0.1:5001:8080 -v "${PWD}/data:/app/data" flask-app:lab9
docker exec flask-data python -m flask --app app init-db   # недеструктивна ініціалізація

# 3) повторний запуск із тими самими даними
docker stop flask-data && docker rm flask-data
docker run -d --name flask-restored -e PORT=8080 -e DATA_DIR=/app/data \
  -p 127.0.0.1:5001:8080 -v "${PWD}/data:/app/data" flask-app:lab9
```

- `PORT` — порт процесу в контейнері (1–65535), `DATA_DIR` — каталог для `app.sqlite3` і `submissions/`.
- `init-db` створює відсутні таблиці з `db/schema.sql` і додає навчальні дані з `db/seed.sql` лише в порожню БД.
- Приклад налаштувань — `.env.example`. Сесії зберігаються в пам'яті процесу, тож після перезапуску контейнера потрібен повторний вхід.

## ЛР10 — Docker Compose: Gunicorn + Nginx

Вимоги: Docker Engine з Compose v2 (`docker compose version`).

```bash
cp .env.example .env            # задати SECRET_KEY:
python -c 'import secrets; print(secrets.token_hex(32))'
mkdir -p data                   # каталог даних (bind mount у backend:/app/data)
docker compose config --quiet
docker compose up --build -d
docker compose exec backend python -m flask --app app init-db   # лише для нової/порожньої БД
docker compose ps -a            # backend — healthy, опубліковано лише 127.0.0.1:8080
curl -i http://127.0.0.1:8080/health
```

- Адреса застосунку: <http://127.0.0.1:8080/> (Nginx :80 → `backend:5000`, Gunicorn, 1 worker).
- `nginx.conf` монтується як `/etc/nginx/conf.d/default.conf` (тільки читання); `ProxyFix(x_for=1, x_proto=1)` вмикається змінною `BEHIND_PROXY=1`.
- `/health` — перевірка готовності для `healthcheck`; nginx стартує після `service_healthy`.
- Відмова бекенду: `docker compose stop backend` → Nginx повертає 502; відновлення — `docker compose start backend`, дочекатися `healthy`, за потреби `docker compose exec nginx nginx -s reload`.
- Зупинка: `docker compose down` (дані в `./data` залишаються; `-v` не використовувати).
- Без доступу до Docker Hub базові образи можна задати в `.env`: `BASE_IMAGE`, `NGINX_IMAGE`, `BUILD_NETWORK=host`.
