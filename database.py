# -*- coding: utf-8 -*-
"""SQLite schema, migrations and connection helpers for VIDRANA V7."""
import os
import secrets
import sqlite3
from datetime import datetime, timezone

from werkzeug.security import generate_password_hash
from config import DB_PATH, ADMIN_EMAIL, ADMIN_DISPLAY_NAME, ADMIN_HANDLE


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 30000")
    return con


def init_db(app) -> None:
    with db_connect() as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            display_name TEXT NOT NULL,
            handle TEXT NOT NULL COLLATE NOCASE UNIQUE,
            email TEXT NOT NULL COLLATE NOCASE UNIQUE,
            phone TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL DEFAULT 0,
            is_banned INTEGER NOT NULL DEFAULT 0,
            is_verified INTEGER NOT NULL DEFAULT 0,
            is_business INTEGER NOT NULL DEFAULT 0,
            avatar_file TEXT,
            banner_file TEXT,
            bio TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS follows (
            follower_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            followed_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            PRIMARY KEY (follower_id, followed_id),
            CHECK (follower_id <> followed_id)
        );
        CREATE TABLE IF NOT EXISTS videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL,
            tags TEXT NOT NULL DEFAULT '',
            video_file TEXT NOT NULL,
            thumbnail_file TEXT,
            views INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS upload_sessions (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL,
            tags TEXT NOT NULL DEFAULT '',
            original_name TEXT NOT NULL,
            extension TEXT NOT NULL,
            expected_size INTEGER NOT NULL,
            received_size INTEGER NOT NULL DEFAULT 0,
            temp_file TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS upload_completions (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            expected_size INTEGER NOT NULL,
            finished_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_videos_created ON videos(created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_videos_user ON videos(user_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_videos_category_created ON videos(category, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_videos_category_views ON videos(category, views DESC);
        CREATE INDEX IF NOT EXISTS idx_upload_user ON upload_sessions(user_id, created_at DESC);
        CREATE TABLE IF NOT EXISTS video_likes (
            video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            PRIMARY KEY(video_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS saved_videos (
            video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            PRIMARY KEY(video_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS watch_history (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            watched_at TEXT NOT NULL,
            PRIMARY KEY(user_id,video_id)
        );
        CREATE INDEX IF NOT EXISTS idx_comments_video ON comments(video_id,created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_history_user ON watch_history(user_id,watched_at DESC);
        """)

        # Backwards-compatible migration from V3 and earlier databases.
        user_columns = {row["name"] for row in con.execute("PRAGMA table_info(users)").fetchall()}
        if "is_verified" not in user_columns:
            con.execute("ALTER TABLE users ADD COLUMN is_verified INTEGER NOT NULL DEFAULT 0")
        if "is_business" not in user_columns:
            con.execute("ALTER TABLE users ADD COLUMN is_business INTEGER NOT NULL DEFAULT 0")
        if "avatar_file" not in user_columns:
            con.execute("ALTER TABLE users ADD COLUMN avatar_file TEXT")
        if "banner_file" not in user_columns:
            con.execute("ALTER TABLE users ADD COLUMN banner_file TEXT")
        if "bio" not in user_columns:
            con.execute("ALTER TABLE users ADD COLUMN bio TEXT NOT NULL DEFAULT ''")

        video_columns = {row["name"] for row in con.execute("PRAGMA table_info(videos)").fetchall()}
        if "tags" not in video_columns:
            con.execute("ALTER TABLE videos ADD COLUMN tags TEXT NOT NULL DEFAULT ''")
        upload_columns = {row["name"] for row in con.execute("PRAGMA table_info(upload_sessions)").fetchall()}
        if "tags" not in upload_columns:
            con.execute("ALTER TABLE upload_sessions ADD COLUMN tags TEXT NOT NULL DEFAULT ''")
        # Keep older V4 category selections visible under their current equivalent pages.
        category_aliases = {
            "آموزشی": "تحصیلات و یادگیری",
            "تکنولوژی": "فناوری و رایانه",
            "ورزش": "ورزشی",
            "فیلم و سریال": "فیلم، سریال و مستند",
        }
        for old_name, new_name in category_aliases.items():
            con.execute("UPDATE videos SET category=? WHERE category=?", (new_name, old_name))
            con.execute("UPDATE upload_sessions SET category=? WHERE category=?", (new_name, old_name))

        # Remove all legacy live-stream data and the obsolete permission column.
        con.executescript("""
            DROP TABLE IF EXISTS live_messages;
            DROP TABLE IF EXISTS live_signals;
            DROP TABLE IF EXISTS live_participants;
            DROP TABLE IF EXISTS live_streams;
        """)
        if "can_stream" in user_columns:
            try:
                con.execute("ALTER TABLE users DROP COLUMN can_stream")
            except sqlite3.OperationalError:
                # Older SQLite builds may not support DROP COLUMN. The column is
                # no longer queried or exposed by the app, so the app still works.
                pass

        # Keep the existing session secret stable across upgrades.
        secret_row = con.execute("SELECT value FROM settings WHERE key='secret_key'").fetchone()
        if secret_row:
            app.secret_key = secret_row["value"]
        else:
            secret = secrets.token_urlsafe(48)
            con.execute("INSERT INTO settings(key,value) VALUES('secret_key',?)", (secret,))
            app.secret_key = secret

        # Exactly one account is an administrator: the configured owner email.
        # V6 accidentally used admin@example.com by default; migrate its legacy
        # arsalan_admin account to the correct owner email when it is still free.
        admin = con.execute(
            "SELECT id FROM users WHERE email=? COLLATE NOCASE", (ADMIN_EMAIL,)
        ).fetchone()
        if not admin:
            legacy_admin = con.execute("""
                SELECT id FROM users
                WHERE lower(handle)=lower(?) AND is_admin=1
                ORDER BY id LIMIT 1
            """, (ADMIN_HANDLE,)).fetchone()
            if legacy_admin:
                email_owner = con.execute(
                    "SELECT id FROM users WHERE email=? COLLATE NOCASE", (ADMIN_EMAIL,)
                ).fetchone()
                if not email_owner:
                    con.execute("UPDATE users SET email=? WHERE id=?", (ADMIN_EMAIL, legacy_admin["id"]))
                    admin = legacy_admin

        configured_password = os.environ.get("VIDRANA_ADMIN_PASSWORD", "").strip()
        generated_password = None
        if not admin:
            if not configured_password:
                configured_password = secrets.token_urlsafe(18)
                generated_password = configured_password
            admin_phone = "+999000000000"
            while con.execute("SELECT 1 FROM users WHERE phone=?", (admin_phone,)).fetchone():
                admin_phone = "+999" + secrets.token_hex(5)
            cur = con.execute("""
                INSERT INTO users(display_name,handle,email,phone,password_hash,
                                  is_admin,is_banned,is_verified,is_business,created_at)
                VALUES(?,?,?,?,?,1,0,1,0,?)
            """, (ADMIN_DISPLAY_NAME, ADMIN_HANDLE, ADMIN_EMAIL, admin_phone,
                  generate_password_hash(configured_password), utc_now()))
            admin_id = cur.lastrowid
        else:
            admin_id = admin["id"]
            if configured_password:
                con.execute("UPDATE users SET password_hash=? WHERE id=?",
                            (generate_password_hash(configured_password), admin_id))

        # First demote everyone, then promote only the one owner account.
        con.execute("UPDATE users SET is_admin=0")
        con.execute("UPDATE users SET is_admin=1,is_verified=1,is_banned=0 WHERE id=?", (admin_id,))
        if generated_password:
            print("\n" + "=" * 58)
            print("VIDRANA OWNER ACCOUNT CREATED")
            print("Email:", ADMIN_EMAIL)
            print("Temporary password (save it now):", generated_password)
            print("Change it after first login from Studio > Change password.")
            print("=" * 58 + "\n")

