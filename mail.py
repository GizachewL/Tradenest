"""Account email: addresses, confirmation, password reset and notifications.

Sent through Brevo's web API, because Render's free plan blocks the usual mail ports.
Needs BREVO_API_KEY and MAIL_FROM. Without them nothing is sent.
"""
import json
import logging
import os
import re
import threading
import urllib.request
from datetime import datetime, timedelta, timezone

from itsdangerous import BadData, URLSafeTimedSerializer

EMAIL = re.compile(r"[^@\s<>\",;]+@[^@\s<>\",;]+\.[a-z0-9-]{2,}")
QUIET = timedelta(hours=1)  # at most one message or support email an hour to the same person
HOURLY = ("message", "support")
log = logging.getLogger(__name__)


def clean_email(text):
    """The address in lower case, or None when it does not look like one."""
    text = (text or "").strip().lower()
    return text if len(text) <= 120 and EMAIL.fullmatch(text) else None


def deliver(api_key, payload):
    request = urllib.request.Request("https://api.brevo.com/v3/smtp/email", data=json.dumps(payload).encode(),
                                     headers={"api-key": api_key, "content-type": "application/json"})
    try:
        urllib.request.urlopen(request, timeout=20).close()
    except OSError as error:  # the site must keep working when the mail service does not
        log.warning("Email not sent: %s", error)


def dispatch(api_key, payload):
    threading.Thread(target=deliver, args=(api_key, payload), daemon=True).start()


class Mailer:
    def __init__(self, store, secret, base_url):
        self.store, self.db, self.base_url = store, store.db, base_url
        self.signer = URLSafeTimedSerializer(secret, salt="account-email")

    # ----- the administrator's switch -----
    def settings(self):
        return {"enabled": False, "target": None, **(self.db.settings.find_one({"_id": "email"}) or {})}

    def change(self, **values):
        self.db.settings.find_one_and_update({"_id": "email"}, {"$set": values}, upsert=True)

    def check_target(self):
        """Switch notifications on, once, when the chosen number of users is reached."""
        target = self.settings().get("target")
        if target and self.db.users.count_documents({}) >= target:
            self.change(enabled=True, target=None)
            return True
        return False

    def configured(self):
        return bool(os.environ.get("BREVO_API_KEY") and os.environ.get("MAIL_FROM"))

    # ----- sending -----
    def send(self, to, subject, text):
        if not self.configured():
            return False
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self.store.next_id(f"mail-{today}") > int(os.environ.get("MAIL_DAILY_LIMIT", "300")):
            return False
        dispatch(os.environ["BREVO_API_KEY"], {
            "sender": {"name": "TradeNest", "email": os.environ["MAIL_FROM"]},
            "to": [{"email": to}], "subject": subject, "textContent": text})
        return True

    def link(self, path):
        return self.base_url().rstrip("/") + path

    def token(self, user, purpose):
        return self.signer.dumps([purpose, user["id"], user["account_email"], user["version"]])

    def read_token(self, token, purpose, max_age):
        """The user a link was made for, if the link is still good."""
        try:
            kind, uid, email, version = self.signer.loads(token, max_age=max_age)
        except (BadData, ValueError, TypeError):
            return None
        user = self.db.users.find_one({"id": uid, "account_email": email, "active": True})
        # Changing the password or stage makes older password links useless.
        if not user or kind != purpose or (purpose == "reset" and user["version"] != version):
            return None
        return user

    def send_confirmation(self, user):
        return self.send(user["account_email"], "Confirm your TradeNest email",
                         f"Hello {user['username']},\n\nOpen this link to confirm your email address:\n"
                         f"{self.link('/email/confirm/' + self.token(user, 'confirm'))}\n\n"
                         "The link works for 2 days. If you did not sign up, ignore this message.")

    def send_reset(self, user):
        return self.send(user["account_email"], "Reset your TradeNest password",
                         f"Hello {user['username']},\n\nOpen this link to choose a new password:\n"
                         f"{self.link('/reset/' + self.token(user, 'reset'))}\n\n"
                         "The link works for 1 hour. If you did not ask for it, ignore this message.")

    def notify(self, uid, kind, subject, path):
        """Tell a person something happened. Private content is never put in the email."""
        if not self.settings().get("enabled") or not self.configured():
            return
        user = self.db.users.find_one({"id": uid, "active": True})
        if not user or not user.get("email_confirmed") or user.get("email_off"):
            return
        if kind in HOURLY:
            now = datetime.now(timezone.utc)
            last = user.get(f"mailed_{kind}", "")
            if last > (now - QUIET).isoformat():
                return
            self.db.users.update_one({"id": uid}, {"$set": {f"mailed_{kind}": now.isoformat()}})
        self.send(user["account_email"], f"TradeNest: {subject}",
                  f"Hello {user['username']},\n\n{subject}.\n\nSee it here: {self.link(path)}\n\n"
                  f"To stop these emails, open {self.link('/account')}")
