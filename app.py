import io
import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

import click
from flask import (
    Flask, abort, current_app, flash, g, redirect, render_template, request, send_file,
    session, url_for,
)
from flask.cli import with_appcontext
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash

CATEGORIES = ("Broken equipment", "Lighting", "Cleanliness", "Water supply", "Safety", "Landscaping", "Other")
PRIORITIES = ("Low", "Normal", "High", "Urgent")
STATUSES = ("Registered", "Assigned", "In Progress", "Resolved")
NEXT_STATUS = {"Assigned": "In Progress", "In Progress": "Resolved"}
MAX_PHOTO = 5 * 1024 * 1024
COMPLAINT_ID = re.compile(r"PK-[A-F0-9]{16}")

def create_app(instance_path=None):
    app = Flask(__name__, instance_path=instance_path)
    instance = Path(app.instance_path)
    instance.mkdir(parents=True, exist_ok=True)
    secret_file = instance / "session.key"
    app.config.update(
        SECRET_KEY=os.environ.get("PARK_CARE_SECRET") or local_secret(secret_file),
        DATABASE=instance / "park-care.sqlite3",
        MAX_CONTENT_LENGTH=MAX_PHOTO + 128 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    app.jinja_env.globals.update(
        categories=CATEGORIES, priorities=PRIORITIES, statuses=STATUSES,
        next_status=NEXT_STATUS, csrf_token=csrf_token,
    )
    app.teardown_appcontext(close_db)
    app.before_request(load_user)
    app.after_request(response_headers)
    for rule, methods, view in ROUTES:
        app.add_url_rule(rule, view_func=view, methods=methods)
    app.register_error_handler(413, photo_too_large)
    app.cli.add_command(create_user)
    with app.app_context():
       get_db().executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
       create_hosted_accounts()
    return app  

def local_secret(path):
    try:
        with path.open("x", encoding="ascii") as handle:
            handle.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    return path.read_text(encoding="ascii")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(32)
    return session["csrf"]


def load_user():
    g.user = get_db().execute(
        "SELECT id, username, role FROM users WHERE id = ?", (session.get("user_id"),)
    ).fetchone()
    if request.method == "POST":
        provided = request.form.get("csrf", "")
        expected = session.get("csrf")
        if not expected or not provided.isascii() or not secrets.compare_digest(expected, provided):
            abort(400, "Invalid form. Reload the page and submit it again.")


def response_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


def roles(*allowed):
    def decorate(view):
        @wraps(view)
        def protected(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("login"))
            if g.user["role"] not in allowed:
                abort(403)
            return view(*args, **kwargs)

        return protected

    return decorate


def form_text(name, label, limit, minimum=1):
    value = request.form.get(name, "").strip()
    if len(value) < minimum or len(value) > limit:
        raise ValueError(f"{label} must be between {minimum} and {limit} characters.")
    return value


def form_choice(name, label, options):
    value = request.form.get(name)
    if value not in options:
        raise ValueError(f"Choose a valid {label}.")
    return value


def insert_user(username, password, role):
    username = username.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username):
        raise ValueError("Use 3–32 letters, numbers, dots, hyphens or underscores for the username.")
    if not 8 <= len(password) <= 128:
        raise ValueError("Use 8–128 characters for the password.")
    db = get_db()
    try:
        with db:
            db.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, generate_password_hash(password), role),
            )
    except sqlite3.IntegrityError as error:
        raise ValueError("That username is already taken.") from error


@click.command("create-user")
@click.argument("username")
@click.option("--role", type=click.Choice(["admin", "staff"]), required=True)
@click.password_option()
@with_appcontext
def create_user(username, role, password):
    """Create a staff or administrator account."""
    try:
        insert_user(username, password, role)
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"Created {role} account for {username}.")

