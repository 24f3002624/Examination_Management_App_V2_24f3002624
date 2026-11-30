from datetime import date, datetime, timedelta
import os

from celery_app import celery
from config import Config
from database import db_transaction, open_db
from services.notification_service import send_email, send_google_chat_message
from services.report_service import (
    build_student_history_csv,
    generate_monthly_report_data,
    render_monthly_report_html,
    render_monthly_report_pdf,
)


@celery.task(name="tasks.send_daily_exam_reminders")
def send_daily_exam_reminders(days_ahead=7):
    today = date.today()
    today_iso = today.isoformat()
    end_date = (today + timedelta(days=max(int(days_ahead), 0))).isoformat()

    with open_db() as conn:
        bookings = conn.execute(
            """
            SELECT b.id AS booking_id, u.id AS student_id, u.name AS student_name, u.email AS student_email,
                   e.title AS examination_name, e.instructions, c.course_code,
                   s.slot_date, s.start_time, s.end_time, s.meeting_link, examiner.name AS examiner_name
            FROM bookings b
            JOIN users u ON b.student_id = u.id
            JOIN examination_slots s ON b.slot_id = s.id
            JOIN examinations e ON s.examination_id = e.id
            JOIN courses c ON e.course_id = c.id
            JOIN users examiner ON s.examiner_id = examiner.id
            WHERE b.status = 'Booked' AND u.is_active = 1 AND s.slot_date >= ? AND s.slot_date <= ?
            ORDER BY s.slot_date ASC, s.start_time ASC
            """,
            (today_iso, end_date),
        ).fetchall()

    chat_lines = []
    for row in bookings:
        subject = f"Examination Reminder: {row['examination_name']} ({row['slot_date']})"
        text = (
            f"Hello {row['student_name']}, reminder for {row['course_code']} - {row['examination_name']} "
            f"on {row['slot_date']} ({row['start_time']}-{row['end_time']}) with {row['examiner_name']}."
        )
        html = f"<h3>Upcoming Examination Reminder</h3><p>{text}</p><p><strong>Instructions:</strong> {row['instructions'] or 'None'}</p>"
        send_email(row["student_email"], subject, html, text, user_id=row["student_id"], notification_type="daily_reminder")
        chat_lines.append(f"- {row['student_name']} | {row['examination_name']} on {row['slot_date']} {row['start_time']} (Examiner: {row['examiner_name']})")

    if chat_lines:
        chat_message = f"*Daily Examination Reminders ({today_iso} to {end_date}):*\n" + "\n".join(chat_lines)
    else:
        chat_message = f"*Daily Examination Reminders ({today_iso}):* No upcoming booked examinations in range."

    chat_status = send_google_chat_message(chat_message, notification_type="daily_reminder", subject=f"Daily Examination Reminders ({today_iso})")
    return {"reminders_sent": len(bookings), "window_start": today_iso, "window_end": end_date, "google_chat_status": chat_status}


@celery.task(name="tasks.send_monthly_admin_report")
def send_monthly_admin_report(year_month=None):
    if year_month is None:
        today = date.today()
        # On the 1st of a month, report on the previous month
        year_month = (today - timedelta(days=1)).strftime("%Y-%m") if today.day == 1 else today.strftime("%Y-%m")

    report = generate_monthly_report_data(year_month)
    pdf_bytes = render_monthly_report_pdf(report)

    reports_dir = os.environ.get("REPORTS_DIR", Config.REPORTS_DIR)
    os.makedirs(reports_dir, exist_ok=True)
    report_filename = f"monthly_report_{report['month']}.pdf"
    report_path = os.path.join(reports_dir, report_filename)
    with open(report_path, "wb") as pdf_file:
        pdf_file.write(pdf_bytes)

    with open_db() as conn:
        admin = conn.execute("SELECT id, email FROM users WHERE role = 'Admin' LIMIT 1").fetchone()
    admin_id = admin["id"] if admin else None
    admin_email = admin["email"] if admin else Config.ADMIN_EMAIL

    summary = (
        f"Monthly Report ({report['month']}): Conducted={report['examinations_conducted']}, "
        f"Evaluated={report['students_evaluated']}, Completed={report['completed_bookings']}, Pending={report['pending_evaluations']}"
    )
    email_status = send_email(
        admin_email,
        f"Monthly Examination Report - {report['month']}",
        render_monthly_report_html(report),
        summary,
        attachment_bytes=pdf_bytes,
        attachment_filename=report_filename,
        user_id=admin_id,
        notification_type="monthly_report",
    )
    return {
        "month": report["month"],
        "email_status": email_status,
        "recipient": admin_email,
        "report_path": report_path,
        "metrics": {
            "examinations_conducted": report["examinations_conducted"],
            "students_evaluated": report["students_evaluated"],
            "completed_bookings": report["completed_bookings"],
            "pending_evaluations": report["pending_evaluations"],
        },
    }


@celery.task(name="tasks.export_student_history_csv", bind=True)
def export_student_history_csv(self, student_id):
    task_id = self.request.id or "manual-export"
    with db_transaction() as conn:
        conn.execute("UPDATE export_jobs SET status = 'Processing' WHERE task_id = ?", (task_id,))
        student = conn.execute("SELECT id, name, email FROM users WHERE id = ?", (student_id,)).fetchone()

    try:
        csv_text, row_count = build_student_history_csv(student_id)
        exports_dir = os.environ.get("EXPORTS_DIR", Config.EXPORTS_DIR)
        os.makedirs(exports_dir, exist_ok=True)
        file_path = os.path.join(exports_dir, f"exam_history_student_{student_id}_{task_id}.csv")
        with open(file_path, "w", encoding="utf-8", newline="") as csv_file:
            csv_file.write(csv_text)

        completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with db_transaction() as conn:
            conn.execute(
                "UPDATE export_jobs SET status = 'Completed', file_path = ?, completed_at = ? WHERE task_id = ?",
                (file_path, completed_at, task_id),
            )
        if student:
            send_email(
                student["email"],
                "Your Examination History CSV Export is Ready",
                f"<p>Hello <strong>{student['name']}</strong>, your CSV export ({row_count} record(s)) is ready.</p>",
                f"Your examination history CSV export ({row_count} records) is ready to download.",
                user_id=student_id,
                notification_type="csv_export",
            )
        return {"task_id": task_id, "status": "Completed", "row_count": row_count, "file_path": file_path}
    except Exception as exc:
        with db_transaction() as conn:
            conn.execute("UPDATE export_jobs SET status = 'Failed', error_message = ? WHERE task_id = ?", (str(exc), task_id))
        raise
