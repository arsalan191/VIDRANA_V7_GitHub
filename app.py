# -*- coding: utf-8 -*-
"""VIDRANA v7 — Persian video platform with verified and business channel badges."""
from __future__ import annotations

import hmac
import os
import re
import secrets
import sqlite3
import uuid
from threading import Lock
from urllib.parse import quote
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Any

from flask import Flask, abort, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from config import (
    APP_DIR, DATA_DIR, MEDIA_DIR, TEMP_UPLOAD_DIR, DB_PATH, ADMIN_EMAIL,
    ADMIN_DISPLAY_NAME, ADMIN_HANDLE, MAX_UPLOAD_BYTES, MAX_COVER_BYTES,
    UPLOAD_CHUNK_BYTES, ALLOWED_VIDEO_EXTENSIONS, ALLOWED_IMAGE_EXTENSIONS,
    CATEGORIES, ADMIN_NAMES,
)
from database import db_connect, init_db, utc_now

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = max(UPLOAD_CHUNK_BYTES + 1024 * 1024, MAX_COVER_BYTES + 512 * 1024)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("VIDRANA_HTTPS", "0") == "1"
app.config["PERMANENT_SESSION_LIFETIME"] = 60 * 60 * 24 * 14
TEMP_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
init_db(app)

# The administrator backend ships beside app.py in this same source folder.
# It is not optional: starting without it would leave the admin UI half-working.
from admin_panel import admin_blueprint
app.register_blueprint(admin_blueprint)

_upload_lock_guard = Lock()
_upload_locks: dict[str, Lock] = {}
def _upload_lock(upload_id: str) -> Lock:
    with _upload_lock_guard:
        return _upload_locks.setdefault(upload_id, Lock())

def row_user(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"], "display_name": row["display_name"],
        "handle": row["handle"], "email": row["email"],
        "is_admin": bool(row["is_admin"]) and str(row["email"]).strip().lower() == ADMIN_EMAIL,
        "is_banned": bool(row["is_banned"]),
        "is_verified": bool(row["is_verified"]), "is_business": bool(row["is_business"]),
        "avatar_url": url_for("media_file", filename=row["avatar_file"]) if row["avatar_file"] else None,
        "banner_url": url_for("media_file", filename=row["banner_file"]) if row["banner_file"] else None,
        "bio": row["bio"] or "", "created_at": row["created_at"],
    }


def get_user_by_id(user_id: int | None) -> dict[str, Any] | None:
    if not user_id:
        return None
    with db_connect() as con:
        return row_user(con.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())


def current_user() -> dict[str, Any] | None:
    return get_user_by_id(session.get("uid"))


def json_error(message: str, status: int = 400):
    return jsonify({"ok": False, "error": message}), status


def normalize_search_text(value: Any) -> str:
    """Normalize common Persian/Arabic keyboard variants before searching."""
    text = str(value or "").strip().replace("ي", "ی").replace("ك", "ک")
    text = text.replace("‌", " ")
    return re.sub(r"\s+", " ", text).strip()


def api_login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user:
            return json_error("برای ادامه وارد حساب کاربری شو.", 401)
        if user["is_banned"]:
            session.clear()
            return json_error("این کانال توسط مدیریت مسدود شده است.", 403)
        request.user = user
        return fn(*args, **kwargs)
    return wrapper



