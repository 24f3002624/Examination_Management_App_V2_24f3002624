from datetime import date, datetime, time
import math

from flask import Blueprint, g, jsonify, request

from cache import CACHE_TTL_EXAMS, CACHE_TTL_SLOTS, cache_response, get_cached_json, invalidate_exam_caches, make_cache_key, set_cached_json
from database import db_transaction, open_db
from services.auth_service import err, parse_int, role_required

examiner_bp = Blueprint("examiner", __name__, url_prefix="/api/examiner")


def _is_examiner_assigned(conn, exam_id, examiner_id):
    assigned_count = conn.execute("SELECT COUNT(*) FROM examination_examiners WHERE examination_id = ?", (exam_id,)).fetchone()[0]
    if assigned_count == 0:
        return True
    row = conn.execute("SELECT 1 FROM examination_examiners WHERE examination_id = ? AND examiner_id = ? LIMIT 1", (exam_id, examiner_id)).fetchone()
    return row is not None


def _check_slot_creation_window(exam_row):
    if exam_row["status"] != "Slot Creation":
        return "Slots can only be created or modified while the examination is in Slot Creation status."
    today = date.today().isoformat()
    if exam_row["slot_creation_start"] and today < exam_row["slot_creation_start"]:
        return f"Slot creation period opens on {exam_row['slot_creation_start']}."
    if exam_row["slot_creation_end"] and today > exam_row["slot_creation_end"]:
        return f"Slot creation period closed on {exam_row['slot_creation_end']}."
    return None


def _validate_slot_payload(data, exam_row):
    slot_date = str(data.get("slot_date", "")).strip()
    start_time = str(data.get("start_time", "")).strip()
    end_time = str(data.get("end_time", "")).strip()
    meeting_link = str(data.get("meeting_link", "")).strip()
    capacity = parse_int(data.get("capacity", 0), minimum=1)

    if not slot_date or not start_time or not end_time:
        return None, "Slot date, start time, and end time are required."
    if capacity is None:
        return None, "Capacity must be a positive integer."

    try:
        parsed_date = date.fromisoformat(slot_date)
        parsed_start = time.fromisoformat(start_time)
        parsed_end = time.fromisoformat(end_time)
        if parsed_date.isoformat() != slot_date or parsed_start.strftime("%H:%M") != start_time or parsed_end.strftime("%H:%M") != end_time:
            raise ValueError
    except ValueError:
        return None, "Use YYYY-MM-DD for slot_date and HH:MM for times."

    now = datetime.now()
    if parsed_date < date.today():
        return None, "Slot date cannot be in the past."
    if parsed_date == date.today() and parsed_start <= now.time().replace(second=0, microsecond=0):
        return None, "Slot start time must be later than the current time."
    if parsed_end <= parsed_start:
        return None, "End time must be later than start time."
    if exam_row["exam_date"] and slot_date != exam_row["exam_date"]:
        return None, f"Slot date must match the examination date ({exam_row['exam_date']})."

    return {
        "slot_date": slot_date,
        "start_time": start_time,
        "end_time": end_time,
        "capacity": capacity,
        "meeting_link": meeting_link,
    }, None


def _slot_overlaps(conn, examiner_id, parsed_slot, exclude_slot_id=None):
    sql = "SELECT id FROM examination_slots WHERE examiner_id = ? AND slot_date = ? AND status != 'Cancelled' AND start_time < ? AND end_time > ?"
    params = [examiner_id, parsed_slot["slot_date"], parsed_slot["end_time"], parsed_slot["start_time"]]
    if exclude_slot_id is not None:
        sql += " AND id != ?"
        params.append(exclude_slot_id)
    return conn.execute(sql + " LIMIT 1", tuple(params)).fetchone() is not None


