"""MongoDB access. Documents use small integer ids so that URLs stay short."""
from datetime import datetime, timezone

from pymongo import MongoClient, ReturnDocument


def connect(uri):
    client = MongoClient(uri, serverSelectionTimeoutMS=10000)
    return client.get_default_database(default="tradenest_market")


def stamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class Store:
    def __init__(self, database):
        self.db = database
        d = database
        if d.users.find_one({"id": None}):
            raise RuntimeError("This database belongs to another app. Use a new database name in MONGODB_URI.")
        d.users.create_index("id", unique=True)
        d.users.create_index("username", unique=True)
        d.users.create_index("role", unique=True, partialFilterExpression={"role": 4})  # one owner
        d.users.create_index("account_email", unique=True,
                             partialFilterExpression={"account_email": {"$exists": True}})
        d.users.create_index([("role", -1), ("id", 1)])
        d.audit.create_index("actor")
        d.audit.create_index("target")
        d.inquiries.create_index("buyer_id")
        d.inquiries.create_index("seller_id")
        d.rfqs.create_index([("status", 1), ("id", -1)])
        d.quotes.create_index("seller_id")
        d.assets.create_index("owner_id")
        d.reports.create_index([("open", 1), ("_id", 1)])
        d.listings.create_index([("status", 1), ("id", -1)])
        d.references.create_index("ref", unique=True)
        d.ledger.create_index("id", unique=True)
        d.ledger.create_index("user_id")
        d.ledger.create_index([("status", 1), ("at", 1)])
        d.orders.create_index("escrow")
        d.payouts.create_index("user_id")
        d.slots.create_index([("kind", 1), ("status", 1), ("id", -1)])
        d.attempts.create_index("at", expireAfterSeconds=900)
        d.attempts.create_index("key")
        d.messages.create_index("user_id")
        d.listings.create_index("id", unique=True)
        d.listings.create_index([("status", 1), ("category", 1), ("type", 1), ("id", -1)])
        d.listings.create_index("seller_id")
        d.images.create_index("id", unique=True)
        d.images.create_index("listing_id")
        d.orders.create_index("id", unique=True)
        d.orders.create_index("buyer_id")
        d.orders.create_index("seller_id")
        d.reviews.create_index("order_id", unique=True)
        d.cart.create_index([("user_id", 1), ("listing_id", 1)], unique=True)
        d.favorites.create_index([("user_id", 1), ("listing_id", 1)], unique=True)
        d.inquiries.create_index("id", unique=True)
        d.rfqs.create_index("id", unique=True)
        d.quotes.create_index([("rfq_id", 1), ("seller_id", 1)], unique=True)
        d.chats.create_index("id", unique=True)
        d.chats.create_index("members")
        d.chat_messages.create_index([("chat_id", 1), ("id", -1)])
        d.attachments.create_index("id", unique=True)
        d.chat_state.create_index([("chat_id", 1), ("user_id", 1)], unique=True)
        d.assets.create_index("id", unique=True)
        d.asset_data.create_index("asset_id", unique=True)
        d.asset_requests.create_index([("asset_id", 1), ("user_id", 1)], unique=True)
        d.blocks.create_index([("user_id", 1), ("blocked", 1)], unique=True)
        d.files.create_index("listing_id")
        d.reports.create_index([("listing_id", 1), ("reporter_id", 1)], unique=True)

    def next_id(self, name):
        doc = self.db.counters.find_one_and_update(
            {"_id": name}, {"$inc": {"value": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
        return doc["value"]

    def insert(self, collection, /, **fields):
        fields = {"id": self.next_id(collection), **fields, "created": stamp()}
        self.db[collection].insert_one(dict(fields))
        return fields
