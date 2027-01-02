"""Business-to-business features: supplier pages, private inquiries and requests for quotation."""
import re

from flask import abort, flash, g, redirect, render_template, request, url_for
from pymongo.errors import DuplicateKeyError

import faq
from categories import BUSINESS_TYPES, CATEGORIES, CURRENCIES, UNITS
from db import stamp


def map_point(text):
    """[latitude, longitude] from plain numbers or a pasted OpenStreetMap or Google Maps link."""
    number = r"(-?\d{1,3}(?:\.\d+)?)"
    for pattern in (rf"mlat={number}&mlon={number}", rf"#map=\d+/{number}/{number}", rf"{number}\s*,\s*{number}"):
        found = re.search(pattern, text)
        if found:
            lat, lon = float(found[1]), float(found[2])
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return [round(lat, 5), round(lon, 5)]
    return None


def add_trade_routes(market, store, tools):
    """Attach the routes to the marketplace blueprint and return (forget, export)."""
    db = store.db
    login_required, limited, audit = tools["login_required"], tools["limited"], tools["audit"]
    money, cents, moderator, box = tools["money"], tools["cents"], tools["is_moderator"], tools["box"]
    for name, value in (("BUSINESS_TYPES", BUSINESS_TYPES), ("listing_questions", faq.listing_questions),
                        ("SUPPLIER_QUESTIONS", faq.SUPPLIER), ("QUOTE_QUESTIONS", faq.QUOTE),
                        ("ASSET_QUESTIONS", faq.ASSET), ("SUPPORT_QUESTIONS", faq.SUPPORT)):
        market.add_app_template_global(value, name)

    def person(uid):
        return db.users.find_one({"id": uid}, {"password": 0})

    def names(ids):
        return {u["id"]: u.get("company") or u["username"] for u in db.users.find({"id": {"$in": list(set(ids))}})}

    def field(name, limit):
        return request.form.get(name, "").strip()[:limit]

    # ----- suppliers -----
    @market.get("/suppliers")
    def suppliers():
        words = request.args.get("q", "").strip()[:80]
        query = {"active": True}
        if words:
            like = {"$regex": re.escape(words), "$options": "i"}
            query["$or"] = [{"company": like}, {"username": like}, {"place": like}]
        selling = {i["seller_id"] for i in db.listings.find({"status": "active"}, {"seller_id": 1})}
        query["id"] = {"$in": list(selling)}
        rows = list(db.users.find(query, {"password": 0}).limit(60))
        return render_template("market/suppliers.html", rows=rows, words=words)

    @market.get("/supplier/<int:uid>")
    def supplier(uid):
        user = person(uid)
        if not user or not user["active"]:
            abort(404)
        items = list(db.listings.find({"seller_id": uid, "status": "active", "seller_active": True}).sort([("id", -1)]))
        reviews = list(db.reviews.find({"seller_id": uid}))
        rating = sum(r["rating"] for r in reviews) / len(reviews) if reviews else None
        if not items and not user.get("company") and not g.user:
            abort(404)
        return render_template("market/supplier.html", s=user, items=items, rating=rating, count=len(reviews))

    @market.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        if request.method == "POST":
            kind = request.form.get("business_type")
            website, where = field("website", 120), field("map", 300)
            point = map_point(where)
            if where and not point:
                flash("The map location was not understood. Use the button, or paste numbers like 9.0108, 38.7613.")
                return redirect(url_for("market.profile"))
            if website and not re.match(r"https?://[^\s]+$", website):
                flash("A website address starts with http:// or https://")
                return redirect(url_for("market.profile"))
            db.users.update_one({"id": g.user["id"]}, {"$set": {
                "company": field("company", 80), "place": field("place", 80), "about": field("about", 1000),
                "business_type": kind if kind in BUSINESS_TYPES else BUSINESS_TYPES[0],
                "phone": field("phone", 30), "email": field("email", 100), "other_contact": field("other_contact", 100),
                "website": website, "show_contact": bool(request.form.get("show_contact")), "point": point}})
            flash("Profile saved.")
            return redirect(url_for("market.supplier", uid=g.user["id"]))
        return render_template("market/profile.html", s=g.user)

    # ----- private inquiries between one buyer and one supplier -----
    def open_inquiry(buyer_id, seller_id, listing_id, title):
        key = {"buyer_id": buyer_id, "seller_id": seller_id, "listing_id": listing_id, "title": title}
        row = db.inquiries.find_one(key)
        return row or store.insert("inquiries", messages=[], updated=stamp(), **key)

    def add_message(row, body):
        other = row["seller_id"] if g.user["id"] == row["buyer_id"] else row["buyer_id"]
        tools["notify"](other, "message", "You have a new message", f"/market/messages/{row['id']}")
        messages = row["messages"][-199:] + [{"sender": g.user["id"], "body": box.seal(body), "at": stamp()}]
        db.inquiries.update_one({"id": row["id"]}, {"$set": {"messages": messages, "updated": stamp()}})

    def message_text():
        body = field("body", 2000)
        if not body:
            flash("Write a message first.")
        elif limited("inquiry", str(g.user["id"]), 30):
            flash("You have sent many messages. Try again in 15 minutes.")
        else:
            return body

    @market.post("/listing/<int:lid>/inquire")
    @login_required
    def inquire(lid):
        item = db.listings.find_one({"id": lid, "status": "active", "seller_active": True}) or abort(404)
        if item["seller_id"] == g.user["id"]:
            abort(400)
        body = message_text()
        if not body:
            return redirect(url_for("market.listing", lid=lid))
        row = open_inquiry(g.user["id"], item["seller_id"], lid, item["title"])
        add_message(row, body)
        return redirect(url_for("market.thread", iid=row["id"]))

    def mine_query():
        return {"$or": [{"buyer_id": g.user["id"]}, {"seller_id": g.user["id"]}]}

    @market.get("/messages")
    @login_required
    def inbox():
        rows = list(db.inquiries.find(mine_query()).sort([("updated", -1)]))
        people = names([r["buyer_id"] for r in rows] + [r["seller_id"] for r in rows])
        return render_template("market/inbox.html", rows=rows, people=people)

    @market.route("/messages/<int:iid>", methods=["GET", "POST"])
    @login_required
    def thread(iid):
        row = db.inquiries.find_one({"id": iid, **mine_query()}) or abort(404)
        if request.method == "POST":
            body = message_text()
            if body:
                add_message(row, body)
            return redirect(url_for("market.thread", iid=iid))
        other = row["seller_id"] if g.user["id"] == row["buyer_id"] else row["buyer_id"]
        row = {**row, "messages": [{**m, "body": box.text(m["body"])} for m in row["messages"]]}
        return render_template("market/thread.html", row=row, other=names([other]).get(other, "removed account"))

    # ----- requests for quotation -----
    @market.get("/rfq")
    def rfqs():
        rows = list(db.rfqs.find({"status": "open"}).sort([("id", -1)]).limit(60))
        own = list(db.rfqs.find({"buyer_id": g.user["id"]}).sort([("id", -1)])) if g.user else []
        return render_template("market/rfqs.html", rows=rows, own=own)

    @market.route("/rfq/new", methods=["GET", "POST"])
    @login_required
    def rfq_new():
        if request.method == "POST":
            category, _, kind = request.form.get("cat", "").partition("|")
            quantity = request.form.get("quantity", type=int)
            title, details, place = field("title", 100), field("details", 2000), field("destination", 80)
            if not (category in CATEGORIES and kind in CATEGORIES[category][2]):
                flash("Choose a category and type.")
            elif len(title) < 3 or len(details) < 10 or not place or request.form.get("unit") not in UNITS:
                flash("Add a title, details of at least 10 characters and a destination.")
            elif not quantity or not 1 <= quantity <= 1_000_000_000:
                flash("Enter the quantity you need.")
            elif limited("rfq", str(g.user["id"]), 10):
                flash("Too many requests. Try again in 15 minutes.")
            else:
                row = store.insert("rfqs", buyer_id=g.user["id"], title=title, details=details, destination=place,
                                   category=category, type=kind, quantity=quantity,
                                   unit=request.form["unit"], status="open")
                flash("Your request is posted. Suppliers can now send quotes.")
                return redirect(url_for("market.rfq", rid=row["id"]))
        return render_template("market/rfq_new.html", form=request.form)

    def get_rfq(rid):
        row = db.rfqs.find_one({"id": rid}) or abort(404)
        if row["status"] == "removed" and not moderator():
            abort(404)
        return row

    @market.get("/rfq/<int:rid>")
    def rfq(rid):
        row = get_rfq(rid)
        quotes = []
        if g.user:  # the buyer sees every quote, a supplier sees only their own
            query = {"rfq_id": rid}
            if g.user["id"] != row["buyer_id"]:
                query["seller_id"] = g.user["id"]
            quotes = list(db.quotes.find(query).sort([("price", 1)]))
        people = names([row["buyer_id"]] + [q["seller_id"] for q in quotes])
        sellers = [q["seller_id"] for q in quotes]
        usernames = {u["id"]: u["username"] for u in db.users.find({"id": {"$in": sellers}})}
        return render_template("market/rfq.html", r=row, quotes=quotes, people=people, moderator=moderator(),
                               buyer=person(row["buyer_id"]), usernames=usernames)

    @market.post("/rfq/<int:rid>/quote")
    @login_required
    def quote(rid):
        row = get_rfq(rid)
        price, currency = cents(request.form.get("price")), request.form.get("currency")
        if row["status"] != "open" or row["buyer_id"] == g.user["id"]:
            abort(400)
        if not tools["billing"].may_quote(g.user, rid):
            flash("Unlock this request first.")
        elif price is None or currency not in CURRENCIES:
            flash("Enter a valid unit price.")
        elif limited("quote", str(g.user["id"]), 20):
            flash("Too many quotes. Try again in 15 minutes.")
        else:
            try:
                store.insert("quotes", rfq_id=rid, seller_id=g.user["id"], price=price,
                             currency=currency, note=field("note", 1000))
                flash("Quote sent.")
                tools["notify"](row["buyer_id"], "quote", "You received a quote", f"/market/rfq/{rid}")
            except DuplicateKeyError:
                flash("You already sent a quote for this request.")
        return redirect(url_for("market.rfq", rid=rid))

    @market.post("/rfq/<int:rid>/close")
    @login_required
    def rfq_close(rid):
        row = get_rfq(rid)
        if row["buyer_id"] == g.user["id"] and row["status"] == "open":
            db.rfqs.update_one({"id": rid}, {"$set": {"status": "closed"}})
        elif moderator() and row["buyer_id"] != g.user["id"]:
            db.rfqs.update_one({"id": rid}, {"$set": {"status": "removed"}})
            audit(f"removed request #{rid}", row["buyer_id"])
        else:
            abort(403)
        return redirect(url_for("market.rfqs"))

    @market.post("/quotes/<int:qid>/contact")
    @login_required
    def quote_contact(qid):
        found = db.quotes.find_one({"id": qid}) or abort(404)
        row = db.rfqs.find_one({"id": found["rfq_id"], "buyer_id": g.user["id"]}) or abort(404)
        thread_row = open_inquiry(g.user["id"], found["seller_id"], None, f"Request: {row['title']}")
        return redirect(url_for("market.thread", iid=thread_row["id"]))

    # ----- used by account deletion and export -----
    def forget(uid):
        for row in list(db.rfqs.find({"buyer_id": uid})):
            db.quotes.delete_many({"rfq_id": row["id"]})
        db.rfqs.delete_many({"buyer_id": uid})
        db.quotes.delete_many({"seller_id": uid})
        db.inquiries.delete_many({"$or": [{"buyer_id": uid}, {"seller_id": uid}]})

    def export(uid):
        def clean(rows):
            return [{k: v for k, v in d.items() if k != "_id"} for d in rows]
        return {
            "requests": clean(db.rfqs.find({"buyer_id": uid})),
            "quotes_sent": clean(db.quotes.find({"seller_id": uid})),
            "conversations": [{**c, "messages": [{**m, "body": box.text(m["body"])} for m in c["messages"]]}
                              for c in clean(db.inquiries.find({"$or": [{"buyer_id": uid}, {"seller_id": uid}]}))],
        }

    return forget, export