def create_hosted_accounts():
    accounts = [
        ("PARK_CARE_ADMIN_USERNAME", "PARK_CARE_ADMIN_PASSWORD", "admin"),
        ("PARK_CARE_STAFF_USERNAME", "PARK_CARE_STAFF_PASSWORD", "staff"),
    ]

    for user_key, pass_key, role in accounts:
        username = os.environ.get(user_key, "").strip()
        password = os.environ.get(pass_key, "")

        if not username and not password:
            continue

        if not username or not password:
            raise RuntimeError(f"Both {user_key} and {pass_key} are required.")

        existing = get_db().execute(
            "SELECT role FROM users WHERE username = ?", (username,)
        ).fetchone()

        if existing:
            if existing["role"] != role:
                raise RuntimeError(f"Username {username} already has a different role.")
            continue

        insert_user(username, password, role)


def home():
    return render_template("home.html")


def register():
    if request.method == "POST":
        try:
            insert_user(request.form.get("username", ""), request.form.get("password", ""), "citizen")
        except ValueError as error:
            return render_template("account.html", register=True, error=str(error)), 400
        flash("Your citizen account is ready. Sign in to report an issue.")
        return redirect(url_for("login"))
    return render_template("account.html", register=True)


def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if user is None or len(password) > 128 or not check_password_hash(user["password_hash"], password):
            return render_template("account.html", error="Check your username and password."), 400
        session.clear()
        session["user_id"] = user["id"]
        return redirect(url_for("dashboard"))
    return render_template("account.html")


def logout():
    session.clear()
    return redirect(url_for("home"))


def read_photo():
    upload = request.files.get("photo")
    if not upload or not upload.filename:
        return None
    data = upload.stream.read(MAX_PHOTO + 1)
    if len(data) > MAX_PHOTO:
        raise ValueError("The photo must be 5 MB or smaller.")
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > 25_000_000:
                raise ValueError("The photo must be smaller than 25 megapixels.")
            image = ImageOps.exif_transpose(image)
            image.thumbnail((1600, 1600))
            output = io.BytesIO()
            image.convert("RGB").save(output, format="JPEG", quality=85)
            return output.getvalue()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as error:
        raise ValueError("Choose a valid JPEG, PNG or WebP photo.") from error


def photo_too_large(_error):
    return render_template("message.html", heading="Upload too large", message="Choose a photo of 5 MB or smaller."), 413


def add_history(db, complaint_id, status, remark):
    db.execute(
        "INSERT INTO history (complaint_id, status, remark) VALUES (?, ?, ?)",
        (complaint_id, status, remark),
    )


