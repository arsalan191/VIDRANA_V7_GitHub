# VIDRANA V7 — Persian Video Platform

A Persian-language video-sharing platform with a clean white interface. The V7 source is kept together in one project folder: website, admin UI, admin API, database code, templates, CSS, and JavaScript. Live streaming is not included.

## Run on Windows

1. Install Python 3.10 or newer.
2. Extract this folder.
3. Double-click `start.bat`.
4. On first startup, the app creates the SQLite database and the owner account. If no `VIDRANA_ADMIN_PASSWORD` is configured, a temporary password is printed in the console. Save it and change it after signing in.
5. Open `http://127.0.0.1:5000`.
6. Sign in to the administrator account using the fixed owner email `arsalanmehdizadeh3785@gmail.com` and its password. The admin page is available at `http://127.0.0.1:5000/#/admin`.

When upgrading from V5/V6, stop the old server first, then copy its `vidrana_data/` folder beside the new `app.py` so that accounts and uploaded media stay available. Keep `.env` only on your computer/server. Never copy either local data item into the GitHub upload.

Only the account with the fixed owner email can access admin endpoints. Other users remain ordinary users even if an old database accidentally marked them as administrators. On upgrade, the previous V6 `arsalan_admin` placeholder account is moved to the fixed owner email when that email is not already registered; all other admin flags are cleared.

## Upload this source to GitHub

1. Create a new repository on GitHub (for example, `vidrana`).
2. Extract the ZIP and open the `VIDRANA_V7_GitHub` folder.
3. Upload the **contents of this folder** to the repository root. Do not upload the outer ZIP file itself.
4. Keep `.gitignore`, `README.md`, `README_FA.txt`, `app.py`, `admin_panel.py`, `config.py`, `database.py`, `requirements.txt`, `start.bat`, `templates/`, and `static/` together.
5. Commit the upload with a message such as `Add VIDRANA V7 source`.

**Never publish** `.env`, `vidrana_data/`, database files, uploaded videos/images, `.venv/`, or any passwords. The included `.gitignore` excludes these local files. The admin source is part of the project and is protected by a server-side fixed-email check; do not put account passwords in source files or README.

GitHub stores the source code, but GitHub Pages cannot run the Python/Flask backend. To make the full application available on the internet, deploy this source to a Python-capable server with HTTPS and persistent storage.

## V7 fixes

- Search by display name, `@handle`, and numeric channel ID.
- Persian/Arabic keyboard variants (`ي/ی` and `ك/ک`) are normalized for search.
- Search failures now show a meaningful message in the page and are logged by the server instead of leaving the results stuck on “searching”.
- Admin backend is stored beside the website code; there is no separate admin ZIP or folder dependency.
- Only the owner account email can access the admin panel and its APIs.
- Existing categories, page layout, and white visual theme are preserved.
- Additive database migration keeps existing accounts, videos, follows, badges, and history.

## Notes

This is a development starter. For a public service, use HTTPS, a production WSGI server, persistent storage, regular backups, rate limits, and server-side video scanning/transcoding. The built-in chunk-upload lock is designed for a single application process; multi-worker deployments require cross-process locking or object storage with atomic upload coordination.

**ساخته شده در 2026**
