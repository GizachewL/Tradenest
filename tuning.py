"""Limits the owner can change from the admin area while the site is running."""
import os

from flask import flash, g, has_app_context, redirect, render_template, request, url_for

MB = 1024 * 1024
MAX_LISTING_UPLOAD = 60  # MB in one listing form; it is held in memory while it is checked

# name: (group, label, normal value, lowest, highest)
# The database cannot keep a single file of 16 MB or more, which sets the file ceilings.
PARAMS = {
    "chat_mb": ("Files", "Chat attachment size (MB)", 5, 1, 15),
    "library_mb": ("Files", "Library file size (MB)", 10, 1, 15),
    "photo_mb": ("Files", "Listing photo size (MB)", 5, 1, 10),
    "buyer_mb": ("Files", "File for buyers size (MB)", 5, 1, 15),
    "photos": ("Files", "Photos per listing", 4, 1, 10),
    "per_page": ("Pages", "Listings per page", 12, 4, 60),
    "feed_size": ("Pages", "Listings loaded at a time on the home page", 8, 4, 30),
    "admin_page": ("Pages", "Accounts per page on the admin page", 50, 10, 200),
    "cart": ("Pages", "Items a cart can hold", 50, 1, 200),
    "members": ("Pages", "Members in a chat group", 200, 2, 1000),
    "mail_daily": ("Email", "Emails sent per day at most", 300, 0, 100000),
    "quiet_minutes": ("Email", "Minutes between message emails to one person", 60, 0, 1440),
    "rate_signup": ("Per 15 minutes", "Sign-ups from one network", 5, 1, 500),
    "rate_login": ("Per 15 minutes", "Wrong passwords before a pause", 5, 3, 20),
    "rate_chat": ("Per 15 minutes", "Chat messages by one user", 200, 10, 5000),
    "rate_attach": ("Per 15 minutes", "Chat attachments by one user", 30, 1, 500),
    "rate_message": ("Per 15 minutes", "Support messages by one user", 20, 1, 200),
    "rate_listing": ("Per 15 minutes", "New listings by one user", 20, 1, 1000),
    "rate_order": ("Per 15 minutes", "Order requests by one user", 20, 1, 500),
    "rate_inquiry": ("Per 15 minutes", "Messages to suppliers by one user", 30, 1, 500),
    "rate_quote": ("Per 15 minutes", "Quotes by one user", 20, 1, 500),
    "rate_rfq": ("Per 15 minutes", "Requests for quotation by one user", 10, 1, 200),
    "rate_asset": ("Per 15 minutes", "Library uploads by one user", 10, 1, 200),
    "rate_contact": ("Per 15 minutes", "Visitor messages from one network", 5, 1, 100),
}


class Tuning:
    def __init__(self, database):
        self.db = database

    def saved(self):
        """What the owner changed, read once per request so that every server process agrees."""
        if not has_app_context():
            return self.db.settings.find_one({"_id": "site"}) or {}
        if "tuning" not in g:
            g.tuning = self.db.settings.find_one({"_id": "site"}) or {}
        return g.tuning

    def normal(self, name):
        if name == "mail_daily" and os.environ.get("MAIL_DAILY_LIMIT", "").isdigit():
            return int(os.environ["MAIL_DAILY_LIMIT"])
        return PARAMS[name][2]

    def __call__(self, name):
        value = self.saved().get(name)
        return self.normal(name) if value is None else value

    def save(self, values):
        self.db.settings.find_one_and_update({"_id": "site"}, {"$set": values}, upsert=True)
        g.pop("tuning", None)


def add_tuning_routes(app, tuning, tools):
    staff_required, confirmed, audit = tools["staff_required"], tools["confirmed"], tools["audit"]

    @app.route("/admin/settings", methods=["GET", "POST"])
    @staff_required(tools["stage"])
    def site_settings():
        if request.method == "POST":
            values, wrong = {}, []
            for name, (_, label, _normal, low, high) in PARAMS.items():
                text = request.form.get(name, "").strip()
                if not text or request.form.get("defaults"):
                    values[name] = None
                elif text.isdecimal() and len(text) <= 7 and low <= int(text) <= high:
                    values[name] = None if int(text) == tuning.normal(name) else int(text)
                else:
                    wrong.append(f"{label}: enter a number from {low} to {high}.")
            new = {n: tuning.normal(n) if values.get(n) is None else values[n] for n in PARAMS}
            if not wrong and new["photos"] * new["photo_mb"] + new["buyer_mb"] > MAX_LISTING_UPLOAD:
                wrong.append(f"Photos x photo size, plus the buyer file, must be {MAX_LISTING_UPLOAD} MB or less.")
            if not confirmed(request.form.get("admin_password", "")):
                flash("Your password is wrong, or there were too many attempts.")
            elif wrong:
                for line in wrong:
                    flash(line)
            else:
                changed = [f"{n}={new[n]}" for n in PARAMS if new[n] != tuning(n)]
                tuning.save(values)
                if changed:
                    audit("settings: " + ", ".join(changed))
                flash("Saved. The new limits apply now.")
            return redirect(url_for("site_settings"))
        groups = {}
        for name, (group, label, _normal, low, high) in PARAMS.items():
            groups.setdefault(group, []).append(
                {"name": name, "label": label, "low": low, "high": high, "value": tuning(name),
                 "normal": tuning.normal(name)})
        return render_template("settings.html", groups=groups)
