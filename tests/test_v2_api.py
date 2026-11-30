from datetime import date, timedelta
import sqlite3
import threading

import pytest

from tests.conftest import login_headers


def _register_student(client, name, email, password="Password@123", code="24f3009999"):
    resp = client.post(
        "/api/auth/register",
        json={
            "name": name,
            "email": email,
            "password": password,
            "role": "Student",
            "contact_details": "+91-9000000000",
            "student_id_code": code,
        },
    )
    assert resp.status_code == 201, resp.get_json()
    return login_headers(client, email, password)


def test_db_schema_single_admin_and_v1_migration(tmp_path):
    import database
    import init_db

    db_path = str(tmp_path / "schema_test.db")
    init_db.initialize_database(db_path)

    conn = database.get_db_connection(db_path)
    try:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        expected_tables = {
            "users",
            "examiner_profiles",
            "courses",
            "examinations",
            "examination_examiners",
            "examination_rubrics",
            "examination_slots",
            "bookings",
            "evaluations",
            "evaluation_scores",
            "export_jobs",
            "notification_logs",
        }
        assert expected_tables.issubset(tables)

        # Single superuser Admin constraint must block a second Admin row
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO users (name, email, password, role, is_active)
                VALUES ('Second Admin', 'admin2@example.com', 'hash', 'Admin', 1)
                """
            )
    finally:
        conn.close()

    # Legacy V1 DB shape migration check
    v1_db = str(tmp_path / "legacy_v1.db")
    legacy_conn = sqlite3.connect(v1_db)
    legacy_conn.executescript(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            role TEXT NOT NULL,
            contact_details TEXT
        );
        CREATE TABLE courses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_code TEXT NOT NULL UNIQUE,
            course_name TEXT NOT NULL,
            description TEXT,
            status TEXT DEFAULT 'Active'
        );
        CREATE TABLE examinations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            exam_type TEXT NOT NULL,
            duration_minutes INTEGER NOT NULL,
            max_marks REAL NOT NULL,
            exam_date TEXT NOT NULL,
            status TEXT DEFAULT 'Draft'
        );
        """
    )
    legacy_conn.commit()
    legacy_conn.close()

    init_db.initialize_database(v1_db)
    migrated = database.get_db_connection(v1_db)
    try:
        user_cols = {r["name"] for r in migrated.execute("PRAGMA table_info(users)").fetchall()}
        exam_cols = {r["name"] for r in migrated.execute("PRAGMA table_info(examinations)").fetchall()}
        assert {"is_active", "student_id_code"}.issubset(user_cols)
        assert {"results_published", "slot_creation_start", "slot_booking_end"}.issubset(exam_cols)
        assert migrated.execute("SELECT COUNT(*) FROM users WHERE role = 'Admin'").fetchone()[0] == 1
    finally:
        migrated.close()


def test_auth_rbac_profile_and_token_revocation(app_ctx):
    client = app_ctx["client"]

    # Non-student self-registration rejected
    bad_reg = client.post(
        "/api/auth/register",
        json={
            "name": "Fake Examiner",
            "email": "fakeex@example.com",
            "password": "Password@123",
            "role": "Examiner",
        },
    )
    assert bad_reg.status_code == 403

    stu_hdr = _register_student(client, "Ananya Nair", "ananya@example.com", code="24f3000555")
    assert client.get("/api/admin/dashboard", headers=stu_hdr).status_code == 403
    assert client.get("/api/examiner/dashboard", headers=stu_hdr).status_code == 403

    me = client.get("/api/auth/me", headers=stu_hdr)
    assert me.status_code == 200
    assert me.get_json()["user"]["email"] == "ananya@example.com"

    # Update profile and confirm change
    upd = client.put(
        "/api/profile",
        headers=stu_hdr,
        json={"name": "Ananya R. Nair", "contact_details": "+91-9888877777"},
    )
    assert upd.status_code == 200
    assert upd.get_json()["user"]["name"] == "Ananya R. Nair"

    # Logout blacklists JWT token in Redis
    out = client.post("/api/auth/logout", headers=stu_hdr)
    assert out.status_code == 200
    assert client.get("/api/auth/me", headers=stu_hdr).status_code == 401


