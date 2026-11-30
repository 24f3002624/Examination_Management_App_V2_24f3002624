from datetime import date, datetime, timedelta, timezone
from functools import wraps
import math
import os
import re
import uuid

from flask import g, jsonify, request
import jwt

from cache import is_token_revoked
from config import Config
from database import open_db

EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")


def _jwt_secret():
    return os.environ.get("JWT_SECRET_KEY", Config.JWT_SECRET_KEY)


def create_access_token(user_row):
    now = datetime.now(timezone.utc)
    expires_delta = timedelta(hours=Config.JWT_EXPIRY_HOURS)
    exp = now + expires_delta
    payload = {
        "sub": str(user_row["id"]),
        "email": user_row["email"],
        "name": user_row["name"],
        "role": user_row["role"],
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, _jwt_secret(), algorithm=Config.JWT_ALGORITHM)
    return token, int(expires_delta.total_seconds())


def decode_access_token(token):
    payload = jwt.decode(token, _jwt_secret(), algorithms=[Config.JWT_ALGORITHM])
    if is_token_revoked(payload.get("jti")):
        raise jwt.InvalidTokenError("Token has been revoked.")
    return payload


def extract_bearer_token():
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return None


def _authenticate_request():
    token = extract_bearer_token()
    if not token:
        return None, err("Authentication token is required.", 401)

    try:
        payload = decode_access_token(token)
        user_id = int(payload["sub"])
    except jwt.ExpiredSignatureError:
        return None, err("Session expired. Please log in again.", 401)
    except (jwt.InvalidTokenError, KeyError, ValueError, TypeError):
        return None, err("Invalid authentication token.", 401)

    with open_db() as conn:
        user = conn.execute(
            "SELECT id, name, email, role, contact_details, student_id_code, is_active, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()

    if user is None:
        return None, err("User account not found.", 401)
    if user["is_active"] != 1:
        return None, err("Account is deactivated. Contact administrator.", 403)

    g.current_user = dict(user)
    g.jwt_payload = payload
    return g.current_user, None


def token_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        _, error_response = _authenticate_request()
        if error_response is not None:
            return error_response
        return view_func(*args, **kwargs)

    return wrapped


def role_required(*allowed_roles):
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            user, error_response = _authenticate_request()
            if error_response is not None:
                return error_response
            if user["role"] not in allowed_roles:
                return err(f"Access forbidden. Required role: {', '.join(allowed_roles)}.", 403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


def err(message, status=400):
    return jsonify({"error": message}), status


def parse_iso_date(value, field_label):
    text = str(value or "").strip()
    if not text:
        return None, None
    try:
        if date.fromisoformat(text).isoformat() != text:
            raise ValueError
        return text, None
    except ValueError:
        return None, f"{field_label} must be a valid YYYY-MM-DD date."


def parse_int(value, minimum=None, maximum=None):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if minimum is not None and number < minimum:
        return None
    if maximum is not None and number > maximum:
        return None
    return number


def parse_float(value, gt_zero=False):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if gt_zero and number <= 0:
        return None
    return number
