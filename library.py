"""Digital library: members view files online. Downloading needs the uploader's permission.

The viewer discourages copying. No website can stop screenshots, screen recording or a determined
person saving what their browser already shows, so never promise more than that.
"""
import io
import re
import threading

import pypdfium2
from flask import Blueprint, abort, flash, g, redirect, render_template, request, send_file, url_for
from PIL import Image, ImageDraw, ImageFont, ImageOps

from db import stamp

MAX_PAGES = 50
TEXT_TYPES = (".txt", ".md", ".csv")
PDF_LOCK = threading.Lock()  # the PDF engine is not safe to use from two threads at once


def clean_image(raw):
    """Re-encode to drop GPS and camera data."""
    try:
        with Image.open(io.BytesIO(raw)) as picture:
            if picture.width * picture.height > 25_000_000:
                raise ValueError
            picture = ImageOps.exif_transpose(picture).convert("RGB")
            out = io.BytesIO()
            picture.save(out, "JPEG", quality=90)
    except Exception:
        raise ValueError("That image could not be read, or it is over 25 megapixels.")
    return out.getvalue()


def sniff(name, data):
    """Return (kind, mime) from the file's own bytes."""
    lower = name.lower()
    if data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[8:12] == b"WEBP":
        return "image", "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif", "image/gif"
    if data[:5] == b"%PDF-":
        return "pdf", "application/pdf"
    if data[4:8] == b"ftyp":
        return ("audio", "audio/mp4") if lower.endswith(".m4a") else ("video", "video/mp4")
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "video", "video/webm"
    if data[:4] == b"OggS":
        return "audio", "audio/ogg"
    if data[:3] == b"ID3" or data[:2] == b"\xff\xfb":
        return "audio", "audio/mpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio", "audio/wav"
    if lower.endswith(TEXT_TYPES):
        try:
            data.decode("utf-8")
            return "text", "text/plain"
        except UnicodeDecodeError:
            pass
    return "other", "application/octet-stream"