def test_admin_lifecycle_rubrics_reassign_and_reschedule(app_ctx):
    client = app_ctx["client"]
    adm_hdr = login_headers(client, "admin@example.com", "Admin@123")
    ex1_hdr = login_headers(client, "examiner@example.com", "Examiner@123")
    ex2_hdr = login_headers(client, "meera.examiner@example.com", "Examiner@123")
    stu_hdr = _register_student(client, "Karan Mehta", "karan@example.com", code="24f3000666")

    ex_rows = client.get("/api/admin/examiners", headers=adm_hdr).get_json()["examiners"]
    ex1_id = next(e["id"] for e in ex_rows if e["email"] == "examiner@example.com")
    ex2_id = next(e["id"] for e in ex_rows if e["email"] == "meera.examiner@example.com")

    # Create Course & Examination in Draft
    c_resp = client.post(
        "/api/admin/courses",
        headers=adm_hdr,
        json={"course_code": "BSCS3001", "course_name": "System Architecture", "status": "Active"},
    )
    assert c_resp.status_code == 201
    course_id = c_resp.get_json()["course"]["id"]

    today = date.today()
    exam_date = (today + timedelta(days=5)).isoformat()
    e_resp = client.post(
        "/api/admin/examinations",
        headers=adm_hdr,
        json={
            "course_id": course_id,
            "title": "System Architecture Demo",
            "exam_type": "Project Demo",
            "duration_minutes": 30,
            "max_marks": 50,
            "exam_date": exam_date,
            "slot_creation_start": today.isoformat(),
            "slot_creation_end": (today + timedelta(days=2)).isoformat(),
            "slot_booking_start": today.isoformat(),
            "slot_booking_end": (today + timedelta(days=4)).isoformat(),
            "status": "Draft",
            "examiner_ids": [ex1_id, ex2_id],
        },
    )
    assert e_resp.status_code == 201
    exam_id = e_resp.get_json()["examination"]["id"]

    # Search examinations by numeric ID
    by_id = client.get(f"/api/admin/examinations?q={exam_id}", headers=adm_hdr).get_json()["examinations"]
    assert any(item["id"] == exam_id for item in by_id)

    # Admin onboarding a new Examiner dispatches credentials notification log safely
    new_ex = client.post(
        "/api/admin/examiners",
        headers=adm_hdr,
        json={
            "name": "Dr. Kavya Menon",
            "email": "kavya.examiner@example.com",
            "password": "TempPass@123",
            "department": "Mathematics",
        },
    )
    assert new_ex.status_code == 201
    notifs = client.get("/api/admin/notifications", headers=adm_hdr).get_json()["notifications"]
    cred_logs = [n for n in notifs if n["notification_type"] == "examiner_credentials" and n["recipient"] == "kavya.examiner@example.com"]
    assert len(cred_logs) == 1
    assert "TempPass@123" not in cred_logs[0]["message"]

    # Add Rubrics and validate max marks cap
    assert (
        client.post(
            f"/api/admin/examinations/{exam_id}/rubrics",
            headers=adm_hdr,
            json={"criterion": "Design", "max_marks": 30, "weightage": 60},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/admin/examinations/{exam_id}/rubrics",
            headers=adm_hdr,
            json={"criterion": "OverCap", "max_marks": 25, "weightage": 40},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/admin/examinations/{exam_id}/rubrics",
            headers=adm_hdr,
            json={"criterion": "Code Quality", "max_marks": 20, "weightage": 40},
        ).status_code
        == 201
    )

    # Booking cannot open with 0 slots
    assert (
        client.post(
            f"/api/admin/examinations/{exam_id}/booking-window",
            headers=adm_hdr,
            json={"action": "open"},
        ).status_code
        == 400
    )

    # Open slot creation; examiners create slots
    assert (
        client.post(
            f"/api/admin/examinations/{exam_id}/slot-creation",
            headers=adm_hdr,
            json={"action": "open"},
        ).status_code
        == 200
    )
    s1 = client.post(
        "/api/examiner/slots",
        headers=ex1_hdr,
        json={
            "examination_id": exam_id,
            "slot_date": (today + timedelta(days=5)).isoformat(),
            "start_time": "09:00",
            "end_time": "09:30",
            "capacity": 2,
        },
    )
    assert s1.status_code == 201
    slot1_id = s1.get_json()["slot"]["id"]

    s2 = client.post(
        "/api/examiner/slots",
        headers=ex1_hdr,
        json={
            "examination_id": exam_id,
            "slot_date": (today + timedelta(days=5)).isoformat(),
            "start_time": "11:00",
            "end_time": "11:30",
            "capacity": 2,
        },
    )
    assert s2.status_code == 201
    slot2_id = s2.get_json()["slot"]["id"]

    # Admin reassigns slot2 to Examiner 2
    reas = client.post(
        f"/api/admin/slots/{slot2_id}/reassign",
        headers=adm_hdr,
        json={"new_examiner_id": ex2_id},
    )
    assert reas.status_code == 200

    # Open booking and Student books slot1
    assert (
        client.post(
            f"/api/admin/examinations/{exam_id}/booking-window",
            headers=adm_hdr,
            json={"action": "open"},
        ).status_code
        == 200
    )
    bk = client.post(f"/api/student/book/{slot1_id}", headers=stu_hdr)
    assert bk.status_code == 201
    booking_id = bk.get_json()["booking_id"]

    # Admin reschedules Student from slot1 to slot2
    opts = client.get(f"/api/admin/bookings/{booking_id}/available-slots", headers=adm_hdr)
    assert opts.status_code == 200
    assert any(opt["id"] == slot2_id for opt in opts.get_json()["slots"])
    resc = client.post(
        f"/api/admin/bookings/{booking_id}/reschedule",
        headers=adm_hdr,
        json={"new_slot_id": slot2_id},
    )
    assert resc.status_code == 200

    # Examiner 2 evaluates candidate; results hidden before Admin publishes
    cands = client.get(f"/api/examiner/candidates?examination_id={exam_id}", headers=ex2_hdr).get_json()["candidates"]
    assert len(cands) == 1
    rubrics = cands[0]["rubrics"]
    ev = client.post(
        f"/api/examiner/evaluate/{booking_id}",
        headers=ex2_hdr,
        json={
            "scores": [
                {"rubric_id": rubrics[0]["id"], "marks_awarded": 27},
                {"rubric_id": rubrics[1]["id"], "marks_awarded": 18},
            ],
            "remarks": "Clean API separation and locking.",
        },
    )
    assert ev.status_code == 201
    assert ev.get_json()["evaluation"]["total_marks"] == 45.0

    # Student results hidden pre-publish
    res_pre = client.get("/api/student/results", headers=stu_hdr).get_json()["results"]
    assert all(r["booking_id"] != booking_id for r in res_pre)

    # Admin publishes results -> visible + PDF scorecard works
    pub = client.post(f"/api/admin/examinations/{exam_id}/publish", headers=adm_hdr)
    assert pub.status_code == 200

    res_post = client.get("/api/student/results", headers=stu_hdr).get_json()["results"]
    mine = [r for r in res_post if r["booking_id"] == booking_id]
    assert len(mine) == 1 and mine[0]["total_marks"] == 45.0

    with client.get(f"/api/student/results/{booking_id}/scorecard", headers=stu_hdr) as pdf_resp:
        assert pdf_resp.status_code == 200
        assert pdf_resp.data.startswith(b"%PDF")


