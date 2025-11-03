# init_admin.py
import sqlite3

DB = "attendance.db"

conn = sqlite3.connect(DB)
cur = conn.cursor()

# Create admins table if not exists
cur.execute("""
CREATE TABLE IF NOT EXISTS admins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now'))
)
""")

# Insert default admin credentials
username = "admin"
password = "password"

# Check if admin already exists
cur.execute("SELECT * FROM admins WHERE username = ?", (username,))
exists = cur.fetchone()

if not exists:
    cur.execute("INSERT INTO admins (username, password) VALUES (?, ?)", (username, password))
    conn.commit()
    print(f"✅ Admin created successfully!\n   Username: {username}\n   Password: {password}")
else:
    print("ℹ️ Admin already exists, no changes made.")

conn.close()
