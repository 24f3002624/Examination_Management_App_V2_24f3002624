from datetime import date, datetime
import io

from flask import Blueprint, jsonify, make_response, request, send_file
from werkzeug.security import generate_password_hash

from cache import CACHE_TTL_EXAMS, CACHE_TTL_RUBRICS, CACHE_TTL_SLOTS, cache_response, get_cache_stats, get_cached_json, invalidate_exam_caches, make_cache_key, set_cached_json
from database import db_transaction, open_db
from services.auth_service import EMAIL_REGEX, err, parse_float, parse_int, parse_iso_date, role_required
from services.report_service import generate_monthly_report_data, render_monthly_report_html, render_monthly_report_pdf

admin_bp = Blueprint("admin", __name__, url_prefix="/api/admin")

ALLOWED_EXAM_TYPES = ("Viva", "Practical", "Project Demo", "Assessment", "Lab Evaluation", "Oral Test")
ALLOWED_EXAM_STATUSES = ("Draft", "Slot Creation", "Booking Open", "Closed", "Completed")
STATUS_ORDER = {"Draft": 0, "Slot Creation": 1, "Booking Open": 2, "Closed": 3, "Completed": 4}
ALLOWED_TRANSITIONS = {
    "Draft": {"Draft", "Slot Creation"},
    "Slot Creation": {"Slot Creation", "Draft", "Booking Open"},
    "Booking Open": {"Booking Open", "Closed"},
    "Closed": {"Closed", "Booking Open", "Completed"},
    "Completed": {"Completed"},
}


@admin_bp.route("/dashboard", methods=["GET"])
@role_required("Admin")
def dashboard():
    with open_db() as conn:
        stats = {
            "total_courses": conn.execute("SELECT COUNT(*) FROM courses").fetchone()[0],
            "active_courses": conn.execute("SELECT COUNT(*) FROM courses WHERE status = 'Active'").fetchone()[0],
            "total_examinations": conn.execute("SELECT COUNT(*) FROM examinations").fetchone()[0],
            "total_students": conn.execute("SELECT COUNT(*) FROM users WHERE role = 'Student'").fetchone()[0],
            "total_examiners": conn.execute("SELECT COUNT(*) FROM users WHERE role = 'Examiner'").fetchone()[0],
            "active_examiners": conn.execute("SELECT COUNT(*) FROM users WHERE role = 'Examiner' AND is_active = 1").fetchone()[0],
            "total_slots": conn.execute("SELECT COUNT(*) FROM examination_slots").fetchone()[0],
            "total_bookings": conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0],
            "active_bookings": conn.execute("SELECT COUNT(*) FROM bookings WHERE status = 'Booked'").fetchone()[0],
            "completed_evaluations": conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0],
        }
        popular_rows = conn.execute(
            """
            SELECT e.id, e.title, c.course_code, COUNT(b.id) AS booking_count
            FROM examinations e JOIN courses c ON e.course_id = c.id
            LEFT JOIN examination_slots s ON s.examination_id = e.id
            LEFT JOIN bookings b ON b.slot_id = s.id AND b.status IN ('Booked', 'Completed')
            GROUP BY e.id ORDER BY booking_count DESC, e.id DESC LIMIT 6
            """
        ).fetchall()
        workload_rows = conn.execute(
            """
            SELECT u.id, u.name, COUNT(DISTINCT s.id) AS slot_count,
                   COUNT(DISTINCT CASE WHEN b.status IN ('Booked', 'Completed') THEN b.id END) AS student_count
            FROM users u LEFT JOIN examination_slots s ON s.examiner_id = u.id LEFT JOIN bookings b ON b.slot_id = s.id
            WHERE u.role = 'Examiner' GROUP BY u.id ORDER BY student_count DESC, slot_count DESC, u.name ASC LIMIT 8
            """
        ).fetchall()
        trend_rows = conn.execute(
            "SELECT substr(booking_date, 1, 10) AS day, COUNT(*) AS count FROM bookings GROUP BY substr(booking_date, 1, 10) ORDER BY day DESC LIMIT 10"
        ).fetchall()
        notif_rows = conn.execute(
            "SELECT id, channel, notification_type, recipient, subject, status, created_at FROM notification_logs ORDER BY id DESC LIMIT 10"
        ).fetchall()

    booking_trends = [dict(row) for row in trend_rows]
    booking_trends.reverse()
    return jsonify({
        "stats": stats,
        "charts": {
            "popular_examinations": [dict(row) for row in popular_rows],
            "examiner_workload": [dict(row) for row in workload_rows],
            "booking_trends": booking_trends,
        },
        "redis": get_cache_stats(),
        "recent_notifications": [dict(row) for row in notif_rows],
    }), 200


@admin_bp.route("/cache/clear", methods=["POST"])
@role_required("Admin")
def clear_cache():
    invalidate_exam_caches()
    return jsonify({"message": "Redis examination caches cleared.", "redis": get_cache_stats()}), 200


@admin_bp.route("/courses", methods=["GET"])
@role_required("Admin")
def list_courses():
    search_query = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()

    sql = "SELECT c.*, COUNT(e.id) AS examination_count FROM courses c LEFT JOIN examinations e ON c.id = e.course_id WHERE 1=1"
    params = []
    if search_query:
        like = f"%{search_query}%"
        sql += " AND (c.course_code LIKE ? OR c.course_name LIKE ? OR c.description LIKE ?)"
        params.extend([like, like, like])
    if status_filter in ("Active", "Inactive"):
        sql += " AND c.status = ?"
        params.append(status_filter)
    sql += " GROUP BY c.id ORDER BY c.course_code ASC"

    with open_db() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return jsonify({"courses": [dict(row) for row in rows]}), 200


@admin_bp.route("/courses", methods=["POST"])
@role_required("Admin")
def create_course():
    data = request.get_json(silent=True) or {}
    code = str(data.get("course_code", "")).strip().upper()
    name = str(data.get("course_name", "")).strip()
    description = str(data.get("description", "")).strip()
    status = str(data.get("status", "Active")).strip() or "Active"

    if not code or not name:
        return err("Course code and course name are required.")
    if status not in ("Active", "Inactive"):
        return err("Course status must be Active or Inactive.")

    with db_transaction() as conn:
        if conn.execute("SELECT id FROM courses WHERE course_code = ?", (code,)).fetchone():
            return err("A course with this code already exists.", 409)
        cur = conn.execute("INSERT INTO courses (course_code, course_name, description, status) VALUES (?, ?, ?, ?)", (code, name, description, status))
        course_row = conn.execute("SELECT * FROM courses WHERE id = ?", (cur.lastrowid,)).fetchone()

    invalidate_exam_caches()
    return jsonify({"message": "Course created successfully.", "course": dict(course_row)}), 201