def api_csrf_check():
    if request.path.startswith("/api/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        token = session.get("csrf_token", "")
        supplied = request.headers.get("X-CSRF-Token", "")
        if not token or not supplied or not hmac.compare_digest(token, supplied):
            return json_error("درخواست امن نبود؛ صفحه را تازه‌سازی کن.", 400)
    return None


@app.before_request
def before_request():
    result = api_csrf_check()
    if result:
        return result


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Permissions-Policy"] = "camera=(self), microphone=(self)"
    return response


@app.errorhandler(413)
def too_large(_error):
    return json_error("درخواست ارسالی بیش از حد بزرگ است. فایل را با محدودیت‌های بارگذاری انتخاب کن.", 413)


@app.route("/")
def index():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(24)
    session.permanent = True
    return render_template("index.html", csrf=session["csrf_token"], user=current_user(), categories=CATEGORIES)


@app.route("/admin")
def admin_panel():
    # Use the same simple, responsive management interface as the main app.
    # The SPA itself checks the authenticated account's admin permission.
    return redirect("/#/admin")


@app.route("/media/<path:filename>")
def media_file(filename: str):
    # Only serve a simple file name from the generated media directory.
    if "/" in filename or "\\" in filename or filename.startswith("."):
        abort(404)
    return send_from_directory(MEDIA_DIR, filename, conditional=True, max_age=3600)


@app.get("/api/me")
def api_me():
    return jsonify({"ok": True, "user": current_user(), "categories": CATEGORIES})


@app.post("/api/auth/register")
def api_register():
    data = request.get_json(silent=True) or {}
    display_name = str(data.get("display_name", "")).strip()[:48]
    handle = str(data.get("handle", "")).strip().lstrip("@").lower()
    email = str(data.get("email", "")).strip().lower()
    phone = re.sub(r"\s+", "", str(data.get("phone", "")).strip())
    password = str(data.get("password", ""))
    if len(display_name) < 2:
        return json_error("نام نمایشی باید حداقل ۲ حرف باشد.")
    if not re.fullmatch(r"[a-z0-9_]{3,24}", handle):
        return json_error("آیدی فقط می‌تواند حروف انگلیسی، عدد و _ باشد (۳ تا ۲۴ کاراکتر).")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return json_error("ایمیل معتبر وارد کن.")
    if not re.fullmatch(r"\+?[0-9()\-]{8,20}", phone):
        return json_error("شماره تماس معتبر وارد کن.")
    if len(password) < 8:
        return json_error("رمز عبور باید حداقل ۸ کاراکتر باشد.")
    try:
        with db_connect() as con:
            cur = con.execute("""
                INSERT INTO users(display_name,handle,email,phone,password_hash,created_at)
                VALUES(?,?,?,?,?,?)
            """, (display_name, handle, email, phone, generate_password_hash(password), utc_now()))
            user_id = cur.lastrowid
    except sqlite3.IntegrityError as exc:
        msg = str(exc).lower()
        if "handle" in msg:
            return json_error("این آیدی قبلاً ثبت شده؛ یک آیدی دیگر انتخاب کن.", 409)
        if "email" in msg:
            return json_error("این ایمیل قبلاً استفاده شده است.", 409)
        if "phone" in msg:
            return json_error("این شماره قبلاً استفاده شده است.", 409)
        return json_error("ساخت حساب انجام نشد؛ اطلاعات را بررسی کن.", 409)
    csrf_token = session.get("csrf_token") or secrets.token_urlsafe(24)
    session.clear()
    session["uid"] = user_id
    session["csrf_token"] = csrf_token
    session.permanent = True
    return jsonify({"ok": True, "user": current_user(), "message": "حساب ساخته شد! خوش اومدی."})


@app.post("/api/auth/login")
def api_login():
    data = request.get_json(silent=True) or {}
    identifier = str(data.get("identifier", "")).strip()
    password = str(data.get("password", ""))
    if not identifier or not password:
        return json_error("ایمیل یا شماره و رمز عبور را وارد کن.")
    with db_connect() as con:
        row = con.execute(
            "SELECT * FROM users WHERE email=? COLLATE NOCASE OR phone=? LIMIT 1",
            (identifier.lower(), identifier),
        ).fetchone()
    if not row or not check_password_hash(row["password_hash"], password):
        return json_error("اطلاعات ورود درست نیست.", 401)
    if row["is_banned"]:
        return json_error("این کانال توسط مدیریت مسدود شده است.", 403)
    csrf_token = session.get("csrf_token") or secrets.token_urlsafe(24)
    session.clear()
    session["uid"] = row["id"]
    session["csrf_token"] = csrf_token
    session.permanent = True
    return jsonify({"ok": True, "user": current_user(), "message": "با موفقیت وارد شدی."})


@app.post("/api/auth/logout")
@api_login_required
def api_logout():
    csrf_token = session.get("csrf_token") or secrets.token_urlsafe(24)
    session.clear()
    session["csrf_token"] = csrf_token
    return jsonify({"ok": True})


def video_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"], "title": row["title"], "description": row["description"],
        "category": row["category"], "tags": [t for t in (row["tags"] or "").split(",") if t],
        "video_url": url_for("media_file", filename=row["video_file"]),
        "thumbnail_url": url_for("media_file", filename=row["thumbnail_file"]) if row["thumbnail_file"] else None,
        "views": row["views"], "created_at": row["created_at"],
        "user": {"id": row["user_id"], "display_name": row["display_name"], "handle": row["handle"],
                 "avatar_url": url_for("media_file", filename=row["avatar_file"]) if row["avatar_file"] else None,
                 "is_verified": bool(row["is_verified"]), "is_business": bool(row["is_business"])},
    }


@app.get("/api/categories")
def api_categories():
    """Return every category as a dedicated destination with its current video count."""
    with db_connect() as con:
        counts = {row["category"]: row["total"] for row in con.execute(
            "SELECT v.category,COUNT(*) AS total FROM videos v JOIN users u ON u.id=v.user_id "
            "WHERE u.is_banned=0 GROUP BY v.category"
        ).fetchall()}
    return jsonify({"ok": True, "categories": [
        {"name": name, "slug": quote(name, safe=""), "count": counts.get(name, 0)} for name in CATEGORIES
    ]})


@app.get("/api/videos")
def api_videos():
    search = str(request.args.get("q", "")).strip()[:100]
    category = str(request.args.get("category", "")).strip()[:40]
    feed = str(request.args.get("feed", "all"))
    try:
        requested_limit = int(request.args.get("limit", 30) or 30)
    except (TypeError, ValueError):
        requested_limit = 30
    limit = min(max(requested_limit, 1), 60)
    sort = str(request.args.get("sort", "newest")).lower()
    order_by = {
        "newest": "v.created_at DESC, v.id DESC",
        "popular": "v.views DESC, v.created_at DESC, v.id DESC",
        "oldest": "v.created_at ASC, v.id ASC",
    }.get(sort, "v.created_at DESC, v.id DESC")
    if category and category != "همه" and category not in CATEGORIES:
        return json_error("این دسته‌بندی وجود ندارد.", 404)
    params: list[Any] = []
    where = ["1=1"]
    if search:
        where.append("(v.title LIKE ? OR v.description LIKE ? OR v.tags LIKE ? OR u.display_name LIKE ? OR u.handle LIKE ?)")
        like = f"%{search}%"
        params.extend([like, like, like, like, like])
    if category and category != "همه":
        where.append("v.category=?")
        params.append(category)
    if feed == "following" and current_user():
        where.append("v.user_id IN (SELECT followed_id FROM follows WHERE follower_id=?)")
        params.append(current_user()["id"])
    params.append(limit)
    with db_connect() as con:
        rows = con.execute(f"""
            SELECT v.*,u.display_name,u.handle,u.avatar_file,u.is_banned,u.is_verified,u.is_business
            FROM videos v JOIN users u ON u.id=v.user_id
            WHERE {' AND '.join(where)} AND u.is_banned=0
            ORDER BY {order_by} LIMIT ?
        """, params).fetchall()
    return jsonify({"ok": True, "videos": [video_dict(row) for row in rows]})


