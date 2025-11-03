"""
Updated app1.py
- Adds /admin/settings for office time, buffer, lat/lon, radius, holidays management
- Enhances /admin/reports with date-range, thumbnails, photo_time, server_time IST display
- Absent employees listing (excludes Sundays & holidays)
- Exports (CSV/PDF) now respect date-range filters
"""

import os
import re
import sqlite3
import math
import uuid
import csv
import time
from io import StringIO, BytesIO
from datetime import datetime, timedelta, date
from flask import (
    Flask, render_template, request, redirect, session, url_for, flash,
    send_file, abort
)
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from PIL import Image, ExifTags
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

# ---------------- CONFIG ----------------
DB = "attendance.db"
UPLOAD_FOLDER = "uploads"
ALLOWED_EXT = {"png", "jpg", "jpeg"}
SELFIE_RETENTION_DAYS = 90

app = Flask(__name__)
app.secret_key = "my_secure_random_key_2025"
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["SESSION_PERMANENT"] = False
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# ---------------- HELPERS ----------------
def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXT

def save_selfie(file_storage):
    """
    Save uploaded selfie and return filename (stored relative to UPLOAD_FOLDER).
    """
    if file_storage and allowed_file(file_storage.filename):
        ext = secure_filename(file_storage.filename).rsplit(".", 1)[1].lower()
        fname = f"{uuid.uuid4().hex}.{ext}"
        path = os.path.join(app.config["UPLOAD_FOLDER"], fname)
        file_storage.save(path)
        return fname
    return None

def delete_old_selfies(days=SELFIE_RETENTION_DAYS):
    cutoff = time.time() - days * 24 * 3600
    for fname in os.listdir(UPLOAD_FOLDER):
        full = os.path.join(UPLOAD_FOLDER, fname)
        try:
            if os.path.isfile(full) and os.path.getmtime(full) < cutoff:
                os.remove(full)
        except Exception:
            pass

def extract_exif_datetime(path):
    try:
        img = Image.open(path)
        exif = img._getexif()
        if not exif:
            return None
        tag_map = {v: k for k, v in ExifTags.TAGS.items()}
        dt_tag = tag_map.get("DateTimeOriginal") or tag_map.get("DateTime")
        if not dt_tag:
            for k, v in ExifTags.TAGS.items():
                if v == "DateTimeOriginal":
                    dt_tag = k
                    break
        if dt_tag and dt_tag in exif:
            dt_str = exif[dt_tag]
            dt_str = dt_str.replace(":", "-", 2)
            try:
                dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                return dt.isoformat()
            except Exception:
                return None
    except Exception:
        return None

def haversine_m(lat1, lon1, lat2, lon2):
    try:
        lat1, lon1, lat2, lon2 = map(float, (lat1, lon1, lat2, lon2))
    except Exception:
        return None
    R = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c

def is_valid_empid(empid):
    return re.match(r'^[A-Za-z]{2}\d{3}$', empid) is not None

def require_admin():
    return "admin_user" in session

def utc_to_ist_str(utc_iso):
    """Convert ISO UTC to IST display string 'YYYY-MM-DD HH:MM:SS'"""
    if not utc_iso:
        return ""
    try:
        dt = datetime.fromisoformat(utc_iso)
        # assume dt is naive UTC (as stored). Add IST offset +5:30
        ist = dt + timedelta(hours=5, minutes=30)
        return ist.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return utc_iso

