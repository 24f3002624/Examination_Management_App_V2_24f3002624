import csv
from datetime import date
import io

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from database import open_db


def generate_monthly_report_data(year_month=None):
    month = (year_month or date.today().strftime("%Y-%m")).strip()

    with open_db() as conn:
        exams_conducted = conn.execute(
            "SELECT COUNT(DISTINCT e.id) FROM examinations e JOIN examination_slots s ON s.examination_id = e.id WHERE substr(s.slot_date, 1, 7) = ?",
            (month,),
        ).fetchone()[0]
        students_evaluated = conn.execute(
            """
            SELECT COUNT(DISTINCT ev.student_id) FROM evaluations ev
            JOIN bookings b ON ev.booking_id = b.id
            JOIN examination_slots s ON b.slot_id = s.id
            WHERE substr(s.slot_date, 1, 7) = ? OR substr(ev.evaluation_date, 1, 7) = ?
            """,
            (month, month),
        ).fetchone()[0]
        completed = conn.execute(
            "SELECT COUNT(*) FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE b.status = 'Completed' AND substr(s.slot_date, 1, 7) = ?",
            (month,),
        ).fetchone()[0]
        pending = conn.execute(
            "SELECT COUNT(*) FROM bookings b JOIN examination_slots s ON b.slot_id = s.id WHERE b.status = 'Booked' AND substr(s.slot_date, 1, 7) = ?",
            (month,),
        ).fetchone()[0]

        examiner_rows = conn.execute(
            """
            SELECT u.name, u.email, COALESCE(ep.department, 'General') AS department,
                   COUNT(DISTINCT s.id) AS slots_conducted, COUNT(DISTINCT ev.id) AS evaluations_completed
            FROM users u
            LEFT JOIN examiner_profiles ep ON u.id = ep.user_id
            LEFT JOIN examination_slots s ON s.examiner_id = u.id AND substr(s.slot_date, 1, 7) = ?
            LEFT JOIN evaluations ev ON ev.examiner_id = u.id AND substr(ev.evaluation_date, 1, 7) = ?
            WHERE u.role = 'Examiner'
            GROUP BY u.id ORDER BY evaluations_completed DESC, slots_conducted DESC, u.name ASC LIMIT 5
            """,
            (month, month),
        ).fetchall()

        breakdown_rows = conn.execute(
            """
            SELECT c.course_code, e.title, e.exam_type, e.status, COUNT(DISTINCT s.id) AS slot_count,
                   COUNT(DISTINCT CASE WHEN b.status = 'Completed' THEN b.id END) AS completed_count,
                   COUNT(DISTINCT CASE WHEN b.status = 'Booked' THEN b.id END) AS pending_count,
                   ROUND(AVG(ev.total_marks), 2) AS average_marks
            FROM examinations e
            JOIN courses c ON e.course_id = c.id
            JOIN examination_slots s ON s.examination_id = e.id
            LEFT JOIN bookings b ON b.slot_id = s.id
            LEFT JOIN evaluations ev ON ev.booking_id = b.id
            WHERE substr(s.slot_date, 1, 7) = ?
            GROUP BY e.id ORDER BY completed_count DESC, e.title ASC
            """,
            (month,),
        ).fetchall()

    return {
        "month": month,
        "examinations_conducted": exams_conducted,
        "students_evaluated": students_evaluated,
        "completed_bookings": completed,
        "pending_evaluations": pending,
        "most_active_examiners": [dict(row) for row in examiner_rows],
        "exam_breakdown": [dict(row) for row in breakdown_rows],
    }


def render_monthly_report_html(report):
    examiner_rows = ""
    for ex in report["most_active_examiners"]:
        examiner_rows += f"<tr><td>{ex['name']}</td><td>{ex['department']}</td><td>{ex['slots_conducted']}</td><td>{ex['evaluations_completed']}</td></tr>"
    if not examiner_rows:
        examiner_rows = "<tr><td colspan='4'>No examiner activity for this period.</td></tr>"

    exam_rows = ""
    for exam in report["exam_breakdown"]:
        avg = exam["average_marks"] if exam["average_marks"] is not None else "-"
        exam_rows += (
            f"<tr><td>{exam['course_code']}</td><td>{exam['title']}</td><td>{exam['exam_type']}</td>"
            f"<td>{exam['completed_count']}</td><td>{exam['pending_count']}</td><td>{avg}</td></tr>"
        )
    if not exam_rows:
        exam_rows = "<tr><td colspan='6'>No examinations scheduled in this period.</td></tr>"

    return f"""<html><body style="font-family:Arial,sans-serif;color:#212529;line-height:1.5;">
      <h2 style="color:#0d6efd;">Monthly Examination Report ({report['month']})</h2>
      <p><strong>Conducted:</strong> {report['examinations_conducted']} &middot; <strong>Students Evaluated:</strong> {report['students_evaluated']} &middot; <strong>Completed:</strong> {report['completed_bookings']} &middot; <strong>Pending:</strong> {report['pending_evaluations']}</p>
      <h3>Most Active Examiners</h3>
      <table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse;width:100%;margin-bottom:16px;">
        <tr style="background:#f8f9fa;"><th>Examiner</th><th>Department</th><th>Slots</th><th>Evaluations</th></tr>{examiner_rows}
      </table>
      <h3>Examination Breakdown</h3>
      <table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse;width:100%;">
        <tr style="background:#f8f9fa;"><th>Course</th><th>Examination</th><th>Type</th><th>Completed</th><th>Pending</th><th>Avg Marks</th></tr>{exam_rows}
      </table>
    </body></html>"""


