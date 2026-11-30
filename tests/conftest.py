import os
import sys

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


@pytest.fixture
def app_ctx(tmp_path, monkeypatch):
    """Create an isolated Flask V2 app with temporary SQLite DB, exports, reports, and eager Celery."""
    db_path = str(tmp_path / "test_exam.db")
    exports_dir = str(tmp_path / "exports")
    reports_dir = str(tmp_path / "reports")

    monkeypatch.setenv("DATABASE_PATH", db_path)
    monkeypatch.setenv("EXPORTS_DIR", exports_dir)
    monkeypatch.setenv("REPORTS_DIR", reports_dir)
    monkeypatch.setenv("CELERY_TASK_ALWAYS_EAGER", "1")
    monkeypatch.setenv("SMTP_ENABLED", "0")
    monkeypatch.setenv("GOOGLE_CHAT_WEBHOOK_URL", "")
    monkeypatch.setenv("CACHE_ENABLED", "1")

    import app as app_mod
    import celery_app
    import init_db

    celery_app.celery.conf.task_always_eager = True
    celery_app.celery.conf.task_store_eager_result = True

    init_db.seed_demo_data(db_path)
    flask_app = app_mod.create_app(init_db=False)
    flask_app.config["TESTING"] = True

    yield {
        "app": flask_app,
        "client": flask_app.test_client(),
        "db_path": db_path,
        "exports_dir": exports_dir,
        "reports_dir": reports_dir,
    }


def login_headers(client, email, password):
    """Authenticate and return Authorization header dict."""
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert resp.status_code == 200, resp.get_json()
    token = resp.get_json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
