from datetime import date, datetime
import io
import os
import uuid

from flask import Blueprint, g, jsonify, request, send_file

from cache import CACHE_TTL_SLOTS, cache_response, get_cached_json, invalidate_exam_caches, make_cache_key, set_cached_json
from database import db_transaction, open_db
from services.auth_service import err, role_required
from services.report_service import render_scorecard_pdf

student_bp = Blueprint("student", __name__, url_prefix="/api/student")


def _check_booking_window(exam_row):
    today = date.today().isoformat()
    exam_status = exam_row["exam_status"] if "exam_status" in exam_row.keys() else exam_row["status"]
    if exam_status != "Booking Open":
        return False, "Booking is not open for this examination."
    if exam_row["slot_booking_start"] and today < exam_row["slot_booking_start"]:
        return False, f"Slot booking opens on {exam_row['slot_booking_start']}."
    if exam_row["slot_booking_end"] and today > exam_row["slot_booking_end"]:
        return False, f"Slot booking deadline passed on {exam_row['slot_booking_end']}."
    return True, None


def _fetch_open_slots_for_exam(conn, exam_id, today, now_time):
    rows = conn.execute(
        """
        SELECT s.id AS slot_id, s.slot_date, s.start_time, s.end_time, s.capacity,
               s.status AS slot_status, s.meeting_link, u.name AS examiner_name,
               (SELECT COUNT(*) FROM bookings b WHERE b.slot_id = s.id AND b.status = 'Booked') AS booked_count
        FROM examination_slots s
        JOIN users u ON s.examiner_id = u.id
        WHERE s.examination_id = ? AND s.status = 'Available'
          AND (s.slot_date > ? OR (s.slot_date = ? AND s.start_time > ?))
          AND s.capacity > (SELECT COUNT(*) FROM bookings b WHERE b.slot_id = s.id AND b.status = 'Booked')
        ORDER BY s.slot_date ASC, s.start_time ASC
        """,
        (exam_id, today, today, now_time),
    ).fetchall()

    slots = []
    for row in rows:
        slot = dict(row)
        slot["available_seats"] = max(0, int(slot["capacity"]) - int(slot["booked_count"]))
        slots.append(slot)
    return slots


def _fetch_student_bookings(student_id, upcoming_only=False):
    today = date.today().isoformat()
    now_time = datetime.now().strftime("%H:%M")
    now_dt = datetime.now()

    sql = """
        SELECT b.id AS booking_id, b.status AS booking_status, b.booking_date,
               e.id AS examination_id, e.title AS exam_title, e.exam_type, e.instructions,
               e.max_marks, e.status AS exam_status, e.slot_booking_end, e.results_published,
               c.course_code, c.course_name, s.id AS slot_id, s.slot_date, s.start_time,
               s.end_time, s.meeting_link, u.name AS examiner_name, ev.total_marks, ev.remarks
        FROM bookings b
        JOIN examination_slots s ON b.slot_id = s.id
        JOIN examinations e ON s.examination_id = e.id
        JOIN courses c ON e.course_id = c.id
        JOIN users u ON s.examiner_id = u.id
        LEFT JOIN evaluations ev ON b.id = ev.booking_id
        WHERE b.student_id = ?
    """
    params = [student_id]
    if upcoming_only:
        sql += " AND b.status = 'Booked' AND (s.slot_date > ? OR (s.slot_date = ? AND s.start_time > ?)) ORDER BY s.slot_date ASC, s.start_time ASC"
        params.extend([today, today, now_time])
    else:
        sql += " ORDER BY s.slot_date DESC, s.start_time DESC, b.id DESC"

    with open_db() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()

    bookings = []
    for row in rows:
        item = dict(row)
        slot_dt = datetime.strptime(f"{item['slot_date']} {item['start_time']}", "%Y-%m-%d %H:%M")
        deadline_ok = not item["slot_booking_end"] or today <= item["slot_booking_end"]
        item["can_cancel"] = item["booking_status"] == "Booked" and now_dt < slot_dt and deadline_ok
        # Keep marks hidden until Admin publishes exam results
        if item["results_published"] != 1:
            item["total_marks"] = None
            item["remarks"] = None
        bookings.append(item)
    return bookings