@app.get("/api/search")
def api_search():
    """Search videos and public channels by Persian name, handle, or numeric ID."""
    query = normalize_search_text(request.args.get("q", ""))[:100]
    if len(query) < 2 and not query.isdigit():
        return jsonify({"ok": True, "channels": [], "videos": []})
    normalized = query.lstrip("@").strip()
    try:
        with db_connect() as con:
            rows = con.execute("""
                SELECT u.id,u.display_name,u.handle,u.avatar_file,u.is_verified,u.is_business,
                       (SELECT COUNT(*) FROM follows f WHERE f.followed_id=u.id) AS followers,
                       (SELECT COUNT(*) FROM videos v WHERE v.user_id=u.id) AS video_count
                FROM users u
                WHERE u.is_banned=0 AND (
                    instr(lower(u.handle), lower(?)) > 0
                    OR instr(lower(replace(replace(replace(u.display_name,char(8204),' '),'ي','ی'),'ك','ک')), lower(?)) > 0
                    OR CAST(u.id AS TEXT)=?
                )
                ORDER BY CASE
                    WHEN lower(u.handle)=lower(?) THEN 0
                    WHEN u.display_name=? THEN 1
                    WHEN CAST(u.id AS TEXT)=? THEN 2
                    ELSE 3 END,
                    u.is_verified DESC, u.id DESC
                LIMIT 30
            """, (normalized, normalized, normalized, normalized, query, normalized)).fetchall()
            video_rows = con.execute("""
                SELECT v.*,u.display_name,u.handle,u.avatar_file,u.is_banned,u.is_verified,u.is_business
                FROM videos v JOIN users u ON u.id=v.user_id
                WHERE u.is_banned=0 AND (
                    instr(lower(COALESCE(v.title,'')), lower(?)) > 0
                    OR instr(lower(replace(replace(replace(COALESCE(v.description,''),char(8204),' '),'ي','ی'),'ك','ک')), lower(?)) > 0
                    OR instr(lower(replace(replace(replace(COALESCE(v.tags,''),char(8204),' '),'ي','ی'),'ك','ک')), lower(?)) > 0
                    OR instr(lower(replace(replace(replace(u.display_name,char(8204),' '),'ي','ی'),'ك','ک')), lower(?)) > 0
                    OR instr(lower(u.handle), lower(?)) > 0
                )
                ORDER BY v.created_at DESC, v.id DESC LIMIT 40
            """, (normalized, normalized, normalized, normalized, normalized)).fetchall()
        channels = [{
            "id": r["id"], "display_name": r["display_name"], "handle": r["handle"],
            "is_verified": bool(r["is_verified"]), "is_business": bool(r["is_business"]),
            "avatar_url": url_for("media_file", filename=r["avatar_file"]) if r["avatar_file"] else None,
            "followers": r["followers"], "video_count": r["video_count"],
        } for r in rows]
        return jsonify({"ok": True, "channels": channels,
                        "videos": [video_dict(row) for row in video_rows]})
    except Exception:
        app.logger.exception("VIDRANA public search failed")
        return json_error("جست‌وجو به مشکل خورد. یک بار صفحه را تازه‌سازی کن؛ اگر ادامه داشت، خطای پنجره سرور را بفرست.", 500)


@app.get("/api/videos/<int:video_id>")
def api_video(video_id: int):
    with db_connect() as con:
        row = con.execute("""
            SELECT v.*,u.display_name,u.handle,u.avatar_file,u.is_banned,u.is_verified,u.is_business FROM videos v
            JOIN users u ON u.id=v.user_id WHERE v.id=?
        """, (video_id,)).fetchone()
        if not row or row["is_banned"]:
            return json_error("ویدیو پیدا نشد.", 404)
        con.execute("UPDATE videos SET views=views+1 WHERE id=?", (video_id,))
        row = con.execute("""
            SELECT v.*,u.display_name,u.handle,u.avatar_file,u.is_verified,u.is_business FROM videos v JOIN users u ON u.id=v.user_id WHERE v.id=?
        """, (video_id,)).fetchone()
    result = video_dict(row)
    with db_connect() as con:
        result["likes"] = con.execute("SELECT COUNT(*) c FROM video_likes WHERE video_id=?", (video_id,)).fetchone()["c"]
        result["comments_count"] = con.execute("SELECT COUNT(*) c FROM comments WHERE video_id=?", (video_id,)).fetchone()["c"]
        result["is_liked"] = bool(me := current_user()) and bool(con.execute(
            "SELECT 1 FROM video_likes WHERE video_id=? AND user_id=?", (video_id, me["id"])
        ).fetchone())
        result["is_saved"] = bool(me) and bool(con.execute(
            "SELECT 1 FROM saved_videos WHERE video_id=? AND user_id=?", (video_id, me["id"])
        ).fetchone())
        if me:
            con.execute("INSERT INTO watch_history(user_id,video_id,watched_at) VALUES(?,?,?) "
                        "ON CONFLICT(user_id,video_id) DO UPDATE SET watched_at=excluded.watched_at",
                        (me["id"], video_id, utc_now()))
    return jsonify({"ok": True, "video": result})


