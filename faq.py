"""Ready-made messages people can tap instead of typing. Edit the lists here."""
ASK = ["Is this still available?", "What is your best price?", "Where can I see it?",
       "Do you deliver, and what does it cost?", "Which payment methods do you accept?", "Can you send more photos?"]
_GOODS = ["Is there a warranty?", "Does everything work?"]
_SIZES = ["Which sizes and colours do you have?", "Is it an original product?"]
_BULK = ["What is your minimum order?", "How long does delivery take?", "Can I get a sample first?"]
_HIRE = ["Are you available on my date?", "What is your rate?", "Can I see earlier work?"]
_FILES = ["What format is it?", "What does it include?"]
BY_CATEGORY = {
    "vehicles": ["What year is it and what is the mileage?", "Are the papers complete and in your name?",
                 "Has it been in an accident?"],
    "property": ["Is the title deed available?", "What is included in the price?", "When can I visit?"],
    "electronics": _GOODS, "home": _GOODS, "fashion": _SIZES, "kids": _SIZES, "beauty": _SIZES,
    "farm": _BULK, "business": _BULK, "services": _HIRE, "rentals": _HIRE,
    "barter": ["What would you like in exchange?"], "digital": _FILES, "books": _FILES,
    "jobs": ["Is the position still open?", "What are the requirements?", "What is the pay?", "How do I apply?"],
}


def listing_questions(category):
    special = BY_CATEGORY.get(category, [])
    if category == "jobs":
        return special
    return special + ([ASK[0], ASK[1]] if category in ("services", "digital", "property") else ASK)


REPLIES = ["Yes, it is still available.", "Sorry, it is no longer available.", "The price is fixed.",
           "I can give a discount for a larger quantity.", "We can meet in a public place so you can check it.",
           "Delivery is possible at extra cost."]
SUPPLIER = ["Do you sell wholesale?", "Where is your shop and when are you open?", "Do you take custom orders?",
            "Can you send me your price list?"]
QUOTE = ["When do you need delivery?", "Can you share a sample or specification?", "Do you accept part shipments?"]
ASSET = ["May I download this file?", "May I use this in my own work, and on what terms?",
         "Is there a newer or fuller version?"]
SUPPORT = ["I cannot sign in to my account.", "I want to report a member or a listing.",
           "How do I delete my account?", "How do I get permission to download a file?"]