@student_bp.route("/dashboard", methods=["GET"])
@role_required("Student")
def dashboard():
    student_id = g.current_user["id"]
    today = date.today().isoformat()
    now_time = datetime.now().strftime("%H:%M")

    with open_db() as conn:
        available_exams = conn.execute(
            """
            SELECT COUNT(DISTINCT e.id) FROM examinations e
            JOIN examination_slots s ON s.examination_id = e.id
            WHERE e.status = 'Booking Open'
              AND (e.slot_booking_start IS NULL OR e.slot_booking_start <= ?)
              AND (e.slot_booking_end IS NULL OR e.slot_booking_end >= ?)
              AND s.status = 'Available'
              AND (s.slot_date > ? OR (s.slot_date = ? AND s.start_time > ?))
            """,
            (today, today, today, today, now_time),
        ).fetchone()[0]

        available_slots = conn.execute(
            """
            SELECT COUNT(*) FROM examination_slots s
            JOIN examinations e ON s.examination_id = e.id
            WHERE e.status = 'Booking Open'
              AND (e.slot_booking_start IS NULL OR e.slot_booking_start <= ?)
              AND (e.slot_booking_end IS NULL OR e.slot_booking_end >= ?)
              AND s.status = 'Available'
              AND (s.slot_date > ? OR (s.slot_date = ? AND s.start_time > ?))
              AND s.capacity > (SELECT COUNT(*) FROM bookings b WHERE b.slot_id = s.id AND b.status = 'Booked')
            """,
            (today, today, today, today, now_time),
        ).fetchone()[0]

        upcoming_rows = conn.execute(
            """
            SELECT b.id AS booking_id, e.title AS exam_title, e.exam_type, c.course_code,
                   s.slot_date, s.start_time, s.end_time, s.meeting_link, u.name AS examiner_name
            FROM bookings b
            JOIN examination_slots s ON b.slot_id = s.id
            JOIN examinations e ON s.examination_id = e.id
            JOIN courses c ON e.course_id = c.id
            JOIN users u ON s.examiner_id = u.id
            WHERE b.student_id = ? AND b.status = 'Booked'
              AND (s.slot_date > ? OR (s.slot_date = ? AND s.start_time > ?))
            ORDER BY s.slot_date ASC, s.start_time ASC
            """,
            (student_id, today, today, now_time),
        ).fetchall()

        booked_count = conn.execute("SELECT COUNT(*) FROM bookings WHERE student_id = ? AND status = 'Booked'", (student_id,)).fetchone()[0]
        published_count = conn.execute(
            """
            SELECT COUNT(*) FROM evaluations ev
            JOIN bookings b ON ev.booking_id = b.id
            JOIN examination_slots s ON b.slot_id = s.id
            JOIN examinations e ON s.examination_id = e.id
            WHERE ev.student_id = ? AND e.results_published = 1
            """,
            (student_id,),
        ).fetchone()[0]
        export_rows = conn.execute(
            "SELECT task_id, status, error_message, created_at, completed_at FROM export_jobs WHERE user_id = ? ORDER BY id DESC LIMIT 5",
            (student_id,),
        ).fetchall()

    upcoming_examinations = [dict(row) for row in upcoming_rows]
    return jsonify({
        "stats": {
            "available_examinations": available_exams,
            "available_slots": available_slots,
            "upcoming_examinations": len(upcoming_examinations),
            "booked_slots": booked_count,
            "published_results": published_count,
        },
        "upcoming_examinations": upcoming_examinations,
        "recent_exports": [dict(row) for row in export_rows],
    }), 200


