from contextlib import contextmanager
import os
import sqlite3

from config import Config

# Optional override for tests
DATABASE = None

_V1_MIGRATION_COLUMNS = {
    "users": [
        ("contact_details", "TEXT NOT NULL DEFAULT ''"),
        ("student_id_code", "TEXT NOT NULL DEFAULT ''"),
        ("is_active", "INTEGER NOT NULL DEFAULT 1"),
        ("created_at", "TEXT NOT NULL DEFAULT ''"),
    ],
    "courses": [
        ("status", "TEXT NOT NULL DEFAULT 'Active'"),
        ("created_at", "TEXT NOT NULL DEFAULT ''"),
    ],
    "examinations": [
        ("exam_type", "TEXT NOT NULL DEFAULT 'Viva'"),
        ("instructions", "TEXT NOT NULL DEFAULT ''"),
        ("duration_minutes", "INTEGER NOT NULL DEFAULT 30"),
        ("max_marks", "REAL NOT NULL DEFAULT 100"),
        ("slot_creation_start", "TEXT"),
        ("slot_creation_end", "TEXT"),
        ("slot_booking_start", "TEXT"),
        ("slot_booking_end", "TEXT"),
        ("results_published", "INTEGER NOT NULL DEFAULT 0"),
        ("published_at", "TEXT"),
        ("created_at", "TEXT NOT NULL DEFAULT ''"),
    ],
    "examination_rubrics": [
        ("weightage", "REAL NOT NULL DEFAULT 0"),
        ("description", "TEXT NOT NULL DEFAULT ''"),
    ],
    "examiner_profiles": [
        ("contact_details", "TEXT NOT NULL DEFAULT ''"),
        ("status", "TEXT NOT NULL DEFAULT 'Active'"),
    ],
}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('Admin', 'Examiner', 'Student')),
    contact_details TEXT NOT NULL DEFAULT '',
    student_id_code TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_single_admin ON users(role) WHERE role = 'Admin';

CREATE TABLE IF NOT EXISTS examiner_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER UNIQUE NOT NULL,
    contact_details TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '',
    qualification TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Inactive')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_code TEXT UNIQUE NOT NULL,
    course_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Inactive')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS examinations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    exam_type TEXT NOT NULL DEFAULT 'Viva'
        CHECK (exam_type IN ('Viva', 'Practical', 'Project Demo', 'Assessment', 'Lab Evaluation', 'Oral Test')),
    description TEXT NOT NULL DEFAULT '',
    instructions TEXT NOT NULL DEFAULT '',
    duration_minutes INTEGER NOT NULL DEFAULT 30 CHECK (duration_minutes > 0),
    max_marks REAL NOT NULL DEFAULT 100 CHECK (max_marks > 0),
    exam_date TEXT,
    slot_creation_start TEXT,
    slot_creation_end TEXT,
    slot_booking_start TEXT,
    slot_booking_end TEXT,
    status TEXT NOT NULL DEFAULT 'Draft'
        CHECK (status IN ('Draft', 'Slot Creation', 'Booking Open', 'Closed', 'Completed')),
    results_published INTEGER NOT NULL DEFAULT 0 CHECK (results_published IN (0, 1)),
    published_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (course_id) REFERENCES courses(id)
);