def _draw_pdf_section(pdf, page_height, y, heading, lines):
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(50, y, heading)
    y -= 18
    pdf.setFont("Helvetica", 10)
    for line in lines:
        if y < 65:
            pdf.showPage()
            y = page_height - 55
            pdf.setFont("Helvetica", 10)
        pdf.drawString(60, y, line)
        y -= 15
    return y - 10


def render_monthly_report_pdf(report):
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    _, page_height = A4
    y = page_height - 55

    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(50, y, f"Monthly Examination Report - {report['month']}")
    y -= 28

    y = _draw_pdf_section(
        pdf,
        page_height,
        y,
        "Monthly Summary Metrics",
        [
            f"Examinations Conducted: {report['examinations_conducted']}",
            f"Students Evaluated: {report['students_evaluated']}",
            f"Completed Bookings: {report['completed_bookings']}",
            f"Pending Evaluations: {report['pending_evaluations']}",
        ],
    )

    examiner_lines = [
        f"- {x['name']} ({x['department']}): {x['evaluations_completed']} evals, {x['slots_conducted']} slots"
        for x in report["most_active_examiners"]
    ]
    y = _draw_pdf_section(pdf, page_height, y, "Most Active Examiners", examiner_lines)

    exam_lines = [
        f"- {x['course_code']} | {x['title']} ({x['exam_type']}) | Done: {x['completed_count']} | Pending: {x['pending_count']} | Avg: {x['average_marks'] if x['average_marks'] is not None else '-'}"
        for x in report["exam_breakdown"]
    ]
    _draw_pdf_section(pdf, page_height, y, "Examination Breakdown", exam_lines)

    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    return buffer.getvalue()


def render_scorecard_pdf(row, rubric_scores, student_id):
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    _, page_height = A4
    y = page_height - 60

    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(50, y, "Examination Scorecard")
    y -= 26
    pdf.setFont("Helvetica", 10)
    pdf.drawString(50, y, f"Published At: {row['published_at'] or row['evaluation_date']}")
    y -= 24

    student_code = row["student_id_code"] or f"ID #{student_id}"
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(50, y, "Candidate Information")
    y -= 18
    pdf.setFont("Helvetica", 11)
    pdf.drawString(50, y, f"Student: {row['student_name']} ({student_code})")
    y -= 16
    pdf.drawString(50, y, f"Email: {row['student_email']}")
    y -= 24

    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(50, y, "Examination Details")
    y -= 18
    pdf.setFont("Helvetica", 11)
    pdf.drawString(50, y, f"Course: {row['course_code']} - {row['course_name']}")
    y -= 16
    pdf.drawString(50, y, f"Examination: {row['examination_title']} ({row['exam_type']})")
    y -= 16
    pdf.drawString(50, y, f"Date & Time: {row['slot_date']} {row['start_time']} - {row['end_time']}")
    y -= 16
    pdf.drawString(50, y, f"Examiner: {row['examiner_name']}")
    y -= 24

    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(50, y, "Rubric Evaluation Breakdown")
    y -= 18
    pdf.setFont("Helvetica", 11)
    rubric_max_sum = 0.0
    for score in rubric_scores:
        rubric_max_sum += float(score["max_marks"])
        pdf.drawString(60, y, f"- {score['criterion']}: {score['marks_awarded']} / {score['max_marks']}")
        y -= 16

    total_possible = rubric_max_sum if rubric_max_sum > 0 else float(row["max_marks"])
    y -= 8
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(50, y, f"Total Marks Obtained: {row['total_marks']} / {total_possible}")
    y -= 20
    pdf.setFont("Helvetica", 11)
    pdf.drawString(50, y, f"Examiner Remarks: {row['remarks'] or 'N/A'}")

    pdf.showPage()
    pdf.save()
    buffer.seek(0)
    return buffer.getvalue()


def build_student_history_csv(student_id):
    with open_db() as conn:
        student = conn.execute("SELECT id, student_id_code FROM users WHERE id = ?", (student_id,)).fetchone()
        rows = conn.execute(
            """
            SELECT b.status AS booking_status, e.title AS examination_name, e.results_published,
                   c.course_code, c.course_name, s.slot_date, s.start_time, s.end_time,
                   examiner.name AS examiner_name, ev.total_marks
            FROM bookings b
            JOIN examination_slots s ON b.slot_id = s.id
            JOIN examinations e ON s.examination_id = e.id
            JOIN courses c ON e.course_id = c.id
            JOIN users examiner ON s.examiner_id = examiner.id
            LEFT JOIN evaluations ev ON ev.booking_id = b.id
            WHERE b.student_id = ?
            ORDER BY s.slot_date DESC, s.start_time DESC, b.id DESC
            """,
            (student_id,),
        ).fetchall()

    student_code = student["student_id_code"] if (student and student["student_id_code"]) else str(student_id)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Student ID", "Examination Name", "Course", "Examination Date", "Examiner", "Marks Obtained", "Booking Status"])

    for row in rows:
        if row["booking_status"] == "Completed" and row["results_published"] == 1:
            marks = row["total_marks"] if row["total_marks"] is not None else "N/A"
        elif row["booking_status"] == "Completed":
            marks = "Pending Publication"
        else:
            marks = "N/A"

        writer.writerow([
            student_code,
            row["examination_name"],
            f"{row['course_code']} - {row['course_name']}",
            f"{row['slot_date']} {row['start_time']}-{row['end_time']}",
            row["examiner_name"],
            marks,
            row["booking_status"],
        ])

    return output.getvalue(), len(rows)