@app.post("/api/upload/init")
@api_login_required
def api_upload_init():
    data = request.get_json(silent=True) or {}
    title = str(data.get("title", "")).strip()[:100]
    description = str(data.get("description", "")).strip()[:2000]
    category = str(data.get("category", "متفرقه")).strip()
    raw_tags = data.get("tags", [])
    if isinstance(raw_tags, str):
        raw_tags = raw_tags.split(",")
    tags = []
    for tag in raw_tags[:5] if isinstance(raw_tags, list) else []:
        clean_tag = str(tag).strip().replace("#", "")[:23]
        if clean_tag and clean_tag not in tags:
            tags.append(clean_tag)
    tags_text = ",".join(tags)
    original_name = secure_filename(str(data.get("filename", "video.mp4"))) or "video.mp4"
    try:
        expected_size = int(data.get("size", 0))
    except (TypeError, ValueError):
        expected_size = 0
    ext = Path(original_name).suffix.lower().lstrip(".")
    if len(title) < 3:
        return json_error("عنوان ویدیو حداقل ۳ کاراکتر باشد.")
    if category not in CATEGORIES:
        return json_error("دسته‌بندی انتخاب‌شده معتبر نیست.")
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        return json_error("فرمت مجاز ویدیو MP4، WEBM یا M4V است.")
    if expected_size <= 0 or expected_size > MAX_UPLOAD_BYTES:
        return json_error("حجم فایل باید بیشتر از صفر و حداکثر ۲ گیگابایت باشد.")

    upload_id = uuid.uuid4().hex
    temp_name = f"{upload_id}.part"
    temp_path = TEMP_UPLOAD_DIR / temp_name
    with temp_path.open("xb"):
        pass
    with db_connect() as con:
        con.execute("""
            INSERT INTO upload_sessions(id,user_id,title,description,category,tags,original_name,extension,
                expected_size,received_size,temp_file,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,0,?,?)
        """, (upload_id, request.user["id"], title, description, category, tags_text, original_name,
              ext, expected_size, temp_name, utc_now()))
    return jsonify({"ok": True, "upload_id": upload_id, "chunk_size": UPLOAD_CHUNK_BYTES,
                    "expected_size": expected_size, "message": "آپلود آماده است."})


@app.get("/api/upload/<upload_id>/status")
@api_login_required
def api_upload_status(upload_id: str):
    with db_connect() as con:
        row = con.execute("SELECT * FROM upload_sessions WHERE id=? AND user_id=?",
                          (upload_id, request.user["id"])).fetchone()
        receipt = con.execute("SELECT video_id,expected_size FROM upload_completions WHERE id=? AND user_id=?",
                              (upload_id, request.user["id"])).fetchone()
    if receipt:
        return jsonify({"ok": True, "received_size": receipt["expected_size"],
                        "expected_size": receipt["expected_size"], "complete": True,
                        "video_id": receipt["video_id"]})
    if not row:
        return json_error("جلسهٔ آپلود پیدا نشد یا قبلاً نهایی شده است.", 404)
    return jsonify({"ok": True, "received_size": row["received_size"],
                    "expected_size": row["expected_size"], "complete": False})