CREATE TABLE IF NOT EXISTS examination_examiners (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    examination_id INTEGER NOT NULL,
    examiner_id INTEGER NOT NULL,
    assigned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (examination_id, examiner_id),
    FOREIGN KEY (examination_id) REFERENCES examinations(id) ON DELETE CASCADE,
    FOREIGN KEY (examiner_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS examination_rubrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    examination_id INTEGER NOT NULL,
    criterion TEXT NOT NULL,
    max_marks REAL NOT NULL CHECK (max_marks > 0),
    weightage REAL NOT NULL DEFAULT 0 CHECK (weightage >= 0),
    description TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (examination_id) REFERENCES examinations(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS examination_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    examination_id INTEGER NOT NULL,
    examiner_id INTEGER NOT NULL,
    slot_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    capacity INTEGER NOT NULL CHECK (capacity > 0),
    status TEXT NOT NULL DEFAULT 'Available' CHECK (status IN ('Available', 'Full', 'Cancelled', 'Completed')),
    meeting_link TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (examination_id) REFERENCES examinations(id) ON DELETE CASCADE,
    FOREIGN KEY (examiner_id) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    slot_id INTEGER NOT NULL,
    booking_date TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status TEXT NOT NULL DEFAULT 'Booked' CHECK (status IN ('Booked', 'Cancelled', 'Completed')),
    marks REAL,
    remarks TEXT NOT NULL DEFAULT '',
    UNIQUE (student_id, slot_id),
    FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (slot_id) REFERENCES examination_slots(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER UNIQUE NOT NULL,
    student_id INTEGER NOT NULL,
    examiner_id INTEGER NOT NULL,
    total_marks REAL NOT NULL CHECK (total_marks >= 0),
    remarks TEXT NOT NULL DEFAULT '',
    evaluation_date TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status TEXT NOT NULL DEFAULT 'Submitted' CHECK (status IN ('Submitted', 'Published')),
    FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE,
    FOREIGN KEY (student_id) REFERENCES users(id),
    FOREIGN KEY (examiner_id) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS evaluation_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_id INTEGER NOT NULL,
    rubric_id INTEGER NOT NULL,
    marks_awarded REAL NOT NULL CHECK (marks_awarded >= 0),
    UNIQUE (evaluation_id, rubric_id),
    FOREIGN KEY (evaluation_id) REFERENCES evaluations(id) ON DELETE CASCADE,
    FOREIGN KEY (rubric_id) REFERENCES examination_rubrics(id)
);

CREATE TABLE IF NOT EXISTS export_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT UNIQUE NOT NULL,
    user_id INTEGER NOT NULL,
    job_type TEXT NOT NULL DEFAULT 'student_history_csv',
    status TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending', 'Processing', 'Completed', 'Failed')),
    file_path TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS notification_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    channel TEXT NOT NULL CHECK (channel IN ('email', 'google_chat', 'in_app')),
    notification_type TEXT NOT NULL,
    recipient TEXT NOT NULL,
    subject TEXT NOT NULL,
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Sent' CHECK (status IN ('Sent', 'Logged', 'Failed')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_exams_course_status ON examinations(course_id, status);
CREATE INDEX IF NOT EXISTS idx_slots_exam_status ON examination_slots(examination_id, status);
CREATE INDEX IF NOT EXISTS idx_slots_examiner_date ON examination_slots(examiner_id, slot_date);
CREATE INDEX IF NOT EXISTS idx_bookings_student_status ON bookings(student_id, status);
CREATE INDEX IF NOT EXISTS idx_bookings_slot_status ON bookings(slot_id, status);
"""


def resolve_database_path(db_path=None):
    """Choose which SQLite file to open (explicit override, env var, or Config default)."""
    return db_path or DATABASE or os.environ.get("DATABASE_PATH") or Config.DATABASE_PATH


def get_db_connection(db_path=None):
    """Open SQLite with dictionary-like Row objects and foreign key checks enabled."""
    target = resolve_database_path(db_path)
    parent = os.path.dirname(os.path.abspath(target))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(target, timeout=15.0)
    # Row factory lets us read columns by name, like row["email"]
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


@contextmanager
def open_db(db_path=None):
    """Context manager for read queries: opens SQLite and closes it automatically."""
    conn = get_db_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def db_transaction(db_path=None):
    """Context manager for writes: locks SQLite (BEGIN IMMEDIATE) and commits or rolls back."""
    conn = get_db_connection(db_path)
    try:
        # BEGIN IMMEDIATE acquires a write lock up front so concurrent bookings wait in line
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        if conn.in_transaction:
            conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def _table_exists(cur, table):
    row = cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _table_columns(cur, table):
    rows = cur.execute(f"PRAGMA table_info({table})").fetchall()
    columns = set()
    for row in rows:
        columns.add(row["name"])
    return columns


def _migrate_v1_schema_if_needed(conn):
    """Upgrade a legacy V1 SQLite schema to V2 idempotently."""
    cur = conn.cursor()
    if not _table_exists(cur, "users"):
        return
    user_cols = _table_columns(cur, "users")
    if "is_active" in user_cols:
        return

    cur.execute("PRAGMA foreign_keys = OFF")
    try:
        for table, columns in _V1_MIGRATION_COLUMNS.items():
            if not _table_exists(cur, table):
                continue
            existing = _table_columns(cur, table)
            for col_name, col_def in columns:
                if col_name not in existing:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")

        if "is_approved" in user_cols:
            cur.execute("UPDATE users SET is_active = CASE WHEN is_approved = 1 THEN 1 ELSE 0 END")

        if _table_exists(cur, "examination_slots"):
            cur.executescript(
                """
                CREATE TABLE examination_slots_v2 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    examination_id INTEGER NOT NULL,
                    examiner_id INTEGER NOT NULL,
                    slot_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    capacity INTEGER NOT NULL CHECK (capacity > 0),
                    status TEXT NOT NULL DEFAULT 'Available' CHECK (status IN ('Available', 'Full', 'Cancelled', 'Completed')),
                    meeting_link TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY (examination_id) REFERENCES examinations(id) ON DELETE CASCADE,
                    FOREIGN KEY (examiner_id) REFERENCES users(id)
                );
                INSERT INTO examination_slots_v2 (id, examination_id, examiner_id, slot_date, start_time, end_time, capacity, status, meeting_link)
                SELECT id, examination_id, examiner_id, slot_date, start_time, end_time, capacity,
                       CASE status WHEN 'Open' THEN 'Available' WHEN 'Closed' THEN 'Cancelled' ELSE status END, ''
                FROM examination_slots;
                DROP TABLE examination_slots;
                ALTER TABLE examination_slots_v2 RENAME TO examination_slots;
                """
            )
        conn.commit()
    finally:
        cur.execute("PRAGMA foreign_keys = ON")


def create_tables(db_path=None):
    """Create all 12 V2 tables and indexes programmatically."""
    with open_db(db_path) as conn:
        _migrate_v1_schema_if_needed(conn)
        conn.executescript(_SCHEMA_SQL)
        conn.execute(
            """
            INSERT OR IGNORE INTO evaluations (booking_id, student_id, examiner_id, total_marks, remarks, status)
            SELECT b.id, b.student_id, s.examiner_id, b.marks, COALESCE(b.remarks, ''),
                   CASE WHEN e.results_published = 1 THEN 'Published' ELSE 'Submitted' END
            FROM bookings b
            JOIN examination_slots s ON b.slot_id = s.id
            JOIN examinations e ON s.examination_id = e.id
            WHERE b.status = 'Completed' AND b.marks IS NOT NULL
            """
        )
        conn.commit()
