from flask import Flask, render_template, redirect, url_for, session, request, flash, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from uuid import uuid4
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import sqlite3
import json
import os
from pathlib import Path
from functools import wraps
from datetime import datetime
import io
import zipfile

MAX_REQUEST_SIZE = 50 * 1024 * 1024
MAX_DOCUMENT_SIZE = 20 * 1024 * 1024
MAX_IMAGE_SIZE = 10 * 1024 * 1024

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-before-production")
app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_SIZE

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "school.db"
TRANSLATIONS_DIR = BASE_DIR / "translations"
UPLOAD_ROOT = BASE_DIR / "uploads"
DOCUMENT_DIR = UPLOAD_ROOT / "documents"
IMAGE_DIR = UPLOAD_ROOT / "images"
NEWS_IMAGE_DIR = IMAGE_DIR / "news"
GALLERY_IMAGE_DIR = IMAGE_DIR / "gallery"
for directory in (DOCUMENT_DIR, NEWS_IMAGE_DIR, GALLERY_IMAGE_DIR):
    directory.mkdir(parents=True, exist_ok=True)

DOCUMENT_EXTENSIONS = {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx"}
IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
LANGUAGES = {"ru": "Русский", "kk": "Қазақша", "en": "English"}

ADMIN_LOGIN = "Kalamkas"
ADMIN_PASSWORD = "k1979m"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def add_column_if_missing(conn, table, column, definition):
    columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS news (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title_ru TEXT NOT NULL,
            title_kk TEXT NOT NULL,
            title_en TEXT NOT NULL,
            text_ru TEXT NOT NULL,
            text_kk TEXT NOT NULL,
            text_en TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    add_column_if_missing(conn, "news", "image_file", "TEXT")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS news_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            news_id INTEGER NOT NULL,
            file_name TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(news_id) REFERENCES news(id) ON DELETE CASCADE
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title_ru TEXT NOT NULL,
            title_kk TEXT NOT NULL,
            title_en TEXT NOT NULL,
            file_name TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS additional_education (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title_ru TEXT NOT NULL,
            title_kk TEXT NOT NULL,
            title_en TEXT NOT NULL,
            description_ru TEXT NOT NULL,
            description_kk TEXT NOT NULL,
            description_en TEXT NOT NULL,
            schedule_ru TEXT DEFAULT '',
            schedule_kk TEXT DEFAULT '',
            schedule_en TEXT DEFAULT '',
            location_ru TEXT DEFAULT '',
            location_kk TEXT DEFAULT '',
            location_en TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS gallery (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title_ru TEXT NOT NULL,
            title_kk TEXT NOT NULL,
            title_en TEXT NOT NULL,
            file_name TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Stage 8: publication status and ordering
    add_column_if_missing(conn, "news", "status", "TEXT DEFAULT 'published'")
    add_column_if_missing(conn, "documents", "status", "TEXT DEFAULT 'published'")
    add_column_if_missing(conn, "additional_education", "status", "TEXT DEFAULT 'published'")
    add_column_if_missing(conn, "gallery", "status", "TEXT DEFAULT 'published'")
    add_column_if_missing(conn, "gallery", "sort_order", "INTEGER DEFAULT 0")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS announcements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title_ru TEXT NOT NULL, title_kk TEXT NOT NULL, title_en TEXT NOT NULL,
            text_ru TEXT NOT NULL, text_kk TEXT NOT NULL, text_en TEXT NOT NULL,
            status TEXT DEFAULT 'published', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS site_settings (
            key TEXT PRIMARY KEY, value TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS menu_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, label_ru TEXT NOT NULL, label_kk TEXT NOT NULL, label_en TEXT NOT NULL,
            target TEXT NOT NULL, visible INTEGER DEFAULT 1, sort_order INTEGER DEFAULT 0
        )
    """)

    defaults = {
        "hero_title_ru": "Добро пожаловать на официальный сайт школы",
        "hero_title_kk": "Мектептің ресми сайтына қош келдіңіз",
        "hero_title_en": "Welcome to the school's official website",
        "hero_text_ru": "Официальная информация, новости и документы школы.",
        "hero_text_kk": "Мектептің ресми ақпараты, жаңалықтары мен құжаттары.",
        "hero_text_en": "Official school information, news and documents.",
    }
    for k,v in defaults.items():
        conn.execute("INSERT OR IGNORE INTO site_settings(key,value) VALUES (?,?)", (k,v))
    if conn.execute("SELECT COUNT(*) FROM menu_items").fetchone()[0] == 0:
        items=[
            ("Главная","Басты бет","Home","#home",1,1),
            ("О школе","Мектеп туралы","About school","#school-info",1,2),
            ("Новости","Жаңалықтар","News","#news",1,3),
            ("Документы","Құжаттар","Documents","#documents",1,4),
            ("Доп. образование","Қосымша білім","Additional education","#additional",1,5),
            ("Галерея","Галерея","Gallery","#gallery",1,6),
            ("Контакты","Байланыстар","Contacts","#contacts",1,7),
        ]
        conn.executemany("INSERT INTO menu_items(label_ru,label_kk,label_en,target,visible,sort_order) VALUES (?,?,?,?,?,?)",items)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS school_sections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            section_key TEXT UNIQUE NOT NULL,
            title_ru TEXT NOT NULL,
            title_kk TEXT NOT NULL,
            title_en TEXT NOT NULL,
            content_ru TEXT NOT NULL,
            content_kk TEXT NOT NULL,
            content_en TEXT NOT NULL,
            sort_order INTEGER DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    default_sections = [
        ("history", "История школы", "Мектеп тарихы", "School history", "Добавьте историю школы через админ-панель.", "Мектеп тарихын әкімшілік панель арқылы қосыңыз.", "Add the school's history through the admin panel.", 1),
        ("administration", "Администрация", "Әкімшілік", "Administration", "Добавьте сведения об администрации через админ-панель.", "Әкімшілік туралы ақпаратты басқару панелі арқылы қосыңыз.", "Add administration information through the admin panel.", 2),
        ("achievements", "Достижения", "Жетістіктер", "Achievements", "Добавьте достижения школы через админ-панель.", "Мектеп жетістіктерін басқару панелі арқылы қосыңыз.", "Add school achievements through the admin panel.", 3),
        ("schedule", "Расписание", "Сабақ кестесі", "Schedule", "Добавьте актуальное расписание через админ-панель.", "Актуалды сабақ кестесін басқару панелі арқылы қосыңыз.", "Add the current schedule through the admin panel.", 4),
        ("requisites", "Реквизиты", "Реквизиттер", "Requisites", "Добавьте официальные реквизиты школы через админ-панель.", "Мектептің ресми реквизиттерін басқару панелі арқылы қосыңыз.", "Add the school's official requisites through the admin panel.", 5),
        ("faq", "Частые вопросы", "Жиі қойылатын сұрақтар", "FAQ", "Добавьте ответы на частые вопросы через админ-панель.", "Жиі қойылатын сұрақтарға жауаптарды басқару панелі арқылы қосыңыз.", "Add answers to frequently asked questions through the admin panel.", 6),
    ]
    for row in default_sections:
        conn.execute("INSERT OR IGNORE INTO school_sections (section_key,title_ru,title_kk,title_en,content_ru,content_kk,content_en,sort_order) VALUES (?,?,?,?,?,?,?,?)", row)

    requested = conn.execute("SELECT id FROM admins WHERE username = ?", (ADMIN_LOGIN,)).fetchone()
    if requested:
        conn.execute(
            "UPDATE admins SET password_hash=? WHERE username=?",
            (generate_password_hash(ADMIN_PASSWORD), ADMIN_LOGIN)
        )
    else:
        old_admin = conn.execute("SELECT id FROM admins ORDER BY id LIMIT 1").fetchone()
        if old_admin:
            conn.execute(
                "UPDATE admins SET username=?, password_hash=? WHERE id=?",
                (ADMIN_LOGIN, generate_password_hash(ADMIN_PASSWORD), old_admin["id"])
            )
        else:
            conn.execute(
                "INSERT INTO admins (username, password_hash) VALUES (?, ?)",
                (ADMIN_LOGIN, generate_password_hash(ADMIN_PASSWORD))
            )
    conn.commit()
    conn.close()


def allowed_file(filename, extensions):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in extensions


def get_translations(language):
    if language not in LANGUAGES:
        language = "ru"
    with (TRANSLATIONS_DIR / f"{language}.json").open("r", encoding="utf-8") as file:
        return json.load(file)


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_id"):
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)
    return wrapped


def auto_translate(text, source, target):
    """Translate text using two public endpoints with a short fallback chain.
    The site remains usable if one translation endpoint is temporarily unavailable.
    """
    if not text or source == target:
        return text

    errors = []
    # 1) Google public translate endpoint
    try:
        params = urlencode({"client": "gtx", "sl": source, "tl": target, "dt": "t", "q": text})
        url = "https://translate.googleapis.com/translate_a/single?" + params
        req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
        translated = "".join(part[0] for part in data[0] if part and part[0])
        if translated:
            return translated
    except Exception as exc:
        errors.append(exc)

    # 2) MyMemory fallback
    try:
        params = urlencode({"q": text, "langpair": f"{source}|{target}"})
        url = "https://api.mymemory.translated.net/get?" + params
        req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))
        translated = data.get("responseData", {}).get("translatedText", "")
        if translated and translated.lower() != text.lower():
            return translated
    except Exception as exc:
        errors.append(exc)

    raise RuntimeError("Автоматический перевод временно недоступен. Попробуйте ещё раз через несколько секунд.")


def build_multilingual(source_language, title, fields=None):
    fields = fields or {}
    values = {}
    for target in ("ru", "kk", "en"):
        values[f"title_{target}"] = auto_translate(title, source_language, target)
        for key, value in fields.items():
            values[f"{key}_{target}"] = auto_translate(value or "", source_language, target)
    return values


def save_uploaded_images(files, target_dir, prefix="img"):
    saved = []
    for file in files:
        if not file or not file.filename:
            continue
        if not allowed_file(file.filename, IMAGE_EXTENSIONS):
            raise ValueError("Разрешены JPG, JPEG, PNG и WEBP.")
        file.stream.seek(0, os.SEEK_END)
        size = file.stream.tell()
        file.stream.seek(0)
        if size > MAX_IMAGE_SIZE:
            raise ValueError("Каждая фотография должна быть не больше 10 МБ.")
        original = secure_filename(file.filename)
        ext = original.rsplit(".", 1)[1].lower()
        stored = f"{prefix}_{uuid4().hex}.{ext}"
        file.save(target_dir / stored)
        saved.append(stored)
    return saved


@app.context_processor
def inject_globals():
    return {"languages": LANGUAGES, "current_language": session.get("language", "ru")}


@app.route("/")
def index():
    language = session.get("language", "ru")
    conn = get_db()
    news = conn.execute("SELECT * FROM news WHERE COALESCE(status,'published')='published' ORDER BY id DESC LIMIT 6").fetchall()
    documents = conn.execute("SELECT * FROM documents WHERE COALESCE(status,'published')='published' ORDER BY id DESC LIMIT 6").fetchall()
    additional = conn.execute("SELECT * FROM additional_education WHERE COALESCE(status,'published')='published' ORDER BY id DESC").fetchall()
    gallery = conn.execute("SELECT * FROM gallery WHERE COALESCE(status,'published')='published' ORDER BY sort_order ASC, id DESC LIMIT 12").fetchall()
    announcements = conn.execute("SELECT * FROM announcements WHERE status='published' ORDER BY id DESC LIMIT 5").fetchall()
    school_sections = {row["section_key"]: row for row in conn.execute("SELECT * FROM school_sections ORDER BY sort_order").fetchall()}
    menu_items = conn.execute("SELECT * FROM menu_items WHERE visible=1 ORDER BY sort_order").fetchall()
    settings = {row['key']: row['value'] for row in conn.execute("SELECT * FROM site_settings").fetchall()}
    news_ids = [row["id"] for row in news]
    news_images = {}
    if news_ids:
        placeholders = ",".join("?" for _ in news_ids)
        rows = conn.execute(
            f"SELECT * FROM news_images WHERE news_id IN ({placeholders}) ORDER BY id ASC",
            news_ids
        ).fetchall()
        for row in rows:
            news_images.setdefault(row["news_id"], []).append(row)
    conn.close()
    return render_template(
        "index.html", t=get_translations(language), news=news, documents=documents,
        additional=additional, gallery=gallery, news_images=news_images, school_sections=school_sections,
        announcements=announcements, menu_items=menu_items, settings=settings
    )


@app.route("/school/<section_key>")
def school_section(section_key):
    language = session.get("language", "ru")
    conn = get_db()
    item = conn.execute("SELECT * FROM school_sections WHERE section_key=?", (section_key,)).fetchone()
    conn.close()
    if not item:
        return render_template("404.html", t=get_translations(language)), 404
    return render_template("school_section.html", t=get_translations(language), item=item)


@app.route("/language/<language>")
def change_language(language):
    if language in LANGUAGES:
        session["language"] = language
    return redirect(request.referrer or url_for("index"))



@app.route("/search")
def search():
    query = request.args.get("q", "").strip()
    language = session.get("language", "ru")
    results = {"news": [], "documents": [], "additional": []}
    if query:
        like = f"%{query}%"
        conn = get_db()
        results["news"] = conn.execute("""
            SELECT * FROM news
            WHERE status='published' AND (title_ru LIKE ? OR title_kk LIKE ? OR title_en LIKE ?
               OR text_ru LIKE ? OR text_kk LIKE ? OR text_en LIKE ?)
            ORDER BY id DESC LIMIT 30
        """, (like, like, like, like, like, like)).fetchall()
        results["documents"] = conn.execute("""
            SELECT * FROM documents
            WHERE status='published' AND (title_ru LIKE ? OR title_kk LIKE ? OR title_en LIKE ?)
            ORDER BY id DESC LIMIT 30
        """, (like, like, like)).fetchall()
        results["additional"] = conn.execute("""
            SELECT * FROM additional_education
            WHERE status='published' AND (title_ru LIKE ? OR title_kk LIKE ? OR title_en LIKE ?
               OR description_ru LIKE ? OR description_kk LIKE ? OR description_en LIKE ?)
            ORDER BY id DESC LIMIT 30
        """, (like, like, like, like, like, like)).fetchall()
        conn.close()
    total = sum(len(v) for v in results.values())
    return render_template("search.html", t=get_translations(language), query=query, results=results, total=total)


@app.route("/news/<int:news_id>")
def news_detail(news_id):
    language = session.get("language", "ru")
    conn = get_db()
    item = conn.execute("SELECT * FROM news WHERE id=?", (news_id,)).fetchone()
    images = conn.execute("SELECT * FROM news_images WHERE news_id=? ORDER BY id", (news_id,)).fetchall()
    related = conn.execute("SELECT * FROM news WHERE id != ? ORDER BY id DESC LIMIT 3", (news_id,)).fetchall()
    conn.close()
    if not item:
        return render_template("404.html", t=get_translations(language)), 404
    return render_template("news_detail.html", t=get_translations(language), item=item, images=images, related=related)


@app.route("/documents/<int:document_id>")
def document_detail(document_id):
    language = session.get("language", "ru")
    conn = get_db()
    item = conn.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone()
    conn.close()
    if not item:
        return render_template("404.html", t=get_translations(language)), 404
    return render_template("document_detail.html", t=get_translations(language), item=item)


@app.route("/additional/<int:item_id>")
def additional_detail(item_id):
    language = session.get("language", "ru")
    conn = get_db()
    item = conn.execute("SELECT * FROM additional_education WHERE id=?", (item_id,)).fetchone()
    conn.close()
    if not item:
        return render_template("404.html", t=get_translations(language)), 404
    return render_template("additional_detail.html", t=get_translations(language), item=item)


@app.route("/gallery")
def gallery_page():
    language = session.get("language", "ru")
    conn = get_db()
    gallery = conn.execute("SELECT * FROM gallery ORDER BY id DESC").fetchall()
    school_sections = conn.execute("SELECT * FROM school_sections ORDER BY sort_order").fetchall()
    conn.close()
    return render_template("gallery.html", t=get_translations(language), gallery=gallery)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if session.get("admin_id"):
        return redirect(url_for("admin_dashboard"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        conn = get_db()
        admin = conn.execute("SELECT * FROM admins WHERE username = ?", (username,)).fetchone()
        conn.close()
        if admin and check_password_hash(admin["password_hash"], password):
            session["admin_id"] = admin["id"]
            session["admin_username"] = admin["username"]
            return redirect(url_for("admin_dashboard"))
        flash("Неверный логин или пароль.", "error")
    return render_template("admin/login.html")


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


@app.route("/admin")
@admin_required
def admin_dashboard():
    conn = get_db()
    news = conn.execute("SELECT * FROM news ORDER BY id DESC").fetchall()
    documents = conn.execute("SELECT * FROM documents ORDER BY id DESC").fetchall()
    additional = conn.execute("SELECT * FROM additional_education ORDER BY id DESC").fetchall()
    gallery = conn.execute("SELECT * FROM gallery ORDER BY sort_order ASC, id DESC").fetchall()
    announcements = conn.execute("SELECT * FROM announcements ORDER BY id DESC").fetchall()
    menu_items = conn.execute("SELECT * FROM menu_items ORDER BY sort_order").fetchall()
    school_sections = conn.execute("SELECT * FROM school_sections ORDER BY sort_order").fetchall()
    news_images = conn.execute("SELECT * FROM news_images ORDER BY id DESC").fetchall()
    conn.close()
    return render_template(
        "admin/dashboard.html", news=news, documents=documents,
        additional=additional, gallery=gallery, news_images=news_images, school_sections=school_sections,
        announcements=announcements, menu_items=menu_items, admin_username=session.get("admin_username")
    )


@app.route("/admin/news/add", methods=["GET", "POST"])
@admin_required
def add_news():
    if request.method == "POST":
        source_language = request.form.get("source_language", "ru")
        title = request.form.get("title", "").strip()
        text = request.form.get("text", "").strip()
        photos = request.files.getlist("photos")
        if source_language not in LANGUAGES:
            source_language = "ru"
        if not title or not text:
            flash("Заполните заголовок и текст новости.", "error")
        else:
            try:
                translated = build_multilingual(source_language, title, {"text": text})
                saved = save_uploaded_images(photos, NEWS_IMAGE_DIR, "news")
            except Exception as exc:
                flash(str(exc) or "Не удалось создать новость.", "error")
            else:
                conn = get_db()
                cursor = conn.execute("""
                    INSERT INTO news (title_ru, title_kk, title_en, text_ru, text_kk, text_en)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    translated["title_ru"], translated["title_kk"], translated["title_en"],
                    translated["text_ru"], translated["text_kk"], translated["text_en"]
                ))
                news_id = cursor.lastrowid
                for filename in saved:
                    conn.execute("INSERT INTO news_images (news_id, file_name) VALUES (?, ?)", (news_id, filename))
                conn.commit()
                conn.close()
                flash("Новость опубликована. Перевод и фотографии добавлены.", "success")
                return redirect(url_for("admin_dashboard"))
    return render_template("admin/news_form.html", item=None, languages=LANGUAGES)


@app.route("/admin/news/<int:news_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_news(news_id):
    conn = get_db()
    item = conn.execute("SELECT * FROM news WHERE id = ?", (news_id,)).fetchone()
    existing_images = conn.execute("SELECT * FROM news_images WHERE news_id=? ORDER BY id", (news_id,)).fetchall()
    if not item:
        conn.close()
        return redirect(url_for("admin_dashboard"))
    if request.method == "POST":
        source_language = request.form.get("source_language", "ru")
        title = request.form.get("title", "").strip()
        text = request.form.get("text", "").strip()
        photos = request.files.getlist("photos")
        if source_language not in LANGUAGES:
            source_language = "ru"
        if not title or not text:
            flash("Заполните заголовок и текст новости.", "error")
        else:
            try:
                translated = build_multilingual(source_language, title, {"text": text})
                saved = save_uploaded_images(photos, NEWS_IMAGE_DIR, "news")
            except Exception as exc:
                flash(str(exc) or "Не удалось обновить новость.", "error")
            else:
                conn.execute("""
                    UPDATE news SET title_ru=?, title_kk=?, title_en=?, text_ru=?, text_kk=?, text_en=? WHERE id=?
                """, (
                    translated["title_ru"], translated["title_kk"], translated["title_en"],
                    translated["text_ru"], translated["text_kk"], translated["text_en"], news_id
                ))
                for filename in saved:
                    conn.execute("INSERT INTO news_images (news_id, file_name) VALUES (?, ?)", (news_id, filename))
                conn.commit()
                conn.close()
                flash("Новость обновлена.", "success")
                return redirect(url_for("admin_dashboard"))
    conn.close()
    return render_template("admin/news_form.html", item=item, existing_images=existing_images, languages=LANGUAGES)


@app.post("/admin/news/<int:news_id>/delete")
@admin_required
def delete_news(news_id):
    conn = get_db()
    images = conn.execute("SELECT file_name FROM news_images WHERE news_id=?", (news_id,)).fetchall()
    conn.execute("DELETE FROM news WHERE id = ?", (news_id,))
    conn.commit()
    conn.close()
    for image in images:
        path = NEWS_IMAGE_DIR / image["file_name"]
        if path.exists():
            path.unlink()
    flash("Новость удалена.", "success")
    return redirect(url_for("admin_dashboard"))


@app.post("/admin/news-images/<int:image_id>/delete")
@admin_required
def delete_news_image(image_id):
    conn = get_db()
    image = conn.execute("SELECT * FROM news_images WHERE id=?", (image_id,)).fetchone()
    if image:
        conn.execute("DELETE FROM news_images WHERE id=?", (image_id,))
        conn.commit()
        path = NEWS_IMAGE_DIR / image["file_name"]
        if path.exists():
            path.unlink()
    conn.close()
    flash("Фотография удалена из новости.", "success")
    return redirect(request.referrer or url_for("admin_dashboard"))


@app.route("/news-images/<path:filename>")
def serve_news_image(filename):
    return send_from_directory(NEWS_IMAGE_DIR, filename)


@app.route("/documents/<path:filename>")
def download_document(filename):
    return send_from_directory(DOCUMENT_DIR, filename, as_attachment=False)


@app.route("/admin/documents/add", methods=["GET", "POST"])
@admin_required
def add_document():
    if request.method == "POST":
        source_language = request.form.get("source_language", "ru")
        title = request.form.get("title", "").strip()
        file = request.files.get("document")
        if source_language not in LANGUAGES:
            source_language = "ru"
        if not title:
            flash("Введите название документа.", "error")
        elif not file or not file.filename:
            flash("Выберите файл.", "error")
        elif not allowed_file(file.filename, DOCUMENT_EXTENSIONS):
            flash("Разрешены PDF, Word, Excel и PowerPoint файлы.", "error")
        else:
            file.stream.seek(0, os.SEEK_END)
            size = file.stream.tell()
            file.stream.seek(0)
            if size > MAX_DOCUMENT_SIZE:
                flash("Размер документа не должен превышать 20 МБ.", "error")
                return render_template("admin/document_form.html", languages=LANGUAGES)
            try:
                translated = build_multilingual(source_language, title)
            except Exception:
                flash("Не удалось выполнить автоматический перевод названия. Проверьте интернет-соединение и попробуйте ещё раз.", "error")
                return render_template("admin/document_form.html", languages=LANGUAGES)
            original_name = secure_filename(file.filename)
            extension = original_name.rsplit(".", 1)[1].lower()
            stored_name = f"{uuid4().hex}.{extension}"
            file.save(DOCUMENT_DIR / stored_name)
            conn = get_db()
            conn.execute("INSERT INTO documents (title_ru, title_kk, title_en, file_name) VALUES (?, ?, ?, ?)",
                         (translated["title_ru"], translated["title_kk"], translated["title_en"], stored_name))
            conn.commit()
            conn.close()
            flash("Документ опубликован.", "success")
            return redirect(url_for("admin_dashboard"))
    return render_template("admin/document_form.html", languages=LANGUAGES)


@app.post("/admin/documents/<int:document_id>/delete")
@admin_required
def delete_document(document_id):
    conn = get_db()
    document = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
    if document:
        conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
        conn.commit()
        file_path = DOCUMENT_DIR / document["file_name"]
        if file_path.exists():
            file_path.unlink()
        flash("Документ удалён.", "success")
    conn.close()
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/additional/add", methods=["GET", "POST"])
@admin_required
def add_additional():
    if request.method == "POST":
        source_language = request.form.get("source_language", "ru")
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        schedule = request.form.get("schedule", "").strip()
        location = request.form.get("location", "").strip()
        if source_language not in LANGUAGES:
            source_language = "ru"
        if not title or not description:
            flash("Заполните название и описание кружка или секции.", "error")
        else:
            try:
                translated = build_multilingual(source_language, title, {
                    "description": description,
                    "schedule": schedule,
                    "location": location,
                })
            except Exception:
                flash("Не удалось выполнить автоматический перевод. Проверьте интернет-соединение.", "error")
            else:
                conn = get_db()
                conn.execute("""
                    INSERT INTO additional_education
                    (title_ru,title_kk,title_en,description_ru,description_kk,description_en,
                     schedule_ru,schedule_kk,schedule_en,location_ru,location_kk,location_en)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """, tuple(translated[k] for k in (
                    "title_ru","title_kk","title_en","description_ru","description_kk","description_en",
                    "schedule_ru","schedule_kk","schedule_en","location_ru","location_kk","location_en"
                )))
                conn.commit()
                conn.close()
                flash("Направление добавлено и переведено.", "success")
                return redirect(url_for("admin_dashboard"))
    return render_template("admin/additional_form.html", item=None, languages=LANGUAGES)


@app.route("/admin/additional/<int:item_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_additional(item_id):
    conn = get_db()
    item = conn.execute("SELECT * FROM additional_education WHERE id=?", (item_id,)).fetchone()
    if not item:
        conn.close()
        return redirect(url_for("admin_dashboard"))
    if request.method == "POST":
        source_language = request.form.get("source_language", "ru")
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        schedule = request.form.get("schedule", "").strip()
        location = request.form.get("location", "").strip()
        if source_language not in LANGUAGES:
            source_language = "ru"
        if not title or not description:
            flash("Заполните название и описание.", "error")
        else:
            try:
                translated = build_multilingual(source_language, title, {
                    "description": description,
                    "schedule": schedule,
                    "location": location,
                })
            except Exception:
                flash("Не удалось выполнить автоматический перевод. Проверьте интернет-соединение.", "error")
            else:
                conn.execute("""
                    UPDATE additional_education SET
                    title_ru=?,title_kk=?,title_en=?,description_ru=?,description_kk=?,description_en=?,
                    schedule_ru=?,schedule_kk=?,schedule_en=?,location_ru=?,location_kk=?,location_en=?
                    WHERE id=?
                """, tuple(translated[k] for k in (
                    "title_ru","title_kk","title_en","description_ru","description_kk","description_en",
                    "schedule_ru","schedule_kk","schedule_en","location_ru","location_kk","location_en"
                )) + (item_id,))
                conn.commit()
                conn.close()
                flash("Направление обновлено.", "success")
                return redirect(url_for("admin_dashboard"))
    conn.close()
    return render_template("admin/additional_form.html", item=item, languages=LANGUAGES)


@app.post("/admin/additional/<int:item_id>/delete")
@admin_required
def delete_additional(item_id):
    conn = get_db()
    conn.execute("DELETE FROM additional_education WHERE id=?", (item_id,))
    conn.commit()
    conn.close()
    flash("Направление удалено.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/gallery/add", methods=["GET", "POST"])
@admin_required
def add_gallery():
    if request.method == "POST":
        source_language = request.form.get("source_language", "ru")
        title = request.form.get("title", "").strip()
        photos = request.files.getlist("photos")
        if source_language not in LANGUAGES:
            source_language = "ru"
        if not title:
            flash("Введите название или подпись фотографии.", "error")
        elif not photos or not any(file and file.filename for file in photos):
            flash("Выберите хотя бы одну фотографию.", "error")
        else:
            try:
                translated = build_multilingual(source_language, title)
                saved = save_uploaded_images(photos, GALLERY_IMAGE_DIR, "gallery")
            except Exception as exc:
                flash(str(exc) or "Не удалось добавить фотографии.", "error")
            else:
                conn = get_db()
                current_max = conn.execute("SELECT COALESCE(MAX(sort_order),0) FROM gallery").fetchone()[0]
                for offset, filename in enumerate(saved, 1):
                    conn.execute("""
                        INSERT INTO gallery (title_ru,title_kk,title_en,file_name,sort_order) VALUES (?,?,?,?,?)
                    """, (translated["title_ru"], translated["title_kk"], translated["title_en"], filename, current_max + offset))
                conn.commit()
                conn.close()
                flash(f"Добавлено фотографий: {len(saved)}.", "success")
                return redirect(url_for("admin_dashboard"))
    return render_template("admin/gallery_form.html", languages=LANGUAGES)


@app.post("/admin/gallery/<int:gallery_id>/delete")
@admin_required
def delete_gallery(gallery_id):
    conn = get_db()
    item = conn.execute("SELECT * FROM gallery WHERE id=?", (gallery_id,)).fetchone()
    if item:
        conn.execute("DELETE FROM gallery WHERE id=?", (gallery_id,))
        conn.commit()
        path = GALLERY_IMAGE_DIR / item["file_name"]
        if path.exists():
            path.unlink()
        flash("Фотография удалена из галереи.", "success")
    conn.close()
    return redirect(url_for("admin_dashboard"))


@app.route("/gallery-images/<path:filename>")
def serve_gallery_image(filename):
    return send_from_directory(GALLERY_IMAGE_DIR, filename)


@app.route("/admin/school/<section_key>", methods=["GET", "POST"])
@admin_required
def edit_school_section(section_key):
    conn = get_db()
    item = conn.execute("SELECT * FROM school_sections WHERE section_key=?", (section_key,)).fetchone()
    if not item:
        conn.close()
        return redirect(url_for("admin_dashboard"))
    if request.method == "POST":
        source_language = request.form.get("source_language", "ru")
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()
        if source_language not in LANGUAGES:
            source_language = "ru"
        if not title or not content:
            flash("Заполните заголовок и содержание.", "error")
        else:
            try:
                translated = build_multilingual(source_language, title, {"content": content})
            except Exception:
                flash("Автоматический перевод временно недоступен. Попробуйте ещё раз.", "error")
            else:
                conn.execute("""UPDATE school_sections SET title_ru=?,title_kk=?,title_en=?,content_ru=?,content_kk=?,content_en=?,updated_at=CURRENT_TIMESTAMP WHERE section_key=?""", (
                    translated["title_ru"], translated["title_kk"], translated["title_en"], translated["content_ru"], translated["content_kk"], translated["content_en"], section_key))
                conn.commit(); conn.close()
                flash("Раздел школы обновлён.", "success")
                return redirect(url_for("admin_dashboard"))
    conn.close()
    return render_template("admin/school_section_form.html", item=item, languages=LANGUAGES)



@app.route("/admin/announcements/add", methods=["GET","POST"])
@admin_required
def add_announcement():
    if request.method == "POST":
        source=request.form.get("source_language","ru"); title=request.form.get("title","").strip(); text=request.form.get("text","").strip()
        status=request.form.get("status","published")
        if source not in LANGUAGES: source="ru"
        if not title or not text: flash("Заполните заголовок и текст объявления.","error")
        else:
            try: tr=build_multilingual(source,title,{"text":text})
            except Exception: flash("Автоматический перевод временно недоступен.","error")
            else:
                c=get_db(); c.execute("INSERT INTO announcements(title_ru,title_kk,title_en,text_ru,text_kk,text_en,status) VALUES (?,?,?,?,?,?,?)",(tr['title_ru'],tr['title_kk'],tr['title_en'],tr['text_ru'],tr['text_kk'],tr['text_en'],status)); c.commit(); c.close(); flash("Объявление сохранено.","success"); return redirect(url_for('admin_dashboard'))
    return render_template('admin/announcement_form.html', languages=LANGUAGES)

@app.post("/admin/announcements/<int:item_id>/toggle")
@admin_required
def toggle_announcement(item_id):
    c=get_db(); row=c.execute("SELECT status FROM announcements WHERE id=?",(item_id,)).fetchone()
    if row: c.execute("UPDATE announcements SET status=? WHERE id=?",('draft' if row['status']=='published' else 'published',item_id)); c.commit()
    c.close(); return redirect(url_for('admin_dashboard'))

@app.post("/admin/announcements/<int:item_id>/delete")
@admin_required
def delete_announcement(item_id):
    c=get_db(); c.execute("DELETE FROM announcements WHERE id=?",(item_id,)); c.commit(); c.close(); flash("Объявление удалено.","success"); return redirect(url_for('admin_dashboard'))

@app.route("/admin/settings", methods=["GET","POST"])
@admin_required
def admin_settings():
    c=get_db()
    if request.method=='POST':
        for key in ('hero_title','hero_text'):
            for lang in LANGUAGES:
                k=f'{key}_{lang}'; c.execute("INSERT INTO site_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(k,request.form.get(k,'').strip()))
        c.commit(); c.close(); flash("Главная страница обновлена.","success"); return redirect(url_for('admin_settings'))
    settings={r['key']:r['value'] for r in c.execute('SELECT * FROM site_settings').fetchall()}; c.close()
    return render_template('admin/settings.html',settings=settings,languages=LANGUAGES)

@app.route("/admin/menu", methods=["GET","POST"])
@admin_required
def admin_menu():
    c=get_db()
    if request.method=='POST':
        ids=request.form.getlist('item_id')
        for pos,item_id in enumerate(ids,1):
            visible=1 if request.form.get(f'visible_{item_id}')=='1' else 0
            c.execute("UPDATE menu_items SET visible=?,sort_order=? WHERE id=?",(visible,pos,item_id))
        c.commit(); c.close(); flash("Меню обновлено.","success"); return redirect(url_for('admin_menu'))
    items=c.execute('SELECT * FROM menu_items ORDER BY sort_order').fetchall(); c.close(); return render_template('admin/menu.html',items=items)

@app.post("/admin/gallery/<int:gallery_id>/move/<direction>")
@admin_required
def move_gallery(gallery_id,direction):
    c=get_db(); item=c.execute('SELECT * FROM gallery WHERE id=?',(gallery_id,)).fetchone()
    if item:
        op='<' if direction=='up' else '>'
        other=c.execute(f"SELECT * FROM gallery WHERE sort_order {op} ? ORDER BY sort_order {'DESC' if direction=='up' else 'ASC'}, id {'DESC' if direction=='up' else 'ASC'} LIMIT 1",(item['sort_order'],)).fetchone()
        if other:
            a,b=item['sort_order'],other['sort_order']; c.execute('UPDATE gallery SET sort_order=? WHERE id=?',(b,item['id'])); c.execute('UPDATE gallery SET sort_order=? WHERE id=?',(a,other['id']))
        c.commit()
    c.close(); return redirect(url_for('admin_dashboard'))

@app.post("/admin/news/<int:news_id>/toggle")
@admin_required
def toggle_news(news_id):
    c=get_db(); r=c.execute('SELECT status FROM news WHERE id=?',(news_id,)).fetchone()
    if r: c.execute("UPDATE news SET status=? WHERE id=?",('draft' if r['status']=='published' else 'published',news_id)); c.commit()
    c.close(); return redirect(url_for('admin_dashboard'))

@app.post("/admin/documents/<int:document_id>/toggle")
@admin_required
def toggle_document(document_id):
    c=get_db(); r=c.execute('SELECT status FROM documents WHERE id=?',(document_id,)).fetchone()
    if r: c.execute("UPDATE documents SET status=? WHERE id=?",('draft' if r['status']=='published' else 'published',document_id)); c.commit()
    c.close(); return redirect(url_for('admin_dashboard'))

@app.get("/admin/backup")
@admin_required
def admin_backup():
    memory=io.BytesIO()
    with zipfile.ZipFile(memory,'w',zipfile.ZIP_DEFLATED) as z:
        if DB_PATH.exists(): z.write(DB_PATH,'school.db')
        for folder in (DOCUMENT_DIR,NEWS_IMAGE_DIR,GALLERY_IMAGE_DIR):
            if folder.exists():
                for p in folder.rglob('*'):
                    if p.is_file(): z.write(p,p.relative_to(BASE_DIR))
    memory.seek(0)
    return app.response_class(memory.getvalue(),mimetype='application/zip',headers={'Content-Disposition':f'attachment; filename=school_backup_{datetime.now():%Y%m%d_%H%M}.zip'})

@app.route("/admin/password", methods=["GET", "POST"])
@admin_required
def change_password():
    if request.method == "POST":
        old_password = request.form.get("old_password", "")
        new_password = request.form.get("new_password", "")
        conn = get_db()
        admin = conn.execute("SELECT * FROM admins WHERE id = ?", (session["admin_id"],)).fetchone()
        if not check_password_hash(admin["password_hash"], old_password):
            flash("Старый пароль указан неверно.", "error")
        elif len(new_password) < 8:
            flash("Новый пароль должен содержать минимум 8 символов.", "error")
        else:
            conn.execute("UPDATE admins SET password_hash=? WHERE id=?", (generate_password_hash(new_password), session["admin_id"]))
            conn.commit()
            flash("Пароль успешно изменён.", "success")
            conn.close()
            return redirect(url_for("admin_dashboard"))
        conn.close()
    return render_template("admin/password.html")



@app.errorhandler(404)
def not_found(_error):
    language = session.get("language", "ru")
    return render_template("404.html", t=get_translations(language)), 404


@app.errorhandler(413)
def too_large(_error):
    return redirect(url_for("admin_dashboard")) if session.get("admin_id") else redirect(url_for("admin_login"))


init_db()

if __name__ == "__main__":
    app.run(debug=True)
