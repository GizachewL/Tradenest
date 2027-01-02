"""Messenger: private chats, groups and saved messages, with a small JSON API used by messenger.js."""
import io
import json
import re
import time

from flask import (Blueprint, abort, flash, g, jsonify, redirect, render_template, request, send_file, session,
                   url_for)

import faq
from db import stamp
from market import clean_photo

REACTIONS = ["👍", "❤️", "😂", "😮", "😢", "🙏", "🔥", "🎉"]
STICKERS = ["😀", "😍", "🥳", "😎", "🤝", "👏", "💯", "🚀", "🌟", "☕", "🌻", "🦁"]
ONLINE = 30  # seconds since the last request


def media_type(data, voice):
    """Decide the type from the file's own first bytes, never from what the browser claims."""
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "audio/webm" if voice else "video/webm"
    if data[4:8] == b"ftyp":
        return "audio/mp4" if voice else "video/mp4"
    if data[:4] == b"OggS":
        return "audio/ogg"
    if data[:3] == b"ID3":
        return "audio/mpeg"
    return "application/octet-stream"


def create_chats(store, box, tools):
    chats = Blueprint("chats", __name__, url_prefix="/chats")
    login_required, limited = tools["login_required"], tools["limited"]
    db = store.db
    setting = tools["setting"]

    def me():
        return g.user["id"]

    def mine(cid):
        return db.chats.find_one({"id": cid, "members": me()}) or abort(404)

    def users(ids):
        return {u["id"]: u for u in db.users.find({"id": {"$in": list(set(ids))}}, {"password": 0})}

    def name_of(people, uid):
        return people[uid]["username"] if uid in people else "removed account"

    def is_group(chat):
        return bool(chat["name"])

    def title(chat, people):
        others = [name_of(people, i) for i in chat["members"] if i != me()]
        return chat["name"] or ", ".join(others) or ("Saved messages" if chat.get("saved") else "Only you")

    def admin_of(chat):
        """The group creator, or the longest-standing member if the creator left."""
        creator = chat.get("creator")
        return creator if creator in chat["members"] else chat["members"][0]

    def blocked(a, b):
        return bool(db.blocks.find_one({"$or": [{"user_id": a, "blocked": b}, {"user_id": b, "blocked": a}]}))

    def state(cid, uid):
        return db.chat_state.find_one({"chat_id": cid, "user_id": uid}) or {"read": 0, "typing": 0}

    def set_state(cid, uid, **values):
        key = {"chat_id": cid, "user_id": uid}
        if db.chat_state.find_one(key):
            db.chat_state.update_one(key, {"$set": values})
        else:
            db.chat_state.insert_one({**key, "read": 0, "typing": 0, **values})

    def seen_now():
        db.users.update_one({"id": me()}, {"$set": {"seen": time.time()}})

    def presence(user):
        if not user or user.get("hide_seen") or g.user.get("hide_seen"):
            return ""  # hiding your own status also hides other people's from you
        seen = user.get("seen")
        if not seen:
            return ""
        if time.time() - seen < ONLINE:
            return "online"
        return "last seen " + time.strftime("%d %b %H:%M UTC", time.gmtime(seen))

    def content(message):
        raw = box.text(message["body"])
        try:
            value = json.loads(raw)
            return value if isinstance(value, dict) and "text" in value else {"text": raw}
        except ValueError:
            return {"text": raw}

    def preview(message):
        c = content(message)
        labels = {"photo": "🖼️ Photo", "video": "🎬 Video", "voice": "🎤 Voice message", "file": "📎 File",
                  "sticker": "Sticker", "location": "📍 Location", "contact": "👤 Contact", "poll": "📊 Poll"}
        return (c["text"] or labels.get(message.get("kind"), ""))[:80]

    # ----- pages -----
    @chats.route("", methods=["GET", "POST"])
    @login_required
    def index():
        if request.method == "GET":
            return render_template("chats/app.html", current=0, stickers=STICKERS, reactions=REACTIONS,
                                   ask=faq.ASK, replies=faq.REPLIES, draft="")
        if request.form.get("saved"):
            found = db.chats.find_one({"members": me(), "saved": True})
            chat = found or store.insert("chats", name="", members=[me()], saved=True, creator=me(),
                                         pinned=0, updated=stamp())
            return redirect(url_for("chats.thread", cid=chat["id"]))
        wanted = [n for n in re.split(r"[,\s@]+", request.form.get("usernames", "").lower()) if n][:50]
        found = db.users.find({"username": {"$in": wanted}, "active": True})
        others = sorted(u["id"] for u in found if u["id"] != me() and not blocked(me(), u["id"]))
        group = request.form.get("name", "").strip()[:40]
        if not others:
            flash("No matching member found. Check the username.")
        else:
            if len(others) > 1 and not group:
                group = "Group"
            if not group:  # reuse the existing private chat
                for chat in db.chats.find({"members": me(), "name": ""}):
                    if sorted(chat["members"]) == sorted([me(), *others]):
                        return open_with_draft(chat["id"])
            if limited("newchat", str(me()), 20):
                flash("You have started many chats. Try again in 15 minutes.")
                return redirect(url_for("chats.index"))
            chat = store.insert("chats", name=group, members=[me(), *others], saved=False, creator=me(),
                                pinned=0, updated=stamp())
            return open_with_draft(chat["id"])
        return redirect(url_for("chats.index"))

    def open_with_draft(cid):
        """Carry a prepared message into the chat. Nothing is sent until the person presses send."""
        kind, _, number = request.form.get("about", "").partition(":")
        paths = {"listing": "/market/listing/", "request": "/market/rfq/", "profile": "/market/supplier/",
                 "file": "/library/a/"}
        parts = [request.form.get("body", "").strip()[:2000]]
        if kind in paths and number.isdigit() and kind != "profile":
            parts.append(f"About {kind} {paths[kind]}{number}")
        text = "\n".join(p for p in parts if p)
        if text:
            session["draft"] = [cid, text]
        return redirect(url_for("chats.thread", cid=cid))

    @chats.get("/<int:cid>")
    @login_required
    def thread(cid):
        mine(cid)
        saved = session.pop("draft", None)
        return render_template("chats/app.html", current=cid, stickers=STICKERS, reactions=REACTIONS, ask=faq.ASK,
                               replies=faq.REPLIES, draft=saved[1] if saved and saved[0] == cid else "")

    @chats.get("/api/people")
    @login_required
    def people_search():
        words = request.args.get("q", "").strip().lower().lstrip("@")[:30]
        if len(words) < 2:
            return jsonify(people=[])
        like = {"$regex": "^" + re.escape(words), "$options": "i"}
        rows = db.users.find({"active": True, "$or": [{"username": like}, {"company": like}]},
                             {"password": 0}).limit(20)
        return jsonify(people=[{"username": u["username"], "company": u.get("company", ""),
                                "type": u.get("business_type", "")}
                               for u in rows if u["id"] != me() and not blocked(me(), u["id"])][:10])

    @chats.get("/api/unread")
    @login_required
    def unread():
        total = sum(db.chat_messages.count_documents(
            {"chat_id": c["id"], "id": {"$gt": state(c["id"], me())["read"]}, "sender": {"$ne": me()}})
            for c in db.chats.find({"members": me()}))
        return jsonify(unread=total)

    # ----- reading -----
    @chats.get("/api/list")
    @login_required
    def api_list():
        seen_now()
        rows = list(db.chats.find({"members": me()}).sort([("updated", -1)]))
        people = users([i for c in rows for i in c["members"]])
        result = []
        for c in rows:
            last = next(iter(db.chat_messages.find({"chat_id": c["id"]}).sort([("id", -1)]).limit(1)), None)
            unread = db.chat_messages.count_documents(
                {"chat_id": c["id"], "id": {"$gt": state(c["id"], me())["read"]}, "sender": {"$ne": me()}})
            other = next((people.get(i) for i in c["members"] if i != me()), None)
            result.append({"id": c["id"], "title": title(c, people), "unread": unread,
                           "last": preview(last) if last else "", "time": last["created"] if last else "",
                           "online": not is_group(c) and presence(other) == "online"})
        return jsonify(chats=result)

    @chats.get("/api/<int:cid>")
    @login_required
    def api_chat(cid):
        chat = mine(cid)
        seen_now()
        words = request.args.get("q", "").strip().lower()[:80]
        limit = 500 if words else 100
        rows = list(db.chat_messages.find({"chat_id": cid}).sort([("id", -1)]).limit(limit))[::-1]
        if rows:
            set_state(cid, me(), read=max(rows[-1]["id"], state(cid, me())["read"]))
        others = [i for i in chat["members"] if i != me()]
        states = {i: state(cid, i) for i in others}
        read_by_all = min((s["read"] for s in states.values()), default=10**12)
        pinned = db.chat_messages.find_one({"id": chat.get("pinned", 0), "chat_id": cid})
        people = users(chat["members"] + [m["sender"] for m in rows])
        by_id = {m["id"]: m for m in rows}

        def view(m):
            c = content(m)
            ref = by_id.get(c.get("reply")) or (db.chat_messages.find_one({"id": c["reply"], "chat_id": cid})
                                                if c.get("reply") else None)
            counts = {}
            for uid, emoji in m.get("reactions", []):
                entry = counts.setdefault(emoji, {"emoji": emoji, "count": 0, "mine": False})
                entry["count"] += 1
                entry["mine"] = entry["mine"] or uid == me()
            votes = m.get("votes", [])
            return {
                "id": m["id"], "mine": m["sender"] == me(), "sender": name_of(people, m["sender"]),
                "kind": m.get("kind", "text"), "text": c["text"], "at": m["created"], "edited": m.get("edited", False),
                "read": m["id"] <= read_by_all, "forwarded": c.get("forwarded"),
                "reply": {"id": ref["id"], "sender": name_of(people, ref["sender"]) if ref["sender"] in people else "",
                          "text": preview(ref)} if ref else None,
                "file": url_for("chats.attachment", cid=cid, fid=m["file_id"]) if m.get("file_id") else None,
                "file_name": m.get("file_name"), "reactions": list(counts.values()),
                "lat": c.get("lat"), "lon": c.get("lon"), "contact": c.get("contact"),
                "options": [{"text": o, "votes": sum(1 for _, n in votes if n == i),
                             "mine": [me(), i] in votes} for i, o in enumerate(c.get("options", []))],
            }

        messages = [view(m) for m in rows if not words or words in content(m)["text"].lower()]
        now = time.time()
        other = people.get(others[0]) if len(others) == 1 and not is_group(chat) else None
        return jsonify(
            id=cid, title=title(chat, people), group=is_group(chat), saved=bool(chat.get("saved")),
            admin=is_group(chat) and admin_of(chat) == me(),
            status=presence(other) if other else (f"{len(chat['members'])} members" if is_group(chat) else ""),
            typing=[name_of(people, i) for i, s in states.items() if now - s["typing"] < 6],
            blocked=bool(other) and bool(db.blocks.find_one({"user_id": me(), "blocked": other["id"]})),
            private=bool(other), hide_seen=bool(g.user.get("hide_seen")),
            members=[{"id": i, "name": name_of(people, i)} for i in chat["members"]], me=me(),
            pinned={"id": pinned["id"], "text": preview(pinned)} if pinned else None,
            messages=messages)

    @chats.get("/<int:cid>/file/<int:fid>")
    @login_required
    def attachment(cid, fid):
        mine(cid)
        message = db.chat_messages.find_one({"chat_id": cid, "file_id": fid}) or abort(404)
        row = db.attachments.find_one({"id": fid}) or abort(404)
        mime = row.get("mime", "application/octet-stream")
        return send_file(io.BytesIO(box.open(row["data"])), mimetype=mime,
                         as_attachment=mime == "application/octet-stream", download_name=message["file_name"])

    # ----- writing -----
    def add(chat, kind, data, file_id=None, file_name=None):
        store.insert("chat_messages", chat_id=chat["id"], sender=me(), kind=kind,
                     body=box.seal(json.dumps(data)), file_id=file_id, file_name=file_name,
                     edited=False, reactions=[], votes=[])
        db.chats.update_one({"id": chat["id"]}, {"$set": {"updated": stamp()}})
        set_state(chat["id"], me(), typing=0)
        for uid in chat["members"][:50]:
            if uid != me():
                tools["notify"](uid, "message", "You have a new message", "/chats")

    def save_file(cid, data, mime):
        return store.insert("attachments", chat_id=cid, mime=mime, data=box.seal(data))["id"]

    def may_post(chat):
        others = [i for i in chat["members"] if i != me()]
        return is_group(chat) or not any(blocked(me(), i) for i in others)

    def error(text):
        return jsonify(error=text), 400

    @chats.post("/api/<int:cid>/send")
    @login_required
    def send(cid):
        chat = mine(cid)
        form = request.form
        kind = form.get("kind", "text")
        data = {"text": form.get("text", "").strip()[:4000]}
        upload = request.files.get("file")
        largest = setting("chat_mb") * 1024 * 1024
        raw = upload.read(largest + 1) if upload and upload.filename else None
        if not may_post(chat):
            return error("You cannot send messages in this chat.")
        if raw is not None and len(raw) > largest:
            return error(f"Attachments must be {setting('chat_mb')} MB or smaller.")
        if limited("chat", str(me()), 200) or (raw is not None and limited("attach", str(me()), 30)):
            return error("Slow down and try again in a few minutes.")
        reply = form.get("reply_to", type=int)
        if reply and db.chat_messages.find_one({"id": reply, "chat_id": cid}):
            data["reply"] = reply
        file_id = file_name = None
        if raw is not None:
            file_name = upload.filename[-100:]
            mime = media_type(raw, kind == "voice")
            if raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n" or raw[8:12] == b"WEBP":
                try:  # re-encoding removes location and camera data
                    raw, mime = clean_photo(io.BytesIO(raw), setting("chat_mb")), "image/jpeg"
                except ValueError as problem:
                    return error(str(problem))
            kind = ("voice" if kind == "voice" and mime.startswith("audio/") else
                    "photo" if mime.startswith("image/") else
                    "video" if mime.startswith("video/") else
                    "voice" if mime.startswith("audio/") else "file")
            file_id = save_file(cid, raw, mime)
        elif kind == "sticker":
            if data["text"] not in STICKERS:
                return error("Unknown sticker.")
        elif kind == "location":
            lat, lon = form.get("lat", type=float), form.get("lon", type=float)
            if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                return error("That location is not valid.")
            data.update(lat=round(lat, 5), lon=round(lon, 5))
        elif kind == "contact":
            user = db.users.find_one({"username": form.get("contact", "").strip().lower().lstrip("@"), "active": True})
            if not user:
                return error("No member has that username.")
            data["contact"] = user["username"]
        elif kind == "poll":
            options = [o.strip()[:100] for o in form.getlist("option") if o.strip()][:10]
            if not data["text"] or len(options) < 2:
                return error("A poll needs a question and at least two options.")
            data["options"] = options
        else:
            kind = "text"
            if not data["text"]:
                return error("Write a message first.")
        add(chat, kind, data, file_id, file_name)
        return jsonify(ok=True)

    @chats.post("/api/<int:cid>/typing")
    @login_required
    def typing(cid):
        mine(cid)
        set_state(cid, me(), typing=time.time())
        return jsonify(ok=True)

    def erase(query):
        for message in list(db.chat_messages.find(query)):
            if message.get("file_id"):
                db.attachments.delete_many({"id": message["file_id"]})
        db.chat_messages.delete_many(query)

    @chats.post("/api/<int:cid>/message/<int:mid>/<action>")
    @login_required
    def message_action(cid, mid, action):
        chat = mine(cid)
        message = db.chat_messages.find_one({"id": mid, "chat_id": cid}) or abort(404)
        own, where = message["sender"] == me(), {"id": mid, "chat_id": cid}
        if action == "edit":
            text = request.form.get("text", "").strip()[:4000]
            if not own or message.get("kind") != "text":
                abort(403)
            if not text:
                return error("A message cannot be empty.")
            data = {**content(message), "text": text}
            db.chat_messages.update_one(where, {"$set": {"body": box.seal(json.dumps(data)), "edited": True}})
        elif action == "delete":
            if not (own or (is_group(chat) and admin_of(chat) == me())):
                abort(403)
            erase(where)
        elif action == "react":
            emoji = request.form.get("emoji")
            if emoji not in REACTIONS:
                abort(400)
            old = message.get("reactions", [])
            new = [r for r in old if r[0] != me()]
            if [me(), emoji] not in old:
                new.append([me(), emoji])
            db.chat_messages.update_one(where, {"$set": {"reactions": new}})
        elif action == "vote":
            option = request.form.get("option", type=int)
            if option is None or not 0 <= option < len(content(message).get("options", [])):
                abort(400)
            votes = [v for v in message.get("votes", []) if v[0] != me()] + [[me(), option]]
            db.chat_messages.update_one(where, {"$set": {"votes": votes}})
        elif action == "pin":
            db.chats.update_one({"id": cid}, {"$set": {"pinned": 0 if chat.get("pinned") == mid else mid}})
        elif action == "forward":
            target = mine(request.form.get("to", type=int))
            if not may_post(target):
                return error("You cannot send messages in that chat.")
            if limited("chat", str(me()), 200):
                return error("Slow down and try again in a few minutes.")
            data = content(message)
            data.pop("reply", None)
            sender = users([message["sender"]])
            data["forwarded"] = data.get("forwarded") or name_of(sender, message["sender"])
            file_id = None
            if message.get("file_id"):
                row = db.attachments.find_one({"id": message["file_id"]}) or abort(404)
                file_id = save_file(target["id"], box.open(row["data"]), row["mime"])
            add(target, message.get("kind", "text"), data, file_id, message.get("file_name"))
        else:
            abort(404)
        return jsonify(ok=True)

    def leave_chat(chat, uid):
        members = [i for i in chat["members"] if i != uid]
        db.chat_state.delete_many({"chat_id": chat["id"], "user_id": uid})
        if members:
            db.chats.update_one({"id": chat["id"]}, {"$set": {"members": members}})
        else:
            erase({"chat_id": chat["id"]})
            db.chats.delete_one({"id": chat["id"]})

    @chats.post("/api/<int:cid>/<action>")
    @login_required
    def chat_action(cid, action):
        chat = mine(cid)
        if action == "leave":
            leave_chat(chat, me())
        elif action in ("add", "remove", "rename"):
            if not (is_group(chat) and admin_of(chat) == me()):
                abort(403)
            if action == "rename":
                name = request.form.get("name", "").strip()[:40]
                if not name:
                    return error("A group needs a name.")
                db.chats.update_one({"id": cid}, {"$set": {"name": name}})
            else:
                name = request.form.get("username", "").strip().lower().lstrip("@")
                user = db.users.find_one({"username": name, "active": True})
                if not user or user["id"] == me() or blocked(me(), user["id"]):
                    return error("That member cannot be changed.")
                if action == "remove":
                    if user["id"] in chat["members"]:
                        leave_chat(chat, user["id"])
                elif user["id"] not in chat["members"]:
                    if len(chat["members"]) >= setting("members") or limited("addmember", str(me()), 50):
                        return error("No more members can be added now.")
                    db.chats.update_one({"id": cid}, {"$set": {"members": chat["members"] + [user["id"]]}})
        elif action == "block":
            others = [i for i in chat["members"] if i != me()]
            if is_group(chat) or len(others) != 1:
                abort(400)
            key = {"user_id": me(), "blocked": others[0]}
            if db.blocks.find_one(key):
                db.blocks.delete_one(key)
            else:
                db.blocks.insert_one(dict(key))
        elif action == "privacy":
            db.users.update_one({"id": me()}, {"$set": {"hide_seen": not g.user.get("hide_seen")}})
        else:
            abort(404)
        return jsonify(ok=True)

    # ----- used by account deletion and export -----
    def forget(uid):
        erase({"sender": uid})
        for chat in list(db.chats.find({"members": uid})):
            leave_chat(chat, uid)
        db.blocks.delete_many({"$or": [{"user_id": uid}, {"blocked": uid}]})
        db.chat_state.delete_many({"user_id": uid})

    def export(uid):
        return [{"chat": m["chat_id"], "at": m["created"], "kind": m.get("kind"), **content(m), "file": m.get("file_name")}
                for m in db.chat_messages.find({"sender": uid})]

    chats.forget, chats.export = forget, export
    return chats
