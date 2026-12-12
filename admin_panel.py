# -*- coding: utf-8
"""VIDRANA V7 administrator API; shipped beside the main website source."""
from __future__ import annotations

from functools import wraps
from pathlib import Path
import sqlite3

from flask import Blueprint, jsonify, request, session

from config import MEDIA_DIR, ADMIN_EMAIL
from database import db_connect

admin_blueprint = Blueprint("vidrana_admin", __name__)


def _error(message: str, status: int = 400):
    return jsonify({"ok": False, "error": message}), status


def _admin_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        user_id = session.get("uid")
        if not user_id:
            return _error("برای دسترسی به پنل مدیریت وارد حساب شو.", 401)
        with db_connect() as con:
            user = con.execute("SELECT id,email,is_admin,is_banned FROM users WHERE id=?", (user_id,)).fetchone()
        if not user or user["is_banned"]:
            session.clear()
            return _error("حساب کاربری در دسترس نیست.", 403)
        if (not user["is_admin"]
                or str(user["email"]).strip().lower() != ADMIN_EMAIL):
            return _error("پنل مدیریت فقط برای حساب ارسلان مهدی‌زاده فعال است.", 403)
        request.vidrana_admin_id = user["id"]
        return fn(*args, **kwargs)
    return wrapped


@admin_blueprint.get("/api/admin/channels")
@_admin_required
def search_channels():
    query = str(request.args.get("q", "")).strip()[:100]
    if len(query) < 2 and not query.isdigit():
        return jsonify({"ok": True, "channels": []})
    normalized = query.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").lstrip("@").strip()
    try:
        with db_connect() as con:
            rows = con.execute("""
                SELECT u.id,u.display_name,u.handle,u.avatar_file,u.email,u.is_admin,u.is_banned,
                       u.is_verified,u.is_business,
                       (SELECT COUNT(*) FROM follows f WHERE f.followed_id=u.id) AS followers,
                       (SELECT COUNT(*) FROM videos v WHERE v.user_id=u.id) AS video_count
                FROM users u
                WHERE instr(lower(u.handle), lower(?)) > 0
                   OR instr(lower(replace(replace(replace(u.display_name,char(8204),' '),'ي','ی'),'ك','ک')), lower(?)) > 0
                   OR CAST(u.id AS TEXT)=?
                ORDER BY CASE WHEN lower(u.handle)=lower(?) THEN 0
                              WHEN u.display_name=? THEN 1
                              WHEN CAST(u.id AS TEXT)=? THEN 2 ELSE 3 END,
                         u.is_admin DESC,u.id DESC
                LIMIT 30
            """, (normalized, normalized, normalized, normalized, query, normalized)).fetchall()
        channels = [dict(row) for row in rows]
        for channel in channels:
            name = channel.pop("avatar_file", None)
            channel["avatar_url"] = f"/media/{name}" if name else None
        return jsonify({"ok": True, "channels": channels})
    except Exception:
        # Keep the API response useful even when an unexpected server-side issue occurs.
        from flask import current_app
        current_app.logger.exception("VIDRANA admin channel search failed")
        return _error("جست‌وجوی کانال انجام نشد. صفحه را تازه‌سازی کن و دوباره تلاش کن.", 500)


@admin_blueprint.get("/api/admin/overview")
@_admin_required
def overview():
    with db_connect() as con:
        totals = {
            "users": con.execute("SELECT COUNT(*) c FROM users").fetchone()["c"],
            "videos": con.execute("SELECT COUNT(*) c FROM videos").fetchone()["c"],
            "banned": con.execute("SELECT COUNT(*) c FROM users WHERE is_banned=1").fetchone()["c"],
        }
        videos = con.execute("""
            SELECT v.id,v.title,v.category,v.created_at,u.display_name,u.handle,u.is_verified,u.is_business
            FROM videos v JOIN users u ON u.id=v.user_id
            ORDER BY v.created_at DESC LIMIT 100
        """).fetchall()
    return jsonify({"ok": True, "totals": totals, "videos": [dict(row) for row in videos]})


@admin_blueprint.post("/api/admin/video/<int:video_id>/delete")
@_admin_required
def delete_video(video_id: int):
    with db_connect() as con:
        row = con.execute("SELECT video_file,thumbnail_file FROM videos WHERE id=?", (video_id,)).fetchone()
        if not row:
            return _error("ویدیو پیدا نشد.", 404)
        con.execute("DELETE FROM videos WHERE id=?", (video_id,))
    for filename in (row["video_file"], row["thumbnail_file"]):
        if filename:
            (MEDIA_DIR / Path(filename).name).unlink(missing_ok=True)
    return jsonify({"ok": True})


@admin_blueprint.post("/api/admin/user/<int:user_id>/ban")
@_admin_required
def ban_user(user_id: int):
    data = request.get_json(silent=True) or {}
    banned = bool(data.get("banned", True))
    if user_id == request.vidrana_admin_id:
        return _error("نمی‌توانی حساب خودت را مسدود کنی.")
    with db_connect() as con:
        target = con.execute("SELECT id,is_admin FROM users WHERE id=?", (user_id,)).fetchone()
        if not target:
            return _error("کانال پیدا نشد.", 404)
        if target["is_admin"]:
            return _error("مسدودکردن حساب مدیر از این بخش مجاز نیست.", 403)
        con.execute("UPDATE users SET is_banned=? WHERE id=?", (1 if banned else 0, user_id))
    return jsonify({"ok": True, "banned": banned})


@admin_blueprint.post("/api/admin/user/<int:user_id>/verify")
@_admin_required
def verify_user(user_id: int):
    data = request.get_json(silent=True) or {}
    verified = bool(data.get("verified", False))
    with db_connect() as con:
        target = con.execute("SELECT id FROM users WHERE id=?", (user_id,)).fetchone()
        if not target:
            return _error("کانال پیدا نشد.", 404)
        con.execute("UPDATE users SET is_verified=? WHERE id=?", (1 if verified else 0, user_id))
    return jsonify({"ok": True, "is_verified": verified})


@admin_blueprint.post("/api/admin/user/<int:user_id>/business")
@_admin_required
def business_user(user_id: int):
    data = request.get_json(silent=True) or {}
    is_business = bool(data.get("is_business", False))
    with db_connect() as con:
        target = con.execute("SELECT id FROM users WHERE id=?", (user_id,)).fetchone()
        if not target:
            return _error("کانال پیدا نشد.", 404)
        con.execute("UPDATE users SET is_business=? WHERE id=?", (1 if is_business else 0, user_id))
    return jsonify({"ok": True, "is_business": is_business})
