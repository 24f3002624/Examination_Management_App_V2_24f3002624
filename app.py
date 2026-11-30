import os
from flask import Flask, jsonify, render_template, request
from cache import CACHE_TTL_EXAMS, cache_response, get_cache_stats, get_cached_json, make_cache_key, set_cached_json
from config import Config
from database import open_db
from init_db import initialize_database
from routes.admin import admin_bp
from routes.auth import auth_bp
from routes.examiner import examiner_bp
from routes.student import student_bp


def create_app(init_db=True):
    app = Flask(__name__)
    app.config.from_object(Config)
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", Config.SECRET_KEY)

    if init_db:
        initialize_database()

    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(examiner_bp)
    app.register_blueprint(student_bp)

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/public/examinations", methods=["GET"])
    def public_examinations():
        cache_key = make_cache_key("exams", "public")
        cached = get_cached_json(cache_key)
        if cached is not None:
            return cache_response(cached, "HIT", CACHE_TTL_EXAMS)

        with open_db() as conn:
            rows = conn.execute(
                """
                SELECT e.id, e.title, e.exam_type, e.exam_date, e.duration_minutes,
                       e.max_marks, e.status, c.course_code, c.course_name,
                       (SELECT COUNT(*) FROM examination_slots s WHERE s.examination_id = e.id AND s.status = 'Available') AS available_slots
                FROM examinations e
                JOIN courses c ON e.course_id = c.id
                WHERE c.status = 'Active' AND e.status IN ('Slot Creation', 'Booking Open')
                ORDER BY e.exam_date ASC, e.id DESC
                LIMIT 12
                """
            ).fetchall()

        payload = {"examinations": [dict(row) for row in rows]}
        set_cached_json(cache_key, payload, CACHE_TTL_EXAMS)
        return cache_response(payload, "MISS", CACHE_TTL_EXAMS)

    @app.route("/api/health", methods=["GET"])
    def health():
        db_ok = False
        try:
            with open_db() as conn:
                conn.execute("SELECT 1").fetchone()
            db_ok = True
        except Exception:
            db_ok = False

        status_code = 200 if db_ok else 503
        return jsonify({"status": "ok" if db_ok else "degraded", "database": db_ok, "redis": get_cache_stats()}), status_code

    @app.errorhandler(404)
    def handle_404(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "API endpoint not found."}), 404
        # Non-API 404s return the Vue SPA shell so client-side routes work on refresh
        return render_template("index.html"), 200

    @app.errorhandler(405)
    def handle_405(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "HTTP method not allowed."}), 405
        return err

    @app.errorhandler(500)
    def handle_500(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Internal server error."}), 500
        return err

    return app


app = create_app(init_db=True)

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
