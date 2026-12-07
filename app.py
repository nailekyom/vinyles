"""Site de collection de vinyles (chezmoy.com).

Pages publiques en lecture seule (collection, envies) et un unique compte
admin pour ajouter, modifier, supprimer et déplacer les vinyles.
"""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from datetime import timedelta
from functools import lru_cache, wraps
from pathlib import Path

import click
from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

import discogs

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = Path(os.environ.get("DATA_DIR") or BASE_DIR / "data")
COVERS_DIR = DATA_DIR / "covers"
DB_PATH = DATA_DIR / "vinyles.db"

# Le nom du statut est aussi le nom de la route qui l'affiche.
STATUSES = {"collection": "Ma collection", "wishlist": "Liste d'envies"}
TEXT_LIMITS = {"artist": 200, "title": 200, "label": 200, "genre": 200, "notes": 2000}
MAX_COVER_BYTES = 8 * 1024 * 1024
MIN_PASSWORD_LENGTH = 12

# Limitation des essais de connexion (fenêtre glissante).
LOGIN_WINDOW = 15 * 60
LOGIN_MAX_PER_IP = 5
LOGIN_MAX_GLOBAL = 30

SCHEMA = """
CREATE TABLE IF NOT EXISTS vinyls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist TEXT NOT NULL,
    title TEXT NOT NULL,
    year INTEGER,
    label TEXT,
    genre TEXT,
    notes TEXT,
    cover TEXT,
    status TEXT NOT NULL CHECK (status IN ('collection', 'wishlist')),
    position INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS admin (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    username TEXT NOT NULL,
    password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (
    ip TEXT NOT NULL,
    at REAL NOT NULL
);
"""

secret_key = os.environ.get("SECRET_KEY", "")
if len(secret_key) < 32 or secret_key == "change-moi":
    raise RuntimeError(
        "SECRET_KEY absent ou trop court : copie .env.example en .env et mets-y "
        "une valeur aléatoire (python -c \"import secrets; print(secrets.token_hex(32))\")."
    )

app = Flask(__name__)
app.config.update(
    SECRET_KEY=secret_key,
    SESSION_COOKIE_NAME="vinyles_session",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "1") != "0",
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    MAX_CONTENT_LENGTH=MAX_COVER_BYTES + 1024 * 1024,
    WTF_CSRF_TIME_LIMIT=None,
)
# Le site est derrière Cloudflare Tunnel : on fait confiance à un seul proxy.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
csrf = CSRFProtect(app)


# --------------------------------------------------------------------------
# Base de données
# --------------------------------------------------------------------------

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=10)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    COVERS_DIR.mkdir(parents=True, exist_ok=True)
    db = get_db()
    db.executescript(SCHEMA)
    # Bases créées avant l'ajout de la priorité des envies.
    columns = {row[1] for row in db.execute("PRAGMA table_info(vinyls)")}
    if "position" not in columns:
        try:
            db.execute("ALTER TABLE vinyls ADD COLUMN position INTEGER")
        except sqlite3.OperationalError as exc:  # l'autre worker gunicorn l'a fait en même temps
            if "duplicate column" not in str(exc):
                raise
    # Les envies sans rang (anciennes bases) sont classées à la suite, par ordre d'ajout.
    unranked = db.execute(
        "SELECT id FROM vinyls WHERE status = 'wishlist' AND position IS NULL ORDER BY id"
    ).fetchall()
    if unranked:
        start = next_wish_position(db)
        db.executemany(
            "UPDATE vinyls SET position = ? WHERE id = ?",
            [(start + i, row[0]) for i, row in enumerate(unranked)],
        )
    db.commit()


def next_wish_position(db):
    """Un nouveau disque arrive en bas de la liste d'envies."""
    return db.execute(
        "SELECT COALESCE(MAX(position), 0) + 1 FROM vinyls WHERE status = 'wishlist'"
    ).fetchone()[0]


with app.app_context():
    init_db()


def get_vinyl_or_404(vid):
    row = get_db().execute("SELECT * FROM vinyls WHERE id = ?", (vid,)).fetchone()
    if row is None:
        abort(404)
    return row


# --------------------------------------------------------------------------
# Authentification
# --------------------------------------------------------------------------

