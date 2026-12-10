"""Додає навчальний XSS-маркер до імені студента в КОПІЇ бази (ЛР7).

python tools/add_xss_marker.py points_xss.db 2
"""
import sqlite3
import sys

path, student_id = sys.argv[1], int(sys.argv[2])
db = sqlite3.connect(path)
try:
    original = db.execute('SELECT name FROM student WHERE id = ?', (student_id,)).fetchone()[0]
    changed = original + " <script>alert('XSS')</script>"
    with db:
        cursor = db.execute('UPDATE student SET name = ? WHERE id = ?', (changed, student_id))
        if cursor.rowcount != 1:
            raise ValueError('Не знайдено рівно одного студента')
    print('було:', original)
    print('стало:', changed)
finally:
    db.close()