@app.post("/api/upload/<upload_id>/chunk")
@api_login_required
def api_upload_chunk(upload_id: str):
    # Per-upload lock avoids two simultaneous requests appending chunks out of order
    # in the normal single-process Flask deployment.
    with _upload_lock(upload_id):
        try:
            offset = int(request.headers.get("X-Upload-Offset", "-1"))
        except ValueError:
            return json_error("موقعیت بخش ارسالی معتبر نیست.")
        chunk = request.get_data(cache=False)
        if not chunk or len(chunk) > UPLOAD_CHUNK_BYTES:
            return json_error("اندازهٔ بخش ارسالی معتبر نیست.")
        with db_connect() as con:
            row = con.execute("SELECT * FROM upload_sessions WHERE id=? AND user_id=?",
                              (upload_id, request.user["id"])).fetchone()
        if not row:
            with db_connect() as con:
                receipt = con.execute("SELECT video_id,expected_size FROM upload_completions WHERE id=? AND user_id=?",
                                      (upload_id, request.user["id"])).fetchone()
            if receipt:
                return jsonify({"ok": True, "complete": True, "received_size": receipt["expected_size"],
                                "expected_size": receipt["expected_size"], "video_id": receipt["video_id"]})
            return json_error("جلسهٔ آپلود پیدا نشد.", 404)
        temp_path = TEMP_UPLOAD_DIR / row["temp_file"]
        actual_size = temp_path.stat().st_size if temp_path.exists() else 0
        if actual_size != row["received_size"]:
            # Recover a crash after a file append but before the matching DB update.
            if actual_size > row["received_size"]:
                with temp_path.open("r+b") as target:
                    target.truncate(row["received_size"])
                actual_size = row["received_size"]
            else:
                # A truncated temporary file cannot be safely resumed at the DB offset.
                with db_connect() as con:
                    con.execute("DELETE FROM upload_sessions WHERE id=? AND user_id=?", (upload_id, request.user["id"]))
                temp_path.unlink(missing_ok=True)
                return json_error("فایل موقت ناقص بود؛ لطفاً آپلود را از ابتدا شروع کن.", 409)
        if offset != row["received_size"]:
            return jsonify({"ok": False, "error": "بخش‌ها باید به ترتیب ارسال شوند.",
                            "received_size": row["received_size"]}), 409
        if row["received_size"] + len(chunk) > row["expected_size"]:
            return json_error("حجم ارسالی از اندازهٔ فایل بیشتر شد.")

        received = row["received_size"] + len(chunk)
        try:
            with temp_path.open("ab") as target:
                target.write(chunk)
                target.flush()
                os.fsync(target.fileno())
            with db_connect() as con:
                result = con.execute("UPDATE upload_sessions SET received_size=? WHERE id=? AND user_id=? AND received_size=?",
                                     (received, upload_id, request.user["id"], offset))
                if result.rowcount != 1:
                    with temp_path.open("r+b") as target:
                        target.truncate(offset)
                    return json_error("وضعیت آپلود هم‌زمان تغییر کرد؛ دوباره تلاش کن.", 409)
        except Exception:
            if temp_path.exists():
                with temp_path.open("r+b") as target:
                    target.truncate(offset)
            raise

        if received < row["expected_size"]:
            return jsonify({"ok": True, "received_size": received, "expected_size": row["expected_size"],
                            "complete": False, "progress": round(received / row["expected_size"] * 100, 2)})

        with temp_path.open("rb") as source:
            header = source.read(64)
        valid_file = ((row["extension"] in {"mp4", "m4v"} and b"ftyp" in header) or
                      (row["extension"] == "webm" and header.startswith(b"\x1aE\xdf\xa3")))
        actual_size = temp_path.stat().st_size if temp_path.exists() else -1
        if not valid_file or actual_size != row["expected_size"]:
            temp_path.unlink(missing_ok=True)
            with db_connect() as con:
                con.execute("DELETE FROM upload_sessions WHERE id=? AND user_id=?", (upload_id, request.user["id"]))
            return json_error("فایل کامل دریافت شد، اما ساختار ویدیویی آن معتبر نبود. فایل MP4 یا WEBM سالم انتخاب کن.", 422)

        final_name = f"video_{uuid.uuid4().hex}.{row['extension']}"
        final_path = MEDIA_DIR / final_name
        os.replace(temp_path, final_path)
        try:
            with db_connect() as con:
                cur = con.execute("""
                    INSERT INTO videos(user_id,title,description,category,tags,video_file,thumbnail_file,created_at)
                    VALUES(?,?,?,?,?,?,NULL,?)
                """, (request.user["id"], row["title"], row["description"], row["category"], row["tags"], final_name, utc_now()))
                video_id = cur.lastrowid
                con.execute("INSERT OR REPLACE INTO upload_completions(id,user_id,video_id,expected_size,finished_at) VALUES(?,?,?,?,?)",
                            (upload_id, request.user["id"], video_id, row["expected_size"], utc_now()))
                con.execute("DELETE FROM upload_sessions WHERE id=? AND user_id=?", (upload_id, request.user["id"]))
        except Exception:
            final_path.unlink(missing_ok=True)
            raise
        return jsonify({"ok": True, "complete": True, "received_size": received,
                        "expected_size": row["expected_size"], "video_id": video_id,
                        "message": "ویدیو کامل دریافت و منتشر شد."})


@app.delete("/api/upload/<upload_id>")
@api_login_required
def api_upload_cancel(upload_id: str):
    with _upload_lock(upload_id):
        with db_connect() as con:
            row = con.execute("SELECT temp_file FROM upload_sessions WHERE id=? AND user_id=?",
                              (upload_id, request.user["id"])).fetchone()
            if row:
                con.execute("DELETE FROM upload_sessions WHERE id=? AND user_id=?", (upload_id, request.user["id"]))
        if row:
            (TEMP_UPLOAD_DIR / row["temp_file"]).unlink(missing_ok=True)
    return jsonify({"ok": True})


@app.post("/api/videos/<int:video_id>/cover")
@api_login_required
def api_video_cover(video_id: int):
    cover = request.files.get("cover")
    if not cover or not cover.filename:
        return json_error("فایل کاور انتخاب نشده است.")
    ext = Path(secure_filename(cover.filename)).suffix.lower().lstrip(".")
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return json_error("کاور باید JPG، PNG یا WEBP باشد.")
    cover_data = cover.stream.read(MAX_COVER_BYTES + 1)
    if not cover_data or len(cover_data) > MAX_COVER_BYTES:
        return json_error("حجم کاور باید حداکثر ۵ مگابایت باشد.")
    if not _image_signature_ok(cover_data, ext):
        return json_error("محتوای فایل با فرمت تصویر انتخاب‌شده مطابقت ندارد.")
    cover_name = f"cover_{uuid.uuid4().hex}.{ext}"
    cover_path = MEDIA_DIR / cover_name
    cover_path.write_bytes(cover_data)
    with db_connect() as con:
        row = con.execute("SELECT user_id,thumbnail_file FROM videos WHERE id=?", (video_id,)).fetchone()
        if not row:
            cover_path.unlink(missing_ok=True)
            return json_error("ویدیو پیدا نشد.", 404)
        if row["user_id"] != request.user["id"] and not request.user["is_admin"]:
            cover_path.unlink(missing_ok=True)
            return json_error("فقط صاحب ویدیو می‌تواند کاور را تغییر دهد.", 403)
        old_cover = row["thumbnail_file"]
        con.execute("UPDATE videos SET thumbnail_file=? WHERE id=?", (cover_name, video_id))
    if old_cover:
        (MEDIA_DIR / old_cover).unlink(missing_ok=True)
    return jsonify({"ok": True, "thumbnail_url": url_for("media_file", filename=cover_name)})