@roles("citizen")
def report():
    if request.method == "POST":
        try:
            park = form_text("park", "Park name", 100)
            location = form_text("location", "Location in the park", 160)
            category = form_choice("category", "category", CATEGORIES)
            description = form_text("description", "Description", 1500, minimum=10)
            photo = read_photo()
        except ValueError as error:
            return render_template("report.html", error=str(error)), 400
        complaint_id = "PK-" + secrets.token_hex(8).upper()
        db = get_db()
        with db:
            db.execute(
                """INSERT INTO complaints (id, citizen_id, park, location, category, description, photo)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (complaint_id, g.user["id"], park, location, category, description, photo),
            )
            add_history(db, complaint_id, "Registered", "Complaint received.")
        flash("Complaint submitted. Save this ID to track it.")
        return redirect(url_for("track", id=complaint_id))
    return render_template("report.html")


def track():
    complaint_id = request.args.get("id", "").strip().upper()
    db = get_db()
    complaint = None
    if COMPLAINT_ID.fullmatch(complaint_id):
        complaint = db.execute(
            "SELECT id, park, category, status, merged_into FROM complaints WHERE id = ?",
            (complaint_id,),
        ).fetchone()
    if complaint is None:
        return render_template("track.html", lookup=complaint_id), (404 if complaint_id else 200)

    canonical = complaint
    if complaint["merged_into"]:
        canonical = db.execute(
            "SELECT id, park, category, status FROM complaints WHERE id = ?", (complaint["merged_into"],)
        ).fetchone()
    timeline = db.execute(
        """SELECT status, remark, recorded_at FROM history WHERE complaint_id = ?
           ORDER BY id DESC""",
        (canonical["id"],),
    ).fetchall()
    return render_template("track.html", lookup=complaint_id, complaint=canonical, timeline=timeline)


DETAILS = """SELECT c.id, c.citizen_id, c.park, c.location, c.category, c.description,
                    c.photo IS NOT NULL AS has_photo, c.priority, c.status, c.staff_id,
                    c.merged_into, c.created_at, u.username AS assignee
             FROM complaints c LEFT JOIN users u ON c.staff_id = u.id"""


@roles("citizen", "staff", "admin")
def dashboard():
    db = get_db()
    filters = {key: request.args.get(key, "").strip() for key in ("park", "category", "priority", "status")}
    query = DETAILS
    conditions = []
    params = []
    if g.user["role"] == "admin":
        for key in filters:
            if filters[key]:
                conditions.append(f"c.{key} = ? COLLATE NOCASE")
                params.append(filters[key])
    elif g.user["role"] == "staff":
        conditions.extend(("c.staff_id = ?", "c.merged_into IS NULL"))
        params.append(g.user["id"])
    else:
        conditions.append("c.citizen_id = ?")
        params.append(g.user["id"])
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    complaints = db.execute(query + " ORDER BY c.created_at DESC, c.rowid DESC", params).fetchall()
    return render_template("dashboard.html", complaints=complaints, filters=filters)


def complaint_detail(complaint_id):
    complaint = get_db().execute(DETAILS + " WHERE c.id = ?", (complaint_id,)).fetchone()
    if complaint is None:
        abort(404)
    role = g.user["role"]
    if role == "citizen" and complaint["citizen_id"] != g.user["id"]:
        abort(404)
    if role == "staff" and (complaint["staff_id"] != g.user["id"] or complaint["merged_into"]):
        abort(404)
    return complaint


@roles("citizen", "staff", "admin")
def detail(complaint_id):
    complaint = complaint_detail(complaint_id)
    db = get_db()
    timeline = db.execute(
        "SELECT status, remark, recorded_at FROM history WHERE complaint_id = ? ORDER BY id DESC", (complaint_id,)
    ).fetchall()
    staff = []
    if g.user["role"] == "admin":
        staff = db.execute("SELECT id, username FROM users WHERE role = 'staff' ORDER BY username").fetchall()
    return render_template("detail.html", complaint=complaint, timeline=timeline, staff=staff)


@roles("citizen", "staff", "admin")
def photo(complaint_id):
    complaint = complaint_detail(complaint_id)
    if not complaint["has_photo"]:
        abort(404)
    row = get_db().execute("SELECT photo FROM complaints WHERE id = ?", (complaint_id,)).fetchone()
    return send_file(io.BytesIO(row["photo"]), mimetype="image/jpeg")


@roles("admin")
def assign(complaint_id):
    db = get_db()
    try:
        priority = form_choice("priority", "priority", PRIORITIES)
        with db:
            db.execute("BEGIN IMMEDIATE")
            complaint = complaint_detail(complaint_id)
            if complaint["merged_into"] or complaint["status"] == "Resolved":
                raise ValueError("This complaint is closed for assignment changes.")
            staff_id = request.form.get("staff_id")
            assignee = db.execute(
                "SELECT id FROM users WHERE id = ? AND role = 'staff'", (staff_id,)
            ).fetchone()
            if staff_id and assignee is None:
                raise ValueError("Choose a valid maintenance staff member.")
            if not assignee and complaint["staff_id"] is not None:
                raise ValueError("Choose a staff member to keep this complaint assigned.")
            new_staff = assignee["id"] if assignee else None
            status = "Assigned" if new_staff and complaint["status"] == "Registered" else complaint["status"]
            db.execute(
                "UPDATE complaints SET staff_id = ?, priority = ?, status = ? WHERE id = ?",
                (new_staff, priority, status, complaint_id),
            )
            if new_staff != complaint["staff_id"]:
                remark = "Assigned to maintenance." if status != complaint["status"] else "Reassigned to maintenance."
                add_history(db, complaint_id, status, remark)
        flash("Assignment and priority saved.")
    except ValueError as error:
        flash(str(error), "error")
    return redirect(url_for("detail", complaint_id=complaint_id))


@roles("staff")
def progress(complaint_id):
    db = get_db()
    try:
        remark = form_text("remark", "Work remarks", 500)
        with db:
            db.execute("BEGIN IMMEDIATE")
            complaint = complaint_detail(complaint_id)
            status = NEXT_STATUS.get(complaint["status"])
            if status is None or request.form.get("status") != status:
                raise ValueError("This status update is no longer available.")
            db.execute(
                """UPDATE complaints SET status = ?,
                   resolved_at = CASE WHEN ? = 'Resolved' THEN CURRENT_TIMESTAMP END WHERE id = ?""",
                (status, status, complaint_id),
            )
            add_history(db, complaint_id, status, remark)
        flash("Work status updated.")
    except ValueError as error:
        flash(str(error), "error")
    return redirect(url_for("detail", complaint_id=complaint_id))


@roles("admin")
def merge(complaint_id):
    db = get_db()
    target_id = request.form.get("target", "").strip().upper()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            source = complaint_detail(complaint_id)
            if not COMPLAINT_ID.fullmatch(target_id) or target_id == source["id"]:
                raise ValueError("Enter the ID of a different complaint.")
            target = db.execute("SELECT id, merged_into FROM complaints WHERE id = ?", (target_id,)).fetchone()
            if target is None:
                raise ValueError("The destination complaint could not be found.")
            if source["merged_into"] or target["merged_into"]:
                raise ValueError("Choose two complaints that have not already been merged into another record.")
            db.execute(
                "UPDATE complaints SET merged_into = ? WHERE id = ? OR merged_into = ?",
                (target_id, complaint_id, complaint_id),
            )
            add_history(db, complaint_id, source["status"], f"Duplicate merged into {target_id}.")
        flash(f"Duplicate merged into {target_id}.")
    except ValueError as error:
        flash(str(error), "error")
    return redirect(url_for("detail", complaint_id=complaint_id))


@roles("admin")
def reports():
    db = get_db()
    totals = db.execute(
        """SELECT COUNT(*) AS total, COUNT(resolved_at) AS resolved,
                  AVG((julianday(resolved_at) - julianday(created_at)) * 24.0) AS hours
           FROM complaints WHERE merged_into IS NULL"""
    ).fetchone()
    groups = db.execute(
        """SELECT category, COUNT(*) AS total, COUNT(resolved_at) AS resolved
           FROM complaints WHERE merged_into IS NULL GROUP BY category ORDER BY total DESC, category"""
    ).fetchall()
    return render_template("reports.html", totals=totals, groups=groups)


ROUTES = (
    ("/", ["GET"], home),
    ("/register", ["GET", "POST"], register),
    ("/login", ["GET", "POST"], login),
    ("/logout", ["POST"], logout),
    ("/report", ["GET", "POST"], report),
    ("/track", ["GET"], track),
    ("/dashboard", ["GET"], dashboard),
    ("/complaints/<complaint_id>", ["GET"], detail),
    ("/complaints/<complaint_id>/photo", ["GET"], photo),
    ("/complaints/<complaint_id>/assign", ["POST"], assign),
    ("/complaints/<complaint_id>/progress", ["POST"], progress),
    ("/complaints/<complaint_id>/merge", ["POST"], merge),
    ("/reports", ["GET"], reports),
)