@examiner_bp.route("/dashboard", methods=["GET"])
@role_required("Examiner")
def dashboard():
    examiner_id = g.current_user["id"]
    with open_db() as conn:
        assigned_exams = conn.execute(
            """
            SELECT COUNT(DISTINCT e.id) FROM examinations e
            LEFT JOIN examination_examiners ee ON e.id = ee.examination_id AND ee.examiner_id = ?
            LEFT JOIN examination_slots s ON e.id = s.examination_id AND s.examiner_id = ?
            WHERE ee.examiner_id IS NOT NULL OR s.examiner_id IS NOT NULL
            """,
            (examiner_id, examiner_id),
        ).fetchone()[0]
        created_slots = conn.execute("SELECT COUNT(*) FROM examination_slots WHERE examiner_id = ?", (examiner_id,)).fetchone()[0]
        booked_students = conn.execute(
            "SELECT COUNT(*) FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE s.examiner_id = ? AND b.status = 'Booked'",
            (examiner_id,),
        ).fetchone()[0]
        completed_evals = conn.execute("SELECT COUNT(*) FROM evaluations WHERE examiner_id = ?", (examiner_id,)).fetchone()[0]
        pending_rows = conn.execute(
            """
            SELECT b.id AS booking_id, u.name AS student_name, u.email AS student_email,
                   e.title AS examination_title, s.slot_date, s.start_time, s.end_time
            FROM bookings b
            JOIN users u ON b.student_id = u.id
            JOIN examination_slots s ON b.slot_id = s.id
            JOIN examinations e ON s.examination_id = e.id
            WHERE s.examiner_id = ? AND b.status = 'Booked'
            ORDER BY s.slot_date ASC, s.start_time ASC LIMIT 10
            """,
            (examiner_id,),
        ).fetchall()

    return jsonify({
        "stats": {
            "assigned_examinations": assigned_exams,
            "created_slots": created_slots,
            "booked_students": booked_students,
            "pending_evaluations": booked_students,
            "completed_evaluations": completed_evals,
        },
        "pending_candidates": [dict(row) for row in pending_rows],
    }), 200


@examiner_bp.route("/examinations", methods=["GET"])
@role_required("Examiner")
def assigned_examinations():
    examiner_id = g.current_user["id"]
    cache_key = make_cache_key("exams", "examiner", examiner_id)
    cached = get_cached_json(cache_key)
    if cached is not None:
        return cache_response(cached, "HIT", CACHE_TTL_EXAMS)

    with open_db() as conn:
        exam_rows = conn.execute(
            """
            SELECT DISTINCT e.*, c.course_code, c.course_name,
                (SELECT COUNT(*) FROM examination_slots s2 WHERE s2.examination_id = e.id AND s2.examiner_id = ?) AS my_slot_count,
                (SELECT COUNT(*) FROM bookings b2 JOIN examination_slots s2 ON b2.slot_id = s2.id
                 WHERE s2.examination_id = e.id AND s2.examiner_id = ? AND b2.status = 'Booked') AS my_pending_evaluations
            FROM examinations e
            JOIN courses c ON e.course_id = c.id
            LEFT JOIN examination_examiners ee ON e.id = ee.examination_id
            LEFT JOIN examination_slots s ON e.id = s.examination_id AND s.examiner_id = ?
            WHERE ee.examiner_id = ? OR s.examiner_id = ?
               OR (NOT EXISTS (SELECT 1 FROM examination_examiners ee2 WHERE ee2.examination_id = e.id) AND e.status = 'Slot Creation')
            ORDER BY e.id DESC
            """,
            (examiner_id, examiner_id, examiner_id, examiner_id, examiner_id),
        ).fetchall()

        exams = []
        for row in exam_rows:
            exam = dict(row)
            rubric_rows = conn.execute("SELECT * FROM examination_rubrics WHERE examination_id = ? ORDER BY id ASC", (exam["id"],)).fetchall()
            exam["rubrics"] = [dict(r) for r in rubric_rows]
            exams.append(exam)

    payload = {"examinations": exams}
    set_cached_json(cache_key, payload, CACHE_TTL_EXAMS)
    return cache_response(payload, "MISS", CACHE_TTL_EXAMS)


@examiner_bp.route("/examinations/<int:exam_id>/complete", methods=["POST"])
@role_required("Examiner")
def complete_examination(exam_id):
    examiner_id = g.current_user["id"]
    with db_transaction() as conn:
        exam = conn.execute("SELECT * FROM examinations WHERE id = ?", (exam_id,)).fetchone()
        if not exam:
            return err("Examination not found.", 404)

        has_slots = conn.execute("SELECT 1 FROM examination_slots WHERE examination_id = ? AND examiner_id = ? LIMIT 1", (exam_id, examiner_id)).fetchone()
        if not _is_examiner_assigned(conn, exam_id, examiner_id) and not has_slots:
            return err("You are not assigned to this examination.", 403)
        if exam["status"] not in ("Booking Open", "Closed"):
            return err(f"Examination cannot be marked Completed from {exam['status']} status.")

        pending_count = conn.execute(
            "SELECT COUNT(*) FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE s.examination_id = ? AND b.status = 'Booked'",
            (exam_id,),
        ).fetchone()[0]
        if pending_count > 0:
            return err(f"{pending_count} booked student(s) still require evaluation before completion.", 409)

        conn.execute("UPDATE examinations SET status = 'Completed' WHERE id = ?", (exam_id,))
        conn.execute("UPDATE examination_slots SET status = 'Completed' WHERE examination_id = ? AND status IN ('Available', 'Full')", (exam_id,))

    invalidate_exam_caches()
    return jsonify({"message": "Examination marked as Completed."}), 200


