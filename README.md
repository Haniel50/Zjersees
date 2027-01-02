# Zjerzees

Football jersey store for Covenant University. FastAPI, SQLite, server-rendered pages.
Before launch, work through HANDOVER.md.

## Run it on your computer

    pip install -r requirements.txt
    SEED_DEMO=1 ADMIN_PASSWORD=change-me-now uvicorn app.main:app --reload

Store: http://localhost:8000 · Admin: http://localhost:8000/admin
(On Windows PowerShell, set each variable first: `$env:SEED_DEMO="1"`.)

## Put it online for free (Render + Neon)

1. At neon.com create a free project in the **Frankfurt** region and copy its connection string.
2. In Render: **New → Blueprint**, pick this repo.
3. Enter `DATABASE_URL` (the Neon string), `ADMIN_PASSWORD` (10+ characters) and `KORAPAY_SECRET_KEY`.
4. Apply, then open `/admin`.

What free costs you:
- The store sleeps after 15 quiet minutes. The next visitor waits about a minute.
- Neon's free plan only lets you rewind 6 hours, so **download a backup often**.
- Never remove `DATABASE_URL`: Render's own disk is wiped on every restart.

## Backups

Admin → Settings → Download backup gives one SQLite file with orders, products, settings and photos.
It holds customer details, so keep it private. To restore Neon data within 6 hours, use Neon's restore.
With a paid disk and no `DATABASE_URL`, the app uses SQLite, backs itself up every 6 hours, and
`python -m app.restore <file>` restores a copy.

## Korapay

Start with the test secret key. Place an order, pay on Korapay's test checkout and check the order
shows "Payment confirmed". Then switch to the live key. The store sends the webhook address with each payment.
An order is marked paid only after the server asks Korapay and the status, currency and amount match.

## How shopping works

Landing → **Shop now** → Country or Club → pick the team → jersey page (Front/Back, Home/Away/Third) → bag and checkout on one page.
Teams show once they have a jersey. Built-in teams and flags are in `app/catalogue.py`.

## Before launch

- Admin → Jerseys → Add jersey: choose the team, kit and price, add front and back photos. The rest is filled in.
- In Admin → Settings, add the home page and landing photos, size measurements (chest, waist, length in cm, from the supplier), fees and bank details.
- Don't set `SEED_DEMO` on the live store.
- Download a backup from Admin → Settings often and keep it somewhere private.

## Keeping it awake

The store pings itself every 10 minutes so Render's free plan does not put it to sleep and show its loading screen.
A restart can still show it briefly. Only a paid Render plan removes it for certain.

## Logos

Admin → Logos takes league and club logos, many at once if the files are named after them. Upload only ones you may use.

## Names, numbers and sizes

Type popular players on a jersey (one per line, e.g. SAKA 7) to offer a Player list. Find your size is a rough
guide from height and weight; enter supplier measurements in Admin → Settings so customers can confirm it.

## News

/news shows headlines from BBC Sport, Sky Sports and ESPN, refreshed every 10 minutes, each linking to the publisher.
Admin → Settings → News chooses the sources. Publishers own their feeds and may restrict commercial use.

## Referral codes

Admin → Referrals: choose a discount and create a code, then share the code or its link. The discount applies to
jerseys only, not lettering or delivery. Each code shows its orders and paid sales; turn it off any time.

## Delivery halls

Admin → Settings → Delivery halls and pickup points turns the checkout box into a dropdown.

## Lettering and social proof

Customers choose one of four free fonts for name and number (not official club fonts). The home page lists recently
paid orders without names, so cancel any test orders.

## Group buys

Admin → Group Buys → Create batch. Pick jerseys, set batch prices and dates, save, then press **Open batch**.
It closes by itself at the closing time. Group-buy jerseys are checked out separately from regular ones.
"Update paid orders" moves all paid orders in a batch to the same tracking stage.

## Reviews

Customers can review once you mark their order Delivered. Nothing shows publicly until you approve it.

## Tests

    pip install pytest && python -m pytest