@student_bp.route("/examinations", methods=["GET"])
@role_required("Student")
def list_examinations():
    student_id = g.current_user["id"]
    search_query = request.args.get("q", "").strip()
    course_filter = request.args.get("course_id", "").strip()
    exam_type = request.args.get("exam_type", "").strip()
    today = date.today().isoformat()
    now_time = datetime.now().strftime("%H:%M")

    catalog_key = make_cache_key("student", "catalog", search_query, course_filter, exam_type)
    catalog = get_cached_json(catalog_key)
    cache_status = "HIT" if catalog is not None else "MISS"

    with open_db() as conn:
        if catalog is None:
            course_rows = conn.execute("SELECT id, course_code, course_name FROM courses WHERE status = 'Active' ORDER BY course_code ASC").fetchall()
            sql = """
                SELECT e.*, c.course_code, c.course_name
                FROM examinations e JOIN courses c ON e.course_id = c.id
                WHERE e.status = 'Booking Open' AND c.status = 'Active'
            """
            params = []
            if search_query:
                like = f"%{search_query}%"
                sql += " AND (e.title LIKE ? OR c.course_code LIKE ? OR c.course_name LIKE ? OR e.description LIKE ?)"
                params.extend([like, like, like, like])
            if course_filter.isdigit():
                sql += " AND c.id = ?"
                params.append(int(course_filter))
            if exam_type:
                sql += " AND e.exam_type = ?"
                params.append(exam_type)
            sql += " ORDER BY e.exam_date ASC, e.id DESC"

            examinations = []
            for row in conn.execute(sql, tuple(params)).fetchall():
                exam = dict(row)
                window_open, window_msg = _check_booking_window(exam)
                exam["booking_window_open"] = window_open
                exam["booking_window_message"] = window_msg
                exam["slots"] = _fetch_open_slots_for_exam(conn, exam["id"], today, now_time)
                rubric_rows = conn.execute(
                    "SELECT id, criterion, max_marks, weightage, description FROM examination_rubrics WHERE examination_id = ? ORDER BY id ASC",
                    (exam["id"],),
                ).fetchall()
                exam["rubrics"] = [dict(r) for r in rubric_rows]
                examinations.append(exam)

            catalog = {"examinations": examinations, "courses": [dict(r) for r in course_rows]}
            set_cached_json(catalog_key, catalog, ttl=CACHE_TTL_SLOTS)

        booked_rows = conn.execute(
            "SELECT DISTINCT s.examination_id FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE b.student_id = ? AND b.status IN ('Booked', 'Completed')",
            (student_id,),
        ).fetchall()

    booked_exam_ids = {row["examination_id"] for row in booked_rows}
    student_exams = []
    for exam in catalog["examinations"]:
        exam_copy = dict(exam)
        exam_copy["already_booked"] = exam["id"] in booked_exam_ids
        student_exams.append(exam_copy)

    return cache_response({"examinations": student_exams, "courses": catalog["courses"]}, cache_status, CACHE_TTL_SLOTS)