def test_concurrent_slot_booking_capacity_locking(app_ctx):
    """Ensure SQLite BEGIN IMMEDIATE prevents overbooking under concurrent threads."""
    flask_app = app_ctx["app"]
    client = app_ctx["client"]
    adm_hdr = login_headers(client, "admin@example.com", "Admin@123")
    ex1_hdr = login_headers(client, "examiner@example.com", "Examiner@123")

    # Find Exam 2 (currently Slot Creation) from demo seed
    exams = client.get("/api/admin/examinations?status=Slot Creation", headers=adm_hdr).get_json()["examinations"]
    exam_id = exams[0]["id"]
    today = date.today()
    # Adjust booking window to include today so students can book right away
    client.put(
        f"/api/admin/examinations/{exam_id}",
        headers=adm_hdr,
        json={
            "course_id": exams[0]["course_id"],
            "title": exams[0]["title"],
            "exam_type": exams[0]["exam_type"],
            "duration_minutes": exams[0]["duration_minutes"],
            "max_marks": exams[0]["max_marks"],
            "exam_date": exams[0]["exam_date"],
            "slot_creation_start": exams[0]["slot_creation_start"],
            "slot_creation_end": exams[0]["slot_creation_end"],
            "slot_booking_start": today.isoformat(),
            "slot_booking_end": (today + timedelta(days=6)).isoformat(),
        },
    )

    slot_resp = client.post(
        "/api/examiner/slots",
        headers=ex1_hdr,
        json={
            "examination_id": exam_id,
            "slot_date": (today + timedelta(days=7)).isoformat(),
            "start_time": "16:00",
            "end_time": "16:30",
            "capacity": 1,
        },
    )
    assert slot_resp.status_code == 201
    slot_id = slot_resp.get_json()["slot"]["id"]

    assert (
        client.post(
            f"/api/admin/examinations/{exam_id}/booking-window",
            headers=adm_hdr,
            json={"action": "open"},
        ).status_code
        == 200
    )

    student_headers_list = [
        _register_student(client, f"Race Student {i}", f"race{i}@example.com", code=f"24f30088{i}")
        for i in range(5)
    ]

    statuses = []
    lock = threading.Lock()
    barrier = threading.Barrier(len(student_headers_list))

    def worker(hdr):
        worker_client = flask_app.test_client()
        barrier.wait()
        r = worker_client.post(f"/api/student/book/{slot_id}", headers=hdr)
        with lock:
            statuses.append(r.status_code)

    threads = [threading.Thread(target=worker, args=(hdr,)) for hdr in student_headers_list]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert statuses.count(201) == 1
    assert statuses.count(409) == 4