@admin_bp.route("/courses/<int:course_id>", methods=["PUT"])
@role_required("Admin")
def update_course(course_id):
    data = request.get_json(silent=True) or {}
    code = str(data.get("course_code", "")).strip().upper()
    name = str(data.get("course_name", "")).strip()
    description = str(data.get("description", "")).strip()
    status = str(data.get("status", "Active")).strip() or "Active"

    if not code or not name:
        return err("Course code and course name are required.")
    if status not in ("Active", "Inactive"):
        return err("Course status must be Active or Inactive.")

    with db_transaction() as conn:
        if not conn.execute("SELECT id FROM courses WHERE id = ?", (course_id,)).fetchone():
            return err("Course not found.", 404)
        if conn.execute("SELECT id FROM courses WHERE course_code = ? AND id != ?", (code, course_id)).fetchone():
            return err("Another course already uses this code.", 409)
        conn.execute("UPDATE courses SET course_code = ?, course_name = ?, description = ?, status = ? WHERE id = ?", (code, name, description, status, course_id))
        course_row = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()

    invalidate_exam_caches()
    return jsonify({"message": "Course updated successfully.", "course": dict(course_row)}), 200


@admin_bp.route("/courses/<int:course_id>", methods=["DELETE"])
@role_required("Admin")
def delete_course(course_id):
    with db_transaction() as conn:
        if not conn.execute("SELECT id FROM courses WHERE id = ?", (course_id,)).fetchone():
            return err("Course not found.", 404)
        if conn.execute("SELECT id FROM examinations WHERE course_id = ? LIMIT 1", (course_id,)).fetchone():
            return err("This course cannot be deleted because it has linked examinations.", 409)
        conn.execute("DELETE FROM courses WHERE id = ?", (course_id,))

    invalidate_exam_caches()
    return jsonify({"message": "Course deleted successfully."}), 200


def _fetch_examiner(conn, examiner_id):
    row = conn.execute(
        """
        SELECT u.id, u.name, u.email, u.contact_details, u.is_active, u.created_at,
               ep.department, ep.qualification, ep.status
        FROM users u JOIN examiner_profiles ep ON u.id = ep.user_id WHERE u.id = ?
        """,
        (examiner_id,),
    ).fetchone()
    return dict(row) if row else None


@admin_bp.route("/examiners", methods=["GET"])
@role_required("Admin")
def list_examiners():
    search_query = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()

    sql = """
        SELECT u.id, u.name, u.email, u.contact_details, u.is_active, u.created_at, ep.department, ep.qualification,
               COALESCE(ep.status, CASE WHEN u.is_active = 1 THEN 'Active' ELSE 'Inactive' END) AS status,
               COUNT(DISTINCT s.id) AS total_slots, COUNT(DISTINCT ev.id) AS total_evaluations
        FROM users u LEFT JOIN examiner_profiles ep ON u.id = ep.user_id
        LEFT JOIN examination_slots s ON u.id = s.examiner_id LEFT JOIN evaluations ev ON u.id = ev.examiner_id
        WHERE u.role = 'Examiner'
    """
    params = []
    if search_query:
        like = f"%{search_query}%"
        if search_query.isdigit():
            sql += " AND (u.id = ? OR u.name LIKE ? OR u.email LIKE ? OR ep.department LIKE ?)"
            params.extend([int(search_query), like, like, like])
        else:
            sql += " AND (u.name LIKE ? OR u.email LIKE ? OR ep.department LIKE ?)"
            params.extend([like, like, like])
    if status_filter in ("Active", "Inactive"):
        sql += " AND COALESCE(ep.status, CASE WHEN u.is_active = 1 THEN 'Active' ELSE 'Inactive' END) = ?"
        params.append(status_filter)
    sql += " GROUP BY u.id ORDER BY u.name ASC"

    with open_db() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return jsonify({"examiners": [dict(row) for row in rows]}), 200


@admin_bp.route("/examiners", methods=["POST"])
@role_required("Admin")
def create_examiner():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    contact = str(data.get("contact_details", "")).strip()
    department = str(data.get("department", "")).strip()
    qualification = str(data.get("qualification", "")).strip()
    status = str(data.get("status", "Active")).strip() or "Active"

    if not name or not email or not password or not department:
        return err("Name, email, password, and department are required.")
    if not EMAIL_REGEX.match(email):
        return err("Please provide a valid email address.")
    if len(password) < 8:
        return err("Password must contain at least 8 characters.")
    if status not in ("Active", "Inactive"):
        return err("Status must be Active or Inactive.")

    is_active = 1 if status == "Active" else 0
    with db_transaction() as conn:
        if conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
            return err("An account with this email already exists.", 409)
        examiner_id = conn.execute(
            "INSERT INTO users (name, email, password, role, contact_details, is_active) VALUES (?, ?, ?, 'Examiner', ?, ?)",
            (name, email, generate_password_hash(password), contact, is_active),
        ).lastrowid
        conn.execute(
            "INSERT INTO examiner_profiles (user_id, contact_details, department, qualification, status) VALUES (?, ?, ?, ?, ?)",
            (examiner_id, contact, department, qualification, status),
        )
        examiner = _fetch_examiner(conn, examiner_id)

    try:
        from services.notification_service import send_examiner_credentials_email
        send_examiner_credentials_email(examiner_id, name, email, password, status=status)
    except Exception:
        pass

    return jsonify({"message": "Examiner created successfully.", "examiner": examiner}), 201


@admin_bp.route("/examiners/<int:examiner_id>", methods=["PUT"])
@role_required("Admin")
def update_examiner(examiner_id):
    data = request.get_json(silent=True) or {}
    with db_transaction() as conn:
        current = conn.execute(
            "SELECT u.*, ep.department, ep.qualification, ep.status AS profile_status FROM users u LEFT JOIN examiner_profiles ep ON u.id = ep.user_id WHERE u.id = ? AND u.role = 'Examiner'",
            (examiner_id,),
        ).fetchone()
        if not current:
            return err("Examiner not found.", 404)

        name = str(data.get("name", current["name"]) or "").strip()
        email = str(data.get("email", current["email"])).strip().lower()
        contact = str(data.get("contact_details", current["contact_details"] or "")).strip()
        department = str(data.get("department", current["department"] or "")).strip()
        qualification = str(data.get("qualification", current["qualification"] or "")).strip()
        status = str(data.get("status", current["profile_status"] or "Active")).strip()
        new_password = str(data.get("password") or data.get("new_password") or "")

        if not name or not email or not department:
            return err("Name, email, and department are required.")
        if not EMAIL_REGEX.match(email):
            return err("Please provide a valid email address.")
        if status not in ("Active", "Inactive"):
            return err("Status must be Active or Inactive.")
        if new_password and len(new_password) < 8:
            return err("Password must contain at least 8 characters.")
        if conn.execute("SELECT id FROM users WHERE email = ? AND id != ?", (email, examiner_id)).fetchone():
            return err("Email already in use by another user.", 409)

        is_active = 1 if status == "Active" else 0
        if new_password:
            conn.execute(
                "UPDATE users SET name = ?, email = ?, contact_details = ?, is_active = ?, password = ? WHERE id = ?",
                (name, email, contact, is_active, generate_password_hash(new_password), examiner_id),
            )
        else:
            conn.execute(
                "UPDATE users SET name = ?, email = ?, contact_details = ?, is_active = ? WHERE id = ?",
                (name, email, contact, is_active, examiner_id),
            )

        if conn.execute("SELECT id FROM examiner_profiles WHERE user_id = ?", (examiner_id,)).fetchone():
            conn.execute(
                "UPDATE examiner_profiles SET contact_details = ?, department = ?, qualification = ?, status = ? WHERE user_id = ?",
                (contact, department, qualification, status, examiner_id),
            )
        else:
            conn.execute(
                "INSERT INTO examiner_profiles (user_id, contact_details, department, qualification, status) VALUES (?, ?, ?, ?, ?)",
                (examiner_id, contact, department, qualification, status),
            )
        examiner = _fetch_examiner(conn, examiner_id)

    invalidate_exam_caches()
    return jsonify({"message": "Examiner updated successfully.", "examiner": examiner}), 200