@student_bp.route("/book/<int:slot_id>", methods=["POST"])
@role_required("Student")
def book_slot(slot_id):
    student_id = g.current_user["id"]
    today = date.today().isoformat()
    now_time = datetime.now().strftime("%H:%M")

    # db_transaction uses BEGIN IMMEDIATE so two concurrent requests cannot overbook the last seat
    with db_transaction() as conn:
        slot = conn.execute(
            """
            SELECT s.*, e.status AS exam_status, e.slot_booking_start, e.slot_booking_end
            FROM examination_slots s JOIN examinations e ON s.examination_id = e.id WHERE s.id = ?
            """,
            (slot_id,),
        ).fetchone()
        if not slot:
            return err("Examination slot not found.", 404)
        if slot["slot_date"] < today or (slot["slot_date"] == today and slot["start_time"] <= now_time):
            return err("This examination slot has already started or expired.")

        window_open, window_msg = _check_booking_window(slot)
        if not window_open:
            return err(window_msg)
        if slot["status"] != "Available":
            return err("This slot is not available for booking.", 409)

        existing = conn.execute(
            "SELECT b.id FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE b.student_id = ? AND s.examination_id = ? AND b.status IN ('Booked', 'Completed') LIMIT 1",
            (student_id, slot["examination_id"]),
        ).fetchone()
        if existing:
            return err("You already have a booking for this examination.", 409)

        booked_count = conn.execute("SELECT COUNT(*) FROM bookings WHERE slot_id = ? AND status = 'Booked'", (slot_id,)).fetchone()[0]
        if booked_count >= slot["capacity"]:
            conn.execute("UPDATE examination_slots SET status = 'Full' WHERE id = ?", (slot_id,))
            conn.commit()
            return err("This slot has reached full capacity.", 409)

        previous = conn.execute("SELECT id, status FROM bookings WHERE student_id = ? AND slot_id = ?", (student_id, slot_id)).fetchone()
        if previous:
            if previous["status"] != "Cancelled":
                return err("This booking cannot be reactivated.", 409)
            conn.execute(
                "UPDATE bookings SET status = 'Booked', marks = NULL, remarks = NULL, booking_date = CURRENT_TIMESTAMP WHERE id = ? AND status = 'Cancelled'",
                (previous["id"],),
            )
            booking_id = previous["id"]
        else:
            booking_id = conn.execute("INSERT INTO bookings (student_id, slot_id, status) VALUES (?, ?, 'Booked')", (student_id, slot_id)).lastrowid

        if booked_count + 1 >= slot["capacity"]:
            conn.execute("UPDATE examination_slots SET status = 'Full' WHERE id = ? AND status = 'Available'", (slot_id,))

    invalidate_exam_caches()
    try:
        from services.notification_service import send_booking_notification
        send_booking_notification(booking_id, "booked")
    except Exception:
        pass

    return jsonify({"message": "Examination slot booked successfully.", "booking_id": booking_id}), 201


@student_bp.route("/bookings", methods=["GET"])
@role_required("Student")
def list_bookings():
    return jsonify({"bookings": _fetch_student_bookings(g.current_user["id"], upcoming_only=False)}), 200


@student_bp.route("/upcoming", methods=["GET"])
@role_required("Student")
def upcoming():
    return jsonify({"bookings": _fetch_student_bookings(g.current_user["id"], upcoming_only=True)}), 200


@student_bp.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
@role_required("Student")
def cancel_booking(booking_id):
    student_id = g.current_user["id"]
    today = date.today().isoformat()

    with db_transaction() as conn:
        booking = conn.execute(
            """
            SELECT b.id, b.slot_id, b.status AS booking_status, s.slot_date, s.start_time,
                   s.capacity, s.status AS slot_status, e.status AS exam_status, e.slot_booking_end
            FROM bookings b
            JOIN examination_slots s ON b.slot_id = s.id
            JOIN examinations e ON s.examination_id = e.id
            WHERE b.id = ? AND b.student_id = ?
            """,
            (booking_id, student_id),
        ).fetchone()
        if not booking:
            return err("Booking not found.", 404)
        if booking["booking_status"] != "Booked":
            return err("This booking cannot be cancelled.")

        slot_dt = datetime.strptime(f"{booking['slot_date'].strip()} {booking['start_time'].strip()}", "%Y-%m-%d %H:%M")
        if datetime.now() >= slot_dt:
            return err("The cancellation deadline for this slot has passed.")
        if booking["slot_booking_end"] and today > booking["slot_booking_end"]:
            return err(f"Booking cancellation deadline ({booking['slot_booking_end']}) has passed.")

        conn.execute("UPDATE bookings SET status = 'Cancelled' WHERE id = ?", (booking_id,))
        if booking["slot_status"] == "Full" and booking["exam_status"] == "Booking Open":
            active_count = conn.execute("SELECT COUNT(*) FROM bookings WHERE slot_id = ? AND status = 'Booked'", (booking["slot_id"],)).fetchone()[0]
            if active_count < booking["capacity"]:
                conn.execute("UPDATE examination_slots SET status = 'Available' WHERE id = ? AND status = 'Full'", (booking["slot_id"],))

    invalidate_exam_caches()
    try:
        from services.notification_service import send_booking_notification
        send_booking_notification(booking_id, "cancelled")
    except Exception:
        pass

    return jsonify({"message": "Booking cancelled successfully."}), 200