def get_admin():
    return get_db().execute(
        "SELECT username, password_hash FROM admin WHERE id = 1"
    ).fetchone()


def auth_fingerprint(password_hash):
    """Empreinte stockée dans la session : changer le mot de passe déconnecte tout le monde."""
    return hmac.new(
        app.secret_key.encode(), password_hash.encode(), hashlib.sha256
    ).hexdigest()


def is_admin():
    if "is_admin" not in g:
        token = session.get("auth")
        admin = get_admin() if token else None
        g.is_admin = bool(
            admin and hmac.compare_digest(token, auth_fingerprint(admin["password_hash"]))
        )
    return g.is_admin


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not is_admin():
            if request.method == "GET":
                return redirect(url_for("login", next=request.path))
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def client_ip():
    return request.headers.get("CF-Connecting-IP") or request.remote_addr or "?"


def too_many_attempts(ip):
    db = get_db()
    db.execute("DELETE FROM login_attempts WHERE at < ?", (time.time() - LOGIN_WINDOW,))
    db.commit()
    per_ip = db.execute("SELECT COUNT(*) FROM login_attempts WHERE ip = ?", (ip,)).fetchone()[0]
    total = db.execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0]
    return per_ip >= LOGIN_MAX_PER_IP or total >= LOGIN_MAX_GLOBAL


def safe_next():
    target = request.args.get("next", "")
    return target if re.fullmatch(r"/[A-Za-z0-9_\-/]*", target) else None


@app.route("/connexion", methods=["GET", "POST"])
def login():
    if is_admin():
        return redirect(url_for("collection"))
    if request.method == "POST":
        ip = client_ip()
        if too_many_attempts(ip):
            flash("Trop de tentatives. Réessaie dans un quart d'heure.", "error")
            return render_template("login.html"), 429
        admin = get_admin()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        # On vérifie toujours le mot de passe pour ne pas trahir le nom d'utilisateur.
        password_ok = check_password_hash(admin["password_hash"], password) if admin else False
        username_ok = bool(admin) and hmac.compare_digest(
            username.encode(), admin["username"].encode()
        )
        db = get_db()
        if password_ok and username_ok:
            db.execute("DELETE FROM login_attempts WHERE ip = ?", (ip,))
            db.commit()
            session.clear()
            session.permanent = True
            session["auth"] = auth_fingerprint(admin["password_hash"])
            flash("Connecté.", "ok")
            return redirect(safe_next() or url_for("collection"))
        db.execute("INSERT INTO login_attempts (ip, at) VALUES (?, ?)", (ip, time.time()))
        db.commit()
        flash("Identifiants incorrects.", "error")
        return render_template("login.html"), 401
    return render_template("login.html")


@app.post("/deconnexion")
def logout():
    session.clear()
    flash("Déconnecté.", "ok")
    return redirect(url_for("collection"))


@app.cli.command("set-password")
@click.option("--username", prompt="Nom d'utilisateur admin")
def set_password(username):
    """Crée ou remplace le compte admin unique."""
    username = username.strip()
    if not username:
        raise click.ClickException("Nom d'utilisateur vide.")
    password = click.prompt("Mot de passe", hide_input=True, confirmation_prompt=True)
    if len(password) < MIN_PASSWORD_LENGTH:
        raise click.ClickException(f"{MIN_PASSWORD_LENGTH} caractères minimum.")
    db = get_db()
    db.execute(
        "INSERT INTO admin (id, username, password_hash) VALUES (1, ?, ?) "
        "ON CONFLICT (id) DO UPDATE SET username = excluded.username, "
        "password_hash = excluded.password_hash",
        (username, generate_password_hash(password)),
    )
    db.commit()
    click.echo("Compte admin enregistré. Les sessions existantes sont déconnectées.")


# --------------------------------------------------------------------------
# Pochettes
# --------------------------------------------------------------------------

def image_extension(data):
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def store_cover(data):
    ext = image_extension(data)
    if not ext:
        raise ValueError("Format d'image non reconnu (JPEG, PNG ou WebP uniquement).")
    name = secrets.token_hex(16) + ext
    (COVERS_DIR / name).write_bytes(data)
    return name


def delete_cover(name):
    if name:
        (COVERS_DIR / name).unlink(missing_ok=True)