@examiner_bp.route("/slots", methods=["GET"])
@role_required("Examiner")
def list_slots():
    examiner_id = g.current_user["id"]
    cache_key = make_cache_key("slots", "examiner", examiner_id)
    cached = get_cached_json(cache_key)
    if cached is not None:
        return cache_response(cached, "HIT", CACHE_TTL_SLOTS)

    with open_db() as conn:
        rows = conn.execute(
            """
            SELECT s.*, e.title AS exam_title, e.status AS exam_status, e.exam_type,
                   e.slot_creation_start, e.slot_creation_end, c.course_code, c.course_name,
                   (SELECT COUNT(*) FROM bookings b WHERE b.slot_id = s.id) AS total_booking_records,
                   (SELECT COUNT(*) FROM bookings b WHERE b.slot_id = s.id AND b.status = 'Booked') AS active_booked_count
            FROM examination_slots s
            JOIN examinations e ON s.examination_id = e.id
            JOIN courses c ON e.course_id = c.id
            WHERE s.examiner_id = ?
            ORDER BY s.slot_date ASC, s.start_time ASC
            """,
            (examiner_id,),
        ).fetchall()

    slots = []
    for row in rows:
        slot = dict(row)
        slot["available_seats"] = max(0, int(slot["capacity"]) - int(slot["active_booked_count"]))
        slot["can_edit"] = slot["exam_status"] == "Slot Creation" and slot["total_booking_records"] == 0
        slots.append(slot)

    payload = {"slots": slots}
    set_cached_json(cache_key, payload, CACHE_TTL_SLOTS)
    return cache_response(payload, "MISS", CACHE_TTL_SLOTS)


@examiner_bp.route("/slots", methods=["POST"])
@role_required("Examiner")
def create_slot():
    examiner_id = g.current_user["id"]
    data = request.get_json(silent=True) or {}
    exam_id = parse_int(data.get("examination_id"))
    if exam_id is None:
        return err("Please select a valid examination.")

    with db_transaction() as conn:
        exam = conn.execute("SELECT * FROM examinations WHERE id = ?", (exam_id,)).fetchone()
        if not exam:
            return err("Examination not found.", 404)
        if not _is_examiner_assigned(conn, exam_id, examiner_id):
            return err("You are not assigned to this examination.", 403)

        window_error = _check_slot_creation_window(exam)
        if window_error:
            return err(window_error)

        parsed, slot_error = _validate_slot_payload(data, exam)
        if slot_error:
            return err(slot_error)
        if _slot_overlaps(conn, examiner_id, parsed):
            return err("This slot overlaps with one of your existing slots.", 409)

        cur = conn.execute(
            "INSERT INTO examination_slots (examination_id, examiner_id, slot_date, start_time, end_time, capacity, status, meeting_link) VALUES (?, ?, ?, ?, ?, ?, 'Available', ?)",
            (exam_id, examiner_id, parsed["slot_date"], parsed["start_time"], parsed["end_time"], parsed["capacity"], parsed["meeting_link"]),
        )
        created_slot = conn.execute("SELECT * FROM examination_slots WHERE id = ?", (cur.lastrowid,)).fetchone()

    invalidate_exam_caches()
    return jsonify({"message": "Examination slot created successfully.", "slot": dict(created_slot)}), 201


