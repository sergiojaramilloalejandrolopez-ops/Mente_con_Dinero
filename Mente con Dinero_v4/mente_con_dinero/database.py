import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "finanzas.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS progress (
            user_id INTEGER NOT NULL,
            module_id INTEGER NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, module_id)
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS quiz_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            module_id INTEGER NOT NULL,
            score INTEGER NOT NULL,
            total INTEGER NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()


def get_user_progress(user_id, total_modules):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT module_id FROM progress WHERE user_id=? AND completed=1", (user_id,))
    completed_modules = {row["module_id"] for row in c.fetchall()}

    # Best quiz score per module
    c.execute("""
        SELECT module_id, MAX(CAST(score AS FLOAT)/total) AS ratio
        FROM quiz_results WHERE user_id=? GROUP BY module_id
    """, (user_id,))
    passed_quizzes = {row["module_id"] for row in c.fetchall() if row["ratio"] >= 0.6}
    conn.close()

    points = len(completed_modules) + len(passed_quizzes)
    max_points = total_modules * 2
    percent = int((points / max_points) * 100) if max_points else 0

    if percent <= 25:
        level = "Principiante"
    elif percent <= 50:
        level = "Aprendiz"
    elif percent <= 80:
        level = "Competente"
    else:
        level = "Experto"

    return {
        "completed_modules": completed_modules,
        "passed_quizzes": passed_quizzes,
        "percent": percent,
        "level": level,
    }
