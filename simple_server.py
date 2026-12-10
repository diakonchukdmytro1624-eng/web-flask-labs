"""Навчальний HTTP-сервер на стандартній бібліотеці Python (ЛР4).

Запуск:  python simple_server.py   ->  http://127.0.0.1:8000/
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PAGES = {
    "/": "Вітаємо! Це навчальний HTTP-сервер.",
    "/test": "Тестова сторінка.",
    "/info": "Сервер створено засобами стандартної бібліотеки Python.",
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        print("Метод:", self.command)
        print("Ціль запиту:", self.path)
        print("Заголовки:\n", self.headers)

        path = urlsplit(self.path).path          # без ?query
        status = 200 if path in PAGES else 404
        text = PAGES.get(path, "Сторінку не знайдено.")
        body = text.encode("utf-8")               # довжина — у байтах

        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 8000), Handler)
    print("Сервер запущено: http://127.0.0.1:8000/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