@admin_bp.route("/examiners/<int:examiner_id>/toggle-status", methods=["POST"])
@role_required("Admin")
def toggle_examiner_status(examiner_id):
    with db_transaction() as conn:
        examiner = conn.execute("SELECT id, is_active FROM users WHERE id = ? AND role = 'Examiner'", (examiner_id,)).fetchone()
        if not examiner:
            return err("Examiner not found.", 404)
        new_active = 0 if examiner["is_active"] == 1 else 1
        new_status = "Active" if new_active == 1 else "Inactive"
        conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (new_active, examiner_id))
        conn.execute("UPDATE examiner_profiles SET status = ? WHERE user_id = ?", (new_status, examiner_id))

    invalidate_exam_caches()
    return jsonify({"message": f"Examiner status updated to {new_status}.", "is_active": new_active, "status": new_status}), 200


@admin_bp.route("/students", methods=["GET"])
@role_required("Admin")
def list_students():
    search_query = request.args.get("q", "").strip()
    sql = """
        SELECT u.id, u.name, u.email, u.contact_details, u.student_id_code, u.is_active, u.created_at,
               COUNT(b.id) AS total_bookings,
               SUM(CASE WHEN b.status = 'Booked' THEN 1 ELSE 0 END) AS active_bookings,
               SUM(CASE WHEN b.status = 'Completed' THEN 1 ELSE 0 END) AS completed_bookings
        FROM users u LEFT JOIN bookings b ON u.id = b.student_id WHERE u.role = 'Student'
    """
    params = []
    if search_query:
        like = f"%{search_query}%"
        if search_query.isdigit():
            sql += " AND (u.id = ? OR u.name LIKE ? OR u.email LIKE ? OR u.student_id_code LIKE ?)"
            params.extend([int(search_query), like, like, like])
        else:
            sql += " AND (u.name LIKE ? OR u.email LIKE ? OR u.student_id_code LIKE ?)"
            params.extend([like, like, like])
    sql += " GROUP BY u.id ORDER BY u.name ASC"

    with open_db() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return jsonify({"students": [dict(row) for row in rows]}), 200


@admin_bp.route("/students/<int:student_id>/toggle-status", methods=["POST"])
@role_required("Admin")
def toggle_student_status(student_id):
    with db_transaction() as conn:
        student = conn.execute("SELECT id, is_active FROM users WHERE id = ? AND role = 'Student'", (student_id,)).fetchone()
        if not student:
            return err("Student not found.", 404)
        new_active = 0 if student["is_active"] == 1 else 1
        conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (new_active, student_id))
    return jsonify({"message": "Student account status updated.", "is_active": new_active}), 200


def _parse_exam_payload(data, current=None):
    fallback = current or {}
    course_id = parse_int(data.get("course_id", fallback.get("course_id")))
    if course_id is None:
        return None, "Please select a valid course."

    title = str(data.get("title", fallback.get("title", ""))).strip()
    exam_type = str(data.get("exam_type", fallback.get("exam_type", "Viva"))).strip() or "Viva"
    description = str(data.get("description", fallback.get("description") or "")).strip()
    instructions = str(data.get("instructions", fallback.get("instructions") or "")).strip()
    default_status = fallback.get("status", "Draft")
    status = str(data.get("status", default_status)).strip() or default_status
    duration = parse_int(data.get("duration_minutes", fallback.get("duration_minutes", 30)), minimum=1)
    max_marks = parse_float(data.get("max_marks", fallback.get("max_marks", 100)), gt_zero=True)

    if not title:
        return None, "Examination title is required."
    if duration is None or max_marks is None:
        return None, "Duration and maximum marks must be valid numbers greater than zero."
    if exam_type not in ALLOWED_EXAM_TYPES:
        return None, f"Examination type must be one of: {', '.join(ALLOWED_EXAM_TYPES)}."
    if current is None and status not in ("Draft", "Slot Creation"):
        return None, "New examinations must start in Draft or Slot Creation status."
    if current is not None and status not in ALLOWED_EXAM_STATUSES:
        return None, "Invalid examination status."

    raw_exam_date = data.get("exam_date") if (current is None or "exam_date" in data) else current["exam_date"]
    exam_date, date_err = parse_iso_date(raw_exam_date, "Examination date")
    if date_err:
        return None, date_err
    if exam_date and (current is None or exam_date != current["exam_date"]) and date.fromisoformat(exam_date) < date.today():
        return None, "Examination date cannot be in the past."

    windows = {}
    for field_name, field_label in [
        ("slot_creation_start", "Slot creation start date"),
        ("slot_creation_end", "Slot creation end date"),
        ("slot_booking_start", "Slot booking start date"),
        ("slot_booking_end", "Slot booking end date"),
    ]:
        raw_date = data.get(field_name) if (current is None or field_name in data) else current[field_name]
        parsed_date, window_err = parse_iso_date(raw_date, field_label)
        if window_err:
            return None, window_err
        windows[field_name] = parsed_date

    if windows["slot_creation_start"] and windows["slot_creation_end"] and windows["slot_creation_start"] > windows["slot_creation_end"]:
        return None, "Slot creation start date cannot be after slot creation end date."
    if windows["slot_booking_start"] and windows["slot_booking_end"] and windows["slot_booking_start"] > windows["slot_booking_end"]:
        return None, "Slot booking start date cannot be after slot booking end date."

    return {
        "course_id": course_id,
        "title": title,
        "exam_type": exam_type,
        "description": description,
        "instructions": instructions,
        "duration_minutes": duration,
        "max_marks": max_marks,
        "exam_date": exam_date,
        "status": status,
        "slot_creation_start": windows["slot_creation_start"],
        "slot_creation_end": windows["slot_creation_end"],
        "slot_booking_start": windows["slot_booking_start"],
        "slot_booking_end": windows["slot_booking_end"],
    }, None


def _sync_exam_examiners(conn, exam_id, examiner_ids):
    if examiner_ids is None:
        return None
    if not isinstance(examiner_ids, list):
        return "examiner_ids must be a list of examiner IDs."

    cleaned_ids = []
    for raw_id in examiner_ids:
        examiner_id = parse_int(raw_id)
        if examiner_id is None or not conn.execute("SELECT id FROM users WHERE id = ? AND role = 'Examiner' AND is_active = 1", (examiner_id,)).fetchone():
            return f"Examiner {raw_id} is not an active Examiner."
        if examiner_id not in cleaned_ids:
            cleaned_ids.append(examiner_id)

    conn.execute("DELETE FROM examination_examiners WHERE examination_id = ?", (exam_id,))
    for examiner_id in cleaned_ids:
        conn.execute("INSERT INTO examination_examiners (examination_id, examiner_id) VALUES (?, ?)", (exam_id, examiner_id))
    return None