@app.get("/api/channel/<handle>")
def api_channel(handle: str):
    with db_connect() as con:
        user = con.execute("SELECT * FROM users WHERE handle=? COLLATE NOCASE", (handle,)).fetchone()
        if not user or user["is_banned"]:
            return json_error("کانال پیدا نشد.", 404)
        followers = con.execute("SELECT COUNT(*) c FROM follows WHERE followed_id=?", (user["id"],)).fetchone()["c"]
        following = con.execute("SELECT COUNT(*) c FROM follows WHERE follower_id=?", (user["id"],)).fetchone()["c"]
        videos = con.execute("""
            SELECT v.*,u.display_name,u.handle,u.avatar_file,u.is_verified,u.is_business FROM videos v JOIN users u ON u.id=v.user_id
            WHERE v.user_id=? ORDER BY v.created_at DESC LIMIT 50
        """, (user["id"],)).fetchall()
        is_following = False
        me = current_user()
        if me:
            is_following = bool(con.execute(
                "SELECT 1 FROM follows WHERE follower_id=? AND followed_id=?",
                (me["id"], user["id"]),
            ).fetchone())
    return jsonify({
        "ok": True,
        "channel": {"id": user["id"], "display_name": user["display_name"], "handle": user["handle"],
                    "bio": user["bio"] or "",
                    "avatar_url": url_for("media_file", filename=user["avatar_file"]) if user["avatar_file"] else None,
                    "banner_url": url_for("media_file", filename=user["banner_file"]) if user["banner_file"] else None,
                    "followers": followers, "following": following, "is_following": is_following,
                    "is_self": bool(me and me["id"] == user["id"]), "is_verified": bool(user["is_verified"]), "is_business": bool(user["is_business"])},
        "videos": [video_dict(row) for row in videos],
    })


@app.post("/api/channel/<int:user_id>/follow")
@api_login_required
def api_follow(user_id: int):
    if user_id == request.user["id"]:
        return json_error("نمی‌توانی کانال خودت را دنبال کنی.")
    with db_connect() as con:
        target = con.execute("SELECT id,is_banned FROM users WHERE id=?", (user_id,)).fetchone()
        if not target or target["is_banned"]:
            return json_error("این کانال در دسترس نیست.", 404)
        exists = con.execute("SELECT 1 FROM follows WHERE follower_id=? AND followed_id=?", (request.user["id"], user_id)).fetchone()
        if exists:
            con.execute("DELETE FROM follows WHERE follower_id=? AND followed_id=?", (request.user["id"], user_id))
            following = False
        else:
            con.execute("INSERT INTO follows(follower_id,followed_id,created_at) VALUES(?,?,?)", (request.user["id"], user_id, utc_now()))
            following = True
        count = con.execute("SELECT COUNT(*) c FROM follows WHERE followed_id=?", (user_id,)).fetchone()["c"]
    return jsonify({"ok": True, "following": following, "followers": count})


@app.get("/api/channel/<int:user_id>/<kind>")
def api_channel_people(user_id: int, kind: str):
    if kind not in {"followers", "following"}:
        return json_error("درخواست نامعتبر است.")
    column = "followed_id" if kind == "followers" else "follower_id"
    other = "follower_id" if kind == "followers" else "followed_id"
    with db_connect() as con:
        rows = con.execute(f"""
            SELECT u.id,u.display_name,u.handle,u.avatar_file,u.is_verified,u.is_business FROM follows f
            JOIN users u ON u.id=f.{other}
            WHERE f.{column}=? AND u.is_banned=0
            ORDER BY f.created_at DESC LIMIT 100
        """, (user_id,)).fetchall()
    people = [dict(r) for r in rows]
    for person in people:
        person["avatar_url"] = url_for("media_file", filename=person["avatar_file"]) if person.get("avatar_file") else None
        person.pop("avatar_file", None)
    return jsonify({"ok": True, "people": people})



def _image_signature_ok(data: bytes, ext: str) -> bool:
    if ext in {"jpg", "jpeg"}:
        return data.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def _save_account_image(field_name: str, prefix: str, column: str):
    upload = request.files.get(field_name)
    if not upload or not upload.filename:
        return json_error("لطفاً یک تصویر انتخاب کن.")
    ext = Path(secure_filename(upload.filename)).suffix.lower().lstrip(".")
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return json_error("فرمت تصویر باید JPG، PNG یا WEBP باشد.")
    data = upload.stream.read(MAX_COVER_BYTES + 1)
    if not data or len(data) > MAX_COVER_BYTES:
        return json_error("حجم تصویر باید حداکثر ۵ مگابایت باشد.")
    if not _image_signature_ok(data, ext):
        return json_error("محتوای فایل با فرمت تصویر انتخاب‌شده مطابقت ندارد.")
    filename = f"{prefix}_{uuid.uuid4().hex}.{ext}"
    path = MEDIA_DIR / filename
    path.write_bytes(data)
    with db_connect() as con:
        old = con.execute(f"SELECT {column} AS old_file FROM users WHERE id=?", (request.user["id"],)).fetchone()
        con.execute(f"UPDATE users SET {column}=? WHERE id=?", (filename, request.user["id"]))
    if old and old["old_file"]:
        (MEDIA_DIR / old["old_file"]).unlink(missing_ok=True)
    return jsonify({"ok": True, "url": url_for("media_file", filename=filename), "user": current_user()})


