import argparse
from datetime import date, timedelta
import os

from werkzeug.security import generate_password_hash

from config import Config
from database import create_tables, db_transaction, resolve_database_path


def _days_from_today(offset_days):
    return (date.today() + timedelta(days=offset_days)).isoformat()


def ensure_admin_exists(db_path=None):
    with db_transaction(db_path) as conn:
        if not conn.execute("SELECT id FROM users WHERE role = 'Admin' LIMIT 1").fetchone():
            conn.execute(
                "INSERT INTO users (name, email, password, role, contact_details, is_active) VALUES (?, ?, ?, 'Admin', ?, 1)",
                (Config.ADMIN_NAME, Config.ADMIN_EMAIL.lower(), generate_password_hash(Config.ADMIN_PASSWORD), "admin-desk@emp-portal.local"),
            )


def initialize_database(db_path=None):
    create_tables(db_path)
    ensure_admin_exists(db_path)


def seed_demo_data(db_path=None):
    initialize_database(db_path)
    with db_transaction(db_path) as conn:
        if conn.execute("SELECT COUNT(*) FROM courses").fetchone()[0] > 0:
            return

        examiner_ids = []
        for name, email, department, qualification in [
            ("Dr. Aarav Sharma", "examiner@example.com", "Computer Science", "Ph.D. Distributed Systems"),
            ("Prof. Meera Iyer", "meera.examiner@example.com", "Data Science", "M.Tech Software Engineering"),
        ]:
            examiner_id = conn.execute(
                "INSERT INTO users (name, email, password, role, contact_details, is_active) VALUES (?, ?, ?, 'Examiner', ?, 1)",
                (name, email, generate_password_hash("Examiner@123"), "+91-9876543210"),
            ).lastrowid
            examiner_ids.append(examiner_id)
            conn.execute(
                "INSERT INTO examiner_profiles (user_id, contact_details, department, qualification, status) VALUES (?, ?, ?, ?, 'Active')",
                (examiner_id, "+91-9876543210", department, qualification),
            )

        student_id = conn.execute(
            "INSERT INTO users (name, email, password, role, contact_details, student_id_code, is_active) VALUES (?, ?, ?, 'Student', ?, ?, 1)",
            ("Riya Verma", "student@example.com", generate_password_hash("Student@123"), "+91-9123456780", "24f3000101"),
        ).lastrowid

        course1_id = conn.execute(
            "INSERT INTO courses (course_code, course_name, description, status) VALUES (?, ?, ?, 'Active')",
            ("BSCS2006", "Modern Application Development II", "Full-stack API, VueJS, Redis caching, and Celery async workflows."),
        ).lastrowid
        course2_id = conn.execute(
            "INSERT INTO courses (course_code, course_name, description, status) VALUES (?, ?, ?, 'Active')",
            ("BSCS2003", "Database Management Systems", "Relational design, normalization, SQL querying, and transactions."),
        ).lastrowid

        exam1_id = conn.execute(
            """
            INSERT INTO examinations (
                course_id, title, exam_type, description, instructions, duration_minutes, max_marks,
                exam_date, slot_creation_start, slot_creation_end, slot_booking_start, slot_booking_end, status, results_published
            ) VALUES (?, 'MAD-2 Project Viva Level 1', 'Project Demo', 'Live demonstration and architecture review.',
                      'Join 10 minutes early.', 30, 100, ?, ?, ?, ?, ?, 'Booking Open', 0)
            """,
            (course1_id, _days_from_today(3), _days_from_today(-5), _days_from_today(-1), _days_from_today(-1), _days_from_today(2)),
        ).lastrowid

        exam2_id = conn.execute(
            """
            INSERT INTO examinations (
                course_id, title, exam_type, description, instructions, duration_minutes, max_marks,
                exam_date, slot_creation_start, slot_creation_end, slot_booking_start, slot_booking_end, status, results_published
            ) VALUES (?, 'DBMS Practical Viva', 'Viva', 'Oral assessment on query optimization and ACID transactions.',
                      'Be ready to write SQL queries on screen share.', 20, 50, ?, ?, ?, ?, ?, 'Slot Creation', 0)
            """,
            (course2_id, _days_from_today(7), _days_from_today(0), _days_from_today(3), _days_from_today(4), _days_from_today(6)),
        ).lastrowid

        for examiner_id in examiner_ids:
            conn.execute("INSERT INTO examination_examiners (examination_id, examiner_id) VALUES (?, ?)", (exam1_id, examiner_id))
            conn.execute("INSERT INTO examination_examiners (examination_id, examiner_id) VALUES (?, ?)", (exam2_id, examiner_id))

        for target_exam_id, criterion, max_marks, weightage, desc in [
            (exam1_id, "Architecture & API Design", 35, 35, "REST endpoints, RBAC, and SQLite schema."),
            (exam1_id, "Caching & Async Jobs", 35, 35, "Redis caching TTLs and Celery worker tasks."),
            (exam1_id, "Code Clarity & Viva Q&A", 30, 30, "Code explanation and live modification."),
            (exam2_id, "SQL Query Writing", 30, 60, "Joins, aggregations, and subqueries."),
            (exam2_id, "Transaction & Locking Concepts", 20, 40, "Isolation levels and foreign keys."),
        ]:
            conn.execute(
                "INSERT INTO examination_rubrics (examination_id, criterion, max_marks, weightage, description) VALUES (?, ?, ?, ?, ?)",
                (target_exam_id, criterion, max_marks, weightage, desc),
            )

        slot1_id = conn.execute(
            "INSERT INTO examination_slots (examination_id, examiner_id, slot_date, start_time, end_time, capacity, status, meeting_link) VALUES (?, ?, ?, '10:00', '10:30', 3, 'Available', 'https://meet.google.com/emp-viva-101')",
            (exam1_id, examiner_ids[0], _days_from_today(3)),
        ).lastrowid
        conn.execute(
            "INSERT INTO examination_slots (examination_id, examiner_id, slot_date, start_time, end_time, capacity, status, meeting_link) VALUES (?, ?, ?, '14:00', '14:30', 2, 'Available', 'https://meet.google.com/emp-viva-102')",
            (exam1_id, examiner_ids[1], _days_from_today(3)),
        )
        conn.execute("INSERT INTO bookings (student_id, slot_id, status) VALUES (?, ?, 'Booked')", (student_id, slot1_id))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Initialize Examination Management Portal DB.")
    parser.add_argument("--demo", action="store_true", help="Seed demo data.")
    parser.add_argument("--reset", action="store_true", help="Delete existing SQLite file first.")
    args = parser.parse_args()

    target = resolve_database_path()
    if args.reset and os.path.exists(target):
        os.remove(target)

    if args.demo:
        seed_demo_data()
        print("Database initialized with Admin and demo data.")
    else:
        initialize_database()
        print("Database tables and Admin account are ready.")
