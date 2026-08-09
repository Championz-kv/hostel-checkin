# Hostel Check-in System — Prototype

Replaces the paper in/out register with QR-based scanning. One admin panel creates a
"session" (e.g. *Morning out — 04 Aug*), generates a QR for it, and students scan it
with a phone browser — no app-store install needed.

## What's included
- `backend/` — FastAPI server (student login, admin session/QR management, scan endpoint, CSV export)
- `frontend/student.html` — the scan page students use
- `frontend/admin.html` — the panel wardens/admins use to create sessions and pull records

## Running it locally (for testing, zero setup)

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

## How the multi-admin setup works

Each admin (warden) now has their **own** students, sessions, and registers — completely
separate from every other admin. Logging in as `admin` will never show you another
warden's students or sessions, and vice versa. This mirrors different hostel blocks each
running their own check-in system under one deployment.

The **master admin** sits above all of that, with its own set of tabs — a regular admin
never sees the Master admin's tabs, and vice versa:
- Regular admin: **Sessions**, **Students**, **Registers** — scoped to their own hostel only.
- Master admin: **Admins** (add new admins, see the full admin list), **All students**, and
  **All registers** — read-only views across every admin, each row labeled with which
  admin/hostel it belongs to. A master admin does *not* get its own Sessions/Students/Registers
  tabs — "master" is a separate oversight role, not just another warden with extra students.

Signing out fully resets the panel (active tab, any open edit form, any session picker
selection) so switching between accounts always starts clean on the first tab for that role.

Log in at `/admin` with either account to see the difference.

## Testing from your laptop only

Open:
- `http://localhost:8000/scan` — log in with CS101 / test123, try the "View details" tab, then hit "Scan again" to trigger the camera (there's no real QR to scan yet without an admin session).
- `http://localhost:8000/admin` — log in with `admin` / `admin123` to create sessions and manage students, or `masteradmin` / `master123` to see the Admins / All students / All registers tabs instead.

## Testing with your phone too

Your phone can't reach `localhost` — that refers to the phone itself. Instead:

1. Find your laptop's local network IP (same WiFi as your phone):
   - Windows: `ipconfig` → look for "IPv4 Address" (something like `192.168.1.42`)
   - Mac/Linux: `ifconfig` or `ip addr` → look for the `inet` entry under your WiFi adapter
2. Make sure the server is running with `--host 0.0.0.0` (already the default above) — this lets it accept connections from other devices, not just the laptop itself.
3. On your phone's browser, go to `http://<that-ip>:8000/scan` (e.g. `http://192.168.1.42:8000/scan`). Use the admin panel at `http://<that-ip>:8000/admin` from your laptop as usual.

**One catch:** browsers only allow camera access on secure origins (`https://` or `localhost`) by default. A plain `http://192.168.x.x` address may get silently blocked when the scan page tries to open the camera. Two ways around it for local testing:
- **Quick fix (Chrome/Edge):** on your *phone*, go to `chrome://flags/#unsafely-treat-insecure-origin-as-secure`, add `http://<your-laptop-ip>:8000`, enable the flag, and restart the browser. This is fine for local testing, not for production.
- **Skip this entirely for now:** everything except the live camera scan works fine over plain HTTP — login, "View details," the whole admin panel. You can test the full flow except the actual camera scan without doing anything extra. Once you're ready to demo live scanning, either use the Chrome flag above or put the server behind a free HTTPS setup (mentioned below).

## What you need to set before a real deployment

**1. A server to run it on**
Any small VPS or even a spare college PC works (FastAPI is lightweight). Needs Python 3.10+.
If the college has an IT department, ask if they can host it on existing infrastructure —
saves you money and gives it a stable IP/domain.

**2. MySQL, if you want it instead of SQLite**
Install MySQL, create a database, then set an environment variable before starting the server:
```bash
export DATABASE_URL="mysql+pymysql://<user>:<password>@localhost:3306/hostel_checkin"
```
Leave it unset to keep using SQLite (fine for a pilot with one hostel block).

**3. Real admin accounts**
Before a real pilot, sign in as `masteradmin`, change its password (via the API for now —
no "change password" UI yet, flagged below), and create one admin account per warden/hostel
block from the Admins tab. Don't leave the demo `admin`/`admin123` account active in production.

**4. A domain or fixed local IP**
Students' phones need a URL to reach the server — either a real domain (if hosted online)
or the server's local IP if you're keeping it on the hostel's own network
(e.g. `http://192.168.1.50:8000/scan`). If it's local-network-only, no domain purchase needed,
but phones must be on the same WiFi as the server.

**5. HTTPS, if going public**
Browsers require HTTPS to allow camera access on most setups *unless* the page is loaded
from `localhost` or a private local IP — so for a same-WiFi local deployment you're fine
without it. If you later host it on the open internet, get a free cert via Let's Encrypt/Caddy.

**6. Student roster**
Right now `/api/students/register` lets any student self-register with roll no. + password.
For the pilot, decide: open self-registration, or admin uploads/pre-loads the roster.
(Bulk-import endpoint isn't built yet — flag if you want it before the demo.)

## Printing the QR
After creating a session in the admin panel, the QR image appears — download/screenshot it
(right-click → save, or the `qr_image_url` in the API response) and print two copies for the gate.

## Not yet built (flag if you want these before the pitch)
- Bulk student roster import (CSV upload) — for now, add students one at a time from the admin panel's Students tab
- Offline scan queue if a phone briefly loses signal mid-scan (current version silently
  retries for ~7 seconds before giving up)
- Editing/removing individual scan entries from the admin panel
- Changing your own admin password from the UI (currently needs a direct database/API change)
- Removing/deactivating an admin account from the Admins tab (you can add, not yet remove)