def _fetch_exam_detail(conn, exam_id):
    exam_row = conn.execute(
        """
        SELECT e.*, c.course_code, c.course_name,
               (SELECT COUNT(*) FROM examination_rubrics r WHERE r.examination_id = e.id) AS rubric_count,
               (SELECT COUNT(*) FROM examination_slots s WHERE s.examination_id = e.id) AS slot_count,
               (SELECT COUNT(*) FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE s.examination_id = e.id AND b.status IN ('Booked', 'Completed')) AS booking_count
        FROM examinations e JOIN courses c ON e.course_id = c.id WHERE e.id = ?
        """,
        (exam_id,),
    ).fetchone()
    if not exam_row:
        return None

    item = dict(exam_row)
    examiner_rows = conn.execute(
        """
        SELECT u.id, u.name, u.email, ep.department
        FROM examination_examiners ee JOIN users u ON ee.examiner_id = u.id
        LEFT JOIN examiner_profiles ep ON u.id = ep.user_id WHERE ee.examination_id = ? ORDER BY u.name ASC
        """,
        (exam_id,),
    ).fetchall()
    examiners = [dict(row) for row in examiner_rows]
    item["assigned_examiners"] = examiners
    item["examiner_ids"] = [ex["id"] for ex in examiners]
    return item


@admin_bp.route("/examinations", methods=["GET"])
@role_required("Admin")
def list_examinations():
    search_query = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()
    course_id = request.args.get("course_id", "").strip()
    exam_type = request.args.get("exam_type", "").strip()

    cache_key = make_cache_key("exams", "admin", search_query, status_filter, course_id, exam_type)
    cached = get_cached_json(cache_key)
    if cached is not None:
        return cache_response(cached, "HIT", CACHE_TTL_EXAMS)

    sql = """
        SELECT e.*, c.course_code, c.course_name,
               (SELECT COUNT(*) FROM examination_rubrics r WHERE r.examination_id = e.id) AS rubric_count,
               (SELECT COUNT(*) FROM examination_slots s WHERE s.examination_id = e.id) AS slot_count,
               (SELECT COUNT(*) FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE s.examination_id = e.id AND b.status IN ('Booked', 'Completed')) AS booking_count
        FROM examinations e JOIN courses c ON e.course_id = c.id WHERE 1=1
    """
    params = []
    if search_query:
        like = f"%{search_query}%"
        if search_query.isdigit():
            sql += " AND (e.id = ? OR e.title LIKE ? OR c.course_code LIKE ? OR c.course_name LIKE ?)"
            params.extend([int(search_query), like, like, like])
        else:
            sql += " AND (e.title LIKE ? OR c.course_code LIKE ? OR c.course_name LIKE ?)"
            params.extend([like, like, like])
    if status_filter in ALLOWED_EXAM_STATUSES:
        sql += " AND e.status = ?"
        params.append(status_filter)
    if course_id.isdigit():
        sql += " AND e.course_id = ?"
        params.append(int(course_id))
    if exam_type in ALLOWED_EXAM_TYPES:
        sql += " AND e.exam_type = ?"
        params.append(exam_type)
    sql += " ORDER BY e.id DESC"

    with open_db() as conn:
        exams = []
        for row in conn.execute(sql, tuple(params)).fetchall():
            item = dict(row)
            examiner_rows = conn.execute(
                "SELECT u.id, u.name, u.email FROM examination_examiners ee JOIN users u ON ee.examiner_id = u.id WHERE ee.examination_id = ? ORDER BY u.name ASC",
                (item["id"],),
            ).fetchall()
            examiners = [dict(ex) for ex in examiner_rows]
            item["assigned_examiners"] = examiners
            item["examiner_ids"] = [ex["id"] for ex in examiners]
            exams.append(item)

    payload = {"examinations": exams}
    set_cached_json(cache_key, payload, CACHE_TTL_EXAMS)
    return cache_response(payload, "MISS", CACHE_TTL_EXAMS)


