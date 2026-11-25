import os
import uuid
import threading
from werkzeug.utils import secure_filename
from flask import (
    Flask, render_template, request, redirect, session, flash,
    send_from_directory,
)
from werkzeug.security import generate_password_hash, check_password_hash
from database import init_db, get_connection
from translations import TRANSLATIONS, DEFAULT_LANGUAGE
from ai_analysis import analyze_media
from logic import find_duplicate, compute_priority, refresh_priority
from extra_texts import EXTRA

# Merge the extra translations (Round 1) into the main dictionary
for _lang, _texts in EXTRA.items():
    TRANSLATIONS[_lang].update(_texts)

app = Flask(__name__)
app.secret_key = "change-this-secret-key"

UPLOAD_FOLDER = "uploads"
ALLOWED_IMAGE = {"jpg", "jpeg", "png"}
ALLOWED_VIDEO = {"mp4", "mov", "avi"}

# Put the email you registered with here to access the dashboard
ADMIN_EMAILS = ["richasingh484117@gmail.com"]  # add ma'am's email here too if she needs admin access

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 MB
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

init_db()


def is_admin():
    if "user_id" not in session:
        return False
    conn = get_connection()
    user = conn.execute(
        "SELECT email FROM users WHERE id = ?", (session["user_id"],)
    ).fetchone()
    conn.close()
    return bool(user) and user["email"] in ADMIN_EMAILS


@app.context_processor
def inject_globals():
    lang = session.get("lang", DEFAULT_LANGUAGE)
    return {
        "t": TRANSLATIONS[lang],
        "current_lang": lang,
        "is_admin": is_admin(),
    }


@app.route("/set_language/<lang>")
def set_language(lang):
    if lang in TRANSLATIONS:
        session["lang"] = lang
    return redirect(request.referrer or "/")


@app.route("/")
def home():
    if "user_id" not in session:
        return render_template("landing.html")
    conn = get_connection()
    query = """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END) AS resolved,
               SUM(CASE WHEN status = 'In Progress' THEN 1 ELSE 0 END) AS progress
        FROM complaints
    """
    if is_admin():
        stats = conn.execute(query).fetchone()
        # Admin: complaints that still need action, most urgent first
        recent = conn.execute(
            """
            SELECT c.*, u.name AS user_name
            FROM complaints c JOIN users u ON u.id = c.user_id
            WHERE c.status != 'Resolved'
            ORDER BY CASE c.priority WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                     c.created_at DESC
            LIMIT 4
            """
        ).fetchall()
    else:
        stats = conn.execute(query + " WHERE user_id = ?", (session["user_id"],)).fetchone()
        # User: own latest complaints
        recent = conn.execute(
            "SELECT * FROM complaints WHERE user_id = ? ORDER BY created_at DESC LIMIT 3",
            (session["user_id"],),
        ).fetchall()
    conn.close()
    return render_template("home.html", name=session["user_name"], stats=stats, recent=recent)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"]
        email = request.form["email"]
        password = request.form["password"]

        conn = get_connection()
        existing = conn.execute(
            "SELECT id FROM users WHERE email = ?", (email,)
        ).fetchone()

        if existing:
            conn.close()
            flash("This email is already registered.")
            return redirect("/register")

        password_hash = generate_password_hash(password)
        conn.execute(
            "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
            (name, email, password_hash),
        )
        conn.commit()
        conn.close()

        flash("Registration successful. Please login.")
        return redirect("/login")

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]

        conn = get_connection()
        user = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            return redirect("/")

        flash("Invalid email or password.")
        return redirect("/login")

    return render_template("login.html")


def run_ai_in_background(complaint_id, media_path, media_type, category):
    """Runs the AI analysis after the complaint is already saved."""
    ai = analyze_media(os.path.join(UPLOAD_FOLDER, media_path), media_type)
    conn = get_connection()
    row = conn.execute(
        "SELECT duplicate_of FROM complaints WHERE id = ?", (complaint_id,)
    ).fetchone()
    dup_id = row["duplicate_of"] if row else None
    similar = 0
    if dup_id:
        similar = conn.execute(
            "SELECT COUNT(*) FROM complaints WHERE id = ? OR duplicate_of = ?",
            (dup_id, dup_id),
        ).fetchone()[0]
    priority = compute_priority(ai.get("severity"), category, similar)
    conn.execute(
        """
        UPDATE complaints
        SET ai_category = ?, ai_severity = ?, ai_summary = ?, priority = ?
        WHERE id = ?
        """,
        (ai.get("category"), ai.get("severity"), ai.get("summary"),
         priority, complaint_id),
    )
    conn.commit()
    if dup_id:
        refresh_priority(conn, dup_id)
    conn.close()


