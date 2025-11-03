# update_db_employees.py
import sqlite3

DB = "attendance.db"

def column_exists(cursor, table, column):
    cursor.execute(f"PRAGMA table_info({table})")
    cols = [r[1] for r in cursor.fetchall()]
    return column in cols

def add_missing_columns():
    conn = sqlite3.connect(DB)
    cur = conn.cursor()

    # 1️⃣ Ensure employees table exists
    cur.execute("""
        CREATE TABLE IF NOT EXISTS employees (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            emp_id TEXT UNIQUE,
            name TEXT,
            department TEXT,
            requires_login INTEGER DEFAULT 0,
            password_hash TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        )
    """)

    # 2️⃣ Add missing columns one by one
    if not column_exists(cur, "employees", "emp_id"):
        cur.execute("ALTER TABLE employees ADD COLUMN emp_id TEXT UNIQUE")
        print("✅ Added missing column: emp_id")

    if not column_exists(cur, "employees", "requires_login"):
        cur.execute("ALTER TABLE employees ADD COLUMN requires_login INTEGER DEFAULT 0")
        print("✅ Added missing column: requires_login")

    if not column_exists(cur, "employees", "password_hash"):
        cur.execute("ALTER TABLE employees ADD COLUMN password_hash TEXT")
        print("✅ Added missing column: password_hash")

    if not column_exists(cur, "employees", "created_at"):
        cur.execute("ALTER TABLE employees ADD COLUMN created_at TEXT DEFAULT (datetime('now'))")
        print("✅ Added missing column: created_at")

    conn.commit()
    conn.close()
    print("✅ Employee table structure updated successfully!")

if __name__ == "__main__":
    add_missing_columns()
