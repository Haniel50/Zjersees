# Zjerzees

Football jersey store for Covenant University. FastAPI, SQLite, server-rendered pages.
Before launch, work through HANDOVER.md.

## Run it on your computer

    pip install -r requirements.txt
    SEED_DEMO=1 ADMIN_PASSWORD=change-me-now uvicorn app.main:app --reload

Store: http://localhost:8000 · Admin: http://localhost:8000/admin
(On Windows PowerShell, set each variable first: `$env:SEED_DEMO="1"`.)

## Put it online (Render)

1. Create a **private** GitHub repo and upload the contents of this folder, so `render.yaml` is at the top level.
   Include the files that start with a dot.
2. In Render: **New → Blueprint**, then connect the repo.
3. Enter `ADMIN_PASSWORD` (long and unique) and `KORAPAY_SECRET_KEY` (test key first).
4. Apply. When it's live, open `/admin` on your Render address.

Notes:
- This uses a paid plan with a 1 GB disk. On the free plan, orders and photos are erased on every restart.
- Deploys cause a short outage because of the disk, so don't deploy while a batch is closing.
- With a custom domain, set `BASE_URL` to `https://your-domain`.
- Keep it to one instance.

## Backups and crashes

- A backup is made at start-up and every 6 hours in `/var/data/backups` (the latest 14 are kept).
- Those sit on the same disk. Download one from Admin → Settings every few days, especially after a batch closes.
- Photos are not in these backups; Render's daily disk snapshots cover them.
- If the database is damaged the app refuses to start and says so in the logs. It never silently starts empty over it.

**Restore a backup** (Render → your service → Shell):

    python -m app.restore                      # lists backups
    python -m app.restore /var/data/backups/<file>.db

Then restart the service. Orders placed after that backup will be missing, so check Korapay for payments since then.
If the app won't start because the database is damaged, restore Render's latest disk snapshot instead.

## Korapay

Start with the test secret key. Place an order, pay on Korapay's test checkout and check the order
shows "Payment confirmed". Then switch to the live key. The store sends the webhook address with each payment.
An order is marked paid only after the server asks Korapay and the status, currency and amount match.

## Before launch

- Add real products and photos in Admin → Products (don't set `SEED_DEMO`).
- In Admin → Settings, add homepage photos, size measurements, fees and bank details.
- Download a backup from Admin → Settings often and keep it somewhere private.

## Group buys

Admin → Group Buys → Create batch. Pick jerseys, set batch prices and dates, save, then press **Open batch**.
It closes by itself at the closing time. Group-buy jerseys are checked out separately from regular ones.
"Update paid orders" moves all paid orders in a batch to the same tracking stage.

## Reviews

Customers can review once you mark their order Delivered. Nothing shows publicly until you approve it.

## Tests

    pip install pytest && python -m pytest