def resolve_cover(current):
    """Nom de fichier de la pochette à enregistrer : fichier envoyé, puis Discogs, sinon l'actuelle."""
    upload = request.files.get("cover_file")
    if upload and upload.filename:
        data = upload.read(MAX_COVER_BYTES + 1)
        if len(data) > MAX_COVER_BYTES:
            raise ValueError("Image trop lourde (8 Mo maximum).")
        return store_cover(data)
    url = request.form.get("cover_url", "").strip()
    if url:
        return store_cover(discogs.download_image(url, MAX_COVER_BYTES))
    if request.form.get("remove_cover"):
        return None
    return current


@app.route("/pochettes/<path:name>")
def cover(name):
    return send_from_directory(COVERS_DIR, name, max_age=30 * 24 * 3600)


# --------------------------------------------------------------------------
# Pages publiques
# --------------------------------------------------------------------------

def list_page(status):
    if status == "wishlist":
        order = "position IS NULL, position, id"
    else:
        order = "artist COLLATE NOCASE, year, title COLLATE NOCASE"
    vinyls = get_db().execute(
        f"SELECT * FROM vinyls WHERE status = ? ORDER BY {order}", (status,)
    ).fetchall()
    return render_template("list.html", vinyls=vinyls, status=status, active=status)


@app.route("/")
def index():
    return redirect(url_for("collection"))


@app.route("/collection")
def collection():
    return list_page("collection")


@app.route("/envies")
def wishlist():
    return list_page("wishlist")


# --------------------------------------------------------------------------
# Administration
# --------------------------------------------------------------------------

def read_form():
    form = request.form
    data = {key: form.get(key, "").strip() for key in ("artist", "title", "year", "label", "genre", "notes")}
    errors = []
    status = form.get("status", "")
    if status not in STATUSES:
        errors.append("Choisis entre collection et liste d'envies.")
    if not data["artist"]:
        errors.append("L'artiste est obligatoire.")
    if not data["title"]:
        errors.append("Le titre de l'album est obligatoire.")
    for key, limit in TEXT_LIMITS.items():
        if len(data[key]) > limit:
            errors.append(f"Le champ « {key} » est trop long ({limit} caractères maximum).")
    year = None
    if data["year"]:
        if data["year"].isdigit() and 1900 <= int(data["year"]) <= 2100:
            year = int(data["year"])
        else:
            errors.append("L'année doit être comprise entre 1900 et 2100.")
    data["year"] = year
    data["status"] = status
    return data, errors


def form_error(vinyl, errors, mode):
    for message in errors:
        flash(message, "error")
    vinyl["cover_url"] = request.form.get("cover_url", "")
    return render_template("form.html", vinyl=vinyl, mode=mode, active=None), 400


@app.route("/admin/ajouter", methods=["GET", "POST"])
@admin_required
def add():
    if request.method == "POST":
        data, errors = read_form()
        cover_name = None
        if not errors:
            try:
                cover_name = resolve_cover(None)
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            return form_error(dict(data), errors, "add")
        db = get_db()
        position = next_wish_position(db) if data["status"] == "wishlist" else None
        db.execute(
            "INSERT INTO vinyls (artist, title, year, label, genre, notes, cover, status, position) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (data["artist"], data["title"], data["year"], data["label"], data["genre"],
             data["notes"], cover_name, data["status"], position),
        )
        db.commit()
        flash(f"« {data['title']} » ajouté.", "ok")
        return redirect(url_for(data["status"]))

    status = request.args.get("status", "wishlist")
    vinyl = {"status": status if status in STATUSES else "wishlist"}
    return render_template("form.html", vinyl=vinyl, mode="add", active=None)


@app.route("/admin/<int:vid>/modifier", methods=["GET", "POST"])
@admin_required
def edit(vid):
    row = get_vinyl_or_404(vid)
    if request.method == "POST":
        data, errors = read_form()
        cover_name = row["cover"]
        if not errors:
            try:
                cover_name = resolve_cover(row["cover"])
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            return form_error({**dict(row), **data}, errors, "edit")
        db = get_db()
        if data["status"] != "wishlist":
            position = None
        elif row["status"] == "wishlist":
            position = row["position"]
        else:
            position = next_wish_position(db)
        db.execute(
            "UPDATE vinyls SET artist = ?, title = ?, year = ?, label = ?, genre = ?, notes = ?, "
            "cover = ?, status = ?, position = ?, updated_at = datetime('now') WHERE id = ?",
            (data["artist"], data["title"], data["year"], data["label"], data["genre"],
             data["notes"], cover_name, data["status"], position, vid),
        )
        db.commit()
        if cover_name != row["cover"]:
            delete_cover(row["cover"])
        flash(f"« {data['title']} » modifié.", "ok")
        return redirect(url_for(data["status"]))
    return render_template("form.html", vinyl=dict(row), mode="edit", active=None)


