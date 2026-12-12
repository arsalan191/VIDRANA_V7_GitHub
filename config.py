# -*- coding: utf-8 -*-
"""Central configuration for VIDRANA."""
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "vidrana_data"
MEDIA_DIR = DATA_DIR / "media"
TEMP_UPLOAD_DIR = DATA_DIR / "upload_tmp"
DB_PATH = DATA_DIR / "vidrana.sqlite3"

# Read a local .env file without requiring an extra package.
_env_path = APP_DIR / ".env"
if _env_path.exists():
    for _line in _env_path.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _key, _value = _line.split("=", 1)
        os.environ.setdefault(_key.strip(), _value.strip().strip('"').strip("'"))

for folder in (DATA_DIR, MEDIA_DIR, TEMP_UPLOAD_DIR):
    folder.mkdir(parents=True, exist_ok=True)

ADMIN_EMAIL = "arsalanmehdizadeh3785@gmail.com"  # Fixed owner identity; cannot be changed through .env.
ADMIN_DISPLAY_NAME = "ارسلان مهدی زاده"
ADMIN_HANDLE = "arsalan_admin"
MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB
MAX_COVER_BYTES = 5 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 4 * 1024 * 1024  # 4 MiB per HTTP request
MAX_REQUEST_BYTES = UPLOAD_CHUNK_BYTES + 1024 * 1024
ALLOWED_VIDEO_EXTENSIONS = {"mp4", "webm", "m4v"}
ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
CATEGORIES = [
    "ماینکرافت", "گیم تاک", "گفت‌وگو", "گیمینگ", "بازی و سرگرمی", "سرگرمی", "ورزشی",
    "کارتون و انیمیشن", "طنز و کمدی", "تحصیلات و یادگیری", "فیلم، سریال و مستند",
    "موسیقی", "خبری", "فناوری و رایانه", "سفر و گردشگری", "حیوانات",
    "کسب‌وکار", "فرهنگ و هنر", "استایل و مد", "سلامت و تندرستی",
    "غذا و نوشیدنی", "خودرو و وسایل نقلیه", "کودک و خانواده", "خانه و زندگی",
    "محیط زیست", "مالی و اقتصادی", "اجتماعی", "علوم پایه",
    "کشاورزی و باغبانی", "متفرقه",
]
ADMIN_NAMES = ["شاهروخ", "کیان خانی", "هیراد شاهمرادی"]
