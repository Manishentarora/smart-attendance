# init_db.py
import sqlite3

def init_db():
    conn = sqlite3.connect('attendance.db')
    c = conn.cursor()

    # Employees table (fully compatible with app1.py)
    c.execute('''
        CREATE TABLE IF NOT EXISTS employees (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            emp_id TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            department TEXT,
            requires_login INTEGER DEFAULT 0,
            password_hash TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        )
    ''')

    # Attendance table
    c.execute('''
        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER NOT NULL,
            selfie_path TEXT,
            photo_time TEXT,
            server_time TEXT,
            gps_lat REAL,
            gps_lon REAL,
            location_ok INTEGER DEFAULT 1,
            status TEXT,
            delay_minutes INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (employee_id) REFERENCES employees(id)
        )
    ''')

    # Settings table
    c.execute('''
        CREATE TABLE IF NOT EXISTS settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            office_start_time TEXT DEFAULT '09:00',
            buffer_minutes INTEGER DEFAULT 10,
            office_lat REAL,
            office_lon REAL,
            office_radius_m INTEGER DEFAULT 100,
            work_hours INTEGER DEFAULT 8
        )
    ''')

    # Admins table
    c.execute('''
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            created_at TEXT DEFAULT (datetime('now'))
        )
    ''')

    # Default admin
    c.execute("SELECT * FROM admins WHERE username='admin'")
    if not c.fetchone():
        c.execute("INSERT INTO admins (username, password) VALUES (?, ?)", ('admin', 'password'))

    # Default office location (Delhi)
    c.execute("SELECT * FROM settings")
    if not c.fetchone():
        c.execute("INSERT INTO settings (office_lat, office_lon) VALUES (?, ?)", (28.6139, 77.2090))

    conn.commit()
    conn.close()
    print("✅ Database initialized successfully (admin / password)")

if __name__ == "__main__":
    init_db()