@examiner_bp.route("/slots/<int:slot_id>", methods=["PUT"])
@role_required("Examiner")
def update_slot(slot_id):
    examiner_id = g.current_user["id"]
    data = request.get_json(silent=True) or {}

    with db_transaction() as conn:
        slot = conn.execute(
            """
            SELECT s.*, e.status AS exam_status, e.exam_date, e.slot_creation_start, e.slot_creation_end
            FROM examination_slots s JOIN examinations e ON s.examination_id = e.id WHERE s.id = ? AND s.examiner_id = ?
            """,
            (slot_id, examiner_id),
        ).fetchone()
        if not slot:
            return err("Examination slot not found.", 404)
        if conn.execute("SELECT COUNT(*) FROM bookings WHERE slot_id = ?", (slot_id,)).fetchone()[0] > 0:
            return err("Slots with existing booking records cannot be updated.", 409)

        exam_info = {
            "status": slot["exam_status"],
            "exam_date": slot["exam_date"],
            "slot_creation_start": slot["slot_creation_start"],
            "slot_creation_end": slot["slot_creation_end"],
        }
        window_error = _check_slot_creation_window(exam_info)
        if window_error:
            return err(window_error)

        merged_data = {
            "slot_date": data.get("slot_date", slot["slot_date"]),
            "start_time": data.get("start_time", slot["start_time"]),
            "end_time": data.get("end_time", slot["end_time"]),
            "capacity": data.get("capacity", slot["capacity"]),
            "meeting_link": data.get("meeting_link", slot["meeting_link"]),
        }
        parsed, slot_error = _validate_slot_payload(merged_data, exam_info)
        if slot_error:
            return err(slot_error)
        if _slot_overlaps(conn, examiner_id, parsed, exclude_slot_id=slot_id):
            return err("This slot overlaps with one of your existing slots.", 409)

        conn.execute(
            "UPDATE examination_slots SET slot_date = ?, start_time = ?, end_time = ?, capacity = ?, meeting_link = ? WHERE id = ? AND examiner_id = ?",
            (parsed["slot_date"], parsed["start_time"], parsed["end_time"], parsed["capacity"], parsed["meeting_link"], slot_id, examiner_id),
        )
        updated_slot = conn.execute("SELECT * FROM examination_slots WHERE id = ?", (slot_id,)).fetchone()

    invalidate_exam_caches()
    return jsonify({"message": "Examination slot updated successfully.", "slot": dict(updated_slot)}), 200


@examiner_bp.route("/slots/<int:slot_id>", methods=["DELETE"])
@role_required("Examiner")
def delete_slot(slot_id):
    examiner_id = g.current_user["id"]
    with db_transaction() as conn:
        slot = conn.execute(
            "SELECT s.id, e.status AS exam_status FROM examination_slots s JOIN examinations e ON s.examination_id = e.id WHERE s.id = ? AND s.examiner_id = ?",
            (slot_id, examiner_id),
        ).fetchone()
        if not slot:
            return err("Examination slot not found.", 404)
        if conn.execute("SELECT COUNT(*) FROM bookings WHERE slot_id = ?", (slot_id,)).fetchone()[0] > 0:
            return err("Slots with existing booking records cannot be deleted.", 409)
        if slot["exam_status"] != "Slot Creation":
            return err("Slots can only be removed while examination is in Slot Creation stage.")
        conn.execute("DELETE FROM examination_slots WHERE id = ? AND examiner_id = ?", (slot_id, examiner_id))

    invalidate_exam_caches()
    return jsonify({"message": "Examination slot deleted successfully."}), 200


@examiner_bp.route("/candidates", methods=["GET"])
@role_required("Examiner")
def list_candidates():
    examiner_id = g.current_user["id"]
    exam_id = request.args.get("examination_id", "").strip()
    status_filter = request.args.get("status", "").strip()

    sql = """
        SELECT b.id AS booking_id, b.status AS booking_status, b.booking_date,
               u.id AS student_id, u.name AS student_name, u.email AS student_email, u.student_id_code,
               e.id AS examination_id, e.title AS examination_title, e.exam_type,
               e.max_marks AS exam_max_marks, e.results_published, c.course_code,
               s.id AS slot_id, s.slot_date, s.start_time, s.end_time,
               ev.id AS evaluation_id, ev.total_marks, ev.remarks, ev.evaluation_date, ev.status AS evaluation_status
        FROM bookings b
        JOIN users u ON b.student_id = u.id
        JOIN examination_slots s ON b.slot_id = s.id
        JOIN examinations e ON s.examination_id = e.id
        JOIN courses c ON e.course_id = c.id
        LEFT JOIN evaluations ev ON b.id = ev.booking_id
        WHERE s.examiner_id = ? AND b.status IN ('Booked', 'Completed')
    """
    params = [examiner_id]
    if exam_id.isdigit():
        sql += " AND e.id = ?"
        params.append(int(exam_id))
    if status_filter in ("Booked", "Completed"):
        sql += " AND b.status = ?"
        params.append(status_filter)
    sql += " ORDER BY s.slot_date ASC, s.start_time ASC, u.name ASC"

    with open_db() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
        rubrics_by_exam = {}
        candidates = []

        for row in rows:
            candidate = dict(row)
            current_exam_id = candidate["examination_id"]
            if current_exam_id not in rubrics_by_exam:
                rubric_rows = conn.execute("SELECT * FROM examination_rubrics WHERE examination_id = ? ORDER BY id ASC", (current_exam_id,)).fetchall()
                rubrics_by_exam[current_exam_id] = [dict(r) for r in rubric_rows]
            candidate["rubrics"] = rubrics_by_exam[current_exam_id]

            if candidate["evaluation_id"]:
                score_rows = conn.execute(
                    """
                    SELECT es.rubric_id, es.marks_awarded, er.criterion, er.max_marks
                    FROM evaluation_scores es JOIN examination_rubrics er ON es.rubric_id = er.id
                    WHERE es.evaluation_id = ? ORDER BY er.id ASC
                    """,
                    (candidate["evaluation_id"],),
                ).fetchall()
                candidate["rubric_scores"] = [dict(sc) for sc in score_rows]
            else:
                candidate["rubric_scores"] = []
            candidates.append(candidate)

    return jsonify({"candidates": candidates}), 200


