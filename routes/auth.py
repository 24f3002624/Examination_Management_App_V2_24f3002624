from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from cache import revoke_token
from database import db_transaction, open_db
from services.auth_service import EMAIL_REGEX, create_access_token, err, token_required

auth_bp = Blueprint("auth", __name__, url_prefix="/api")


def _serialize_user_with_profile(conn, user_dict):
    result = dict(user_dict)
    if result["role"] == "Examiner":
        profile = conn.execute(
            "SELECT contact_details, department, qualification, status FROM examiner_profiles WHERE user_id = ?",
            (result["id"],),
        ).fetchone()
        if profile:
            result["examiner_profile"] = dict(profile)
        else:
            result["examiner_profile"] = {
                "contact_details": result.get("contact_details", ""),
                "department": "",
                "qualification": "",
                "status": "Active" if result.get("is_active") == 1 else "Inactive",
            }
    return result


@auth_bp.route("/auth/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    role = str(data.get("role", "Student")).strip()
    contact = str(data.get("contact_details", "")).strip()
    student_id_code = str(data.get("student_id_code", "")).strip()

    if role != "Student":
        return err("Only Students can self-register. Examiners are added by Admin.", 403)
    if not name or not email or not password:
        return err("Name, email, and password are required.")
    if not EMAIL_REGEX.match(email):
        return err("Please provide a valid email address.")
    if len(password) < 8:
        return err("Password must contain at least 8 characters.")

    with db_transaction() as conn:
        if conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
            return err("An account with this email already exists.", 409)

        cur = conn.execute(
            "INSERT INTO users (name, email, password, role, contact_details, student_id_code, is_active) VALUES (?, ?, ?, 'Student', ?, ?, 1)",
            (name, email, generate_password_hash(password), contact, student_id_code),
        )
        new_user = conn.execute(
            "SELECT id, name, email, role, contact_details, student_id_code, is_active, created_at FROM users WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()

    return jsonify({"message": "Registration successful. You can now log in.", "user": dict(new_user)}), 201


@auth_bp.route("/auth/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    if not email or not password:
        return err("Email and password are required.")

    with open_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if not user or not check_password_hash(user["password"], password):
            return err("Invalid email or password.", 401)
        if user["is_active"] != 1:
            return err("Your account has been deactivated. Contact the Administrator.", 403)

        if user["role"] == "Examiner":
            prof = conn.execute("SELECT status FROM examiner_profiles WHERE user_id = ?", (user["id"],)).fetchone()
            if prof and prof["status"] != "Active":
                return err("Your examiner profile is inactive. Contact the Administrator.", 403)

        user_dict = {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "role": user["role"],
            "contact_details": user["contact_details"],
            "student_id_code": user["student_id_code"],
            "is_active": user["is_active"],
            "created_at": user["created_at"],
        }
        payload_user = _serialize_user_with_profile(conn, user_dict)

    access_token, expires_in = create_access_token(user)
    return jsonify({"access_token": access_token, "token_type": "Bearer", "expires_in": expires_in, "user": payload_user}), 200


@auth_bp.route("/auth/logout", methods=["POST"])
@token_required
def logout():
    token_id = g.jwt_payload.get("jti")
    exp_timestamp = int(g.jwt_payload.get("exp", 0))
    now_timestamp = int(datetime.now(timezone.utc).timestamp())
    revoke_token(token_id, max(exp_timestamp - now_timestamp, 1))
    return jsonify({"message": "Logged out successfully."}), 200


@auth_bp.route("/auth/me", methods=["GET"])
@token_required
def me():
    with open_db() as conn:
        return jsonify({"user": _serialize_user_with_profile(conn, g.current_user)}), 200


@auth_bp.route("/profile", methods=["GET", "PUT"])
@token_required
def profile():
    user_id = g.current_user["id"]
    role = g.current_user["role"]

    if request.method == "GET":
        with open_db() as conn:
            return jsonify({"user": _serialize_user_with_profile(conn, g.current_user)}), 200

    data = request.get_json(silent=True) or {}
    name = str(data.get("name", g.current_user["name"])).strip()
    email = str(data.get("email", g.current_user["email"])).strip().lower()
    contact = str(data.get("contact_details", g.current_user.get("contact_details", ""))).strip()
    student_code = str(data.get("student_id_code", g.current_user.get("student_id_code", ""))).strip()
    department = str(data.get("department", "")).strip()
    qualification = str(data.get("qualification", "")).strip()
    current_pw = str(data.get("current_password", ""))
    new_pw = str(data.get("new_password", ""))
    confirm_pw = str(data.get("confirm_password", ""))

    if not name or not email:
        return err("Name and email are required.")
    if not EMAIL_REGEX.match(email):
        return err("Please provide a valid email address.")

    with db_transaction() as conn:
        if conn.execute("SELECT id FROM users WHERE email = ? AND id != ?", (email, user_id)).fetchone():
            return err("An account with this email already exists.", 409)

        new_pw_hash = None
        if current_pw or new_pw or confirm_pw:
            if not current_pw:
                return err("Current password is required to change password.")
            pw_row = conn.execute("SELECT password FROM users WHERE id = ?", (user_id,)).fetchone()
            if not check_password_hash(pw_row["password"], current_pw):
                return err("Current password is incorrect.")
            if len(new_pw) < 8:
                return err("New password must contain at least 8 characters.")
            if confirm_pw and confirm_pw != new_pw:
                return err("New passwords do not match.")
            new_pw_hash = generate_password_hash(new_pw)

        if role == "Examiner":
            prof = conn.execute("SELECT department, qualification FROM examiner_profiles WHERE user_id = ?", (user_id,)).fetchone()
            final_dept = department or (prof["department"] if prof else "")
            final_qual = qualification or (prof["qualification"] if prof else "")
            if not final_dept:
                return err("Department is required for Examiner profile.")

        if new_pw_hash:
            conn.execute(
                "UPDATE users SET name = ?, email = ?, contact_details = ?, student_id_code = ?, password = ? WHERE id = ?",
                (name, email, contact, student_code, new_pw_hash, user_id),
            )
        else:
            conn.execute(
                "UPDATE users SET name = ?, email = ?, contact_details = ?, student_id_code = ? WHERE id = ?",
                (name, email, contact, student_code, user_id),
            )

        if role == "Examiner":
            if conn.execute("SELECT id FROM examiner_profiles WHERE user_id = ?", (user_id,)).fetchone():
                conn.execute(
                    "UPDATE examiner_profiles SET contact_details = ?, department = ?, qualification = ? WHERE user_id = ?",
                    (contact, final_dept, final_qual, user_id),
                )
            else:
                conn.execute(
                    "INSERT INTO examiner_profiles (user_id, contact_details, department, qualification, status) VALUES (?, ?, ?, ?, 'Active')",
                    (user_id, contact, final_dept, final_qual),
                )

        updated = conn.execute(
            "SELECT id, name, email, role, contact_details, student_id_code, is_active, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        user_payload = _serialize_user_with_profile(conn, dict(updated))

    return jsonify({"message": "Profile updated successfully.", "user": user_payload}), 200