def test_redis_caching_and_invalidation(app_ctx):
    client = app_ctx["client"]
    adm_hdr = login_headers(client, "admin@example.com", "Admin@123")

    r1 = client.get("/api/public/examinations")
    assert r1.status_code == 200
    assert r1.headers.get("X-Cache") == "MISS"

    r2 = client.get("/api/public/examinations")
    assert r2.status_code == 200
    assert r2.headers.get("X-Cache") == "HIT"

    # Write invalidates exam caches
    assert client.post("/api/admin/cache/clear", headers=adm_hdr).status_code == 200
    r3 = client.get("/api/public/examinations")
    assert r3.headers.get("X-Cache") == "MISS"


def test_celery_csv_export_reminders_and_monthly_report(app_ctx):
    client = app_ctx["client"]
    adm_hdr = login_headers(client, "admin@example.com", "Admin@123")
    stu_hdr = login_headers(client, "student@example.com", "Student@123")

    # 1. Student CSV export
    exp = client.post("/api/student/exports/history", headers=stu_hdr)
    assert exp.status_code == 202
    tid = exp.get_json()["job"]["task_id"]

    stat = client.get(f"/api/student/exports/{tid}/status", headers=stu_hdr)
    assert stat.status_code == 200 and stat.get_json()["job"]["status"] == "Completed"

    with client.get(f"/api/student/exports/{tid}/download", headers=stu_hdr) as csv_resp:
        assert csv_resp.status_code == 200
        lines = csv_resp.data.decode("utf-8-sig").splitlines()
    assert lines[0] == "Student ID,Examination Name,Course,Examination Date,Examiner,Marks Obtained,Booking Status"
    assert len(lines) >= 2

    # 2. Admin daily reminders -> email + Google Chat logs
    rem = client.post("/api/admin/jobs/daily-reminders", json={"days_ahead": 7}, headers=adm_hdr)
    assert rem.status_code == 202
    rem_tid = rem.get_json()["task_id"]
    assert client.get(f"/api/admin/jobs/{rem_tid}/status", headers=adm_hdr).get_json()["job"]["state"] == "SUCCESS"

    notifs = client.get("/api/admin/notifications", headers=adm_hdr).get_json()["notifications"]
    channels = {n["channel"] for n in notifs}
    assert {"email", "google_chat"}.issubset(channels)

    # 3. Admin monthly report -> HTML & PDF previews
    rep = client.post("/api/admin/jobs/monthly-report", json={}, headers=adm_hdr)
    assert rep.status_code == 202
    html_prev = client.get("/api/admin/reports/monthly/preview?format=html", headers=adm_hdr)
    assert html_prev.status_code == 200 and b"<html" in html_prev.data.lower()

    with client.get("/api/admin/reports/monthly/preview?format=pdf", headers=adm_hdr) as pdf_prev:
        assert pdf_prev.status_code == 200 and pdf_prev.data.startswith(b"%PDF")
