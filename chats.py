"""Private and group chats between members, with file attachments."""
import io
import re

from flask import Blueprint, abort, flash, g, redirect, render_template, request, send_file, url_for

from db import stamp

MAX_FILE = 5 * 1024 * 1024


def create_chats(store, box, tools):
    chats = Blueprint("chats", __name__, url_prefix="/chats")
    login_required, limited = tools["login_required"], tools["limited"]
    db = store.db

    def mine(cid):
        return db.chats.find_one({"id": cid, "members": g.user["id"]}) or abort(404)

    def names(ids):
        return {u["id"]: u["username"] for u in db.users.find({"id": {"$in": list(set(ids))}})}

    def title(chat, people):
        others = [people.get(i, "removed account") for i in chat["members"] if i != g.user["id"]]
        return chat["name"] or ", ".join(others) or "Only you"

    @chats.route("", methods=["GET", "POST"])
    @login_required
    def index():
        if request.method == "POST":
            wanted = [n for n in re.split(r"[,\s]+", request.form.get("usernames", "").lower()) if n][:30]
            found = db.users.find({"username": {"$in": wanted}, "active": True})
            others = sorted(u["id"] for u in found if u["id"] != g.user["id"])
            if not others:
                flash("No matching member found. Check the username.")
            elif limited("newchat", str(g.user["id"]), 10):
                flash("You have started many chats. Try again in 15 minutes.")
            else:
                name = request.form.get("name", "").strip()[:40] if len(others) > 1 else ""
                if len(others) > 1 and not name:
                    name = "Group"
                members = [g.user["id"], *others]
                if len(others) == 1:  # reuse the existing private chat
                    for chat in db.chats.find({"members": g.user["id"], "name": ""}):
                        if sorted(chat["members"]) == sorted(members):
                            return redirect(url_for("chats.thread", cid=chat["id"]))
                chat = store.insert("chats", name=name, members=members, updated=stamp())
                return redirect(url_for("chats.thread", cid=chat["id"]))
            return redirect(url_for("chats.index"))
        rows = list(db.chats.find({"members": g.user["id"]}).sort([("updated", -1)]))
        people = names([i for c in rows for i in c["members"]])
        return render_template("chats/index.html", rows=[(c, title(c, people)) for c in rows])

    @chats.route("/<int:cid>", methods=["GET", "POST"])
    @login_required
    def thread(cid):
        chat = mine(cid)
        if request.method == "POST":
            body = request.form.get("body", "").strip()[:4000]
            upload = request.files.get("file")
            data = upload.read(MAX_FILE + 1) if upload and upload.filename else None
            if data is not None and len(data) > MAX_FILE:
                flash("Attachments must be 5 MB or smaller.")
            elif not body and data is None:
                flash("Write a message or attach a file.")
            elif limited("chat", str(g.user["id"]), 60) or (data is not None and limited("attach", str(g.user["id"]), 10)):
                flash("Slow down and try again in a few minutes.")
            else:
                file_id = file_name = None
                if data is not None:
                    file_name = upload.filename[-100:]
                    file_id = store.insert("attachments", chat_id=cid, data=box.seal(data))["id"]
                store.insert("chat_messages", chat_id=cid, sender=g.user["id"], body=box.seal(body),
                             file_id=file_id, file_name=file_name)
                db.chats.update_one({"id": cid}, {"$set": {"updated": stamp()}})
            return redirect(url_for("chats.thread", cid=cid))
        rows = list(db.chat_messages.find({"chat_id": cid}).sort([("id", -1)]).limit(100))[::-1]
        people = names(chat["members"] + [m["sender"] for m in rows])
        messages = [{**m, "body": box.text(m["body"])} for m in rows]
        return render_template("chats/thread.html", chat=chat, title=title(chat, people),
                               messages=messages, people=people)

    @chats.get("/<int:cid>/file/<int:fid>")
    @login_required
    def attachment(cid, fid):
        mine(cid)
        message = db.chat_messages.find_one({"chat_id": cid, "file_id": fid}) or abort(404)
        row = db.attachments.find_one({"id": fid}) or abort(404)
        return send_file(io.BytesIO(box.open(row["data"])), mimetype="application/octet-stream",
                         as_attachment=True, download_name=message["file_name"])

    def erase(query):
        for message in list(db.chat_messages.find(query)):
            if message["file_id"]:
                db.attachments.delete_many({"id": message["file_id"]})
        db.chat_messages.delete_many(query)

    @chats.post("/<int:cid>/delete/<int:mid>")
    @login_required
    def delete_message(cid, mid):
        mine(cid)
        erase({"id": mid, "chat_id": cid, "sender": g.user["id"]})
        return redirect(url_for("chats.thread", cid=cid))

    def leave_chat(chat, uid):
        members = [i for i in chat["members"] if i != uid]
        if members:
            db.chats.update_one({"id": chat["id"]}, {"$set": {"members": members}})
        else:
            erase({"chat_id": chat["id"]})
            db.chats.delete_one({"id": chat["id"]})

    @chats.post("/<int:cid>/leave")
    @login_required
    def leave(cid):
        leave_chat(mine(cid), g.user["id"])
        return redirect(url_for("chats.index"))

    def forget(uid):
        erase({"sender": uid})
        for chat in list(db.chats.find({"members": uid})):
            leave_chat(chat, uid)

    def export(uid):
        return [{"chat": m["chat_id"], "at": m["created"], "text": box.text(m["body"]), "file": m["file_name"]}
                for m in db.chat_messages.find({"sender": uid})]

    chats.forget, chats.export = forget, export
    return chats