@admin_bp.route("/examinations", methods=["POST"])
@role_required("Admin")
def create_examination():
    data = request.get_json(silent=True) or {}
    parsed, parse_error = _parse_exam_payload(data)
    if parse_error:
        return err(parse_error)

    with db_transaction() as conn:
        if not conn.execute("SELECT id FROM courses WHERE id = ?", (parsed["course_id"],)).fetchone():
            return err("Selected course not found.", 404)

        exam_id = conn.execute(
            """
            INSERT INTO examinations (
                course_id, title, exam_type, description, instructions, duration_minutes, max_marks,
                exam_date, slot_creation_start, slot_creation_end, slot_booking_start, slot_booking_end, status, results_published
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                parsed["course_id"], parsed["title"], parsed["exam_type"], parsed["description"], parsed["instructions"],
                parsed["duration_minutes"], parsed["max_marks"], parsed["exam_date"],
                parsed["slot_creation_start"], parsed["slot_creation_end"], parsed["slot_booking_start"], parsed["slot_booking_end"],
                parsed["status"],
            ),
        ).lastrowid

        sync_error = _sync_exam_examiners(conn, exam_id, data.get("examiner_ids"))
        if sync_error:
            conn.rollback()
            return err(sync_error)
        exam = _fetch_exam_detail(conn, exam_id)

    invalidate_exam_caches()
    return jsonify({"message": "Examination created successfully.", "examination": exam}), 201


@admin_bp.route("/examinations/<int:exam_id>", methods=["PUT"])
@role_required("Admin")
def update_examination(exam_id):
    data = request.get_json(silent=True) or {}
    with db_transaction() as conn:
        current = conn.execute("SELECT * FROM examinations WHERE id = ?", (exam_id,)).fetchone()
        if not current:
            return err("Examination not found.", 404)

        parsed, parse_error = _parse_exam_payload(data, current=dict(current))
        if parse_error:
            return err(parse_error)
        if not conn.execute("SELECT id FROM courses WHERE id = ?", (parsed["course_id"],)).fetchone():
            return err("Selected course not found.", 404)

        if conn.execute("SELECT COUNT(*) FROM examination_slots WHERE examination_id = ?", (exam_id,)).fetchone()[0] > 0:
            if not parsed["exam_date"]:
                return err("The examination date cannot be cleared while slots exist.")
            if conn.execute("SELECT id FROM examination_slots WHERE examination_id = ? AND slot_date != ? AND status != 'Cancelled' LIMIT 1", (exam_id, parsed["exam_date"])).fetchone():
                return err("Examination date cannot be changed because active slots use a different date.")

        current_status = current["status"]
        next_status = parsed["status"]
        if next_status not in ALLOWED_TRANSITIONS.get(current_status, set()):
            return err(f"Cannot change status from {current_status} to {next_status}.")

        booking_stats = conn.execute(
            "SELECT COUNT(*) AS total, SUM(CASE WHEN b.status = 'Booked' THEN 1 ELSE 0 END) AS pending FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE s.examination_id = ?",
            (exam_id,),
        ).fetchone()
        total_bookings = booking_stats["total"] or 0
        pending_bookings = booking_stats["pending"] or 0

        if STATUS_ORDER[next_status] < STATUS_ORDER[current_status] and total_bookings > 0:
            if not (current_status == "Closed" and next_status == "Booking Open"):
                return err("Cannot move an examination backwards while bookings exist.")
        if next_status == "Booking Open" and not conn.execute("SELECT 1 FROM examination_slots WHERE examination_id = ? AND status IN ('Available', 'Full') LIMIT 1", (exam_id,)).fetchone():
            return err("Create at least one examination slot before opening student booking.")
        if next_status == "Completed" and pending_bookings > 0:
            return err("Complete or cancel all pending bookings before marking the examination Completed.")

        conn.execute(
            """
            UPDATE examinations
            SET course_id = ?, title = ?, exam_type = ?, description = ?, instructions = ?, duration_minutes = ?,
                max_marks = ?, exam_date = ?, slot_creation_start = ?, slot_creation_end = ?,
                slot_booking_start = ?, slot_booking_end = ?, status = ?
            WHERE id = ?
            """,
            (
                parsed["course_id"], parsed["title"], parsed["exam_type"], parsed["description"], parsed["instructions"],
                parsed["duration_minutes"], parsed["max_marks"], parsed["exam_date"],
                parsed["slot_creation_start"], parsed["slot_creation_end"], parsed["slot_booking_start"], parsed["slot_booking_end"],
                next_status, exam_id,
            ),
        )
        if next_status == "Completed":
            conn.execute("UPDATE examination_slots SET status = 'Completed' WHERE examination_id = ? AND status IN ('Available', 'Full')", (exam_id,))
        if "examiner_ids" in data:
            sync_error = _sync_exam_examiners(conn, exam_id, data.get("examiner_ids"))
            if sync_error:
                conn.rollback()
                return err(sync_error)
        exam = _fetch_exam_detail(conn, exam_id)

    invalidate_exam_caches()
    return jsonify({"message": "Examination updated successfully.", "examination": exam}), 200


@admin_bp.route("/examinations/<int:exam_id>", methods=["DELETE"])
@role_required("Admin")
def delete_examination(exam_id):
    with db_transaction() as conn:
        if not conn.execute("SELECT id FROM examinations WHERE id = ?", (exam_id,)).fetchone():
            return err("Examination not found.", 404)
        if conn.execute("SELECT b.id FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE s.examination_id = ? LIMIT 1", (exam_id,)).fetchone():
            return err("This examination cannot be deleted because it has bookings.", 409)
        for table in ("examination_rubrics", "examination_slots", "examination_examiners"):
            conn.execute(f"DELETE FROM {table} WHERE examination_id = ?", (exam_id,))
        conn.execute("DELETE FROM examinations WHERE id = ?", (exam_id,))

    invalidate_exam_caches()
    return jsonify({"message": "Examination deleted successfully."}), 200


@admin_bp.route("/examinations/<int:exam_id>/slot-creation", methods=["POST"])
@role_required("Admin")
def toggle_slot_creation(exam_id):
    data = request.get_json(silent=True) or {}
    action = str(data.get("action", "")).strip().lower()
    if action not in ("open", "close"):
        return err("Action must be 'open' or 'close'.")

    with db_transaction() as conn:
        exam = conn.execute("SELECT * FROM examinations WHERE id = ?", (exam_id,)).fetchone()
        if not exam:
            return err("Examination not found.", 404)
        if action == "open":
            if exam["status"] not in ("Draft", "Slot Creation"):
                return err(f"Cannot open slot creation from status {exam['status']}.")
            new_status = "Slot Creation"
        else:
            if exam["status"] != "Slot Creation":
                return err("Examination is not currently in Slot Creation.")
            has_slots = conn.execute("SELECT 1 FROM examination_slots WHERE examination_id = ? LIMIT 1", (exam_id,)).fetchone()
            if not has_slots:
                new_status = "Draft"
            elif data.get("open_booking"):
                new_status = "Booking Open"
            else:
                new_status = "Closed"
        conn.execute("UPDATE examinations SET status = ? WHERE id = ?", (new_status, exam_id))
        updated = _fetch_exam_detail(conn, exam_id)

    invalidate_exam_caches()
    return jsonify({"message": f"Examination status updated to {new_status}.", "examination": updated}), 200


@admin_bp.route("/examinations/<int:exam_id>/booking-window", methods=["POST"])
@role_required("Admin")
def toggle_booking_window(exam_id):
    data = request.get_json(silent=True) or {}
    action = str(data.get("action", "")).strip().lower()
    if action not in ("open", "close"):
        return err("Action must be 'open' or 'close'.")

    with db_transaction() as conn:
        exam = conn.execute("SELECT * FROM examinations WHERE id = ?", (exam_id,)).fetchone()
        if not exam:
            return err("Examination not found.", 404)
        if action == "open":
            if exam["status"] not in ("Slot Creation", "Closed", "Booking Open"):
                return err(f"Cannot open student booking from status {exam['status']}.")
            if not conn.execute("SELECT 1 FROM examination_slots WHERE examination_id = ? AND status IN ('Available', 'Full') LIMIT 1", (exam_id,)).fetchone():
                return err("At least one examination slot must exist before opening booking.")
            new_status = "Booking Open"
        else:
            if exam["status"] != "Booking Open":
                return err("Examination booking is not currently open.")
            new_status = "Closed"
        conn.execute("UPDATE examinations SET status = ? WHERE id = ?", (new_status, exam_id))
        updated = _fetch_exam_detail(conn, exam_id)

    invalidate_exam_caches()
    return jsonify({"message": f"Student slot booking status updated to {new_status}.", "examination": updated}), 200


@admin_bp.route("/examinations/<int:exam_id>/publish", methods=["POST"])
@role_required("Admin")
def publish_results(exam_id):
    with db_transaction() as conn:
        if not conn.execute("SELECT id FROM examinations WHERE id = ?", (exam_id,)).fetchone():
            return err("Examination not found.", 404)
        eval_count = conn.execute(
            "SELECT COUNT(*) FROM evaluations ev JOIN bookings b ON ev.booking_id = b.id JOIN examination_slots s ON b.slot_id = s.id WHERE s.examination_id = ?",
            (exam_id,),
        ).fetchone()[0]
        if eval_count == 0:
            return err("No completed evaluations found for this examination yet.")

        published_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE examinations SET results_published = 1, published_at = ? WHERE id = ?", (published_at, exam_id))
        conn.execute(
            "UPDATE evaluations SET status = 'Published' WHERE id IN (SELECT ev.id FROM evaluations ev JOIN bookings b ON ev.booking_id = b.id JOIN examination_slots s ON b.slot_id = s.id WHERE s.examination_id = ?)",
            (exam_id,),
        )
        updated = _fetch_exam_detail(conn, exam_id)

    try:
        from services.notification_service import send_result_published_notifications
        send_result_published_notifications(exam_id)
    except Exception:
        pass
    invalidate_exam_caches()
    return jsonify({"message": f"Results published for {eval_count} evaluated student(s).", "examination": updated}), 200


def _has_completed_evals(conn, exam_id):
    return conn.execute("SELECT 1 FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE s.examination_id = ? AND b.status = 'Completed' LIMIT 1", (exam_id,)).fetchone() is not None


def _parse_rubric(data, existing=None):
    fallback = existing or {}
    criterion = str(data.get("criterion", fallback.get("criterion", ""))).strip()
    description = str(data.get("description", fallback.get("description") or "")).strip()
    max_marks = parse_float(data.get("max_marks", fallback.get("max_marks", 0)), gt_zero=True)
    weightage = parse_float(data.get("weightage", fallback.get("weightage", 0)))
    if not criterion:
        return None, "Criterion name is required."
    if max_marks is None or weightage is None or weightage < 0:
        return None, "Maximum marks must be > 0 and weightage must be >= 0."
    return (criterion, max_marks, weightage, description), None


@admin_bp.route("/examinations/<int:exam_id>/rubrics", methods=["GET"])
@role_required("Admin")
def list_rubrics(exam_id):
    with open_db() as conn:
        exam_row = conn.execute("SELECT id, title, max_marks FROM examinations WHERE id = ?", (exam_id,)).fetchone()
    if not exam_row:
        return err("Examination not found.", 404)

    cache_key = make_cache_key("rubrics", "exam", exam_id)
    cached = get_cached_json(cache_key)
    if cached is not None:
        return cache_response(cached, "HIT", CACHE_TTL_RUBRICS)

    with open_db() as conn:
        rubric_rows = conn.execute("SELECT * FROM examination_rubrics WHERE examination_id = ? ORDER BY id ASC", (exam_id,)).fetchall()

    payload = {"examination": dict(exam_row), "rubrics": [dict(row) for row in rubric_rows]}
    set_cached_json(cache_key, payload, CACHE_TTL_RUBRICS)
    return cache_response(payload, "MISS", CACHE_TTL_RUBRICS)


@admin_bp.route("/examinations/<int:exam_id>/rubrics", methods=["POST"])
@role_required("Admin")
def create_rubric(exam_id):
    parsed, parse_error = _parse_rubric(request.get_json(silent=True) or {})
    if parse_error:
        return err(parse_error)
    criterion, max_marks, weightage, description = parsed

    with db_transaction() as conn:
        exam = conn.execute("SELECT id, max_marks FROM examinations WHERE id = ?", (exam_id,)).fetchone()
        if not exam:
            return err("Examination not found.", 404)
        if _has_completed_evals(conn, exam_id):
            return err("Rubrics cannot be changed after candidate evaluations have started.", 409)

        existing_sum = conn.execute("SELECT COALESCE(SUM(max_marks), 0) FROM examination_rubrics WHERE examination_id = ?", (exam_id,)).fetchone()[0]
        if existing_sum + max_marks > float(exam["max_marks"]) + 0.0001:
            return err(f"Total rubric marks ({existing_sum + max_marks}) cannot exceed examination maximum marks ({exam['max_marks']}).")

        cur = conn.execute(
            "INSERT INTO examination_rubrics (examination_id, criterion, max_marks, weightage, description) VALUES (?, ?, ?, ?, ?)",
            (exam_id, criterion, max_marks, weightage, description),
        )
        rubric = conn.execute("SELECT * FROM examination_rubrics WHERE id = ?", (cur.lastrowid,)).fetchone()

    invalidate_exam_caches()
    return jsonify({"message": "Rubric criterion added successfully.", "rubric": dict(rubric)}), 201


@admin_bp.route("/rubrics/<int:rubric_id>", methods=["PUT"])
@role_required("Admin")
def update_rubric(rubric_id):
    data = request.get_json(silent=True) or {}
    with db_transaction() as conn:
        rubric = conn.execute("SELECT * FROM examination_rubrics WHERE id = ?", (rubric_id,)).fetchone()
        if not rubric:
            return err("Rubric criterion not found.", 404)
        parsed, parse_error = _parse_rubric(data, dict(rubric))
        if parse_error:
            return err(parse_error)
        criterion, max_marks, weightage, description = parsed

        if _has_completed_evals(conn, rubric["examination_id"]):
            return err("Rubrics cannot be edited after evaluations are completed.", 409)
        exam = conn.execute("SELECT max_marks FROM examinations WHERE id = ?", (rubric["examination_id"],)).fetchone()
        other_sum = conn.execute("SELECT COALESCE(SUM(max_marks), 0) FROM examination_rubrics WHERE examination_id = ? AND id != ?", (rubric["examination_id"], rubric_id)).fetchone()[0]
        if exam and other_sum + max_marks > float(exam["max_marks"]) + 0.0001:
            return err(f"Total rubric marks ({other_sum + max_marks}) cannot exceed examination maximum marks ({exam['max_marks']}).")

        conn.execute("UPDATE examination_rubrics SET criterion = ?, max_marks = ?, weightage = ?, description = ? WHERE id = ?", (criterion, max_marks, weightage, description, rubric_id))
        updated = conn.execute("SELECT * FROM examination_rubrics WHERE id = ?", (rubric_id,)).fetchone()

    invalidate_exam_caches()
    return jsonify({"message": "Rubric criterion updated successfully.", "rubric": dict(updated)}), 200


@admin_bp.route("/rubrics/<int:rubric_id>", methods=["DELETE"])
@role_required("Admin")
def delete_rubric(rubric_id):
    with db_transaction() as conn:
        rubric = conn.execute("SELECT * FROM examination_rubrics WHERE id = ?", (rubric_id,)).fetchone()
        if not rubric:
            return err("Rubric criterion not found.", 404)
        exam_id = rubric["examination_id"]
        if _has_completed_evals(conn, exam_id):
            return err("Rubrics cannot be deleted after evaluations are completed.", 409)
        if conn.execute("SELECT COUNT(*) FROM examination_rubrics WHERE examination_id = ?", (exam_id,)).fetchone()[0] <= 1:
            exam_row = conn.execute("SELECT status FROM examinations WHERE id = ?", (exam_id,)).fetchone()
            if exam_row and exam_row["status"] in ("Booking Open", "Closed", "Completed"):
                return err("An active examination must retain at least one rubric criterion.")
        conn.execute("DELETE FROM examination_rubrics WHERE id = ?", (rubric_id,))

    invalidate_exam_caches()
    return jsonify({"message": "Rubric criterion deleted successfully."}), 200


@admin_bp.route("/slots", methods=["GET"])
@role_required("Admin")
def list_slots():
    search_query = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()
    examination_id = request.args.get("examination_id", "").strip()

    cache_key = make_cache_key("slots", "admin", search_query, status_filter, examination_id)
    cached = get_cached_json(cache_key)
    if cached is not None:
        return cache_response(cached, "HIT", CACHE_TTL_SLOTS)

    sql = """
        SELECT s.id AS slot_id, s.examination_id, s.examiner_id, s.slot_date, s.start_time, s.end_time,
               s.capacity, s.status AS slot_status, s.meeting_link, e.title AS exam_title, e.status AS exam_status,
               c.course_code, c.course_name, u.name AS examiner_name, u.email AS examiner_email,
               (SELECT COUNT(*) FROM bookings b WHERE b.slot_id = s.id AND b.status = 'Booked') AS active_booked_count,
               (SELECT COUNT(*) FROM bookings b WHERE b.slot_id = s.id AND b.status = 'Completed') AS completed_eval_count
        FROM examination_slots s JOIN examinations e ON s.examination_id = e.id JOIN courses c ON e.course_id = c.id JOIN users u ON s.examiner_id = u.id
        WHERE 1=1
    """
    params = []
    if search_query:
        like = f"%{search_query}%"
        sql += " AND (e.title LIKE ? OR c.course_code LIKE ? OR c.course_name LIKE ? OR u.name LIKE ? OR s.slot_date LIKE ?)"
        params.extend([like, like, like, like, like])
    if status_filter in ("Available", "Full", "Cancelled", "Completed"):
        sql += " AND s.status = ?"
        params.append(status_filter)
    if examination_id.isdigit():
        sql += " AND s.examination_id = ?"
        params.append(int(examination_id))
    sql += " ORDER BY s.slot_date DESC, s.start_time DESC"

    with open_db() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()

    slots = []
    for row in rows:
        slot = dict(row)
        slot["available_seats"] = max(0, int(slot["capacity"]) - int(slot["active_booked_count"]))
        slots.append(slot)

    payload = {"slots": slots}
    set_cached_json(cache_key, payload, CACHE_TTL_SLOTS)
    return cache_response(payload, "MISS", CACHE_TTL_SLOTS)


@admin_bp.route("/slots/<int:slot_id>/reassign", methods=["POST"])
@role_required("Admin")
def reassign_slot_examiner(slot_id):
    new_examiner_id = parse_int((request.get_json(silent=True) or {}).get("new_examiner_id"))
    if new_examiner_id is None:
        return err("Please select a valid examiner.")

    with db_transaction() as conn:
        slot = conn.execute("SELECT * FROM examination_slots WHERE id = ?", (slot_id,)).fetchone()
        if not slot:
            return err("Examination slot not found.", 404)
        if new_examiner_id == slot["examiner_id"]:
            return err("Selected examiner is already assigned to this slot.")
        if conn.execute("SELECT COUNT(*) FROM bookings WHERE slot_id = ? AND status = 'Completed'", (slot_id,)).fetchone()[0] > 0:
            return err("Cannot reassign examiner for a slot with completed evaluations.", 409)

        target = conn.execute("SELECT id, name, role, is_active FROM users WHERE id = ?", (new_examiner_id,)).fetchone()
        if not target or target["role"] != "Examiner" or target["is_active"] != 1:
            return err("Target examiner must be an active Examiner.")
        if conn.execute(
            "SELECT id FROM examination_slots WHERE examiner_id = ? AND slot_date = ? AND status != 'Cancelled' AND start_time < ? AND end_time > ? AND id != ? LIMIT 1",
            (new_examiner_id, slot["slot_date"], slot["end_time"], slot["start_time"], slot_id),
        ).fetchone():
            return err("Target examiner already has an overlapping slot at this time.", 409)
        conn.execute("UPDATE examination_slots SET examiner_id = ? WHERE id = ?", (new_examiner_id, slot_id))

    invalidate_exam_caches()
    return jsonify({"message": f"Slot examiner reassigned to {target['name']}."}), 200


@admin_bp.route("/bookings", methods=["GET"])
@role_required("Admin")
def list_bookings():
    search_query = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()
    examination_id = request.args.get("examination_id", "").strip()

    sql = """
        SELECT b.id AS booking_id, b.status AS booking_status, b.booking_date,
               student.id AS student_id, student.name AS student_name, student.email AS student_email, student.student_id_code,
               e.id AS examination_id, e.title AS exam_title, c.course_code, c.course_name,
               s.id AS slot_id, s.slot_date, s.start_time, s.end_time,
               examiner.id AS examiner_id, examiner.name AS examiner_name, ev.total_marks, ev.remarks
        FROM bookings b JOIN users AS student ON b.student_id = student.id JOIN examination_slots s ON b.slot_id = s.id
        JOIN examinations e ON s.examination_id = e.id JOIN courses c ON e.course_id = c.id
        JOIN users AS examiner ON s.examiner_id = examiner.id LEFT JOIN evaluations ev ON b.id = ev.booking_id
        WHERE 1=1
    """
    params = []
    if search_query:
        like = f"%{search_query}%"
        if search_query.isdigit():
            sql += " AND (b.id = ? OR student.name LIKE ? OR student.email LIKE ? OR e.title LIKE ? OR examiner.name LIKE ?)"
            params.extend([int(search_query), like, like, like, like])
        else:
            sql += " AND (student.name LIKE ? OR student.email LIKE ? OR e.title LIKE ? OR examiner.name LIKE ?)"
            params.extend([like, like, like, like])
    if status_filter in ("Booked", "Cancelled", "Completed"):
        sql += " AND b.status = ?"
        params.append(status_filter)
    if examination_id.isdigit():
        sql += " AND e.id = ?"
        params.append(int(examination_id))
    sql += " ORDER BY b.id DESC"

    with open_db() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return jsonify({"bookings": [dict(row) for row in rows]}), 200


@admin_bp.route("/bookings/<int:booking_id>/available-slots", methods=["GET"])
@role_required("Admin")
def reschedule_options(booking_id):
    today = date.today().isoformat()
    now_time = datetime.now().strftime("%H:%M")

    with open_db() as conn:
        booking = conn.execute(
            "SELECT b.id, b.slot_id, s.examination_id FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE b.id = ?",
            (booking_id,),
        ).fetchone()
        if not booking:
            return err("Booking not found.", 404)

        slot_rows = conn.execute(
            """
            SELECT s.id, s.slot_date, s.start_time, s.end_time, s.capacity, u.name AS examiner_name,
                   (SELECT COUNT(*) FROM bookings b2 WHERE b2.slot_id = s.id AND b2.status = 'Booked') AS active_booked_count
            FROM examination_slots s JOIN users u ON s.examiner_id = u.id JOIN examinations e ON s.examination_id = e.id
            WHERE s.examination_id = ? AND s.id != ? AND s.status = 'Available' AND e.status = 'Booking Open'
              AND (s.slot_date > ? OR (s.slot_date = ? AND s.start_time > ?))
              AND s.capacity > (SELECT COUNT(*) FROM bookings b2 WHERE b2.slot_id = s.id AND b2.status = 'Booked')
            ORDER BY s.slot_date ASC, s.start_time ASC
            """,
            (booking["examination_id"], booking["slot_id"], today, today, now_time),
        ).fetchall()

    return jsonify({"slots": [dict(row) for row in slot_rows]}), 200


@admin_bp.route("/bookings/<int:booking_id>/reschedule", methods=["POST"])
@role_required("Admin")
def reschedule_booking(booking_id):
    new_slot_id = parse_int((request.get_json(silent=True) or {}).get("new_slot_id"))
    if new_slot_id is None:
        return err("Please select a valid destination slot.")

    today = date.today().isoformat()
    current_time = datetime.now().strftime("%H:%M")

    with db_transaction() as conn:
        cur_booking = conn.execute("SELECT b.*, s.examination_id FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE b.id = ?", (booking_id,)).fetchone()
        if not cur_booking or cur_booking["status"] != "Booked":
            return err("Only active Booked records can be rescheduled.")
        if new_slot_id == cur_booking["slot_id"]:
            return err("Destination slot cannot be the same as the current slot.")

        dest_slot = conn.execute("SELECT s.*, e.status AS exam_status FROM examination_slots s JOIN examinations e ON s.examination_id = e.id WHERE s.id = ?", (new_slot_id,)).fetchone()
        if not dest_slot:
            return err("Destination slot not found.", 404)
        if dest_slot["examination_id"] != cur_booking["examination_id"]:
            return err("Destination slot belongs to a different examination.")
        if dest_slot["exam_status"] != "Booking Open":
            return err("Destination examination is not open for bookings.")
        if dest_slot["status"] != "Available":
            return err("Destination slot is not available.")
        if dest_slot["slot_date"] < today or (dest_slot["slot_date"] == today and dest_slot["start_time"] <= current_time):
            return err("Cannot reschedule to a past or expired slot.")

        dest_booked = conn.execute("SELECT COUNT(*) FROM bookings WHERE slot_id = ? AND status = 'Booked'", (new_slot_id,)).fetchone()[0]
        if dest_booked >= dest_slot["capacity"]:
            conn.execute("UPDATE examination_slots SET status = 'Full' WHERE id = ?", (new_slot_id,))
            conn.commit()
            return err("Destination slot is already full.", 409)

        old_slot_id = cur_booking["slot_id"]
        previous_dest = conn.execute("SELECT id FROM bookings WHERE student_id = ? AND slot_id = ?", (cur_booking["student_id"], new_slot_id)).fetchone()
        if previous_dest:
            conn.execute("UPDATE bookings SET status = 'Cancelled' WHERE id = ?", (booking_id,))
            conn.execute("UPDATE bookings SET status = 'Booked', marks = NULL, remarks = NULL WHERE id = ?", (previous_dest["id"],))
        else:
            conn.execute("UPDATE bookings SET slot_id = ? WHERE id = ?", (new_slot_id, booking_id))

        old_slot = conn.execute(
            "SELECT s.status, s.capacity, e.status AS exam_status FROM examination_slots s JOIN examinations e ON s.examination_id = e.id WHERE s.id = ?",
            (old_slot_id,),
        ).fetchone()
        if old_slot and old_slot["status"] == "Full" and old_slot["exam_status"] == "Booking Open":
            if conn.execute("SELECT COUNT(*) FROM bookings WHERE slot_id = ? AND status = 'Booked'", (old_slot_id,)).fetchone()[0] < old_slot["capacity"]:
                conn.execute("UPDATE examination_slots SET status = 'Available' WHERE id = ? AND status = 'Full'", (old_slot_id,))
        if dest_booked + 1 >= dest_slot["capacity"]:
            conn.execute("UPDATE examination_slots SET status = 'Full' WHERE id = ? AND status = 'Available'", (new_slot_id,))

    invalidate_exam_caches()
    return jsonify({"message": "Booking rescheduled successfully."}), 200


@admin_bp.route("/reports", methods=["GET"])
@role_required("Admin")
def reports():
    month = request.args.get("month", "").strip()
    date_filter = " WHERE substr(s.slot_date, 1, 7) = ?" if len(month) == 7 else ""
    params = (month,) if len(month) == 7 else ()

    with open_db() as conn:
        exam_rows = conn.execute(
            f"""
            SELECT e.id, e.title, e.exam_type, e.status, e.max_marks, e.exam_date, e.results_published, c.course_code, c.course_name,
                   COUNT(DISTINCT s.id) AS total_slots,
                   COUNT(DISTINCT CASE WHEN b.status = 'Booked' THEN b.id END) AS pending_bookings,
                   COUNT(DISTINCT CASE WHEN b.status = 'Completed' THEN b.id END) AS completed_bookings,
                   COUNT(DISTINCT CASE WHEN b.status = 'Cancelled' THEN b.id END) AS cancelled_bookings,
                   ROUND(AVG(ev.total_marks), 2) AS avg_marks, MAX(ev.total_marks) AS highest_marks, MIN(ev.total_marks) AS lowest_marks
            FROM examinations e JOIN courses c ON e.course_id = c.id LEFT JOIN examination_slots s ON s.examination_id = e.id
            LEFT JOIN bookings b ON b.slot_id = s.id LEFT JOIN evaluations ev ON ev.booking_id = b.id
            {date_filter} GROUP BY e.id ORDER BY e.id DESC
            """,
            params,
        ).fetchall()
        examiner_rows = conn.execute(
            """
            SELECT u.id, u.name, u.email, ep.department, COUNT(DISTINCT s.id) AS slots_created, COUNT(DISTINCT ev.id) AS evaluations_completed
            FROM users u LEFT JOIN examiner_profiles ep ON u.id = ep.user_id LEFT JOIN examination_slots s ON s.examiner_id = u.id
            LEFT JOIN evaluations ev ON ev.examiner_id = u.id WHERE u.role = 'Examiner' GROUP BY u.id ORDER BY evaluations_completed DESC, slots_created DESC
            """
        ).fetchall()

    return jsonify({"month": month or "all", "examinations": [dict(r) for r in exam_rows], "examiners": [dict(r) for r in examiner_rows]}), 200


@admin_bp.route("/reports/monthly/preview", methods=["GET"])
@role_required("Admin")
def monthly_report_preview():
    month = request.args.get("month", "").strip() or None
    output_format = request.args.get("format", "json").strip().lower()
    report_data = generate_monthly_report_data(month)

    if output_format == "html":
        resp = make_response(render_monthly_report_html(report_data), 200)
        resp.headers["Content-Type"] = "text/html; charset=utf-8"
        return resp
    if output_format == "pdf":
        return send_file(io.BytesIO(render_monthly_report_pdf(report_data)), mimetype="application/pdf", as_attachment=True, download_name=f"monthly_report_{report_data['month']}.pdf")
    return jsonify({"report": report_data}), 200


@admin_bp.route("/notifications", methods=["GET"])
@role_required("Admin")
def list_notifications():
    with open_db() as conn:
        rows = conn.execute("SELECT * FROM notification_logs ORDER BY id DESC LIMIT 50").fetchall()
    return jsonify({"notifications": [dict(row) for row in rows]}), 200


@admin_bp.route("/jobs/daily-reminders", methods=["POST"])
@role_required("Admin")
def trigger_daily_reminders():
    from tasks import send_daily_exam_reminders
    days = parse_int((request.get_json(silent=True) or {}).get("days_ahead", 7), minimum=0) or 7
    task_result = send_daily_exam_reminders.apply_async(args=[days])
    return jsonify({"message": "Daily examination reminder job queued.", "task_id": task_result.id}), 202


@admin_bp.route("/jobs/monthly-report", methods=["POST"])
@role_required("Admin")
def trigger_monthly_report():
    from tasks import send_monthly_admin_report
    month = str((request.get_json(silent=True) or {}).get("month", "")).strip() or None
    task_result = send_monthly_admin_report.apply_async(args=[month])
    return jsonify({"message": "Monthly examination report job queued.", "task_id": task_result.id}), 202


@admin_bp.route("/jobs/<task_id>/status", methods=["GET"])
@role_required("Admin")
def celery_job_status(task_id):
    from celery_app import celery
    res = celery.AsyncResult(task_id)
    payload = {"task_id": task_id, "state": res.state}
    if res.successful():
        payload["result"] = res.result
    elif res.failed():
        payload["error"] = str(res.result)
    return jsonify({"job": payload}), 200