# ---------------- DB INIT ----------------
def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS employees (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        emp_id TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        department TEXT,
        requires_login INTEGER DEFAULT 0,
        password_hash TEXT,
        created_at TEXT DEFAULT (datetime('now'))
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS attendance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        employee_id INTEGER NOT NULL,
        selfie_path TEXT,
        photo_time TEXT,
        server_time TEXT,
        gps_lat REAL,
        gps_lon REAL,
        location_ok INTEGER DEFAULT 0,
        status TEXT,
        delay_minutes INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (employee_id) REFERENCES employees(id)
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS settings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        office_start_time TEXT DEFAULT '09:30',
        buffer_minutes INTEGER DEFAULT 10,
        office_lat REAL,
        office_lon REAL,
        office_radius_m INTEGER DEFAULT 150,
        work_hours INTEGER DEFAULT 8
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS holidays (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT UNIQUE NOT NULL,
        name TEXT,
        created_at TEXT DEFAULT (datetime('now'))
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS admins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now'))
    )
    """)

    # default admin
    cur.execute("SELECT * FROM admins WHERE username = 'admin'")
    if not cur.fetchone():
        cur.execute("INSERT INTO admins (username, password) VALUES (?, ?)", ("admin", "password"))

    # default settings row (pre-populate with Sector 63 Noida coords)
    cur.execute("SELECT * FROM settings LIMIT 1")
    if not cur.fetchone():
        cur.execute("INSERT INTO settings (office_lat, office_lon, office_radius_m, office_start_time, buffer_minutes) VALUES (?, ?, ?, ?, ?)",
                    (28.628454, 77.376945, 150, "09:30", 10))

    conn.commit()
    conn.close()

# ---------------- ROUTES ----------------

@app.route("/")
def home():
    return redirect(url_for("checkin"))

# Admin authentication (unchanged)
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT * FROM admins WHERE username = ?", (username,))
        admin = cur.fetchone()
        conn.close()
        if admin and admin["password"] == password:
            session["admin_user"] = username
            flash("Logged in.", "success")
            return redirect(url_for("admin_dashboard"))
        else:
            flash("Invalid credentials", "danger")
            return redirect(url_for("admin_login"))
    return render_template("login.html")

@app.route("/admin/logout")
def admin_logout():
    session.pop("admin_user", None)
    return redirect(url_for("admin_login"))

# Admin settings page: view & update settings + manage holidays
@app.route("/admin/settings", methods=["GET", "POST"])
def admin_settings():
    if not require_admin():
        return redirect(url_for("admin_login"))
    conn = get_db()
    cur = conn.cursor()

    if request.method == "POST":
        # handle settings update
        office_start_time = request.form.get("office_start_time", "09:30")
        buffer_minutes = int(request.form.get("buffer_minutes") or 10)
        office_lat = request.form.get("office_lat") or None
        office_lon = request.form.get("office_lon") or None
        office_radius_m = int(request.form.get("office_radius_m") or 150)

        cur.execute("SELECT id FROM settings LIMIT 1")
        row = cur.fetchone()
        if row:
            cur.execute("""
                UPDATE settings SET office_start_time=?, buffer_minutes=?, office_lat=?, office_lon=?, office_radius_m=? WHERE id=?
            """, (office_start_time, buffer_minutes, office_lat, office_lon, office_radius_m, row["id"]))
        else:
            cur.execute("""
                INSERT INTO settings (office_start_time, buffer_minutes, office_lat, office_lon, office_radius_m)
                VALUES (?, ?, ?, ?, ?)
            """, (office_start_time, buffer_minutes, office_lat, office_lon, office_radius_m))
        conn.commit()
        flash("Settings saved.", "success")
        return redirect(url_for("admin_settings"))

    # GET: show current settings and holidays
    cur.execute("SELECT * FROM settings LIMIT 1")
    settings = cur.fetchone()
    cur.execute("SELECT * FROM holidays ORDER BY date DESC")
    holidays = cur.fetchall()
    conn.close()
    return render_template("settings.html", settings=settings, holidays=holidays)

@app.route("/admin/holidays/add", methods=["POST"])
def admin_add_holiday():
    if not require_admin():
        return redirect(url_for("admin_login"))
    d = request.form.get("holiday_date")
    name = request.form.get("holiday_name", "")
    if not d:
        flash("Select a date for the holiday.", "danger")
        return redirect(url_for("admin_settings"))
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("INSERT OR IGNORE INTO holidays (date, name) VALUES (?, ?)", (d, name))
        conn.commit()
        flash("Holiday added.", "success")
    except Exception as e:
        flash("Could not add holiday.", "danger")
    finally:
        conn.close()
    return redirect(url_for("admin_settings"))

@app.route("/admin/holidays/delete/<int:hid>", methods=["POST"])
def admin_delete_holiday(hid):
    if not require_admin():
        return redirect(url_for("admin_login"))
    conn = get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM holidays WHERE id = ?", (hid,))
    conn.commit()
    conn.close()
    flash("Holiday removed.", "success")
    return redirect(url_for("admin_settings"))

# Admin employees routes (unchanged)
@app.route("/admin/employees")
def admin_employees():
    if not require_admin():
        return redirect(url_for("admin_login"))
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM employees ORDER BY emp_id")
    emps = cur.fetchall()
    conn.close()
    return render_template("employees.html", employees=emps)

@app.route("/admin/employees/add", methods=["GET", "POST"])
def admin_add_employee():
    if not require_admin():
        return redirect(url_for("admin_login"))
    if request.method == "POST":
        emp_id = request.form.get("emp_id", "").strip().upper()
        name = request.form.get("name", "").strip()
        dept = request.form.get("department", "").strip()
        requires_login = 1 if request.form.get("requires_login") == "on" else 0
        password = request.form.get("password", "").strip()
        if not emp_id or not name:
            flash("Employee ID and Name are required.", "danger")
            return redirect(url_for("admin_add_employee"))
        if not is_valid_empid(emp_id):
            flash("Employee ID must be 2 letters + 3 digits.", "danger")
            return redirect(url_for("admin_add_employee"))
        if requires_login and not password:
            flash("Password required for login-enabled employees.", "danger")
            return redirect(url_for("admin_add_employee"))
        password_hash = generate_password_hash(password) if password else None
        conn = get_db()
        cur = conn.cursor()
        try:
            cur.execute("""
                INSERT INTO employees (emp_id, name, department, requires_login, password_hash)
                VALUES (?, ?, ?, ?, ?)
            """, (emp_id, name, dept, requires_login, password_hash))
            conn.commit()
            flash("Employee added.", "success")
        except sqlite3.IntegrityError:
            flash("Employee ID already exists.", "danger")
        finally:
            conn.close()
        return redirect(url_for("admin_employees"))
    return render_template("add_employee.html")

@app.route("/admin/employees/delete/<int:emp_pk>", methods=["POST"])
def admin_delete_employee(emp_pk):
    if not require_admin():
        return redirect(url_for("admin_login"))
    conn = get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM employees WHERE id = ?", (emp_pk,))
    conn.commit()
    conn.close()
    flash("Employee deleted.", "success")
    return redirect(url_for("admin_employees"))

# Public checkin (non-login)
@app.route("/checkin", methods=["GET"])
def checkin():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT id, emp_id, name, department FROM employees WHERE requires_login = 0 ORDER BY emp_id")
    public_emps = cur.fetchall()
    conn.close()
    return render_template("checkin.html", public_emps=public_emps)

# submit_checkin: saves selfie filename, photo_time (EXIF if present), stores server_time as UTC ISO
@app.route("/submit_checkin", methods=["POST"])
def submit_checkin():
    emp_pk = request.form.get("employee_pk")
    gps_lat = request.form.get("gps_lat")
    gps_lon = request.form.get("gps_lon")
    photo = request.files.get("photo")
    if not emp_pk or not photo:
        flash("Employee selection and selfie are required.", "danger")
        return redirect(url_for("checkin"))
    selfie_fname = save_selfie(photo)
    if not selfie_fname:
        flash("Invalid selfie.", "danger")
        return redirect(url_for("checkin"))

    selfie_path = os.path.join(app.config["UPLOAD_FOLDER"], selfie_fname)
    photo_time = extract_exif_datetime(selfie_path)
    server_time_dt = datetime.utcnow()
    server_time = server_time_dt.isoformat()

    # settings
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM settings LIMIT 1")
    settings = cur.fetchone()
    if settings:
        office_lat = settings["office_lat"]
        office_lon = settings["office_lon"]
        radius = settings["office_radius_m"] or 150
        office_start = settings["office_start_time"] or "09:30"
        buffer_minutes = settings["buffer_minutes"] or 10
    else:
        office_lat, office_lon, radius = 28.628454, 77.376945, 150
        office_start, buffer_minutes = "09:30", 10

    # location check
    location_ok = 0
    distance_m = None
    if gps_lat and gps_lon:
        try:
            distance_m = haversine_m(float(gps_lat), float(gps_lon), float(office_lat), float(office_lon))
            location_ok = 1 if distance_m is not None and distance_m <= radius else 0
        except Exception:
            location_ok = 0

    # lateness
    now_local = datetime.now()
    try:
        start_h, start_m = map(int, office_start.split(":"))
    except Exception:
        start_h, start_m = 9, 30
    start_dt = now_local.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
    allowed_dt = start_dt + timedelta(minutes=buffer_minutes)
    status = "On Time"
    delay_minutes = 0
    if now_local > allowed_dt:
        delta = now_local - allowed_dt
        delay_minutes = int(delta.total_seconds() // 60)
        status = "Late"

    # exif tamper check
    if photo_time:
        try:
            pt = datetime.fromisoformat(photo_time)
            diff_sec = abs((server_time_dt - pt).total_seconds())
            if diff_sec > 120:
                status = "Suspicious"
        except Exception:
            pass

    if not gps_lat or not gps_lon:
        status = "GPS Missing" if status == "On Time" else status + " / GPS Missing"
    elif location_ok == 0:
        status = "Too Far from Office"

    # insert row
    cur.execute("SELECT * FROM employees WHERE id = ?", (emp_pk,))
    emp = cur.fetchone()
    if not emp:
        conn.close()
        flash("Employee not found.", "danger")
        return redirect(url_for("checkin"))

    cur.execute("""
        INSERT INTO attendance (employee_id, selfie_path, photo_time, server_time, gps_lat, gps_lon, location_ok, status, delay_minutes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (emp["id"], selfie_fname, photo_time, server_time, gps_lat or None, gps_lon or None, location_ok, status, delay_minutes))
    conn.commit()
    conn.close()
    flash(f"Check-in recorded for {emp['emp_id']} - {emp['name']}. Status: {status}", "success")
    return redirect(url_for("checkin"))

# Employee login & checkin (login-based)
@app.route("/employee/login", methods=["GET", "POST"])
def employee_login():
    if request.method == "POST":
        emp_id = request.form.get("emp_id", "").strip().upper()
        password = request.form.get("password", "").strip()
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT * FROM employees WHERE emp_id = ?", (emp_id,))
        emp = cur.fetchone()
        conn.close()
        if not emp:
            flash("Employee not found.", "danger")
            return redirect(url_for("employee_login"))
        if not emp["requires_login"]:
            flash("Employee set for public check-in; use the public page.", "warning")
            return redirect(url_for("checkin"))
        if emp["password_hash"] and check_password_hash(emp["password_hash"], password):
            session["emp_user"] = {"id": emp["id"], "emp_id": emp["emp_id"], "name": emp["name"]}
            return redirect(url_for("employee_checkin"))
        else:
            flash("Invalid password.", "danger")
            return redirect(url_for("employee_login"))
    return render_template("employee_login.html")

@app.route("/employee/checkin", methods=["GET", "POST"])
def employee_checkin():
    if "emp_user" not in session:
        return redirect(url_for("employee_login"))
    emp_user = session["emp_user"]
    if request.method == "POST":
        gps_lat = request.form.get("gps_lat")
        gps_lon = request.form.get("gps_lon")
        photo = request.files.get("photo")
        if not photo:
            flash("Selfie required.", "danger")
            return redirect(url_for("employee_checkin"))
        selfie_fname = save_selfie(photo)
        if not selfie_fname:
            flash("Invalid selfie.", "danger")
            return redirect(url_for("employee_checkin"))

        selfie_path = os.path.join(app.config["UPLOAD_FOLDER"], selfie_fname)
        photo_time = extract_exif_datetime(selfie_path)
        server_time_dt = datetime.utcnow()
        server_time = server_time_dt.isoformat()

        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT * FROM settings LIMIT 1")
        settings = cur.fetchone()
        if settings:
            office_lat = settings["office_lat"]; office_lon = settings["office_lon"]; radius = settings["office_radius_m"] or 150
            office_start = settings["office_start_time"]; buffer_minutes = settings["buffer_minutes"] or 10
        else:
            office_lat, office_lon, radius = 28.628454, 77.376945, 150
            office_start, buffer_minutes = "09:30", 10

        location_ok = 0
        if gps_lat and gps_lon:
            try:
                distance_m = haversine_m(float(gps_lat), float(gps_lon), float(office_lat), float(office_lon))
                location_ok = 1 if distance_m is not None and distance_m <= radius else 0
            except Exception:
                location_ok = 0

        now_local = datetime.now()
        try:
            start_h, start_m = map(int, office_start.split(":"))
        except Exception:
            start_h, start_m = 9, 30
        start_dt = now_local.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
        allowed_dt = start_dt + timedelta(minutes=buffer_minutes)
        status = "On Time"; delay_minutes = 0
        if now_local > allowed_dt:
            delta = now_local - allowed_dt
            delay_minutes = int(delta.total_seconds() // 60)
            status = "Late"

        if photo_time:
            try:
                pt = datetime.fromisoformat(photo_time)
                diff_sec = abs((server_time_dt - pt).total_seconds())
                if diff_sec > 120:
                    status = "Suspicious"
            except Exception:
                pass

        if not gps_lat or not gps_lon:
            status = "GPS Missing" if status == "On Time" else status + " / GPS Missing"
        elif location_ok == 0:
            status = "Too Far from Office"

        cur.execute("""
            INSERT INTO attendance (employee_id, selfie_path, photo_time, server_time, gps_lat, gps_lon, location_ok, status, delay_minutes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (emp_user["id"], selfie_fname, photo_time, server_time, gps_lat or None, gps_lon or None, location_ok, status, delay_minutes))
        conn.commit()
        conn.close()
        flash(f"Check-in recorded. Status: {status}", "success")
        return redirect(url_for("employee_checkin"))

    return render_template("employee_checkin.html", emp=session.get("emp_user"))

@app.route("/employee/logout")
def employee_logout():
    session.pop("emp_user", None)
    return redirect(url_for("checkin"))

# Admin dashboard
@app.route("/admin/dashboard")
def admin_dashboard():
    if not require_admin():
        return redirect(url_for("admin_login"))
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) as total FROM employees")
    emp_total = cur.fetchone()["total"]
    cur.execute("SELECT COUNT(*) as total FROM attendance WHERE date(created_at)=date('now')")
    today_att = cur.fetchone()["total"]
    conn.close()
    return render_template("dashboard.html", emp_total=emp_total, today_att=today_att)

# Reports with date-range, thumbnails, absent list, filters
@app.route("/admin/reports")
def admin_reports():
    if not require_admin():
        return redirect(url_for("admin_login"))

    # filters
    emp_id = request.args.get("employee_id")
    dept = request.args.get("department")
    period = request.args.get("period")  # preset: today, week, month, year
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")

    # compute from_date/to_date based on period or supplied values
    today_local = datetime.now().date()
    if period and not (from_date and to_date):
        if period == "today":
            from_date = to_date = today_local.isoformat()
        elif period == "week":
            start = today_local - timedelta(days=6)
            from_date, to_date = start.isoformat(), today_local.isoformat()
        elif period == "month":
            start = today_local.replace(day=1)
            from_date, to_date = start.isoformat(), today_local.isoformat()
        elif period == "year":
            start = today_local.replace(month=1, day=1)
            from_date, to_date = start.isoformat(), today_local.isoformat()
    # if neither given nor period, default to today
    if not from_date or not to_date:
        from_date = to_date = today_local.isoformat()

    conn = get_db()
    cur = conn.cursor()

    # build where clauses using localdate conversion in SQL
    where = []
    params = []
    # date(a.server_time, 'localtime') between from_date and to_date
    where.append("date(a.server_time, 'localtime') BETWEEN ? AND ?")
    params.extend([from_date, to_date])

    if emp_id:
        where.append("e.id = ?"); params.append(emp_id)
    if dept:
        where.append("e.department = ?"); params.append(dept)

    where_sql = " AND ".join(where)
    query = f"""
      SELECT a.*, e.emp_id, e.name, e.department
      FROM attendance a
      JOIN employees e ON a.employee_id = e.id
      WHERE {where_sql}
      ORDER BY a.server_time DESC
    """
    cur.execute(query, params)
    rows = cur.fetchall()

    # convert server_time and prepare photo_time display
    processed = []
    for r in rows:
        processed.append({
            "id": r["id"],
            "emp_id": r["emp_id"],
            "name": r["name"],
            "department": r["department"],
            "selfie_path": r["selfie_path"],
            "photo_time": r["photo_time"] or "",
            "photo_time_display": (r["photo_time"] and utc_to_ist_str(r["photo_time"])) or "",
            "server_time": r["server_time"],
            "server_time_display": utc_to_ist_str(r["server_time"]),
            "gps_lat": r["gps_lat"],
            "gps_lon": r["gps_lon"],
            "status": r["status"],
            "delay_minutes": r["delay_minutes"] or 0
        })

    # get filter dropdown data
    cur.execute("SELECT id, emp_id, name FROM employees ORDER BY emp_id")
    employees = cur.fetchall()
    cur.execute("SELECT DISTINCT department FROM employees WHERE department IS NOT NULL AND department != '' ORDER BY department")
    departments = [rr["department"] for rr in cur.fetchall()]

    # Prepare absent employees list:
    #  - list all employees who DID NOT have any attendance record on any working day in [from_date,to_date]
    #  - working days exclude Sundays and holidays table
    # build list of working dates between from_date and to_date
    start_dt = datetime.fromisoformat(from_date).date()
    end_dt = datetime.fromisoformat(to_date).date()
    day_count = (end_dt - start_dt).days + 1
    working_dates = []
    # fetch holidays set
    cur.execute("SELECT date FROM holidays")
    hols = {h["date"] for h in cur.fetchall()}
    for i in range(day_count):
        d = start_dt + timedelta(days=i)
        if d.weekday() == 6:  # Sunday = 6
            continue
        if d.isoformat() in hols:
            continue
        working_dates.append(d.isoformat())

    absent_employees = []
    if working_dates:
        # for each employee, check count of attendance rows in working_dates
        cur.execute("SELECT id, emp_id, name, department FROM employees ORDER BY emp_id")
        all_emps = cur.fetchall()
        for emp in all_emps:
            cur.execute("""
                SELECT COUNT(*) AS cnt FROM attendance a
                WHERE a.employee_id = ?
                AND date(a.server_time, 'localtime') IN ({seq})
            """.format(seq=",".join("?" for _ in working_dates)), [emp["id"]] + working_dates)
            res = cur.fetchone()
            cnt = res["cnt"] if res else 0
            if cnt == 0:
                absent_employees.append(emp)

    # fetch holidays for display
    cur.execute("SELECT * FROM holidays ORDER BY date DESC")
    holidays = cur.fetchall()
    conn.close()

    return render_template("report.html",
                           rows=processed,
                           employees=employees,
                           departments=departments,
                           holidays=holidays,
                           from_date=from_date,
                           to_date=to_date,
                           period=period or "custom",
                           absent_employees=absent_employees)

# Export CSV and PDF updated to accept the same filters (simplified - use current request args)
@app.route("/admin/export_csv")
def export_csv():
    if not require_admin():
        return redirect(url_for("admin_login"))

    # reuse filtering logic: build where exactly like admin_reports but simpler: use provided args
    emp_id = request.args.get("employee_id")
    dept = request.args.get("department")
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")
    period = request.args.get("period")

    # compute date range if needed (same logic as reports)
    today_local = datetime.now().date()
    if period and not (from_date and to_date):
        if period == "today":
            from_date = to_date = today_local.isoformat()
        elif period == "week":
            start = today_local - timedelta(days=6)
            from_date, to_date = start.isoformat(), today_local.isoformat()
        elif period == "month":
            start = today_local.replace(day=1)
            from_date, to_date = start.isoformat(), today_local.isoformat()
        elif period == "year":
            start = today_local.replace(month=1, day=1)
            from_date, to_date = start.isoformat(), today_local.isoformat()
    if not from_date or not to_date:
        from_date = to_date = today_local.isoformat()

    conn = get_db()
    cur = conn.cursor()
    where = ["date(a.server_time, 'localtime') BETWEEN ? AND ?"]
    params = [from_date, to_date]
    if emp_id:
        where.append("e.id = ?"); params.append(emp_id)
    if dept:
        where.append("e.department = ?"); params.append(dept)
    where_sql = " AND ".join(where)
    query = f"""
      SELECT e.emp_id, e.name, e.department, a.server_time, a.photo_time, a.status, a.delay_minutes, a.selfie_path
      FROM attendance a
      JOIN employees e ON a.employee_id = e.id
      WHERE {where_sql}
      ORDER BY a.server_time DESC
    """
    cur.execute(query, params)
    rows = cur.fetchall()
    conn.close()

    si = StringIO()
    cw = csv.writer(si)
    cw.writerow(["Emp ID", "Name", "Department", "Server Time (IST)", "Photo Time (IST)", "Status", "Delay (min)", "Selfie Filename"])
    for r in rows:
        cw.writerow([
            r["emp_id"], r["name"], r["department"],
            utc_to_ist_str(r["server_time"]), (r["photo_time"] and utc_to_ist_str(r["photo_time"])) or "",
            r["status"], r["delay_minutes"], r["selfie_path"]
        ])

    output = BytesIO()
    output.write(si.getvalue().encode("utf-8"))
    output.seek(0)
    return send_file(output, mimetype="text/csv", as_attachment=True, download_name="attendance_report.csv")

@app.route("/admin/export_pdf")
def export_pdf():
    if not require_admin():
        return redirect(url_for("admin_login"))
    # similar to CSV: keep it simple and export basic columns
    emp_id = request.args.get("employee_id")
    dept = request.args.get("department")
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")
    period = request.args.get("period")
    today_local = datetime.now().date()
    if period and not (from_date and to_date):
        if period == "today":
            from_date = to_date = today_local.isoformat()
        elif period == "week":
            start = today_local - timedelta(days=6)
            from_date, to_date = start.isoformat(), today_local.isoformat()
        elif period == "month":
            start = today_local.replace(day=1)
            from_date, to_date = start.isoformat(), today_local.isoformat()
        elif period == "year":
            start = today_local.replace(month=1, day=1)
            from_date, to_date = start.isoformat(), today_local.isoformat()
    if not from_date or not to_date:
        from_date = to_date = today_local.isoformat()

    conn = get_db()
    cur = conn.cursor()
    where = ["date(a.server_time, 'localtime') BETWEEN ? AND ?"]
    params = [from_date, to_date]
    if emp_id:
        where.append("e.id = ?"); params.append(emp_id)
    if dept:
        where.append("e.department = ?"); params.append(dept)
    where_sql = " AND ".join(where)
    query = f"""
      SELECT e.emp_id, e.name, e.department, a.server_time, a.photo_time, a.status, a.delay_minutes
      FROM attendance a
      JOIN employees e ON a.employee_id = e.id
      WHERE {where_sql}
      ORDER BY a.server_time DESC
    """
    cur.execute(query, params)
    rows = cur.fetchall()
    conn.close()

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter)
    width, height = letter
    y = height - 50

    c.setFont("Helvetica-Bold", 14)
    c.drawString(160, y, "Attendance Report")
    y -= 30
    c.setFont("Helvetica", 10)
    c.drawString(40, y, f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S (IST)')}")
    y -= 30

    headers = ["Emp ID", "Name", "Dept", "Server Time", "Status", "Delay"]
    x_positions = [40, 100, 200, 320, 420, 500]
    c.setFont("Helvetica-Bold", 10)
    for i, h in enumerate(headers):
        c.drawString(x_positions[i], y, h)
    y -= 15
    c.line(40, y, 560, y)
    y -= 10
    c.setFont("Helvetica", 9)

    for r in rows:
        if y < 60:
            c.showPage()
            y = height - 50
        c.drawString(40, y, r["emp_id"])
        c.drawString(100, y, r["name"])
        c.drawString(200, y, (r["department"] or "-"))
        c.drawString(320, y, utc_to_ist_str(r["server_time"])[:16])
        c.drawString(420, y, (r["status"] or ""))
        c.drawString(500, y, str(r["delay_minutes"] or ""))
        y -= 14

    c.save()
    buffer.seek(0)
    return send_file(buffer, mimetype="application/pdf", as_attachment=True, download_name="attendance_report.pdf")

# Serve uploaded selfies (admin only)
@app.route("/uploads/<path:filename>")
def serve_upload(filename):
    if not require_admin():
        return redirect(url_for("admin_login"))
    full = os.path.join(UPLOAD_FOLDER, filename)
    if not os.path.exists(full):
        abort(404)
    return send_file(full)

# ---------------- RUN ----------------
if __name__ == "__main__":
    init_db()
    try:
        delete_old_selfies(SELFIE_RETENTION_DAYS)
    except Exception:
        pass

    import os
    port = int(os.environ.get("PORT", 5000))  # Render will assign a port dynamically
    app.run(host="0.0.0.0", port=port, debug=False)