"""Pages for adding, confirming and using an account email, and the administrator's switch."""
from flask import abort, flash, g, redirect, render_template, request, url_for
from pymongo.errors import DuplicateKeyError
from werkzeug.security import generate_password_hash

from mail import clean_email


def add_email_routes(app, store, mailer, tools):
    db = store.db
    login_required, staff_required = tools["login_required"], tools["staff_required"]
    limited, audit, confirmed = tools["limited"], tools["audit"], tools["confirmed"]
    password_problem, update_user = tools["password_problem"], tools["update_user"]

    @app.post("/account/email")
    @login_required
    def set_email():
        address = clean_email(request.form.get("email"))
        if not address:
            flash("Enter a valid email address.")
        elif not confirmed(request.form.get("current", "")):
            flash("Your password is wrong, or there were too many attempts.")
        elif address != g.user.get("account_email"):
            try:
                db.users.update_one({"id": g.user["id"]},
                                    {"$set": {"account_email": address, "email_confirmed": False}})
            except DuplicateKeyError:
                flash("That email cannot be used.")
            else:
                sent = not limited("confirm-mail", str(g.user["id"]), 3) and mailer.send_confirmation(
                    db.users.find_one({"id": g.user["id"]}))
                flash("Email saved. Open the link we sent to confirm it." if sent else "Email saved.")
        return redirect(url_for("account"))

    @app.post("/account/email/resend")
    @login_required
    def resend_email():
        if not g.user.get("account_email") or g.user.get("email_confirmed"):
            abort(400)
        if limited("confirm-mail", str(g.user["id"]), 3):
            flash("Please wait 15 minutes before asking again.")
        elif mailer.send_confirmation(g.user):
            flash("Link sent. Check your inbox and spam folder.")
        else:
            flash("Email sending is not available at the moment.")
        return redirect(url_for("account"))

    @app.post("/account/notifications")
    @login_required
    def email_choice():
        db.users.update_one({"id": g.user["id"]}, {"$set": {"email_off": not request.form.get("wanted")}})
        flash("Saved.")
        return redirect(url_for("account"))

    @app.route("/email/confirm/<token>", methods=["GET", "POST"])
    def confirm_email(token):
        # A button, so that mail scanners which open links cannot confirm an address.
        user = mailer.read_token(token, "confirm", 2 * 86400)
        if user and request.method == "POST":
            db.users.update_one({"id": user["id"]}, {"$set": {"email_confirmed": True}})
            flash("Your email is confirmed.")
            return redirect(url_for("account") if g.user else url_for("login"))
        return render_template("email/confirm.html", user=user)

    @app.route("/forgot", methods=["GET", "POST"])
    def forgot():
        if request.method == "POST":
            address = clean_email(request.form.get("email"))
            if limited("forgot", "", 5):
                flash("Too many requests. Try again in 15 minutes.")
            else:
                user = address and db.users.find_one(
                    {"account_email": address, "email_confirmed": True, "active": True})
                if user and not limited("forgot-user", str(user["id"]), 3):
                    mailer.send_reset(user)
                # The same answer either way, so nobody can learn who has an account.
                flash("If that confirmed email has an account, a reset link is on its way.")
            return redirect(url_for("forgot"))
        return render_template("email/forgot.html", ready=mailer.configured())

    @app.route("/reset/<token>", methods=["GET", "POST"])
    def reset_password(token):
        user = mailer.read_token(token, "reset", 3600)
        if user and request.method == "POST":
            new = request.form.get("new", "")
            problem = password_problem(new, user["username"])
            if problem:
                flash(problem)
            else:
                update_user(user["id"], password=generate_password_hash(new), must_change=False)
                audit("password reset by email", user["id"], user["id"])
                flash("Password changed. Log in with the new one.")
                return redirect(url_for("login"))
        return render_template("email/reset.html", user=user)

    @app.post("/admin/email/<action>")
    @staff_required(tools["stage"])
    def email_admin(action):
        if action not in ("on", "off", "target"):
            abort(404)
        if not confirmed(request.form.get("admin_password", "")):
            flash("Your password is wrong, or there were too many attempts.")
        elif action == "target":
            text = request.form.get("target", "").strip()
            target = int(text) if text.isdigit() and len(text) <= 7 else None
            if text and not target:
                flash("Enter a whole number of users, or leave it empty.")
            else:
                mailer.change(target=target)
                audit(f"set email target: {target or 'none'}")
                flash("Notifications are now on: the target is already reached." if mailer.check_target()
                      else "Saved.")
        else:
            mailer.change(enabled=action == "on", target=None)
            audit(f"email notifications {action}")
            flash(f"Email notifications are {action}.")
        return redirect(url_for("admin"))