@app.post("/api/account/avatar")
@api_login_required
def api_account_avatar():
    return _save_account_image("avatar", "avatar", "avatar_file")


@app.post("/api/account/banner")
@api_login_required
def api_account_banner():
    return _save_account_image("banner", "banner", "banner_file")


@app.post("/api/account/profile")
@api_login_required
def api_account_profile():
    data = request.get_json(silent=True) or {}
    display_name = str(data.get("display_name", "")).strip()[:48]
    bio = str(data.get("bio", "")).strip()[:320]
    if len(display_name) < 2:
        return json_error("نام نمایشی باید حداقل ۲ حرف باشد.")
    with db_connect() as con:
        con.execute("UPDATE users SET display_name=?,bio=? WHERE id=?",
                    (display_name, bio, request.user["id"]))
    return jsonify({"ok": True, "user": current_user(), "message": "اطلاعات کانال ذخیره شد."})


@app.post("/api/account/password")
@api_login_required
def api_change_password():
    data = request.get_json(silent=True) or {}
    current_password = str(data.get("current_password", ""))
    new_password = str(data.get("new_password", ""))
    if len(new_password) < 8:
        return json_error("رمز جدید باید حداقل ۸ کاراکتر باشد.")
    with db_connect() as con:
        row = con.execute("SELECT password_hash FROM users WHERE id=?", (request.user["id"],)).fetchone()
        if not row or not check_password_hash(row["password_hash"], current_password):
            return json_error("رمز فعلی درست نیست.", 401)
        con.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new_password), request.user["id"]))
    return jsonify({"ok": True, "message": "رمز عبور با موفقیت تغییر کرد."})


@app.post("/api/videos/<int:video_id>/like")
@api_login_required
def api_video_like(video_id: int):
    with db_connect() as con:
        exists = con.execute("SELECT 1 FROM videos WHERE id=?", (video_id,)).fetchone()
        if not exists:
            return json_error("ویدیو پیدا نشد.", 404)
        liked = con.execute("SELECT 1 FROM video_likes WHERE video_id=? AND user_id=?",
                            (video_id, request.user["id"])).fetchone()
        if liked:
            con.execute("DELETE FROM video_likes WHERE video_id=? AND user_id=?", (video_id, request.user["id"]))
            active = False
        else:
            con.execute("INSERT INTO video_likes(video_id,user_id,created_at) VALUES(?,?,?)",
                        (video_id, request.user["id"], utc_now()))
            active = True
        total = con.execute("SELECT COUNT(*) c FROM video_likes WHERE video_id=?", (video_id,)).fetchone()["c"]
    return jsonify({"ok": True, "liked": active, "likes": total})


@app.post("/api/videos/<int:video_id>/save")
@api_login_required
def api_video_save(video_id: int):
    with db_connect() as con:
        if not con.execute("SELECT 1 FROM videos WHERE id=?", (video_id,)).fetchone():
            return json_error("ویدیو پیدا نشد.", 404)
        exists = con.execute("SELECT 1 FROM saved_videos WHERE video_id=? AND user_id=?",
                             (video_id, request.user["id"])).fetchone()
        if exists:
            con.execute("DELETE FROM saved_videos WHERE video_id=? AND user_id=?", (video_id, request.user["id"]))
            saved = False
        else:
            con.execute("INSERT INTO saved_videos(video_id,user_id,created_at) VALUES(?,?,?)",
                        (video_id, request.user["id"], utc_now()))
            saved = True
    return jsonify({"ok": True, "saved": saved})


@app.get("/api/videos/<int:video_id>/comments")
def api_video_comments(video_id: int):
    with db_connect() as con:
        if not con.execute("SELECT 1 FROM videos WHERE id=?", (video_id,)).fetchone():
            return json_error("ویدیو پیدا نشد.", 404)
        rows = con.execute("""
            SELECT c.id,c.body,c.created_at,u.id AS user_id,u.display_name,u.handle,u.avatar_file,
                   u.is_verified,u.is_business
            FROM comments c JOIN users u ON u.id=c.user_id
            WHERE c.video_id=? AND u.is_banned=0 ORDER BY c.created_at DESC LIMIT 100
        """, (video_id,)).fetchall()
    comments = []
    for row in rows:
        item = dict(row)
        item["avatar_url"] = url_for("media_file", filename=item["avatar_file"]) if item["avatar_file"] else None
        item.pop("avatar_file", None)
        item["is_verified"] = bool(item["is_verified"])
        item["is_business"] = bool(item["is_business"])
        comments.append(item)
    return jsonify({"ok": True, "comments": comments})


@app.post("/api/videos/<int:video_id>/comments")
@api_login_required
def api_video_comment_add(video_id: int):
    data = request.get_json(silent=True) or {}
    body = str(data.get("body", "")).strip()[:500]
    if len(body) < 2:
        return json_error("نظر باید حداقل ۲ حرف باشد.")
    with db_connect() as con:
        if not con.execute("SELECT 1 FROM videos WHERE id=?", (video_id,)).fetchone():
            return json_error("ویدیو پیدا نشد.", 404)
        cur = con.execute("INSERT INTO comments(video_id,user_id,body,created_at) VALUES(?,?,?,?)",
                          (video_id, request.user["id"], body, utc_now()))
        comment_id = cur.lastrowid
    return jsonify({"ok": True, "comment_id": comment_id, "message": "نظرت ثبت شد."})