@examiner_bp.route("/evaluate/<int:booking_id>", methods=["POST"])
@role_required("Examiner")
def evaluate_candidate(booking_id):
    examiner_id = g.current_user["id"]
    data = request.get_json(silent=True) or {}
    remarks = str(data.get("remarks", "")).strip()

    with db_transaction() as conn:
        booking = conn.execute(
            """
            SELECT b.id AS booking_id, b.student_id, b.status AS booking_status,
                   s.examiner_id, e.id AS examination_id, e.results_published
            FROM bookings b
            JOIN examination_slots s ON b.slot_id = s.id
            JOIN examinations e ON s.examination_id = e.id
            WHERE b.id = ? AND s.examiner_id = ?
            """,
            (booking_id, examiner_id),
        ).fetchone()
        if not booking:
            return err("Candidate not found in your assigned slots.", 404)
        if booking["booking_status"] != "Booked":
            return err("Only booked candidates can be evaluated.", 409)

        rubrics = conn.execute(
            "SELECT id, criterion, max_marks FROM examination_rubrics WHERE examination_id = ? ORDER BY id ASC",
            (booking["examination_id"],),
        ).fetchall()
        if not rubrics:
            return err("Examination rubrics must be configured before evaluating candidates.")

        raw_scores = data.get("scores")
        score_map = {}
        if isinstance(raw_scores, dict):
            for key, value in raw_scores.items():
                score_map[str(key)] = value
        elif isinstance(raw_scores, list):
            for entry in raw_scores:
                if isinstance(entry, dict) and "rubric_id" in entry:
                    score_map[str(entry["rubric_id"])] = entry.get("marks_awarded")
        else:
            return err("Rubric scores are required for evaluation.")

        parsed_scores = []
        total_sum = 0.0
        for rubric in rubrics:
            rubric_key = str(rubric["id"])
            if rubric_key not in score_map:
                return err(f"Marks for rubric '{rubric['criterion']}' are required.")
            try:
                awarded = float(score_map[rubric_key])
                if not math.isfinite(awarded) or awarded < 0 or awarded > float(rubric["max_marks"]):
                    raise ValueError
            except (TypeError, ValueError):
                return err(f"Marks for '{rubric['criterion']}' must be between 0 and {rubric['max_marks']}.")
            parsed_scores.append((rubric["id"], awarded))
            total_sum += awarded

        computed_total = round(total_sum, 2)
        if "total_marks" in data and data["total_marks"] not in (None, ""):
            try:
                explicit_total = float(data["total_marks"])
            except (TypeError, ValueError):
                return err("Total marks must be a valid number.")
            if abs(explicit_total - computed_total) > 0.01:
                return err("Total marks must equal the sum of rubric scores.")

        eval_status = "Published" if booking["results_published"] == 1 else "Submitted"
        cur = conn.execute(
            "INSERT INTO evaluations (booking_id, student_id, examiner_id, total_marks, remarks, status) VALUES (?, ?, ?, ?, ?, ?)",
            (booking_id, booking["student_id"], examiner_id, computed_total, remarks, eval_status),
        )
        evaluation_id = cur.lastrowid

        for rubric_id, marks_awarded in parsed_scores:
            conn.execute("INSERT INTO evaluation_scores (evaluation_id, rubric_id, marks_awarded) VALUES (?, ?, ?)", (evaluation_id, rubric_id, marks_awarded))

        conn.execute("UPDATE bookings SET status = 'Completed', marks = ?, remarks = ? WHERE id = ? AND status = 'Booked'", (computed_total, remarks, booking_id))

    invalidate_exam_caches()
    return jsonify({
        "message": "Candidate evaluation submitted successfully.",
        "evaluation": {"id": evaluation_id, "booking_id": booking_id, "total_marks": computed_total, "remarks": remarks, "status": eval_status},
    }), 201
