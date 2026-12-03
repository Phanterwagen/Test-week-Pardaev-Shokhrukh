import os
import sqlite3


def get_db_path():
    # Путь к файлу базы можно поменять через переменную окружения
    # (это пригодится в тестах, чтобы не трогать настоящую базу).
    return os.getenv("DB_PATH", "warehouse.db")


def get_connection():
    conn = sqlite3.connect(get_db_path())
    # Строки из базы можно будет читать по имени колонки: row["sku"]
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_connection()
    try:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS products (
                    sku  TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    qty  INTEGER NOT NULL DEFAULT 0 CHECK (qty >= 0)
                )
                """
            )
            # Журнал движений: каждая приёмка и каждое списание — одна строка.
            # created_at база заполняет сама текущим временем в UTC.
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS movements (
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    sku        TEXT NOT NULL REFERENCES products(sku),
                    kind       TEXT NOT NULL CHECK (kind IN ('receive', 'ship')),
                    qty        INTEGER NOT NULL CHECK (qty > 0),
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                )
                """
            )
    finally:
        conn.close()