@app.route("/report", methods=["GET", "POST"])
def report():
    if "user_id" not in session:
        return redirect("/login")

    if request.method == "POST":
        category = request.form["category"]
        description = request.form["description"]
        address = request.form.get("address", "")

        latitude = request.form.get("latitude") or None
        longitude = request.form.get("longitude") or None
        if latitude and longitude:
            latitude = float(latitude)
            longitude = float(longitude)

        media_path = None
        media_type = None
        file = request.files.get("media")

        if file and file.filename:
            filename = secure_filename(file.filename)
            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

            if ext in ALLOWED_IMAGE:
                media_type = "image"
            elif ext in ALLOWED_VIDEO:
                media_type = "video"
            else:
                flash("Only JPG, PNG, MP4, MOV, AVI files are allowed.")
                return redirect("/report")

            unique_name = f"{uuid.uuid4().hex}.{ext}"
            file.save(os.path.join(app.config["UPLOAD_FOLDER"], unique_name))
            media_path = unique_name

        conn = get_connection()
        dup_id = find_duplicate(conn, category, latitude, longitude)
        similar = 0
        if dup_id:
            similar = conn.execute(
                "SELECT COUNT(*) FROM complaints WHERE id = ? OR duplicate_of = ?",
                (dup_id, dup_id),
            ).fetchone()[0]
        priority = compute_priority(None, category, similar)

        cur = conn.execute(
            """
            INSERT INTO complaints
            (user_id, category, description, address, latitude, longitude,
             media_path, media_type, duplicate_of, priority)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (session["user_id"], category, description, address,
             latitude, longitude, media_path, media_type, dup_id, priority),
        )
        complaint_id = cur.lastrowid
        conn.commit()
        if dup_id:
            refresh_priority(conn, dup_id)
        conn.close()

        if media_path:
            threading.Thread(
                target=run_ai_in_background,
                args=(complaint_id, media_path, media_type, category),
                daemon=True,
            ).start()

        lang = session.get("lang", DEFAULT_LANGUAGE)
        flash(TRANSLATIONS[lang]["report_success"])
        return redirect("/my_complaints")

    return render_template("report.html")


STATUS_MAP = {"pending": "Pending", "progress": "In Progress", "resolved": "Resolved"}


@app.route("/my_complaints")
def my_complaints():
    if "user_id" not in session:
        return redirect("/login")
    conn = get_connection()
    admin = is_admin()
    if admin:
        complaints = conn.execute(
            """
            SELECT c.*, u.name AS user_name
            FROM complaints c JOIN users u ON u.id = c.user_id
            ORDER BY CASE c.priority WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                     c.created_at DESC
            """
        ).fetchall()
    else:
        complaints = conn.execute(
            "SELECT * FROM complaints WHERE user_id = ? ORDER BY created_at DESC",
            (session["user_id"],),
        ).fetchall()
    conn.close()

    counts = {"all": len(complaints)}
    for key, value in STATUS_MAP.items():
        counts[key] = sum(1 for c in complaints if c["status"] == value)

    active = request.args.get("status", "all")
    if active in STATUS_MAP:
        complaints = [c for c in complaints if c["status"] == STATUS_MAP[active]]
    else:
        active = "all"

    return render_template(
        "my_complaints.html",
        complaints=complaints,
        admin_view=admin,
        counts=counts,
        active=active,
    )


@app.route("/dashboard")
def dashboard():
    if not is_admin():
        return redirect("/")
    conn = get_connection()
    complaints = conn.execute(
        """
        SELECT c.*, u.name AS user_name,
               (SELECT COUNT(*) FROM complaints d WHERE d.duplicate_of = c.id) AS similar
        FROM complaints c JOIN users u ON u.id = c.user_id
        ORDER BY CASE c.priority WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
                 c.created_at DESC
        """
    ).fetchall()
    conn.close()
    return render_template("dashboard.html", complaints=complaints)


@app.route("/update_status/<int:complaint_id>", methods=["POST"])
def update_status(complaint_id):
    if not is_admin():
        return redirect("/")
    status = request.form["status"]
    if status in ("Pending", "In Progress", "Resolved"):
        conn = get_connection()
        conn.execute(
            "UPDATE complaints SET status = ? WHERE id = ?", (status, complaint_id)
        )
        conn.commit()
        conn.close()
    return redirect(request.referrer or "/dashboard")


@app.route("/uploads/<filename>")
def uploaded_file(filename):
    if "user_id" not in session:
        return redirect("/login")
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")


if __name__ == "__main__":
    app.run(debug=True)