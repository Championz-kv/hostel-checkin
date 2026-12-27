# Hostel Check-in System — Prototype

Replaces the paper in/out register with QR-based scanning. One admin panel creates a
"session" (e.g. *Main gate — 04 Aug*), generates a QR for it, and students scan it —
with their phone's own camera app, no in-app camera or install needed.

## What's included
- `backend/` — FastAPI server (student login, multi-admin/master accounts, session/QR management, scan endpoint, CSV export)
- `frontend/student.html` — the page students use to log in and check in
- `frontend/admin.html` — the panel wardens/admins use to create sessions, manage students, and pull records

## Deploying it online (Render — free, no credit card)

This is the real deployment path — a local laptop server only works for devices on the
exact same WiFi, which breaks the moment a student is on mobile data or the hostel WiFi
has client isolation enabled (common on college networks). Render gives you a proper public
URL reachable from any network.

**1. Push this project to a GitHub repo.**

**2. Sign up at [render.com](https://render.com) with GitHub** — no card required.

**3. Create the web service:** New → Web Service → connect your repo:
   - Root Directory: `backend`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `uvicorn main:app --host 0.0.0.0 --port $PORT --proxy-headers`
   - Instance Type: Free

   The `--proxy-headers` flag matters here: Render terminates HTTPS at its edge and forwards
   plain HTTP internally, so without this flag the app would think it's being accessed over
   `http://` and print QR codes with `http://` links instead of `https://`. With the flag,
   it correctly detects the real public scheme.

**4. Create the database:** New → PostgreSQL → Free plan → create it, then copy the
   "Internal Database URL" it gives you.

**5. Set the environment variable:** in your Web Service → Environment tab, add
   `DATABASE_URL` = the Postgres URL from step 4.

**6. Deploy.** You'll get a URL like `https://hostel-checkin.onrender.com`. That's it —
   `/scan` and `/admin` both work from that URL, on any network, any device, HTTPS included.
   No local IP, no firewall rule, no Chrome flag.

**Two things worth knowing:**
- The free service sleeps after 15 minutes with no traffic — the next request takes
  30–60 seconds to wake it. Whoever opens `/admin` to create a session ends up "waking" it,
  so in practice this rarely affects students — just don't be alarmed if the first load of
  the day feels slow.
- The free Postgres database expires after 30 days. Fine for an extended demo/pilot, but
  note the creation date — you'll need to recreate it (and re-seed accounts) if the pilot
  runs longer than that. CSV exports of each session's data are a reasonable way to keep a
  backup of anything you don't want to lose along the way.

**Before showing this to anyone outside your testing:** sign in as `masteradmin` and change
its password and the demo `admin` account's password (currently needs a direct API call —
see "Not yet built" below) — don't leave the seeded defaults live on a public URL.

## Running it locally (for quick development/testing)

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

Two dummy student accounts and two admin accounts are seeded automatically the first time
the server starts (only if the admins table is empty):

| Role | Username/Roll no. | Password | Notes |
|---|---|---|---|
| Master admin | `masteradmin` | `master123` | Can create other admins, view everything across all hostels |
| Demo admin | `admin` | `admin123` | A regular hostel warden account — owns the two dummy students below |
| Student | `CS101` | `test123` | Aarav Sharma |
| Student | `CS102` | `test123` | Priya Nair |

Open:
- `http://localhost:8000/scan` — log in with CS101 / test123, try "View details", or "Scan again" to trigger the in-app camera fallback.
- `http://localhost:8000/admin` — log in with `admin` / `admin123`, or `masteradmin` / `master123` to see the Admins / All students / All registers tabs instead.

On `localhost` specifically, the browser's camera permission works fine without any flag —
the HTTPS-only restriction only kicks in for a plain-HTTP address that *isn't* localhost
(like a local network IP), which is one more reason Render is the smoother path even for
ongoing testing with your phone.

## Deploying on Vercel with Supabase
1. Supabase: create a project, click **Connect**, copy the **Transaction pooler** string (port 6543).
2. Vercel: import the repo (Root Directory = repository root) and set `DATABASE_URL` and `MASTER_PASSWORD`.
3. Deploy, open `/admin`, sign in as `masteradmin` and create the hostel admins.

Optional, to keep a copy of each QR in Supabase Storage, also set `SUPABASE_URL` (the project URL) and
`SUPABASE_SECRET_KEY` (server only, never commit it). A private bucket `qr-codes` is created automatically.

## In/out tracking
Every student has a status, **IN** or **OUT** (new students start as IN). Each scan flips it and adds
an entry showing the new status, so the same QR can be scanned again and again. A repeat scan within
30 seconds is ignored (`SCAN_COOLDOWN_SECONDS` in `backend/main.py`).

Only name and password are required for a student. Students without a roll number sign in with their name.
Students can change their own roll number, mobile number and password from **View details**.

An older database is upgraded automatically at startup (`backend/migrate.py`). With SQLite a copy is
saved first as `hostel.db.backup`.

## How the multi-admin setup works

Each admin (warden) has their **own** students, sessions, and registers — completely
separate from every other admin. This mirrors different hostel blocks each running their
own check-in system under one deployment.

The **master admin** sits above that, with a separate set of tabs:
- Regular admin: **Sessions**, **Students**, **Registers** — scoped to their own hostel only.
- Master admin: **Admins** (add new admins, see the full admin list), **All students**, and
  **All registers** — read-only views across every admin, each row labeled with which
  admin/hostel it belongs to.

Signing out fully resets the panel so switching between accounts always starts clean.

## How the QR / scan link works

Each session's QR encodes a full link (e.g. `https://yourapp.onrender.com/scan?token=xxxx`),
built automatically from whatever host is actually serving the request — no hardcoded URL
anywhere in the code. A student's stock camera app or Google Lens opens that link directly;
if they're already logged in on that phone, the check-in submits immediately with no camera
screen at all. First-time visitors see a quick login, then it submits automatically. The
in-app "Scan" tab in `/scan` still works too, as a fallback.

## Printing the QR
After creating a session in the admin panel, the QR image appears — right-click → save (or
or open it again later from **Registers → View**) and print two copies for the gate.

## Not yet built (flag if you want these before the pitch)
- Bulk student roster import (CSV upload) — for now, add students one at a time from the admin panel's Students tab
- Offline scan queue if a phone briefly loses signal mid-scan (current version silently retries for ~7 seconds before giving up)
- Editing an individual scan log entry (you can remove a whole session/register, but not hand-correct one row within it)
- Changing your own admin password from the UI (currently needs a direct database/API change)
- Removing/deactivating an admin account from the Admins tab (you can add, not yet remove)