def watermark(picture, who):
    """Write the viewer's name across the picture, so a leaked copy can be traced."""
    picture = picture.convert("RGBA")
    layer = Image.new("RGBA", picture.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    size = max(14, picture.width // 32)
    font = ImageFont.load_default(size=size)
    text = f"TradeNest · {who}"
    step_x, step_y = int(draw.textlength(text, font=font)) + size * 4, size * 7
    for row, y in enumerate(range(size, picture.height + step_y, step_y)):
        for x in range(-(row % 2) * step_x // 2, picture.width, step_x):
            draw.text((x, y), text, font=font, fill=(255, 255, 255, 80), stroke_width=1, stroke_fill=(0, 0, 0, 60))
    out = io.BytesIO()
    Image.alpha_composite(picture, layer).convert("RGB").save(out, "JPEG", quality=85)
    out.seek(0)
    return out


def create_library(store, box, tools):
    library = Blueprint("library", __name__, url_prefix="/library")
    login_required, limited, audit = tools["login_required"], tools["limited"], tools["audit"]
    db = store.db
    setting = tools["setting"]

    def me():
        return g.user["id"]

    def moderator():
        return g.user["role"] >= 2

    def names(ids):
        return {u["id"]: u["username"] for u in db.users.find({"id": {"$in": list(set(ids))}})}

    def find(source, item_id):
        """A library upload ('a') or the file attached to a marketplace listing ('l')."""
        if source == "a":
            row = db.assets.find_one({"id": item_id}) or abort(404)
            if not row.get("active", True) and row["owner_id"] != me() and not moderator():
                abort(404)
            return row
        if source == "l":
            listing = db.listings.find_one({"id": item_id}) or abort(404)
            if listing["seller_id"] != me() and not moderator() and (
                    listing["status"] == "removed" or not listing.get("seller_active")):
                abort(404)
            # A private file is closed to everyone but the seller, moderators and accepted buyers.
            if (listing.get("private_file", True) and listing["seller_id"] != me() and not moderator()
                    and not may_download("l", {"id": item_id, "owner_id": listing["seller_id"]})):
                abort(403)
            stored = db.files.find_one({"listing_id": item_id}) or abort(404)
            data = box.open(stored["data"])
            kind, mime = sniff(stored["name"], data)
            return {"id": item_id, "owner_id": listing["seller_id"], "title": listing["title"], "description": "",
                    "name": stored["name"], "kind": kind, "mime": mime, "raw": data}
        abort(404)

    def content(row):
        if "raw" in row:
            return row["raw"]
        stored = db.asset_data.find_one({"asset_id": row["id"]}) or abort(404)
        return box.open(stored["data"])

    def request_of(asset_id, uid):
        return db.asset_requests.find_one({"asset_id": asset_id, "user_id": uid})

    def may_download(source, row):
        if row["owner_id"] == me():
            return True
        if source == "l":
            return bool(db.orders.find_one({"listing_id": row["id"], "buyer_id": me(),
                                            "status": {"$in": ["accepted", "completed"]}}))
        asked = request_of(row["id"], me())
        return bool(row.get("open_download") or (asked and asked["status"] == "approved"))

    @library.get("")
    @login_required
    def index():
        words = request.args.get("q", "").strip()[:80]
        query = {"active": True}
        if words:
            query["title"] = {"$regex": re.escape(words), "$options": "i"}
        rows = list(db.assets.find(query).sort([("id", -1)]).limit(90))
        own = list(db.assets.find({"owner_id": me()}).sort([("id", -1)]))
        mine = {a["id"]: a for a in own}
        waiting = list(db.asset_requests.find({"asset_id": {"$in": list(mine)}, "status": "requested"}))
        reported = [a for a in db.assets.find({"reported": True})] if moderator() else []
        people = names([a["owner_id"] for a in rows + reported] + [w["user_id"] for w in waiting])
        return render_template("library/index.html", rows=rows, own=own, waiting=waiting, mine=mine,
                               reported=reported, people=people, words=words)

    @library.post("/upload")
    @login_required
    def upload():
        file = request.files.get("file")
        title = request.form.get("title", "").strip()[:100]
        largest = setting("library_mb") * 1024 * 1024
        data = file.read(largest + 1) if file and file.filename else b""
        if not request.form.get("rights"):
            flash("Please confirm you have the right to share this file.")
        elif not data or len(title) < 3:
            flash("Choose a file and give it a title of at least 3 characters.")
        elif len(data) > largest:
            flash(f"Files must be {setting('library_mb')} MB or smaller.")
        elif limited("asset", str(me()), 10):
            flash("You have uploaded many files. Try again in 15 minutes.")
        else:
            name = file.filename[-100:]
            kind, mime = sniff(name, data)
            try:
                if kind == "image":
                    data = clean_image(data)
                    name = name.rsplit(".", 1)[0] + ".jpg"
            except ValueError as problem:
                flash(str(problem))
            else:
                row = store.insert("assets", owner_id=me(), title=title, name=name, kind=kind, mime=mime,
                                   description=request.form.get("description", "").strip()[:1000],
                                   size=len(data), open_download=bool(request.form.get("open_download")),
                                   active=True, reported=False, created=stamp())
                db.asset_data.insert_one({"asset_id": row["id"], "data": box.seal(data)})
                return redirect(url_for("library.view", source="a", item_id=row["id"]))
        return redirect(url_for("library.index"))

    @library.get("/<source>/<int:item_id>")
    @login_required
    def view(source, item_id):
        row = find(source, item_id)
        owner = db.users.find_one({"id": row["owner_id"]}, {"password": 0})
        pages, text = 0, ""
        if row["kind"] == "pdf":
            try:
                data = content(row)
                with PDF_LOCK:
                    pages = min(len(pypdfium2.PdfDocument(data)), MAX_PAGES)
            except Exception:
                row = {**row, "kind": "other"}
        elif row["kind"] == "text":
            text = content(row).decode("utf-8")[:200_000]
        asked = request_of(item_id, me()) if source == "a" else None
        requests = []
        if source == "a" and row["owner_id"] == me():
            requests = list(db.asset_requests.find({"asset_id": item_id}))
        return render_template("library/view.html", a=row, source=source, owner=owner, pages=pages, text=text,
                               allowed=may_download(source, row), asked=asked, requests=requests,
                               people=names([r["user_id"] for r in requests]), moderator=moderator())

    @library.get("/<source>/<int:item_id>/view")
    @login_required
    def stream(source, item_id):
        row = find(source, item_id)
        if row["kind"] not in ("image", "gif", "video", "audio"):
            abort(404)
        # Opening the media address by itself would offer "Save", so it only works inside the page.
        if request.headers.get("Sec-Fetch-Dest") == "document":
            abort(403)
        data = content(row)
        if row["kind"] == "image":
            try:
                return send_file(watermark(Image.open(io.BytesIO(data)), g.user["username"]), mimetype="image/jpeg")
            except Exception:
                abort(404)
        return send_file(io.BytesIO(data), mimetype=row["mime"], conditional=True)

    @library.get("/<source>/<int:item_id>/page/<int:number>")
    @login_required
    def page(source, item_id, number):
        row = find(source, item_id)
        if row["kind"] != "pdf" or not 1 <= number <= MAX_PAGES:
            abort(404)
        try:
            data = content(row)
            with PDF_LOCK:
                sheet = pypdfium2.PdfDocument(data)[number - 1]
                width, height = sheet.get_size()
                picture = sheet.render(scale=min(1.6, 1600 / max(width, height, 1))).to_pil()
        except Exception:
            abort(404)
        return send_file(watermark(picture, g.user["username"]), mimetype="image/jpeg")

    @library.get("/<int:item_id>/download")
    @login_required
    def download(item_id):
        row = find("a", item_id)
        if not may_download("a", row):
            abort(403)
        return send_file(io.BytesIO(content(row)), mimetype="application/octet-stream",
                         as_attachment=True, download_name=row["name"])

    @library.post("/<int:item_id>/request")
    @login_required
    def ask(item_id):
        row = find("a", item_id)
        if row["owner_id"] != me() and not request_of(item_id, me()):
            if limited("assetrequest", str(me()), 20):
                flash("You have sent many requests. Try again in 15 minutes.")
            else:
                store.insert("asset_requests", asset_id=item_id, user_id=me(), status="requested", created=stamp())
                flash("Request sent. The uploader decides.")
                tools["notify"](row["owner_id"], "library", "Someone asked to download your file",
                                f"/library/a/{item_id}")
        return redirect(url_for("library.view", source="a", item_id=item_id))

    @library.post("/requests/<int:rid>/<decision>")
    @login_required
    def decide(rid, decision):
        asked = db.asset_requests.find_one({"id": rid}) or abort(404)
        row = db.assets.find_one({"id": asked["asset_id"], "owner_id": me()}) or abort(404)
        if decision not in ("approve", "decline"):
            abort(404)
        db.asset_requests.update_one({"id": rid}, {"$set": {"status": "approved" if decision == "approve"
                                                            else "declined"}})
        flash("Saved.")
        tools["notify"](asked["user_id"], "library", "Your download request was answered", f"/library/a/{row['id']}")
        return redirect(url_for("library.view", source="a", item_id=row["id"]))

    def erase(item_id):
        db.asset_data.delete_many({"asset_id": item_id})
        db.asset_requests.delete_many({"asset_id": item_id})
        db.assets.delete_one({"id": item_id})

    @library.post("/<int:item_id>/<action>")
    @login_required
    def manage(item_id, action):
        row = find("a", item_id)
        own = row["owner_id"] == me()
        if action == "delete" and (own or moderator()):
            if not own:
                audit("library file removed", row["owner_id"])
            erase(item_id)
            flash("File deleted.")
            return redirect(url_for("library.index"))
        if action == "sharing" and own:
            db.assets.update_one({"id": item_id}, {"$set": {"open_download": bool(request.form.get("open_download"))}})
        elif action == "report" and not own:
            if not limited("assetreport", str(me()), 10):
                db.assets.update_one({"id": item_id}, {"$set": {"reported": True}})
            flash("Thank you. A moderator will look at it.")
        elif action == "keep" and moderator():
            db.assets.update_one({"id": item_id}, {"$set": {"reported": False}})
        else:
            abort(403)
        return redirect(url_for("library.view", source="a", item_id=item_id))

    # ----- used by account deletion, export and disabling -----
    def forget(uid):
        for row in list(db.assets.find({"owner_id": uid})):
            erase(row["id"])
        db.asset_requests.delete_many({"user_id": uid})

    def export(uid):
        def rows(cursor):
            return [{k: v for k, v in d.items() if k != "_id"} for d in cursor]
        return {"files": rows(db.assets.find({"owner_id": uid})),
                "download_requests": rows(db.asset_requests.find({"user_id": uid}))}

    def set_active(uid, active):
        db.assets.update_many({"owner_id": uid}, {"$set": {"active": active}})

    library.forget, library.export, library.set_active = forget, export, set_active
    return library