@app.delete("/api/comments/<int:comment_id>")
@api_login_required
def api_comment_delete(comment_id: int):
    with db_connect() as con:
        row = con.execute("SELECT user_id FROM comments WHERE id=?", (comment_id,)).fetchone()
        if not row:
            return json_error("نظر پیدا نشد.", 404)
        if row["user_id"] != request.user["id"] and not request.user["is_admin"]:
            return json_error("فقط نویسنده نظر یا مدیر می‌تواند آن را حذف کند.", 403)
        con.execute("DELETE FROM comments WHERE id=?", (comment_id,))
    return jsonify({"ok": True})


@app.get("/api/saved")
@api_login_required
def api_saved_videos():
    with db_connect() as con:
        rows = con.execute("""
            SELECT v.*,u.display_name,u.handle,u.avatar_file,u.is_verified,u.is_business
            FROM saved_videos s JOIN videos v ON v.id=s.video_id
            JOIN users u ON u.id=v.user_id
            WHERE s.user_id=? AND u.is_banned=0 ORDER BY s.created_at DESC LIMIT 100
        """, (request.user["id"],)).fetchall()
    return jsonify({"ok": True, "videos": [video_dict(row) for row in rows]})


@app.get("/api/history")
@api_login_required
def api_watch_history():
    with db_connect() as con:
        rows = con.execute("""
            SELECT v.*,u.display_name,u.handle,u.avatar_file,u.is_verified,u.is_business
            FROM watch_history h JOIN videos v ON v.id=h.video_id
            JOIN users u ON u.id=v.user_id
            WHERE h.user_id=? AND u.is_banned=0 ORDER BY h.watched_at DESC LIMIT 100
        """, (request.user["id"],)).fetchall()
    return jsonify({"ok": True, "videos": [video_dict(row) for row in rows]})


@app.get("/api/studio/videos")
@api_login_required
def api_studio_videos():
    with db_connect() as con:
        rows = con.execute("""
            SELECT v.*,u.display_name,u.handle,u.avatar_file,u.is_verified,u.is_business
            FROM videos v JOIN users u ON u.id=v.user_id
            WHERE v.user_id=? ORDER BY v.created_at DESC LIMIT 100
        """, (request.user["id"],)).fetchall()
    return jsonify({"ok": True, "videos": [video_dict(row) for row in rows]})


@app.post("/api/videos/<int:video_id>/edit")
@api_login_required
def api_video_edit(video_id: int):
    data = request.get_json(silent=True) or {}
    title = str(data.get("title", "")).strip()[:100]
    description = str(data.get("description", "")).strip()[:2000]
    category = str(data.get("category", "")).strip()
    raw_tags = data.get("tags", [])
    if isinstance(raw_tags, str):
        raw_tags = raw_tags.split(",")
    tags = []
    for tag in raw_tags[:5] if isinstance(raw_tags, list) else []:
        clean = str(tag).strip().replace("#", "")[:23]
        if clean and clean not in tags:
            tags.append(clean)
    if len(title) < 3:
        return json_error("عنوان ویدیو باید حداقل ۳ کاراکتر باشد.")
    if category not in CATEGORIES:
        return json_error("دسته‌بندی معتبر نیست.")
    with db_connect() as con:
        row = con.execute("SELECT user_id FROM videos WHERE id=?", (video_id,)).fetchone()
        if not row:
            return json_error("ویدیو پیدا نشد.", 404)
        if row["user_id"] != request.user["id"] and not request.user["is_admin"]:
            return json_error("فقط صاحب ویدیو یا مدیر می‌تواند آن را ویرایش کند.", 403)
        con.execute("UPDATE videos SET title=?,description=?,category=?,tags=? WHERE id=?",
                    (title, description, category, ",".join(tags), video_id))
    return jsonify({"ok": True, "message": "اطلاعات ویدیو ذخیره شد."})


@app.delete("/api/videos/<int:video_id>")
@api_login_required
def api_video_delete(video_id: int):
    with db_connect() as con:
        row = con.execute("SELECT user_id,video_file,thumbnail_file FROM videos WHERE id=?", (video_id,)).fetchone()
        if not row:
            return json_error("ویدیو پیدا نشد.", 404)
        if row["user_id"] != request.user["id"] and not request.user["is_admin"]:
            return json_error("فقط صاحب ویدیو یا مدیر می‌تواند آن را حذف کند.", 403)
        con.execute("DELETE FROM videos WHERE id=?", (video_id,))
    for name in (row["video_file"], row["thumbnail_file"]):
        if name:
            (MEDIA_DIR / name).unlink(missing_ok=True)
    return jsonify({"ok": True})


@app.get("/api/studio/stats")
@api_login_required
def api_studio_stats():
    with db_connect() as con:
        videos = con.execute("SELECT COUNT(*) c,COALESCE(SUM(views),0) views FROM videos WHERE user_id=?", (request.user["id"],)).fetchone()
        followers = con.execute("SELECT COUNT(*) c FROM follows WHERE followed_id=?", (request.user["id"],)).fetchone()["c"]
    return jsonify({"ok": True, "stats": {"videos": videos["c"], "views": videos["views"], "followers": followers}})




if __name__ == "__main__":
    host = os.environ.get("VIDRANA_HOST", "127.0.0.1")
    port = int(os.environ.get("VIDRANA_PORT", "5000"))
    print("\nVIDRANA v7 is starting...")
    print(f"Open http://{host}:{port} in your browser")
    print("Public deployment needs HTTPS, a production WSGI server, backups and upload scanning.\n")
    app.run(host=host, port=port, debug=False, threaded=True)
