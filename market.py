"""Marketplace: listings, photos, search, saved items, orders, reviews and moderation."""
import io
import math
import re

from flask import (Blueprint, Response, abort, flash, g, jsonify, redirect, render_template, request, send_file,
                   url_for)
from PIL import Image, ImageOps
from pymongo.errors import DuplicateKeyError

from categories import CATEGORIES, CONDITIONS, CURRENCIES, UNITS
from db import stamp
from trade import add_trade_routes

MODERATOR = 2  # manager stage and above
MAX_QUANTITY = 1_000_000_000
Image.MAX_IMAGE_PIXELS = 25_000_000


def clean_photo(upload, max_mb=5):
    """Re-encode as a small JPEG. This removes GPS and other hidden data, and rejects non-images."""
    raw = upload.read(max_mb * 1024 * 1024 + 1)
    if len(raw) > max_mb * 1024 * 1024:
        raise ValueError(f"Each photo must be {max_mb} MB or smaller.")
    try:
        with Image.open(io.BytesIO(raw)) as picture:
            if picture.format not in ("JPEG", "PNG", "WEBP") or picture.width * picture.height > 25_000_000:
                raise ValueError
            picture = ImageOps.exif_transpose(picture).convert("RGB")
            picture.thumbnail((1200, 1200))
            out = io.BytesIO()
            picture.save(out, "JPEG", quality=80)
    except Exception:
        raise ValueError("Photos must be JPEG, PNG or WebP images of up to 25 megapixels.")
    return out.getvalue()


