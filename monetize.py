"""Income streams, escrow, payouts and featured slots. Everything starts switched off.

The site does not move money. People pay by bank or mobile money, enter the transaction reference,
and the owner checks the account and confirms. Amounts are in cents.
"""
import csv
import io
from datetime import datetime, timedelta, timezone

from flask import Response, abort, flash, g, has_app_context, redirect, render_template, request, url_for
from pymongo.errors import DuplicateKeyError

from db import stamp

SWITCHES = {
    "master": "Monetization (master switch)",
    "commission": "Commission on completed orders",
    "escrow": "Escrow: buyers pay the platform, then sellers are paid out",
    "subscriptions": "Paid seller plans and listing limits",
    "boosts": "Featured listing boosts and badges",
    "leads": "Lead unlock credits for quotation requests",
    "banners": "Home page banner slots",
}
NORMAL = {"commission_bp": 500, "free_limit": 5, "pro_price": 50000, "pro_limit": 50, "business_price": 150000,
          "business_limit": 500, "boost_price": 10000, "boost_days": 7, "lead_price": 2000, "pay_to": ""}
TYPES = {"commission": "Order commission", "subscription": "Subscription", "boost": "Listing boost",
         "lead": "Lead unlock"}
PLANS = {"free": "Free", "pro": "Pro", "business": "Business"}
PERIODS = {"today": "Today", "7": "7 days", "30": "30 days", "all": "All time"}
FEE_CURRENCY = "ETB"
PLAN_DAYS = 30
PER_PAGE = 50
LOCAL = timedelta(hours=3)  # East Africa Time, for "today" and monthly reports
FORMAT = "%Y-%m-%d %H:%M:%S"
HELD = ("submitted", "held", "refund_due")  # escrow states in which the platform owes someone


def now():
    return datetime.now(timezone.utc)


def shown(cents, currency=FEE_CURRENCY):
    return f"{currency} {cents / 100:,.2f}".replace(".00", "")


def since(period):
    """The earliest UTC time stamp that belongs to the period."""
    if period == "all":
        return ""
    if period == "today":
        start = (now() + LOCAL).replace(hour=0, minute=0, second=0) - LOCAL
    else:
        start = now() - timedelta(days=int(period))
    return start.strftime(FORMAT)