@app.post("/admin/<int:vid>/acquis")
@admin_required
def acquire(vid):
    row = get_vinyl_or_404(vid)
    db = get_db()
    db.execute(
        "UPDATE vinyls SET status = 'collection', position = NULL, "
        "updated_at = datetime('now') WHERE id = ?",
        (vid,),
    )
    db.commit()
    flash(f"« {row['title']} » rejoint la collection !", "ok")
    return redirect(url_for("wishlist"))


@app.post("/admin/<int:vid>/supprimer")
@admin_required
def delete(vid):
    row = get_vinyl_or_404(vid)
    db = get_db()
    db.execute("DELETE FROM vinyls WHERE id = ?", (vid,))
    db.commit()
    delete_cover(row["cover"])
    flash(f"« {row['title']} » supprimé.", "ok")
    return redirect(url_for(row["status"]))


@app.post("/admin/envies/ordre")
@admin_required
def reorder_wishlist():
    """Enregistre l'ordre de priorité de la liste d'envies (le premier est le plus voulu)."""
    ids = (request.get_json(silent=True) or {}).get("ids")
    if not isinstance(ids, list) or not all(type(i) is int for i in ids):
        return jsonify(error="Requête invalide."), 400
    db = get_db()
    current = {row[0] for row in db.execute("SELECT id FROM vinyls WHERE status = 'wishlist'")}
    if len(ids) != len(current) or set(ids) != current:
        return jsonify(error="La liste a changé entre-temps, recharge la page."), 409
    db.executemany(
        "UPDATE vinyls SET position = ? WHERE id = ?",
        [(rank, vid) for rank, vid in enumerate(ids, start=1)],
    )
    db.commit()
    return jsonify(ok=True)


@app.route("/admin/discogs")
@admin_required
def discogs_search():
    query = request.args.get("q", "").strip()[:200]
    if not query:
        return jsonify(results=[])
    if not discogs.configured():
        return jsonify(error="Ajoute DISCOGS_TOKEN dans le fichier .env pour activer la recherche."), 503
    try:
        return jsonify(results=discogs.search(query))
    except discogs.DiscogsError as exc:
        return jsonify(error=str(exc)), 502


# --------------------------------------------------------------------------
# Divers
# --------------------------------------------------------------------------

@lru_cache(maxsize=32)
def _file_version(path, mtime):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:10]


def asset_url(filename):
    """URL d'un fichier statique avec sa version : après une mise à jour, les navigateurs
    (et le cache de Cloudflare) récupèrent forcément le nouveau fichier."""
    path = Path(app.static_folder) / filename
    try:
        version = _file_version(str(path), path.stat().st_mtime)
    except OSError:
        version = "0"
    return url_for("static", filename=filename, v=version)


@app.context_processor
def inject_globals():
    return {"is_admin": is_admin(), "statuses": STATUSES, "asset": asset_url}


@app.after_request
def security_headers(response):
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data: blob: https://i.discogs.com; "
        "style-src 'self'; script-src 'self'; object-src 'none'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if request.endpoint not in ("static", "cover"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(CSRFError)
def csrf_error(_exc):
    flash("La page avait expiré, recommence.", "error")
    return redirect(request.referrer if request.referrer and request.referrer.startswith(request.host_url) else url_for("collection"))


@app.errorhandler(403)
def forbidden(_exc):
    return render_template("error.html", message="Accès réservé à l'administrateur."), 403


@app.errorhandler(404)
def not_found(_exc):
    return render_template("error.html", message="Cette page n'existe pas."), 404


@app.errorhandler(413)
def too_large(_exc):
    return render_template("error.html", message="Fichier trop lourd (8 Mo maximum)."), 413


if __name__ == "__main__":
    app.run(debug=True)
