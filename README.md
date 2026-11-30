# Examination Management Portal

Web application for scheduling viva, practical, and project examinations across Admin, Examiner, and Student roles.

## Stack

- **Backend:** Python, Flask REST API, PyJWT, SQLite3
- **Frontend:** Vue 3, Vue Router 4, Bootstrap 5, Chart.js
- **Cache & Background Jobs:** Redis, Celery Worker & Celery Beat, ReportLab (PDF), CSV export, SMTP / Google Chat notifications

## Setup & Run

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Initialize database with demo data:
   ```bash
   python init_db.py --reset --demo
   ```
3. Start Redis on `127.0.0.1:6379`.
4. Start Flask app:
   ```bash
   python app.py
   ```
   Open http://127.0.0.1:5000.
5. Start Celery Worker and Beat in separate terminals:
   - Windows:
     ```bash
     celery -A celery_app.celery worker --loglevel=info --pool=solo
     celery -A celery_app.celery beat --loglevel=info
     ```
   - Linux / macOS:
     ```bash
     celery -A celery_app.celery worker --loglevel=info
     celery -A celery_app.celery beat --loglevel=info
     ```

## Demo Accounts

| Role | Email | Password |
| --- | --- | --- |
| Admin | `admin@example.com` | `Admin@123` |
| Examiner 1 | `examiner@example.com` | `Examiner@123` |
| Examiner 2 | `meera.examiner@example.com` | `Examiner@123` |
| Student | `student@example.com` | `Student@123` |

## Tests

```bash
pytest -v
```
