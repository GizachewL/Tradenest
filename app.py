"""TradeNest: public site, accounts, support chat, admin and marketplace on Flask + MongoDB."""
import hashlib
import hmac
import io
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

import click
from cryptography.exceptions import InvalidTag
from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, send_file,
                   request, send_from_directory, session, url_for)
from pymongo.errors import DuplicateKeyError
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

from chats import create_chats
from crypto import Box
from categories import BUSINESS_TYPES
from db import Store, connect, stamp
from email_routes import add_email_routes
from library import create_library
from mail import Mailer, clean_email
from market import create_market
from monetize import Billing, add_money_routes, shown
from tuning import MB, PARAMS, Tuning, add_tuning_routes

ROOT = Path(__file__).resolve().parent
PUBLIC_FILES = {"manual.pdf", "feed.js", "extra.js", "styles.css", "script.js", "theme.js", "menu.js", "chat.js", "messenger.js", "money.js"}  # nothing else in the folder is served
USERNAME = re.compile(r"[a-z0-9_]{3,30}")
COMMON = {"password123", "1234567890", "qwertyuiop", "password1234", "iloveyou123"}
WINDOW = timedelta(minutes=15)
# Admin stages. Only the owner can give or remove them.
USER, SUPPORT, MANAGER, ADMIN, OWNER = range(5)
STAGES = ["User", "Support agent", "Manager", "Senior admin", "Owner"]
# Lowest stage allowed to perform each action on a user of a lower stage.
NEEDS = {"disable": MANAGER, "enable": MANAGER, "reset": MANAGER, "delete": ADMIN, "stage": OWNER}


# Pages a signed-in person can use before they have given an email address.
NO_EMAIL_NEEDED = {"home", "account", "change_password", "set_email", "logout", "delete_page", "delete_account",
                   "export", "privacy", "terms", "about", "contact", "help_page", "api_session",
                   "confirm_email", "forgot", "reset_password", "market.feed", "market.image"}


