from email.message import EmailMessage
import os
import smtplib

import requests

from config import Config
from database import db_transaction, open_db


def _log_notification(user_id, channel, notification_type, recipient, subject, message, status):
    with db_transaction() as conn:
        conn.execute(
            "INSERT INTO notification_logs (user_id, channel, notification_type, recipient, subject, message, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, channel, notification_type, recipient, subject, message, status),
        )


def send_email(
    to_email,
    subject,
    html_body,
    text_body="",
    attachment_bytes=None,
    attachment_filename=None,
    user_id=None,
    notification_type="email",
    log_message=None,
):
    smtp_enabled = os.environ.get("SMTP_ENABLED", "1" if Config.SMTP_ENABLED else "0") == "1"
    smtp_host = os.environ.get("SMTP_HOST", Config.SMTP_HOST)
    smtp_port = int(os.environ.get("SMTP_PORT", str(Config.SMTP_PORT)))
    smtp_user = os.environ.get("SMTP_USERNAME", Config.SMTP_USERNAME)
    smtp_pass = os.environ.get("SMTP_PASSWORD", Config.SMTP_PASSWORD)
    smtp_tls = os.environ.get("SMTP_USE_TLS", "1" if Config.SMTP_USE_TLS else "0") == "1"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("SMTP_FROM_EMAIL", Config.SMTP_FROM_EMAIL)
    msg["To"] = to_email
    msg.set_content(text_body or "Please view this message in an HTML email client.")
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    if attachment_bytes and attachment_filename:
        msg.add_attachment(attachment_bytes, maintype="application", subtype="pdf", filename=attachment_filename)

    status = "Logged"
    if smtp_enabled and smtp_host:
        try:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=4) as server:
                if smtp_tls:
                    server.starttls()
                if smtp_user and smtp_pass:
                    server.login(smtp_user, smtp_pass)
                server.send_message(msg)
                status = "Sent"
        except Exception:
            # Record as Logged when local SMTP/MailHog is not running
            status = "Logged"

    saved_summary = log_message if log_message is not None else (text_body or subject)
    _log_notification(user_id, "email", notification_type, to_email, subject, saved_summary, status)
    return status


def send_google_chat_message(text_message, user_id=None, notification_type="daily_reminder", subject="Google Chat Reminder"):
    webhook_url = os.environ.get("GOOGLE_CHAT_WEBHOOK_URL", Config.GOOGLE_CHAT_WEBHOOK_URL).strip()
    status = "Logged"
    if webhook_url:
        try:
            resp = requests.post(webhook_url, json={"text": text_message}, timeout=5)
            status = "Sent" if 200 <= resp.status_code < 300 else "Failed"
        except Exception:
            status = "Failed"

    recipient = webhook_url or "google-chat-webhook-unconfigured"
    _log_notification(user_id, "google_chat", notification_type, recipient, subject, text_message, status)
    return status


def send_booking_notification(booking_id, event_type="booked"):
    with open_db() as conn:
        row = conn.execute(
            """
            SELECT b.id AS booking_id, u.id AS student_id, u.name AS student_name, u.email AS student_email,
                   e.title AS exam_title, e.instructions, c.course_code, s.slot_date, s.start_time, s.end_time,
                   s.meeting_link, examiner.name AS examiner_name
            FROM bookings b
            JOIN users u ON b.student_id = u.id
            JOIN examination_slots s ON b.slot_id = s.id
            JOIN examinations e ON s.examination_id = e.id
            JOIN courses c ON e.course_id = c.id
            JOIN users examiner ON s.examiner_id = examiner.id
            WHERE b.id = ?
            """,
            (booking_id,),
        ).fetchone()
    if not row:
        return

    action = "Confirmed" if event_type == "booked" else "Cancelled"
    subject = f"Examination Slot {action}: {row['exam_title']}"
    text = (
        f"Hello {row['student_name']}, your booking (#{row['booking_id']}) for "
        f"{row['course_code']} - {row['exam_title']} on {row['slot_date']} "
        f"({row['start_time']}-{row['end_time']}) is {action.lower()}."
    )
    html = f"<h3>Booking {action}</h3><p>{text}</p><p><strong>Examiner:</strong> {row['examiner_name']} | <strong>Link:</strong> {row['meeting_link'] or 'TBA'}</p>"
    send_email(row["student_email"], subject, html, text, user_id=row["student_id"], notification_type=f"booking_{event_type}")


def send_result_published_notifications(exam_id):
    with open_db() as conn:
        rows = conn.execute(
            """
            SELECT ev.total_marks, ev.remarks, u.id AS student_id, u.name AS student_name, u.email AS student_email,
                   e.title AS exam_title, e.max_marks, c.course_code
            FROM evaluations ev
            JOIN bookings b ON ev.booking_id = b.id
            JOIN examination_slots s ON b.slot_id = s.id
            JOIN examinations e ON s.examination_id = e.id
            JOIN courses c ON e.course_id = c.id
            JOIN users u ON ev.student_id = u.id
            WHERE e.id = ?
            """,
            (exam_id,),
        ).fetchall()

    for row in rows:
        subject = f"Results Published: {row['course_code']} - {row['exam_title']}"
        text = (
            f"Hello {row['student_name']}, results for {row['course_code']} - {row['exam_title']} "
            f"are published. Marks: {row['total_marks']} / {row['max_marks']}. Remarks: {row['remarks'] or 'N/A'}."
        )
        html = f"<h3>Examination Results Published</h3><p>{text}</p>"
        send_email(row["student_email"], subject, html, text, user_id=row["student_id"], notification_type="result_published")


def send_examiner_credentials_email(examiner_id, name, email, temp_password, status="Active"):
    subject = "Your Examination Management Portal Examiner Account"
    text = f"Hello {name}, an Administrator created your Examiner account ({status}). Email: {email} Password: {temp_password}"
    html = (
        f"<h3>Examiner Account Created</h3>"
        f"<p>Hello <strong>{name}</strong>, your Examiner account is ready ({status}).</p>"
        f"<p><strong>Email:</strong> {email}<br><strong>Initial Password:</strong> {temp_password}</p>"
    )
    # Keep plaintext password out of notification_logs
    send_email(
        email,
        subject,
        html,
        text,
        user_id=examiner_id,
        notification_type="examiner_credentials",
        log_message=f"Onboarding login credentials email dispatched to {email} ({status}).",
    )