def cents(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return round(value * 100) if math.isfinite(value) and 0 <= value <= 1_000_000_000 else None


def money(value, currency):
    return f"{currency} {value / 100:,.2f}".replace(".00", "")


def unit_price(item, quantity):
    """The listed price, or the best bulk price the quantity qualifies for."""
    price = item["price"]
    for tier in item.get("tiers", []):
        if quantity >= tier["qty"]:
            price = tier["price"]
    return price




def create_market(store, tools):
    market = Blueprint("market", __name__, url_prefix="/market")
    login_required, staff_required = tools["login_required"], tools["staff_required"]
    limited, audit = tools["limited"], tools["audit"]
    db, box, notify = store.db, tools["box"], tools["notify"]
    setting, billing = tools["setting"], tools["billing"]

    market.add_app_template_global(CATEGORIES, "CATEGORIES")
    market.add_app_template_global(CONDITIONS, "CONDITIONS")
    market.add_app_template_global(CURRENCIES, "CURRENCIES")
    market.add_app_template_global(money, "money")
    market.add_app_template_global(UNITS, "UNITS")

    def names(ids):
        return {u["id"]: u["username"] for u in db.users.find({"id": {"$in": list(set(ids))}})}

    def is_moderator():
        return bool(g.user) and g.user["role"] >= MODERATOR

    def visible(listing):
        return listing["status"] in ("active", "sold") and listing["seller_active"]

    def get_listing(lid):
        listing = db.listings.find_one({"id": lid}) or abort(404)
        owner = g.user and g.user["id"] == listing["seller_id"]
        if not (visible(listing) or owner or is_moderator()):
            abort(404)
        return listing

    def own_listing(lid):
        return db.listings.find_one({"id": lid, "seller_id": g.user["id"]}) or abort(404)

    # ----- browse and search -----
    @market.get("")
    def browse():
        args = request.args
        query = {"status": "active", "seller_active": True}
        category, _, kind = args.get("cat", "").partition("|")
        if category in CATEGORIES:
            query["category"] = category
            if kind in CATEGORIES[category][2]:
                query["type"] = kind
        words = args.get("q", "").strip()[:80]
        if words:
            like = {"$regex": re.escape(words), "$options": "i"}
            query["$or"] = [{"title": like}, {"description": like}]
        if args.get("condition") in CONDITIONS:
            query["condition"] = args["condition"]
        place = args.get("location", "").strip()[:80]
        if place:
            query["location"] = {"$regex": re.escape(place), "$options": "i"}
        sort = args.get("sort", "new")
        currency = args.get("currency", "")
        low, high = cents(args.get("min")), cents(args.get("max"))
        # Prices in different currencies cannot be compared, so price tools use one currency.
        if currency not in CURRENCIES and (sort != "new" or low is not None or high is not None):
            currency = "ETB"
        if currency in CURRENCIES:
            query["currency"] = currency
        price = {}
        if low is not None:
            price["$gte"] = low
        if high is not None:
            price["$lte"] = high
        if price:
            query["price"] = price
        order = {"low": [("price", 1), ("id", -1)], "high": [("price", -1), ("id", -1)]}.get(sort, [("id", -1)])
        total = db.listings.count_documents(query)
        pages = max(1, math.ceil(total / setting("per_page")))
        page = min(max(args.get("page", 1, type=int), 1), pages)
        items = list(db.listings.find(query).sort(order).skip((page - 1) * setting("per_page")).limit(setting("per_page")))
        link = lambda n: url_for("market.browse", **{**args.to_dict(), "page": n})
        return render_template("market/browse.html", items=items, total=total, page=page, pages=pages,
                               link=link, args=args, currency=currency,
                               featured=billing.featured() if page == 1 and not query.get("category") and not words else [])

    @market.get("/api/feed")
    def feed():
        """Newest listings first, a few at a time. Anyone may read this."""
        query = {"status": "active", "seller_active": True}
        before = request.args.get("before", 0, type=int)
        if before > 0:
            query["id"] = {"$lt": before}
        rows = list(db.listings.find(query).sort([("id", -1)]).limit(setting("feed_size") + 1))
        more, rows = len(rows) > setting("feed_size"), rows[:setting("feed_size")]
        sellers = {u["id"]: u for u in db.users.find({"id": {"$in": [r["seller_id"] for r in rows]}},
                                                      {"password": 0})}
        top = billing.featured() if before <= 0 else []
        every = rows + [i for i in top if i["id"] not in {r["id"] for r in rows}]
        sellers.update({u["id"]: u for u in db.users.find({"id": {"$in": [r["seller_id"] for r in every]}},
                                                          {"password": 0})})
        favorites = carted = set()
        if g.user:
            mine = {"user_id": g.user["id"], "listing_id": {"$in": [r["id"] for r in every]}}
            favorites = {f["listing_id"] for f in db.favorites.find(mine)}
            carted = {c["listing_id"] for c in db.cart.find(mine)}
        def card(row):
            seller = sellers.get(row["seller_id"], {})
            return {
                "id": row["id"], "title": row["title"], "description": row["description"][:220],
                "price": money(row["price"], row["currency"]), "location": row["location"],
                "image": (row.get("images") or [None])[0], "when": str(row.get("created", ""))[:10],
                "seller": seller.get("company") or seller.get("username", ""), "seller_id": row["seller_id"],
                "seller_type": seller.get("business_type", ""),
                "favorite": row["id"] in favorites, "cart": row["id"] in carted,
                "own": bool(g.user) and g.user["id"] == row["seller_id"]}

        return jsonify(items=[card(r) for r in rows], next=rows[-1]["id"] if more else 0,
                       featured=[{**card(r), "featured": True} for r in top],
                       banners=[{"listing_id": b["listing_id"], "text": b["headline"] or b["item"]["title"]}
                                for b in (billing.banners() if before <= 0 else [])])

    @market.get("/search")
    def search():
        target = "market.suppliers" if request.args.get("in") == "suppliers" else "market.browse"
        return redirect(url_for(target, q=request.args.get("q", "")[:80]))

    @market.get("/image/<int:iid>")
    def image(iid):
        photo = db.images.find_one({"id": iid}) or abort(404)
        get_listing(photo["listing_id"])
        return Response(bytes(photo["data"]), mimetype="image/jpeg")

    @market.get("/listing/<int:lid>")
    def listing(lid):
        if not g.user:
            flash("Log in or sign up to view this item.")
            return redirect(url_for("login", next=url_for("market.listing", lid=lid)))
        item = get_listing(lid)
        in_cart = db.cart.find_one({"user_id": g.user["id"], "listing_id": lid})
        reviews = list(db.reviews.find({"seller_id": item["seller_id"]}).sort([("_id", -1)]))
        rating = sum(r["rating"] for r in reviews) / len(reviews) if reviews else None
        saved = order = None
        if g.user:
            saved = db.favorites.find_one({"user_id": g.user["id"], "listing_id": lid})
            order = db.orders.find_one({"listing_id": lid, "buyer_id": g.user["id"],
                                        "status": {"$in": ["requested", "accepted"]}})
        people = names([item["seller_id"]] + [r["buyer_id"] for r in reviews])
        featured = any(i["id"] == lid for i in billing.featured())
        return render_template("market/listing.html", featured=featured, item=item, reviews=reviews[:10], rating=rating,
                               count=len(reviews), people=people, saved=saved, in_cart=in_cart, order=order, can_download=may_download(item),
                               moderator=is_moderator(), seller=db.users.find_one({"id": item["seller_id"]}, {"password": 0}))

    # ----- selling -----
    def read_form():
        form = request.form
        category, _, kind = form.get("cat", "").partition("|")
        data = {
            "title": form.get("title", "").strip(), "description": form.get("description", "").strip(),
            "location": form.get("location", "").strip(), "condition": form.get("condition"),
            "currency": form.get("currency"), "price": cents(form.get("price")),
            "category": category, "type": kind,
        }
        if not (category in CATEGORIES and kind in CATEGORIES[category][2]):
            raise ValueError("Choose a category and type.")
        if not 3 <= len(data["title"]) <= 100 or not 10 <= len(data["description"]) <= 3000:
            raise ValueError("Titles need 3 to 100 characters and descriptions 10 to 3000.")
        if not 2 <= len(data["location"]) <= 80 or data["condition"] not in CONDITIONS:
            raise ValueError("Add a location and condition.")
        if data["price"] is None or data["currency"] not in CURRENCIES:
            raise ValueError("Enter a valid price and currency.")
        moq = form.get("moq", 1, type=int)
        if form.get("unit") not in UNITS or not 1 <= moq <= MAX_QUANTITY:
            raise ValueError("Choose a unit and a minimum order of at least 1.")
        lead = form.get("lead_days", "").strip()
        if lead and not (lead.isdigit() and int(lead) <= 365):
            raise ValueError("Lead time is a number of days up to 365.")
        tiers, last_qty, last_price = [], moq, data["price"]
        for n in (1, 2, 3):
            qty_text, price_text = form.get(f"tier_qty{n}", "").strip(), form.get(f"tier_price{n}", "").strip()
            if not qty_text and not price_text:
                continue
            qty, price = form.get(f"tier_qty{n}", type=int), cents(price_text)
            if qty is None or price is None or not last_qty < qty <= MAX_QUANTITY or price >= last_price:
                raise ValueError("Each bulk price needs a larger quantity and a lower price than the one before.")
            tiers.append({"qty": qty, "price": price})
            last_qty, last_price = qty, price
        data.update(unit=form["unit"], moq=moq, lead_days=lead, tiers=tiers, private_file=bool(form.get("private_file")))
        download = request.files.get("download")
        if download and download.filename:
            largest = setting("buyer_mb") * 1024 * 1024
            content = download.read(largest + 1)
            if len(content) > largest:
                raise ValueError(f"The file for buyers must be {setting('buyer_mb')} MB or smaller.")
            data["download"] = (download.filename[-100:], content)
        files = [f for f in request.files.getlist("photos") if f.filename]
        if len(files) > setting("photos"):
            raise ValueError(f"Add at most {setting('photos')} photos.")
        return data, [clean_photo(f, setting("photo_mb")) for f in files]

    def add_photos(lid, photos):
        return [store.insert("images", listing_id=lid, data=p)["id"] for p in photos]

    def add_download(lid, download):
        name, content = download
        db.files.delete_many({"listing_id": lid})
        row = store.insert("files", listing_id=lid, name=name, data=box.seal(content))
        return {"file_id": row["id"], "file_name": name}

    def may_download(item):
        if not g.user:
            return False
        if g.user["id"] == item["seller_id"] or is_moderator():
            return True
        return bool(db.orders.find_one({"listing_id": item["id"], "buyer_id": g.user["id"],
                                        "status": {"$in": ["accepted", "completed"]}}))

    @market.get("/listing/<int:lid>/download")
    @login_required
    def download(lid):
        item = get_listing(lid)
        if not may_download(item):
            abort(403)
        row = db.files.find_one({"listing_id": lid}) or abort(404)
        return send_file(io.BytesIO(box.open(row["data"])), mimetype="application/octet-stream",
                         as_attachment=True, download_name=row["name"])

    @market.route("/sell", methods=["GET", "POST"])
    @login_required
    def sell():
        if request.method == "POST":
            try:
                if limited("listing", str(g.user["id"]), 20):
                    raise ValueError("You have posted many listings. Try again in 15 minutes.")
                if billing.may_list(g.user["id"]):
                    raise ValueError(billing.may_list(g.user["id"]))
                if not request.form.get("rules"):
                    raise ValueError("Please confirm your item follows the marketplace rules.")
                data, photos = read_form()
            except ValueError as error:
                flash(str(error))
            else:
                attached = data.pop("download", None)
                item = store.insert("listings", seller_id=g.user["id"], seller_active=True,
                                    status="active", images=[], **data)
                changes = {"images": add_photos(item["id"], photos)}
                if attached:
                    changes.update(add_download(item["id"], attached))
                db.listings.update_one({"id": item["id"]}, {"$set": changes})
                flash("Your listing is live.")
                return redirect(url_for("market.listing", lid=item["id"]))
        return render_template("market/sell.html", item=None, form=request.form)

    @market.route("/listing/<int:lid>/edit", methods=["GET", "POST"])
    @login_required
    def edit(lid):
        item = own_listing(lid)
        if item["status"] == "removed":
            abort(403)
        if request.method == "POST":
            try:
                if limited("edit", str(g.user["id"]), 30):
                    raise ValueError("Too many edits. Try again in 15 minutes.")
                data, photos = read_form()
            except ValueError as error:
                flash(str(error))
            else:
                attached = data.pop("download", None)
                if attached:
                    data.update(add_download(lid, attached))
                if photos:  # new photos replace the old ones
                    db.images.delete_many({"listing_id": lid})
                    data["images"] = add_photos(lid, photos)
                db.listings.update_one({"id": lid, "status": {"$ne": "removed"}}, {"$set": data})
                flash("Listing updated.")
                return redirect(url_for("market.listing", lid=lid))
        saved = {**item, "private_file": item.get("private_file", True), "cat": f"{item['category']}|{item['type']}", "price": f"{item['price'] / 100:.2f}"}
        for n, tier in enumerate(item.get("tiers", []), 1):
            saved.update({f"tier_qty{n}": tier["qty"], f"tier_price{n}": f"{tier['price'] / 100:.2f}"})
        return render_template("market/sell.html", item=item, form=request.form or saved)

    @market.post("/listing/<int:lid>/status")
    @login_required
    def status(lid):
        item = own_listing(lid)
        new = request.form.get("status")
        if new not in ("active", "sold"):
            abort(400)
        if new == "active" and item["status"] != "active" and billing.may_list(g.user["id"]):
            flash(billing.may_list(g.user["id"]))
            return redirect(url_for("market.listing", lid=lid))
        db.listings.update_one({"id": lid, "status": {"$ne": "removed"}}, {"$set": {"status": new}})
        return redirect(url_for("market.listing", lid=lid))

    def erase_listing(lid):
        for order in db.orders.find({"listing_id": lid, "status": {"$in": ["requested", "accepted"]}}):
            billing.cancelled(order)
        db.slots.delete_many({"listing_id": lid})
        for name in ("images", "files", "favorites", "cart", "reports"):
            db[name].delete_many({"listing_id": lid})
        db.orders.update_many({"listing_id": lid, "status": {"$in": ["requested", "accepted"]}},
                              {"$set": {"status": "cancelled"}})
        db.listings.delete_one({"id": lid})

    @market.post("/listing/<int:lid>/delete")
    @login_required
    def delete(lid):
        own_listing(lid)
        erase_listing(lid)
        flash("Listing deleted.")
        return redirect(url_for("market.mine"))

    @market.get("/mine")
    @login_required
    def mine():
        items = list(db.listings.find({"seller_id": g.user["id"]}).sort([("id", -1)]))
        return render_template("market/grid.html", title="My listings", items=items)

    # ----- saved items -----
    @market.post("/listing/<int:lid>/save")
    @login_required
    def save(lid):
        get_listing(lid)
        key = {"user_id": g.user["id"], "listing_id": lid}
        on = not db.favorites.find_one(key)
        if not on:
            db.favorites.delete_one(key)
        else:
            try:
                db.favorites.insert_one(dict(key))
            except DuplicateKeyError:
                pass
        if wants_json():
            return jsonify(on=on, message="Added to favorites. Open Menu, then Favorites." if on
                           else "Removed from favorites.")
        return redirect(url_for("market.listing", lid=lid))

    @market.get("/saved")
    @login_required
    def saved():
        ids = [f["listing_id"] for f in db.favorites.find({"user_id": g.user["id"]})]
        items = [i for i in db.listings.find({"id": {"$in": ids}}).sort([("id", -1)]) if visible(i)]
        return render_template("market/grid.html", title="Favorites", items=items)

    # ----- orders -----
    def contact_field():
        value = request.form.get("contact", "").strip()
        return value if 5 <= len(value) <= 100 else None

    def open_order(lid):
        return db.orders.find_one({"listing_id": lid, "buyer_id": g.user["id"],
                                   "status": {"$in": ["requested", "accepted"]}})

    def place_order(item, quantity, contact, note):
        """Send one order request. Returns what is wrong, or None when it was sent."""
        if open_order(item["id"]):
            return "You already have an open order for this."
        if not contact:
            return "Add a phone number or email so the seller can reach you."
        if quantity is None or not item.get("moq", 1) <= quantity <= MAX_QUANTITY:
            return f"Order at least {item.get('moq', 1)}."
        if limited("order", str(g.user["id"]), 20):
            return "Too many orders. Try again in 15 minutes."
        store.insert("orders", listing_id=item["id"], buyer_id=g.user["id"], seller_id=item["seller_id"],
                     title=item["title"], price=unit_price(item, quantity), currency=item["currency"],
                     quantity=quantity, unit=item.get("unit", "piece"),
                     buyer_contact=contact, seller_contact="", note=note[:500], status="requested",
                     **billing.order_terms())
        db.cart.delete_many({"user_id": g.user["id"], "listing_id": item["id"]})
        notify(item["seller_id"], "order", "You have a new order request", "/market/orders")

    def can_buy(item):
        return item["seller_id"] != g.user["id"] and item["status"] == "active" and item["seller_active"]

    @market.post("/listing/<int:lid>/order")
    @login_required
    def order(lid):
        item = get_listing(lid)
        if not can_buy(item):
            abort(400)
        problem = place_order(item, request.form.get("quantity", type=int), contact_field(),
                              request.form.get("note", "").strip())
        flash(problem or "Request sent to the seller.")
        return redirect(url_for("market.listing", lid=lid) if problem else url_for("market.orders"))

    # ----- cart -----
    def wants_json():
        return request.headers.get("Accept") == "application/json"

    @market.post("/listing/<int:lid>/cart")
    @login_required
    def add_to_cart(lid):
        key = {"user_id": g.user["id"], "listing_id": lid}
        row = db.cart.find_one(key)
        if request.form.get("remove"):  # works even after the listing is gone
            db.cart.delete_many(key)
            on, message = False, "Removed from your cart."
        else:
            item = get_listing(lid)
            if not can_buy(item):
                abort(400)
            quantity = request.form.get("quantity", type=int) or (row or {}).get("quantity") or item.get("moq", 1)
            quantity = min(max(quantity, item.get("moq", 1)), MAX_QUANTITY)
            on, message = True, "Added to your cart. Open Menu, then My cart."
            if row:
                db.cart.update_one(key, {"$set": {"quantity": quantity}})
            elif db.cart.count_documents({"user_id": g.user["id"]}) >= setting("cart"):
                on, message = False, f"A cart holds up to {setting('cart')} items."
            else:
                try:
                    db.cart.insert_one({**key, "quantity": quantity})
                except DuplicateKeyError:
                    pass
        if wants_json():
            return jsonify(on=on, message=message)
        flash(message)
        return redirect(url_for("market.cart"))

    @market.get("/cart")
    @login_required
    def cart():
        rows = []
        for entry in db.cart.find({"user_id": g.user["id"]}):
            item = db.listings.find_one({"id": entry["listing_id"]})
            if item:
                rows.append({"item": item, "quantity": entry["quantity"], "available": can_buy(item),
                             "unit_price": unit_price(item, entry["quantity"])})
        return render_template("market/cart.html", rows=rows)

    @market.post("/cart/order")
    @login_required
    def order_cart():
        contact, note = contact_field(), request.form.get("note", "").strip()
        if not contact:
            flash("Add a phone number or email so the sellers can reach you.")
            return redirect(url_for("market.cart"))
        sent, problems = 0, []
        for entry in list(db.cart.find({"user_id": g.user["id"]})):
            item = db.listings.find_one({"id": entry["listing_id"]})
            if not item or not can_buy(item):
                continue
            problem = place_order(item, entry["quantity"], contact, note)
            if problem:
                problems.append(f"{item['title']}: {problem}")
            else:
                sent += 1
        flash(f"{sent} order request{'' if sent == 1 else 's'} sent.")
        for problem in problems:
            flash(problem)
        return redirect(url_for("market.cart") if problems or not sent else url_for("market.orders"))

    @market.get("/orders")
    @login_required
    def orders():
        uid = g.user["id"]
        rows = list(db.orders.find({"$or": [{"buyer_id": uid}, {"seller_id": uid}]}).sort([("id", -1)]))
        people = names([r["buyer_id"] for r in rows] + [r["seller_id"] for r in rows])
        reviewed = {r["order_id"] for r in db.reviews.find({"buyer_id": uid})}
        return render_template("market/orders.html", rows=rows, people=people, reviewed=reviewed)

    # action: (who may do it, statuses it applies to, resulting status)
    MOVES = {"accept": ("seller_id", ["requested"], "accepted"),
             "decline": ("seller_id", ["requested"], "declined"),
             "cancel": ("buyer_id", ["requested", "accepted"], "cancelled"),
             "complete": ("buyer_id", ["accepted"], "completed")}

    @market.post("/orders/<int:oid>/<action>")
    @login_required
    def move(oid, action):
        if action not in MOVES:
            abort(404)
        who, before, after = MOVES[action]
        row = db.orders.find_one({"id": oid, who: g.user["id"]}) or abort(404)
        changes = {"status": after}
        if action == "accept":
            changes["seller_contact"] = contact_field()
            if not changes["seller_contact"]:
                flash("Add a phone number or email for the buyer.")
                return redirect(url_for("market.orders"))
        if action == "accept":
            changes.update(billing.accept_terms())
        if action == "complete" and row.get("escrow") == "submitted":
            flash("Your payment is still being checked. Confirm receipt after that.")
            return redirect(url_for("market.orders"))
        if row["status"] in before:
            if db.orders.update_one({"id": oid, "status": row["status"]}, {"$set": changes}).modified_count:
                if action == "complete":
                    billing.completed(row)
                elif action == "cancel":
                    billing.cancelled(row)
            notify(row["buyer_id" if who == "seller_id" else "seller_id"], "order",
                   f"An order was {after}", "/market/orders")
        return redirect(url_for("market.orders"))

    @market.post("/orders/<int:oid>/review")
    @login_required
    def review(oid):
        row = db.orders.find_one({"id": oid, "buyer_id": g.user["id"], "status": "completed"}) or abort(404)
        rating = request.form.get("rating", type=int)
        if rating not in range(1, 6):
            abort(400)
        try:
            db.reviews.insert_one({"order_id": oid, "seller_id": row["seller_id"], "buyer_id": g.user["id"],
                                   "rating": rating, "text": request.form.get("text", "").strip()[:500],
                                   "created": stamp()})
            flash("Thank you for your review.")
        except DuplicateKeyError:
            flash("You already reviewed this order.")
        return redirect(url_for("market.orders"))

    # ----- reports and moderation -----
    @market.post("/listing/<int:lid>/report")
    @login_required
    def report(lid):
        get_listing(lid)
        reason = request.form.get("reason", "").strip()
        if not 5 <= len(reason) <= 500:
            flash("Say what is wrong in 5 to 500 characters.")
        elif limited("report", str(g.user["id"]), 10):
            flash("Too many reports. Try again in 15 minutes.")
        else:
            try:
                db.reports.insert_one({"listing_id": lid, "reporter_id": g.user["id"], "reason": reason,
                                       "open": True, "created": stamp()})
            except DuplicateKeyError:
                pass
            flash("Thank you. A moderator will look at it.")
        return redirect(url_for("market.listing", lid=lid))

    @market.get("/reports")
    @staff_required(MODERATOR)
    def reports():
        rows = list(db.reports.find({"open": True}).sort([("_id", 1)]).limit(100))
        titles = {i["id"]: i for i in db.listings.find({"id": {"$in": [r["listing_id"] for r in rows]}})}
        return render_template("market/reports.html", rows=rows, titles=titles)

    @market.post("/moderate/<int:lid>/<action>")
    @staff_required(MODERATOR)
    def moderate(lid, action):
        item = db.listings.find_one({"id": lid}) or abort(404)
        if action not in ("remove", "restore", "dismiss"):
            abort(404)
        if item["seller_id"] == g.user["id"]:
            abort(403)
        if action == "remove":
            db.listings.update_one({"id": lid}, {"$set": {"status": "removed"}})
        elif action == "restore":
            db.listings.update_one({"id": lid}, {"$set": {"status": "active"}})
        db.reports.update_many({"listing_id": lid}, {"$set": {"open": False}})
        audit(f"{action} listing #{lid}", item["seller_id"])
        return redirect(url_for("market.reports"))

    # ----- used by account deletion, export and disabling -----
    trade_forget, trade_export = add_trade_routes(market, store, {
        "login_required": login_required, "limited": limited, "audit": audit,
        "money": money, "cents": cents, "is_moderator": is_moderator, "box": box, "notify": notify,
        "billing": billing})

    def forget(uid):
        trade_forget(uid)
        for item in list(db.listings.find({"seller_id": uid})):
            erase_listing(item["id"])
        db.orders.update_many({"buyer_id": uid, "status": {"$in": ["requested", "accepted"]}},
                              {"$set": {"status": "cancelled"}})
        db.orders.update_many({"buyer_id": uid}, {"$set": {"buyer_contact": "", "note": ""}})
        db.orders.update_many({"seller_id": uid}, {"$set": {"seller_contact": ""}})
        db.favorites.delete_many({"user_id": uid})
        db.cart.delete_many({"user_id": uid})
        db.reports.delete_many({"reporter_id": uid})
        db.reviews.delete_many({"$or": [{"seller_id": uid}, {"buyer_id": uid}]})

    def export(uid):
        def rows(name, query, hidden=()):
            return [{k: v for k, v in d.items() if k != "_id" and k not in hidden}
                    for d in db[name].find(query)]
        return {
            **trade_export(uid),
            "listings": rows("listings", {"seller_id": uid}),
            "orders_as_buyer": rows("orders", {"buyer_id": uid}, ("seller_contact",)),
            "orders_as_seller": rows("orders", {"seller_id": uid}, ("buyer_contact", "note")),
            "reviews_written": rows("reviews", {"buyer_id": uid}),
            "saved": rows("favorites", {"user_id": uid}),
            "cart": rows("cart", {"user_id": uid}),
            "reports": rows("reports", {"reporter_id": uid}),
        }

    def set_active(uid, active):
        db.listings.update_many({"seller_id": uid}, {"$set": {"seller_active": active}})

    market.forget, market.export, market.set_active = forget, export, set_active
    return market