def to_cents(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return round(value * 100) if 0 <= value <= 10_000_000 else None


def safe_cell(value):
    text = str(value)
    # A leading =, +, - or @ would be run as a formula by spreadsheet programs.
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


class Billing:
    def __init__(self, store, box, notify):
        self.store, self.db, self.box, self.notify = store, store.db, box, notify

    # ----- settings -----
    def config(self):
        if has_app_context() and "money_config" in g:
            return g.money_config
        row = {**NORMAL, **(self.db.settings.find_one({"_id": "money"}) or {})}
        if has_app_context():
            g.money_config = row
        return row

    def save_config(self, values):
        self.db.settings.find_one_and_update({"_id": "money"}, {"$set": values}, upsert=True)
        if has_app_context():
            g.pop("money_config", None)

    def on(self, name):
        config = self.config()
        return bool(config.get("master") and config.get(name))

    # ----- plans and limits -----
    def plan_of(self, user):
        if user.get("plan") in ("pro", "business") and user.get("plan_until", "") > stamp():
            return user["plan"]
        return "free"

    def listing_limit(self, user):
        return self.config()[f"{self.plan_of(user)}_limit"]

    def may_list(self, uid):
        """What stops this seller from having one more active listing, or None."""
        if not self.on("subscriptions"):
            return None
        user = self.db.users.find_one({"id": uid})
        limit = self.listing_limit(user)
        if self.db.listings.count_documents({"seller_id": uid, "status": "active"}) >= limit:
            return f"Your plan allows {limit} active listings. Open Billing to change your plan."

    def may_quote(self, user, rid):
        return not self.on("leads") or rid in user.get("unlocked", [])

    # ----- ledger -----
    def record(self, kind, uid, amount, currency, status, **extra):
        user = self.db.users.find_one({"id": uid}) or {}
        return self.store.insert("ledger", type=kind, user_id=uid, username=user.get("username", f"#{uid}"),
                                 amount=amount, currency=currency, status=status, at=stamp(), **extra)

    def claim_reference(self, text):
        """A transaction reference can pay for one thing only. Returns it, or None."""
        ref = " ".join(text.split()).upper()
        if not 4 <= len(ref) <= 60:
            flash("Enter the transaction reference, 4 to 60 characters.")
            return None
        try:
            self.db.references.insert_one({"ref": ref})
        except DuplicateKeyError:
            flash("That transaction reference was already used.")
            return None
        return ref

    def free_reference(self, ref):
        self.db.references.delete_many({"ref": ref})

    # ----- orders -----
    def order_terms(self):
        """Saved on a new order, so that later changes do not alter it."""
        return {"commission_bp": self.config()["commission_bp"]} if self.on("commission") else {}

    def accept_terms(self):
        return {"escrow": "awaiting"} if self.on("escrow") else {}

    def completed(self, order):
        total = order.get("quantity", 1) * order["price"]
        fee = round(total * order.get("commission_bp", 0) / 10000)
        changes = {"completed_at": stamp(), "fee": fee}
        if order.get("escrow") == "awaiting":
            changes["escrow"] = None  # the buyer paid the seller directly
        self.db.orders.update_one({"id": order["id"]}, {"$set": changes})
        if fee:
            kept = order.get("escrow") == "held"  # taken out of the money the platform is holding
            self.record("commission", order["seller_id"], fee, order["currency"],
                        "collected" if kept else "due", note=f"Order #{order['id']}")

    def cancelled(self, order):
        state = {"awaiting": None, "held": "refund_due"}
        if order.get("escrow") in state:
            self.db.orders.update_one({"id": order["id"]}, {"$set": {"escrow": state[order["escrow"]]}})

    def holds_money_for(self, uid):
        return bool(self.db.orders.find_one({"$or": [{"buyer_id": uid}, {"seller_id": uid}],
                                             "escrow": {"$in": list(HELD)}})
                    or self.db.ledger.find_one({"user_id": uid, "status": "submitted"}))

    def relevant(self, user):
        """Whether this person should see the Billing page."""
        uid = user["id"]
        return bool(self.config().get("master") or self.db.ledger.find_one({"user_id": uid})
                    or self.db.orders.find_one({"seller_id": uid, "escrow": {"$in": ["held", "paid_out"]}}))

    # ----- featured listings and banners -----
    def slots(self, kind):
        rows = self.db.slots.find({"kind": kind, "status": "active"}).sort([("id", -1)])
        live = [s for s in rows if not s["ends"] or s["ends"] > stamp()][:12 if kind == "featured" else 3]
        listings = {i["id"]: i for i in self.db.listings.find(
            {"id": {"$in": [s["listing_id"] for s in live]}, "status": "active", "seller_active": True})}
        return [{**s, "item": listings[s["listing_id"]]} for s in live if s["listing_id"] in listings]

    def featured(self):
        seen = {}
        for slot in self.slots("featured") if self.on("boosts") else []:
            seen.setdefault(slot["listing_id"], slot["item"])
        return list(seen.values())

    def banners(self):
        return self.slots("banner") if self.on("banners") else []

    def add_slot(self, kind, listing_id, days, headline=""):
        ends = (now() + timedelta(days=days)).strftime(FORMAT) if days else ""
        self.store.insert("slots", kind=kind, listing_id=listing_id, headline=headline, status="active", ends=ends)

    # ----- a confirmed payment takes effect -----
    def activate(self, entry):
        user = self.db.users.find_one({"id": entry["user_id"]})
        if not user:
            return
        meta = entry.get("meta", {})
        if entry["type"] == "subscription":
            start = now()
            if user.get("plan") == meta["plan"] and user.get("plan_until", "") > stamp():  # renewal adds on
                start = datetime.strptime(user["plan_until"], FORMAT).replace(tzinfo=timezone.utc)
            self.db.users.update_one({"id": user["id"]}, {"$set": {
                "plan": meta["plan"], "plan_until": (start + timedelta(days=PLAN_DAYS)).strftime(FORMAT)}})
        elif entry["type"] == "boost":
            self.add_slot("featured", meta["listing_id"], meta["days"])
        elif entry["type"] == "lead":
            self.db.users.update_one({"id": user["id"]}, {"$inc": {"lead_credits": meta["credits"]}})

    # ----- figures -----
    def owed(self):
        """Money waiting to be paid to sellers, grouped by seller and currency."""
        rows = {}
        for o in self.db.orders.find({"escrow": "held", "status": "completed"}):
            row = rows.setdefault((o["seller_id"], o["currency"]),
                                  {"seller_id": o["seller_id"], "currency": o["currency"], "amount": 0, "orders": []})
            row["amount"] += o.get("quantity", 1) * o["price"] - o.get("fee", 0)
            row["orders"].append(o["id"])
        return list(rows.values())

    def summary(self, period):
        start = since(period)
        gmv, revenue, streams, pending = {}, {}, {}, {}
        for o in self.db.orders.find({"status": "completed"}):
            if o.get("completed_at", o.get("created", "")) >= start:
                gmv[o["currency"]] = gmv.get(o["currency"], 0) + o.get("quantity", 1) * o["price"]
        for e in self.db.ledger.find({"status": "collected", "at": {"$gte": start}}):
            revenue[e["currency"]] = revenue.get(e["currency"], 0) + e["amount"]
            key = (e["type"], e["currency"])
            streams[key] = streams.get(key, 0) + e["amount"]
        for row in self.owed():
            pending[row["currency"]] = pending.get(row["currency"], 0) + row["amount"]
        subscribers = self.db.users.count_documents(
            {"plan": {"$in": ["pro", "business"]}, "plan_until": {"$gt": stamp()}, "active": True})
        return {"gmv": gmv, "revenue": revenue, "streams": streams, "pending": pending, "subscribers": subscribers}

    def export(self, uid):
        user = self.db.users.find_one({"id": uid})
        sealed = user.get("payout_details")
        return {"plan": self.plan_of(user), "lead_credits": user.get("lead_credits", 0),
                "payout_details": self.box.text(sealed) if sealed else None,
                "payments": [{k: e.get(k) for k in ("type", "amount", "currency", "status", "ref", "at")}
                             for e in self.db.ledger.find({"user_id": uid})]}


def add_money_routes(app, billing, tools):
    db, box, store = billing.db, billing.box, billing.store
    login_required, staff_required = tools["login_required"], tools["staff_required"]
    limited, audit, confirmed = tools["limited"], tools["audit"], tools["confirmed"]
    owner = lambda view: staff_required(tools["stage"])(view)

    # ----- what members do -----
    @app.get("/billing")
    @login_required
    def billing_page():
        uid = g.user["id"]
        sealed = g.user.get("payout_details")
        listings = list(db.listings.find({"seller_id": uid, "status": "active"}).sort([("id", -1)]))
        held = list(db.orders.find({"seller_id": uid, "escrow": {"$in": ["held", "paid_out"]}}).sort([("id", -1)]))
        return render_template(
            "money/billing.html", c=billing.config(), plan=billing.plan_of(g.user), PLANS=PLANS, TYPES=TYPES,
            limit=billing.listing_limit(g.user), used=len(listings), listings=listings, held=held,
            entries=list(db.ledger.find({"user_id": uid}).sort([("id", -1)]).limit(100)),
            payouts=list(db.payouts.find({"user_id": uid}).sort([("id", -1)]).limit(50)),
            details=box.text(sealed) if sealed else "", chosen=request.args.get("boost", 0, type=int))

    def back():
        return redirect(url_for("billing_page"))

    @app.post("/billing/buy")
    @login_required
    def buy():
        what, config, uid = request.form.get("what"), billing.config(), g.user["id"]
        stream = {"pro": "subscriptions", "business": "subscriptions", "boost": "boosts", "lead": "leads"}.get(what)
        if not stream or not billing.on(stream):
            abort(404)
        if limited("billing", str(uid), 10):
            flash("Too many attempts. Try again in 15 minutes.")
            return back()
        if stream == "subscriptions":
            kind, amount, meta = "subscription", config[f"{what}_price"], {"plan": what}
        elif what == "boost":
            lid = request.form.get("listing", type=int)
            if not db.listings.find_one({"id": lid, "seller_id": uid, "status": "active"}):
                abort(400)
            kind, amount, meta = "boost", config["boost_price"], {"listing_id": lid, "days": config["boost_days"]}
        else:
            credits = request.form.get("credits", type=int)
            if not credits or not 1 <= credits <= 500:
                flash("Choose 1 to 500 credits.")
                return back()
            kind, amount, meta = "lead", credits * config["lead_price"], {"credits": credits}
        # The price the person saw must still be the price, since they have already paid it.
        if request.form.get("amount", type=int) != amount:
            flash("The price has changed. Check the new price before you pay.")
            return back()
        ref = billing.claim_reference(request.form.get("ref", ""))
        if ref:
            billing.record(kind, uid, amount, FEE_CURRENCY, "submitted", ref=ref, meta=meta)
            flash("Thank you. It starts once the payment is confirmed.")
        return back()

    @app.post("/billing/due/<int:eid>")
    @login_required
    def pay_due(eid):
        entry = db.ledger.find_one({"id": eid, "user_id": g.user["id"], "status": "due"}) or abort(404)
        ref = billing.claim_reference(request.form.get("ref", ""))
        if ref:
            db.ledger.update_one({"id": entry["id"], "status": "due"}, {"$set": {"status": "submitted", "ref": ref}})
            flash("Thank you. It will be checked.")
        return back()

    @app.post("/billing/order/<int:oid>/pay")
    @login_required
    def pay_order(oid):
        db.orders.find_one({"id": oid, "buyer_id": g.user["id"], "escrow": "awaiting", "status": "accepted"}) or abort(404)
        ref = billing.claim_reference(request.form.get("ref", ""))
        if ref:
            db.orders.update_one({"id": oid, "escrow": "awaiting"}, {"$set": {"escrow": "submitted", "pay_ref": ref}})
            flash("Thank you. The seller is told once the payment is confirmed.")
        return redirect(url_for("market.orders"))

    @app.post("/billing/payout-details")
    @login_required
    def payout_details():
        text = request.form.get("details", "").strip()
        if not confirmed(request.form.get("current", "")):
            flash("Your password is wrong, or there were too many attempts.")
        elif not 5 <= len(text) <= 300:
            flash("Enter your bank or mobile money details, 5 to 300 characters.")
        else:
            db.users.update_one({"id": g.user["id"]}, {"$set": {"payout_details": box.seal(text)}})
            flash("Payout details saved.")
        return back()

    @app.post("/billing/unlock/<int:rid>")
    @login_required
    def unlock(rid):
        if not billing.on("leads"):
            abort(404)
        row = db.rfqs.find_one({"id": rid, "status": "open"}) or abort(404)
        user = db.users.find_one({"id": g.user["id"]})
        if row["buyer_id"] != user["id"] and rid not in user.get("unlocked", []):
            if db.users.update_one({"id": user["id"], "lead_credits": {"$gte": 1}},
                                   {"$inc": {"lead_credits": -1}}).modified_count:
                db.users.update_one({"id": user["id"]}, {"$set": {"unlocked": user.get("unlocked", []) + [rid]}})
                flash("Request unlocked. You can now send a quote.")
            else:
                flash("You have no lead credits. Buy some below.")
                return back()
        return redirect(url_for("market.rfq", rid=rid))

    # ----- the owner's revenue page -----
    def ledger_query():
        args = request.args
        query = {}
        period = args.get("period", "30") if args.get("period", "30") in PERIODS else "30"
        month = args.get("month", "")
        try:
            first = datetime.strptime(month, "%Y-%m")
            after = (first + timedelta(days=32)).replace(day=1)
            query["at"] = {"$gte": (first - LOCAL).strftime(FORMAT), "$lt": (after - LOCAL).strftime(FORMAT)}
        except ValueError:
            query["at"] = {"$gte": since(period)}
        if args.get("type") in TYPES:
            query["type"] = args["type"]
        if args.get("status") in ("due", "submitted", "collected", "rejected"):
            query["status"] = args["status"]
        name = args.get("user", "").strip().lower()[:30]
        if name:
            query["username"] = name
        return period, query

    @app.get("/admin/revenue")
    @owner
    def revenue():
        period, query = ledger_query()
        total = db.ledger.count_documents(query)
        pages = max((total + PER_PAGE - 1) // PER_PAGE, 1)
        page = min(max(request.args.get("page", 1, type=int), 1), pages)
        entries = list(db.ledger.find(query).sort([("id", -1)]).skip((page - 1) * PER_PAGE).limit(PER_PAGE))
        owed = billing.owed()
        orders = list(db.orders.find({"escrow": {"$in": list(HELD)}}).sort([("id", 1)]))
        sellers = {r["seller_id"] for r in owed} | {o["seller_id"] for o in orders} | {o["buyer_id"] for o in orders}
        people = {u["id"]: u for u in db.users.find({"id": {"$in": list(sellers)}}, {"password": 0})}
        for row in owed:
            seller = people.get(row["seller_id"], {})
            sealed = seller.get("payout_details")
            row.update(name=seller.get("username", f"#{row['seller_id']}"), held=bool(seller.get("payout_hold")),
                       details=box.text(sealed) if sealed else "")
        slots = list(db.slots.find().sort([("id", -1)]).limit(100))
        titles = {i["id"]: i["title"] for i in db.listings.find({"id": {"$in": [s["listing_id"] for s in slots]}})}
        keep = {k: v for k, v in request.args.items() if k in ("period", "type", "status", "user", "month")}
        return render_template(
            "money/admin.html", c=billing.config(), SWITCHES=SWITCHES, TYPES=TYPES, PERIODS=PERIODS,
            period=period, s=billing.summary(period), entries=entries, page=page, pages=pages, keep=keep,
            waiting=list(db.ledger.find({"status": "submitted"}).sort([("id", 1)]).limit(100)),
            owed=owed, orders=orders, people=people, slots=slots, titles=titles, now=stamp(),
            paid=list(db.payouts.find().sort([("id", -1)]).limit(20)))

    def done():
        return redirect(url_for("revenue"))

    def password_ok():
        if confirmed(request.form.get("admin_password", "")):
            return True
        flash("Your password is wrong, or there were too many attempts.")
        return False

    @app.post("/admin/revenue/settings")
    @owner
    def money_settings():
        form, values, wrong = request.form, {}, []
        for name in SWITCHES:
            values[name] = bool(form.get(name))
        try:
            rate = float(form.get("commission_rate", ""))
            values["commission_bp"] = round(rate * 100) if 0 <= rate <= 30 else None
        except ValueError:
            values["commission_bp"] = None
        if values["commission_bp"] is None:
            wrong.append("The commission rate is from 0 to 30 percent.")
        for name in ("pro_price", "business_price", "boost_price", "lead_price"):
            values[name] = to_cents(form.get(name))
            if not values[name]:
                wrong.append("Every price must be more than zero.")
        for name, high in (("free_limit", 100000), ("pro_limit", 100000), ("business_limit", 100000), ("boost_days", 365)):
            values[name] = form.get(name, type=int)
            if values[name] is None or not 1 <= values[name] <= high:
                wrong.append("Listing limits and boost days must be whole numbers above zero.")
        values["pay_to"] = form.get("pay_to", "").strip()[:500]
        charging = any(values[k] for k in ("commission", "escrow", "subscriptions", "boosts", "leads"))
        if values["master"] and charging and not values["pay_to"]:
            wrong.append("Say how people should pay you before switching on charges.")
        if password_ok():
            if wrong:
                for line in dict.fromkeys(wrong):
                    flash(line)
            else:
                old = billing.config()
                changed = [f"{k}={v}" for k, v in values.items() if k != "pay_to" and v != old.get(k, False)]
                changed += ["pay_to changed"] if values["pay_to"] != old["pay_to"] else []
                billing.save_config(values)
                audit("money settings: " + (", ".join(changed) or "no change"))
                flash("Saved.")
        return done()

    @app.post("/admin/revenue/payment/<int:eid>/<action>")
    @owner
    def decide_payment(eid, action):
        entry = db.ledger.find_one({"id": eid, "status": "submitted"}) or abort(404)
        if action not in ("confirm", "reject"):
            abort(404)
        if password_ok():
            if action == "confirm":
                changes = {"status": "collected", "at": stamp()}
            else:  # a commission stays owed; anything else was never bought
                changes = {"status": "due" if entry["type"] == "commission" else "rejected"}
            if db.ledger.update_one({"id": eid, "status": "submitted"}, {"$set": changes}).modified_count:
                if action == "confirm":
                    billing.activate(entry)
                else:
                    billing.free_reference(entry["ref"])
                audit(f"{action} payment #{eid}", entry["user_id"])
                billing.notify(entry["user_id"], "billing", f"Your payment was {action}ed", "/billing")
        return done()

    @app.post("/admin/revenue/order/<int:oid>/<action>")
    @owner
    def decide_order(oid, action):
        order = db.orders.find_one({"id": oid, "escrow": {"$in": list(HELD)}}) or abort(404)
        state, status = order["escrow"], order["status"]
        allowed = {"confirm": state == "submitted", "reject": state == "submitted",
                   "release": state == "held" and status == "accepted",
                   "refund": state == "held" and status == "accepted", "refunded": state == "refund_due"}
        if not allowed.get(action):
            abort(404)
        if not password_ok():
            return done()
        match = {"id": oid, "escrow": state, "status": status}
        if action == "confirm":
            # Money for an order that was cancelled meanwhile goes back to the buyer.
            new = "held" if status in ("accepted", "completed") else "refund_due"
            db.orders.update_one(match, {"$set": {"escrow": new}})
            billing.notify(order["seller_id"], "billing", "A buyer's payment is confirmed", "/market/orders")
        elif action == "reject":
            db.orders.update_one(match, {"$set": {"escrow": "awaiting" if status == "accepted" else None}})
            billing.free_reference(order["pay_ref"])
        elif action == "release":
            if db.orders.update_one(match, {"$set": {"status": "completed"}}).modified_count:
                billing.completed(order)
        elif action == "refund":
            db.orders.update_one(match, {"$set": {"status": "cancelled", "escrow": "refund_due"}})
        else:
            ref = billing.claim_reference(request.form.get("ref", ""))
            if not ref:
                return done()
            if db.orders.update_one(match, {"$set": {"escrow": "refunded"}}).modified_count:
                store.insert("payouts", kind="refund", user_id=order["buyer_id"], currency=order["currency"],
                             amount=order.get("quantity", 1) * order["price"], orders=[oid], ref=ref)
        audit(f"{action} money for order #{oid}", order["buyer_id"])
        return done()

    @app.post("/admin/revenue/payout/<int:uid>/<action>")
    @owner
    def payout(uid, action):
        if action not in ("paid", "hold", "resume"):
            abort(404)
        if not password_ok():
            return done()
        if action != "paid":
            db.users.update_one({"id": uid}, {"$set": {"payout_hold": action == "hold"}})
            audit(f"payout {action}", uid)
            return done()
        currency = request.form.get("currency")
        row = next((r for r in billing.owed() if r["seller_id"] == uid and r["currency"] == currency), None)
        seller = db.users.find_one({"id": uid}) or {}
        if not row or seller.get("payout_hold"):
            flash("Nothing to pay, or the payout is on hold.")
        elif request.form.get("amount", type=int) != row["amount"]:
            flash("The amount owed has changed. Check it and try again.")
        else:
            ref = billing.claim_reference(request.form.get("ref", ""))
            if ref:
                for oid in row["orders"]:
                    db.orders.update_one({"id": oid, "escrow": "held"}, {"$set": {"escrow": "paid_out"}})
                store.insert("payouts", kind="payout", user_id=uid, currency=currency, amount=row["amount"],
                             orders=row["orders"], ref=ref)
                audit(f"paid out {shown(row['amount'], currency)}", uid)
                billing.notify(uid, "billing", "Your payout was sent", "/billing")
                flash("Marked as paid.")
        return done()

    @app.post("/admin/revenue/slot")
    @owner
    def new_slot():
        kind, lid = request.form.get("kind"), request.form.get("listing", type=int)
        days, headline = request.form.get("days", 0, type=int), request.form.get("headline", "").strip()[:80]
        if kind not in ("featured", "banner") or not 0 <= days <= 365:
            abort(400)
        if not db.listings.find_one({"id": lid, "status": "active"}):
            flash("There is no active listing with that number.")
        else:
            billing.add_slot(kind, lid, days, headline)
            audit(f"added {kind} slot for listing #{lid}")
        return done()

    @app.post("/admin/revenue/slot/<int:sid>/<action>")
    @owner
    def change_slot(sid, action):
        if action == "remove":
            db.slots.delete_many({"id": sid})
        elif action in ("pause", "approve"):
            db.slots.update_one({"id": sid}, {"$set": {"status": "paused" if action == "pause" else "active"}})
        else:
            abort(404)
        audit(f"{action} slot #{sid}")
        return done()

    @app.get("/admin/revenue/report.csv")
    @owner
    def report():
        _, query = ledger_query()
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["Number", "Date (East Africa Time)", "Type", "Status", "Name", "Amount", "Currency",
                         "Reference", "Note"])
        for e in db.ledger.find(query).sort([("id", 1)]):
            local = (datetime.strptime(e["at"], FORMAT) + LOCAL).strftime(FORMAT)
            writer.writerow([safe_cell(v) for v in (e["id"], local, TYPES[e["type"]], e["status"], e["username"],
                                                    f"{e['amount'] / 100:.2f}", e["currency"],
                                                    e.get("ref", ""), e.get("note", ""))])
        audit("downloaded revenue report")
        return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=tradenest-revenue.csv"})
