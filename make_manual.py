"""Rebuild manual.pdf after editing the text below:  python make_manual.py  (needs reportlab)."""
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate

SECTIONS = [
    ("1. Getting around", [
        "The green bar at the top has <b>Home</b>, <b>About</b>, <b>Login</b> and the <b>Help &amp; Support</b> list.",
        "The three-line button opens the <b>Menu</b>. Use its search box to find a page.",
        "The sun or moon button switches between light and dark.",
        "The round chat button at the lower right opens your chats and shows how many messages are unread."]),
    ("2. Your account", [
        "To sign up, press <b>Login</b>, then <b>Sign up</b>. Choose a username of 3 to 30 letters, numbers or underscores.",
        "Give your email address when you sign up. It is not shown to other members. Open the link we send to confirm it.",
        "Forgot your password? Select <b>Forgot your password?</b> on the login page. This needs a confirmed email.",
        "Email notifications may be switched on by the site. Turn yours off on <b>My account</b>.",
        "Use a password of at least 10 characters that is hard to guess, and choose what you are, such as supplier, manufacturer or buyer.",
        "Under Menu, <b>My profile</b>, you can add a shop name, contact information and your shop location on a map. All are optional.",
        "Contact information is shown to signed-in members only if you tick the box. A shop map location is public.",
        "To log out or delete your account, open Menu, then <b>Settings</b>.",
        "To get a copy of your data, open Menu, Settings, <b>My account</b>, then <b>Download my data</b>."]),
    ("Paid features (only when switched on by the site)", [
        "Open Menu, Settings, <b>Billing</b> to see your plan, boost a listing, buy lead credits and see your fees.",
        "Pay by the method shown there, then enter the transaction reference. The purchase starts once it is confirmed.",
        "With escrow, pay TradeNest after the seller accepts, and select <b>I received it</b> only when you have the goods.",
        "Sellers paid through escrow must add their bank or mobile money details under Billing."]),
    ("3. Finding and buying", [
        "Scroll the Home page to see the newest listings. Under Menu, <b>Browse market</b>, you can search and filter.",
        "Log in or sign up to view an item, add it to your cart or save it as a favorite.",
        "Your items are under Menu, <b>My cart</b> and <b>Favorites</b>.",
        "To order, add your phone or email and press <b>Send request</b>. From the cart, one button sends requests to all the sellers.",
        "Follow your order under Menu, <b>My orders</b>. After the seller accepts, you see their contact. Press <b>I received it</b> when it arrives, then you can rate the seller.",
        "TradeNest does not take payments. Agree payment and delivery with the seller."]),
    ("4. Selling", [
        "Open Menu, <b>Sell something</b>. Choose a category and type, describe the item, set a price and add photos. The form shows how many and how large they can be.",
        "You can attach one file for buyers (the form shows the size limit). Keep it hidden until you accept an order, or untick the box to let every member view it.",
        "Accept or decline requests under Menu, <b>My orders</b>. Edit or remove listings under <b>My listings</b>."]),
    ("5. Chat", [
        "Search for a member by username or shop name, or press a Chat button on a listing or profile.",
        "You can make groups, send photos, video, voice messages, files (within the size limit), location, contacts and polls.",
        "You can reply, edit, delete, forward, react, pin, search and block.",
        "<b>Common messages</b> offers ready-made questions and answers that you can edit before sending.",
        "Messages are stored encrypted, but this is not end-to-end encryption. There are no voice or video calls."]),
    ("6. Digital library", [
        "Registered members can view files online. Upload your own, within the size shown, and only what you have the right to share.",
        "Downloading needs the uploader's permission. Press <b>Request download</b> and wait for their answer.",
        "Please do not copy, record or screenshot other people's files without permission. Your username is shown on what you view."]),
    ("7. Staying safe", [
        "Meet in a public place and check the item before paying. Never send money in advance to someone you do not know.",
        "Never share your password. Support will not ask for it.",
        "Report a listing or library file with its <b>Report</b> option."]),
    ("8. Help", [
        "Open <b>Help &amp; Support</b>, then <b>Contact us</b>. Signed-in members can read their support chat history.",
        "Forgot your password? Use Contact us. Staff can reset it after confirming who you are."]),
]


def build(path="manual.pdf"):
    green = colors.HexColor("#14532d")
    base = getSampleStyleSheet()
    title = ParagraphStyle("t", parent=base["Title"], textColor=green)
    head = ParagraphStyle("h", parent=base["Heading2"], textColor=green)
    text = ParagraphStyle("b", parent=base["BodyText"], fontSize=11, leading=15, textColor=green)
    story = [Paragraph("TradeNest user manual", title)]
    for name, lines in SECTIONS:
        story.append(Paragraph(name, head))
        story.append(ListFlowable([ListItem(Paragraph(line, text)) for line in lines], bulletType="bullet",
                                  bulletColor=green))
    SimpleDocTemplate(path, pagesize=A4, title="TradeNest user manual", author="TradeNest",
                      leftMargin=54, rightMargin=54, topMargin=54, bottomMargin=54).build(story)


if __name__ == "__main__":
    build()
