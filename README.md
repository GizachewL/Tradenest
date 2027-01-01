# TradeNest

Website and account server for TradeNest.

## Vision

A single beautiful platform that can host:

- **Apps** (mobile, desktop, games, tools)
- **Websites & Web Apps**
- **Files** of every kind
- **Videos**
- **Bookstore & Library**
- **Online Market / Shop**
- Open uploads by anyone, grouped by type
- Optimized for computer and mobile

This repository is the high-quality foundation and public showcase of that vision.

## Deploy on Render with MongoDB Atlas

1. **Database.** In MongoDB Atlas create a cluster (the free one is enough to start) and a database user with read and write access to the `tradenest_market` database only. Copy the connection string and end its path with `/tradenest_market`.
2. **Code.** Push these files to the `main` branch on GitHub.
3. **Service.** In Render choose **New > Blueprint** and pick the repository. Render reads `render.yaml` and asks for:
   - `MONGODB_URI`: the connection string
   - `OWNER_USERNAME` and `OWNER_PASSWORD`: your first owner login (at least 10 characters)
   - `CONTACT_EMAIL`: shown to users
4. **Network access.** In Render open the service, then **Connect > Outbound**, and add those addresses to **Network Access** in Atlas. Then redeploy.
5. **First login.** Sign in as the owner and choose a new password. Then delete `OWNER_PASSWORD` in Render.

The free Render service sleeps when idle, so the first visit after a pause is slow.

## Run on your own computer

```
pip install -r requirements.txt
export MONGODB_URI=mongodb://localhost:27017/tradenest_market
INSECURE_DEV=1 flask --app app create-owner
INSECURE_DEV=1 flask --app app run
```

`INSECURE_DEV` allows plain http. Never set it on a live site.

## Marketplace

Categories and types are listed in `categories.py`. Buyers send an order request, the seller accepts or declines, and they arrange payment and delivery themselves. Listings have a unit, minimum order quantity and optional bulk prices. Buyers can contact suppliers privately and post requests for quotation. There is no online payment. Buyers can review a seller after confirming receipt. Managers and above handle reports.

Photos are stored in MongoDB after being resized to at most 1200 pixels, so watch the database size.

**Use a new database.** The earlier Node version of TradeNest stored data in a different shape, so end the connection string with `/tradenest_market`. Accounts from that version do not carry over. Owners sign in with a username, not an email.

**Create a new Render service.** The earlier one runs Node; this one runs Python.

## Chats and private messages

Members get private chats, groups and saved messages: replies, editing, delete for everyone, forwarding, reactions, pins, search, read ticks, typing and online status, photos, video, voice messages, files, stickers, location, contacts, polls, group management and blocking. The screen checks for news every 2.5 seconds. There are no calls or push notifications. Attachments are limited to 5 MB. Sellers can attach a file that buyers download after an order is accepted. Message text and attached files are encrypted in the database with `MESSAGE_KEY`. **Never change or lose that key**, or old messages cannot be read. This is not end-to-end encryption.

## Admin stages

| Stage | Can do |
|---|---|
| Support agent | Read and answer support chats |
| Manager | Also disable, enable and reset passwords, and moderate listings |
| Senior admin | Also delete accounts and see the activity log |
| Owner | Also give or remove stages |

Staff can only act on accounts below their own stage.

## Before opening sign-ups

- Add two-step verification for the owner and staff.
- Have the privacy notice checked against the data protection law that applies to you and your users.
- Set up regular database backups.
- Test sign-up, selling and ordering on the live site with two accounts.

## Current Features (Frontend Showcase)

- Dark / light mode with system preference
- Fully responsive design
- Vision & categories sections
- Real project showcase (Mind Summit, Gebeta)
- Bookstore / Library concept
- Online Market concept
- Upload form preview (nothing is sent)
- Green theme in plain CSS, with no external libraries or fonts
- Grouped three-line menu with search
- Chat demo that stays in the browser

## Roadmap to Real Platform

1. **Now** — This polished frontend + vision site
2. **Next** — Backend (Supabase / Firebase / custom), object storage (Cloudflare R2 / S3), authentication
3. **Then** — Real file uploads, type-based search & filtering, moderation
4. **Later** — Marketplace payments, library/bookstore features, mobile apps, advanced discovery

## Projects by Gizachew

- [Mind Summit](https://github.com/GizachewL/mind-summit) — Bilingual brain-challenge game
- [Gebeta](https://github.com/GizachewL/gebeta) — Traditional Ethiopian strategy game

---

Built with care by Gizachew.  
The best websites start with a clear vision and excellent foundations.

## Profiles, digital library and common messages
- Sign-up asks what the member is (supplier, manufacturer, buyer and other types). Contact details and a shop map are optional, under My profile.
- `/library`: members view files online; download needs the uploader's approval. Viewing is watermarked with the viewer's name. Screenshots and screen recording cannot be technically prevented.
- Ready-made messages are listed in `faq.py`.
- Log out and Delete account are under Menu, then Settings.