def create_app(database=None):
    dev = os.environ.get("INSECURE_DEV") == "1"
    secret = os.environ.get("SECRET_KEY") or (secrets.token_hex(32) if dev else None)
    if not secret:
        raise RuntimeError("Set SECRET_KEY.")
    message_key = os.environ.get("MESSAGE_KEY") or (secrets.token_hex(32) if dev else None)
    if not message_key:
        raise RuntimeError("Set MESSAGE_KEY.")
    box = Box(message_key)
    if database is None:
        if not os.environ.get("MONGODB_URI"):
            raise RuntimeError("Set MONGODB_URI.")
        database = connect(os.environ["MONGODB_URI"])
    store = Store(database)
    db = store.db
    setting = Tuning(db)

    app = Flask(__name__, static_folder=None)
    app.config.update(
        SECRET_KEY=secret,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=not dev,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=2),
        MAX_CONTENT_LENGTH=64 * 1024,
        TRUSTED_HOSTS=os.environ.get("TRUSTED_HOSTS", "").split(",") if os.environ.get("TRUSTED_HOSTS") else None,
    )
    app.jinja_env.globals["on_render"] = bool(os.environ.get("RENDER"))
    if os.environ.get("RENDER") or os.environ.get("BEHIND_PROXY") == "1":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    dummy_hash = generate_password_hash(secrets.token_hex(16))

    def client_ip():
        # Render sits behind Cloudflare, which puts the visitor's address in this header.
        if os.environ.get("RENDER") and request.headers.get("CF-Connecting-IP"):
            return request.headers["CF-Connecting-IP"]
        return request.remote_addr

    def find_user(**query):
        return db.users.find_one(query)

    def audit(action, target=None, actor=None):
        db.audit.insert_one({"at": stamp(), "actor": actor or (g.user["id"] if g.get("user") else None),
                             "action": action, "target": target})

    # ----- rate limiting (only a keyed hash of the IP address is stored) -----
    def key(kind, value=""):
        raw = f"{kind}|{client_ip()}|{value}".encode()
        return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()

    def too_many(k, limit):
        since = datetime.now(timezone.utc) - WINDOW
        return db.attempts.count_documents({"key": k, "at": {"$gte": since}}) >= limit

    def record(k):
        db.attempts.insert_one({"key": k, "at": datetime.now(timezone.utc)})

    def limited(kind, value, limit):
        """Count one use and say whether the limit was already reached."""
        k = key(kind, value)
        if f"rate_{kind}" in PARAMS:  # the owner can change these
            limit = setting(f"rate_{kind}")
        if too_many(k, limit):
            return True
        record(k)
        return False

    def password_problem(password, username):
        if not 10 <= len(password) <= 128:
            return "Use a password of 10 to 128 characters."
        if password.lower() in COMMON or username in password.lower() or len(set(password)) < 5:
            return "That password is too easy to guess."

    def new_user(username, password, role=USER, must_change=False, **extra):
        return store.insert("users", username=username, password=generate_password_hash(password),
                            role=role, active=True, version=0, must_change=must_change, **extra)

    def update_user(uid, **changes):
        """Change a user and sign them out everywhere."""
        db.users.update_one({"id": uid}, {"$set": changes, "$inc": {"version": 1}})

    def sign_in(user):
        session.clear()
        session.permanent = True
        session.update(uid=user["id"], v=user["version"])

    # ----- request checks -----
    @app.before_request
    def load_user_and_check_csrf():
        g.user = None
        if request.endpoint in ("healthz", "asset"):
            return
        if "uid" in session:
            user = find_user(id=session["uid"])
            if user and user["active"] and user["version"] == session.get("v"):
                g.user = user
            else:
                session.clear()
        if request.method == "POST":
            if request.endpoint in ("market.sell", "market.edit", "chats.send", "library.upload"):
                if not g.user:
                    return redirect(url_for("login"))
                # Room for the file or photos that this page accepts, and the rest of the form.
                size = {"chats.send": setting("chat_mb"), "library.upload": setting("library_mb")}.get(
                    request.endpoint, setting("photos") * setting("photo_mb") + setting("buyer_mb"))
                request.max_content_length = (size + 1) * MB
            sent = request.form.get("csrf", "")
            if not sent or not hmac.compare_digest(sent.encode(), session.get("csrf", "").encode()):
                abort(400, "This form expired. Go back, reload the page and try again.")
        if g.user and g.user["must_change"] and request.endpoint not in ("account", "change_password", "logout", "privacy", "api_session"):
            flash("Choose a new password to continue.")
            return redirect(url_for("account"))
        if g.user and not g.user.get("account_email") and request.endpoint not in NO_EMAIL_NEEDED:
            if request.headers.get("Accept") == "application/json":  # a button on the home feed
                return jsonify(on=False, message="Add your email first: open Menu, Settings, My account.")
            flash("Add your email address to continue.")
            return redirect(url_for("account"))

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]
    app.jinja_env.globals.update(csrf_token=csrf_token, STAGES=STAGES, NEEDS=NEEDS, setting=setting)

    @app.after_request
    def security_headers(response):
        response.headers.update({
            "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
                                       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; "
                                       "frame-src https://www.openstreetmap.org",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), microphone=(self), geolocation=(self)",
        })
        if not dev:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.endpoint not in ("asset", "home"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(413)
    def too_large(_):
        return "That upload is too large. Go back and choose smaller files.", 413

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not g.user:
                return redirect(url_for("login"))
            return view(*args, **kwargs)
        return wrapped

    def staff_required(minimum):
        def decorate(view):
            @wraps(view)
            @login_required
            def wrapped(*args, **kwargs):
                if g.user["role"] < minimum:
                    abort(403)
                return view(*args, **kwargs)
            return wrapped
        return decorate

    def public_url():
        # Never built from the request's Host header on the real site: that could be forged.
        return os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL") or (request.url_root if dev else "")

    mailer = Mailer(store, secret, public_url, setting)
    app.extensions["mailer"] = mailer
    billing = Billing(store, box, mailer.notify)
    app.extensions["billing"] = billing
    app.jinja_env.globals.update(billing=billing, shown=shown)
    market = create_market(store, {"billing": billing, "setting": setting, "login_required": login_required, "staff_required": staff_required,
                                   "limited": limited, "audit": audit, "box": box, "notify": mailer.notify})
    app.register_blueprint(market)
    chats = create_chats(store, box, {"setting": setting, "login_required": login_required, "limited": limited, "notify": mailer.notify})
    app.register_blueprint(chats)
    library = create_library(store, box, {"setting": setting, "login_required": login_required, "limited": limited, "audit": audit,
                                          "notify": mailer.notify})
    app.register_blueprint(library)

    def after_sign_in():
        """Go back to what the person was trying to see. Only addresses on this site are allowed."""
        target = request.args.get("next", "")
        return target if re.fullmatch(r"/market/listing/\d{1,12}", target) else url_for("account")

    # ----- public site -----
    @app.get("/")
    def home():
        return send_from_directory(ROOT, "index.html")

    @app.get("/<name>")
    def asset(name):
        if name not in PUBLIC_FILES:
            abort(404)
        return send_from_directory(ROOT, name)

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.get("/api/session")
    def api_session():
        return jsonify(user=g.user["username"] if g.user else None,
                       role=g.user["role"] if g.user else USER, csrf=csrf_token(),
                       billing=bool(g.user) and billing.relevant(g.user))

    @app.get("/privacy")
    def privacy():
        return render_template("privacy.html", contact=os.environ.get("CONTACT_EMAIL"))

    @app.get("/terms")
    def terms():
        return render_template("terms.html")

    # ----- accounts -----
    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            username = request.form.get("username", "").strip().lower()
            password = request.form.get("password", "")
            email = clean_email(request.form.get("email"))
            k = key("signup")
            problem = password_problem(password, username)
            if too_many(k, setting("rate_signup")):
                flash("Too many sign-ups from your network. Try again in 15 minutes.")
            elif not USERNAME.fullmatch(username):
                flash("Usernames are 3 to 30 letters, numbers or underscores.")
            elif problem:
                flash(problem)
            elif not email:
                flash("Enter a valid email address.")
            elif request.form.get("business_type") not in BUSINESS_TYPES:
                flash("Choose what you are: supplier, manufacturer, buyer or another type.")
            elif not request.form.get("consent"):
                flash("Please accept the privacy notice and rules.")
            else:
                record(k)
                try:
                    user = new_user(username, password, business_type=request.form["business_type"],
                                    account_email=email, email_confirmed=False)
                except DuplicateKeyError:
                    flash("That username is taken." if find_user(username=username) else "That email cannot be used.")
                else:
                    sign_in(user)
                    if mailer.send_confirmation(user):
                        flash("We sent you a link to confirm your email.")
                    mailer.check_target()
                    return redirect(after_sign_in())
        return render_template("auth.html", register=True)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "").strip().lower()[:30]
            password = request.form.get("password", "")[:128]
            k = key("login", username)
            if too_many(k, setting("rate_login")) or too_many(key("login-ip"), setting("rate_login") * 4):
                flash("Too many attempts. Try again in 15 minutes.")
                return render_template("auth.html", register=False), 429
            user = find_user(username=username)
            # Always check a hash, so response time does not reveal which usernames exist.
            valid = check_password_hash(user["password"] if user else dummy_hash, password)
            if user and valid and user["active"]:
                db.attempts.delete_many({"key": k})
                sign_in(user)
                return redirect(after_sign_in())
            record(k)
            record(key("login-ip"))
            flash("Wrong username or password, or the account is disabled.")
        return render_template("auth.html", register=False)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("home"))

    @app.get("/account")
    @login_required
    def account():
        return render_template("account.html", mail_ready=mailer.configured())

    def confirmed(password):
        k = key("confirm", str(g.user["id"]))
        if too_many(k, setting("rate_login")):
            return False
        if check_password_hash(g.user["password"], password[:128]):
            return True
        record(k)
        return False

    @app.post("/account/password")
    @login_required
    def change_password():
        new = request.form.get("new", "")
        problem = password_problem(new, g.user["username"])
        if not confirmed(request.form.get("current", "")):
            flash("Current password is wrong, or there were too many attempts.")
        elif problem:
            flash(problem)
        elif check_password_hash(g.user["password"], new):
            flash("Choose a password you are not already using.")
        else:
            update_user(g.user["id"], password=generate_password_hash(new), must_change=False)
            sign_in(find_user(id=g.user["id"]))
            flash("Password changed. Other devices have been signed out.")
        return redirect(url_for("account"))

    @app.post("/account/export")
    @login_required
    def export():
        uid = g.user["id"]
        response = jsonify(
            username=g.user["username"], account_email=g.user.get("account_email"), created=g.user["created"], stage=STAGES[g.user["role"]],
            history=[{"at": e["at"], "action": e["action"]}
                     for e in db.audit.find({"$or": [{"target": uid}, {"actor": uid}]})],
            support_messages=[{"at": m["at"], "from_staff": m["from_staff"], "body": box.text(m["body"])}
                              for m in db.messages.find({"user_id": uid}).sort([("_id", 1)])],
            chat_messages=chats.export(uid),
            marketplace=market.export(uid), library=library.export(uid), billing=billing.export(uid),
            profile={k: g.user.get(k) for k in ("business_type", "company", "place", "about", "phone", "email",
                                                "other_contact", "website", "point")})
        response.headers["Content-Disposition"] = "attachment; filename=my-data.json"
        return response

    def remove_user(uid):
        """Delete an account with its listings, photos and support conversation."""
        market.forget(uid)
        chats.forget(uid)
        library.forget(uid)
        db.messages.delete_many({"user_id": uid})
        db.users.delete_one({"id": uid})

    @app.get("/account/delete")
    @login_required
    def delete_page():
        return render_template("delete.html", owner=g.user["role"] == OWNER)

    @app.post("/account/delete")
    @login_required
    def delete_account():
        if not confirmed(request.form.get("current", "")):
            flash("Password is wrong, or there were too many attempts.")
        elif g.user["role"] == OWNER:
            flash("The owner account cannot be deleted here.")
        elif billing.holds_money_for(g.user["id"]):
            flash("You have a payment or escrow still open. Delete your account once it is settled.")
        else:
            audit("account deleted", g.user["id"])
            remove_user(g.user["id"])
            session.clear()
            flash("Your account has been deleted.")
            return redirect(url_for("login"))
        return redirect(url_for("delete_page"))

    # ----- support -----
    def thread(uid):
        messages = list(db.messages.find({"user_id": uid}).sort([("_id", 1)]))
        senders = {u["id"]: u["username"] for u in
                   db.users.find({"id": {"$in": [m["sender_id"] for m in messages]}})}
        return [{**m, "body": box.text(m["body"]), "sender": senders.get(m["sender_id"])} for m in messages]

    def post_message(uid, from_staff):
        body = request.form.get("body", "").strip()
        if not 1 <= len(body) <= 2000:
            flash("Write a message of 1 to 2000 characters.")
        elif not from_staff and limited("message", str(g.user["id"]), 20):
            flash("You have sent many messages. Try again in 15 minutes.")
        else:
            db.messages.insert_one({"user_id": uid, "sender_id": g.user["id"], "from_staff": from_staff,
                                    "body": box.seal(body), "at": stamp()})
            if from_staff:
                mailer.notify(uid, "support", "Support replied to you", "/support")

    @app.get("/help")
    def help_page():
        return render_template("help.html")

    @app.get("/about")
    def about():
        return render_template("about.html")

    @app.route("/contact", methods=["GET", "POST"])
    def contact():
        if request.method == "POST":  # for people without an account
            name, reply_to, body = (request.form.get(k, "").strip() for k in ("name", "reply_to", "body"))
            if not (1 <= len(name) <= 80 and 5 <= len(reply_to) <= 120 and 1 <= len(body) <= 2000):
                flash("Add your name, a way to reply and a message.")
            elif limited("contact", "", 5):
                flash("Too many messages. Try again in 15 minutes.")
            else:
                store.insert("tickets", name=name, reply_to=reply_to, body=box.seal(body))
                flash("Message sent. Support will reply using the contact you gave.")
            return redirect(url_for("contact"))
        return render_template("contact.html", contact=os.environ.get("CONTACT_EMAIL"))

    @app.route("/support", methods=["GET", "POST"])
    @login_required
    def support():
        # The conversation is always the signed-in user's own; no id is taken from the request.
        if request.method == "POST":
            post_message(g.user["id"], False)
            return redirect(url_for("support"))
        return render_template("support.html", messages=thread(g.user["id"]), customer=None)

    @app.get("/support/inbox")
    @staff_required(SUPPORT)
    def inbox():
        latest = {}
        for m in db.messages.find({}, {"body": 0}).sort([("_id", -1)]).limit(2000):
            latest.setdefault(m["user_id"], m)
        latest.pop(g.user["id"], None)
        users = {u["id"]: u["username"] for u in db.users.find({"id": {"$in": list(latest)}})}
        rows = [{"id": uid, "username": users[uid], "at": m["at"], "from_staff": m["from_staff"]}
                for uid, m in latest.items() if uid in users]
        rows.sort(key=lambda r: r["from_staff"])  # waiting first, newest first within each group
        tickets = [{**t, "body": box.text(t["body"])} for t in db.tickets.find().sort([("id", -1)]).limit(100)]
        return render_template("inbox.html", rows=rows, tickets=tickets)

    @app.post("/support/tickets/<int:tid>/delete")
    @staff_required(SUPPORT)
    def delete_ticket(tid):
        db.tickets.delete_many({"id": tid})
        audit(f"deleted contact message #{tid}")
        return redirect(url_for("inbox"))

    @app.route("/support/inbox/<int:uid>", methods=["GET", "POST"])
    @staff_required(SUPPORT)
    def conversation(uid):
        customer = find_user(id=uid) or abort(404)
        if uid == g.user["id"]:
            return redirect(url_for("support"))
        if request.method == "POST":
            post_message(uid, True)
            return redirect(url_for("conversation", uid=uid))
        audit("opened support chat", uid)
        return render_template("support.html", messages=thread(uid), customer=customer)

    # ----- admin -----
    def admin_page(temporary=None):
        words = request.args.get("q", "").strip().lower()[:120]
        page = max(request.args.get("page", 1, type=int), 1)
        query = {}
        if words:
            pattern = {"$regex": re.escape(words)}
            query = {"$or": [{"username": pattern}, {"account_email": pattern}]}
        per = setting("admin_page")
        pages = max((db.users.count_documents(query) + per - 1) // per, 1)
        page = min(page, pages)
        users = list(db.users.find(query, {"password": 0}).sort([("role", -1), ("id", 1)])
                     .skip((page - 1) * per).limit(per))
        log = list(db.audit.find().sort([("_id", -1)]).limit(50)) if g.user["role"] >= ADMIN else None
        seen = [e[k] for e in log or [] for k in ("actor", "target")]
        return render_template("admin.html", users=users, log=log, temporary=temporary,
                               words=words, page=page, pages=pages,
                               names={u["id"]: u["username"] for u in db.users.find({"id": {"$in": seen}})},
                               email={**mailer.settings(), "ready": mailer.configured(),
                                      "users": db.users.count_documents({}),
                                      "confirmed": db.users.count_documents({"email_confirmed": True})})

    @app.get("/admin")
    @staff_required(SUPPORT)
    def admin():
        return admin_page()

    add_email_routes(app, store, mailer, {
        "login_required": login_required, "staff_required": staff_required, "limited": limited, "audit": audit,
        "confirmed": confirmed, "password_problem": password_problem, "update_user": update_user, "stage": ADMIN})

    add_money_routes(app, billing, {"login_required": login_required, "staff_required": staff_required,
                                    "limited": limited, "audit": audit, "confirmed": confirmed, "stage": OWNER})
    add_tuning_routes(app, setting, {"staff_required": staff_required, "confirmed": confirmed,
                                     "audit": audit, "stage": OWNER})

    @app.get("/admin/manual.pdf")
    @staff_required(SUPPORT)
    def admin_manual():
        # The repository is public, so only an encrypted copy is kept there. The key is a server setting.
        try:
            pdf = Box(os.environ["ADMIN_MANUAL_KEY"]).open((ROOT / "admin_manual.bin").read_bytes())
        except (KeyError, OSError, InvalidTag):
            abort(404)
        return send_file(io.BytesIO(pdf), mimetype="application/pdf", download_name="admin-manual.pdf")

    @app.post("/admin/users/<int:uid>/<action>")
    @staff_required(MANAGER)
    def admin_action(uid, action):
        if action not in NEEDS:
            abort(404)
        user = find_user(id=uid) or abort(404)
        # Nobody can act on themselves, on an equal or higher stage, or beyond their own stage.
        if uid == g.user["id"] or user["role"] >= g.user["role"] or g.user["role"] < NEEDS[action]:
            abort(403)
        if not confirmed(request.form.get("admin_password", "")):
            flash("Your password is wrong, or there were too many attempts.")
            return redirect(url_for("admin"))
        note = action
        if action in ("disable", "enable"):
            update_user(uid, active=action == "enable")
            market.set_active(uid, action == "enable")
            library.set_active(uid, action == "enable")
        elif action == "delete":
            if billing.holds_money_for(uid):
                flash("This account has a payment or escrow still open. Settle it first, or disable the account.")
                return redirect(url_for("admin"))
            remove_user(uid)
        elif action == "stage":
            stage = request.form.get("stage", type=int)
            if stage not in (USER, SUPPORT, MANAGER, ADMIN):
                abort(400)
            update_user(uid, role=stage)
            note = f"set stage: {STAGES[stage]}"
        elif action == "reset":
            temporary = secrets.token_urlsafe(12)
            update_user(uid, password=generate_password_hash(temporary), must_change=True)
            audit("password reset", uid)
            return admin_page((user["username"], temporary))  # shown once, never stored in a cookie
        audit(note, uid)
        flash(f"Done: {note} ({user['username']}).")
        return redirect(url_for("admin"))

    # ----- creating the owner -----
    def make_owner(username, password, must_change=False):
        username = username.strip().lower()
        problem = None if USERNAME.fullmatch(username) else "Invalid username."
        problem = problem or password_problem(password, username)
        if problem:
            raise ValueError(problem)
        new_user(username, password, OWNER, must_change)

    # Render's free plan has no shell, so the first owner can come from two settings.
    name, password = os.environ.get("OWNER_USERNAME"), os.environ.get("OWNER_PASSWORD")
    if name and password and not find_user(role=OWNER):
        try:
            make_owner(name, password, must_change=True)
        except DuplicateKeyError:
            app.logger.warning("Owner not created: it already exists or the username is taken.")
        except ValueError as error:
            app.logger.warning("Owner not created: %s", error)

    @app.cli.command("create-owner")
    @click.option("--username", prompt=True)
    @click.password_option()
    def create_owner(username, password):
        try:
            make_owner(username, password)
        except ValueError as error:
            raise click.ClickException(str(error))
        except DuplicateKeyError:
            raise click.ClickException("An owner already exists, or that username is taken.")
        click.echo("Owner created.")

    return app
