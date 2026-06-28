# PMI Digital Donor

PMI Digital Donor is a Flask-based blood donor registration and management system built for small-scale deployment. It supports separate participant and admin workflows, digital QR verification, event scheduling, and a status workflow for donor processing.

## ✨ What this project does

- Participant registration with auto-generated username (USN)
- Participant login and event registration
- Donor screening form with blood type and rhesus support
- QR code generation for on-site verification
- Admin dashboard, event management, participant search, export reporting
- QR-based verification and donation status updates
- Audit logging for admin actions

## 🧠 Core Components

### `app.py`
- Main Flask application
- Handles authentication, participant flow, admin flow, QR generation, and export
- Uses custom CSRF protection middleware
- Stores session data in Flask’s signed cookies

### `models.py`
- SQLAlchemy ORM models for:
  - `User`
  - `Event`
  - `DonorForm`
  - `Screening`
  - `Examination`
  - `DonorStatus`
  - `QRToken`
  - `AuditLog`

### `templates/`
- Jinja templates for participant and admin UX
- Uses Tailwind CSS via CDN for styling

## 📁 Important Files

- `app.py` — main application logic
- `models.py` — database schema and relationships
- `README.md` — project documentation
- `requirements.txt` — Python dependencies
- `templates/` — rendered HTML views
- `static/` — compiled CSS and other assets
- `instance/pmi_donor.db` — default SQLite database file

## 🚀 Setup and Run

1. Open terminal in project folder:

   ```powershell
   cd "c:\Users\azelv\OneDrive\Desktop\web pmi donor"
   ```

2. Create and activate a Python venv:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. Install dependencies:

   ```powershell
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   ```

4. Set environment variables in `.env` (create if missing):

   ```text
   SECRET_KEY=replace_with_secure_random_string
   DATABASE_URL=sqlite:///pmi_donor.db
   FLASK_ENV=production
   FLASK_DEBUG=false
   PORT=5000
   SESSION_COOKIE_SECURE=true
   REMEMBER_COOKIE_SECURE=true
   DEFAULT_ADMIN_USERNAME=adminpmibatola15
   DEFAULT_ADMIN_PASSWORD=secure_admin_password
   ```

5. Run the app:

   ```powershell
   python app.py
   ```

6. Open browser:
- Participant: `http://127.0.0.1:5000/`
- Admin: `http://127.0.0.1:5000/admin/login`

## 🔧 Architecture Overview

### Participant workflow
- `/` — participant login
- `/register` — register new participant
- `/peserta/dashboard` — participant dashboard
- `/peserta/daftar-donor/<event_id>` — donor form submission
- `/peserta/qr/<form_id>` — show QR card for participant

### Admin workflow
- `/admin/login` — admin login
- `/admin/dashboard` — summary and metrics
- `/admin/events` — create, toggle, delete events
- `/admin/users` — search participant records
- `/admin/scan` — scan or paste QR token
- `/verify/<token>` — verify QR tokens and update status
- `/admin/export/<fmt>` — export data to `excel` or `csv`

## 🧩 Data Model Summary

### User
- `role`: `admin` or `peserta`
- `username` is unique
- `password_hash` stored with `werkzeug.security` using `scrypt`

### Event
- `status_pendaftaran` controls whether participants can register

### DonorForm
- stores personal metadata, blood type, rhesus, phone, address
- uses `DonorStatus` for workflow state
- has 1-to-1 relations with `Screening`, `Examination`, `QRToken`

### QRToken
- generated using UUID v4
- used to build verification URLs and QR images

## ✅ Current bug fixes included

- Fixed broken QR page after registration (`view_qr()` was passing `font=form` instead of `form=form`).
- Fixed missing CSRF hidden fields in `admin_events.html` for event toggle and delete buttons.
- Ensured the app uses the default old database `pmi_donor.db` with auto-upgrade of missing `rhesus` column on startup.

## ⚠️ Security and implementation issues found

### 1. CSRF protection is custom and brittle

- The app uses a custom `@app.before_request` token check.
- Most POST forms now include `_csrf_token`, but the code must be maintained carefully when adding new forms.
- If any POST form is missing the hidden token, it will break or become vulnerable.

### 2. No rate limiting or brute-force protection

- `login_peserta` and `login_admin` do not throttle repeated failed attempts.
- An attacker can try many passwords against both endpoints.

### 3. No HTTPS enforcement or security headers

- `SESSION_COOKIE_SECURE` is only enabled if env `SESSION_COOKIE_SECURE=true` and `FLASK_DEBUG` is false.
- There is no HSTS, no Content Security Policy, no frame-breaker headers.
- External JS/CSS dependencies are loaded from CDNs, which is a supply-chain risk.

### 4. Secret key fallback warning

- If `SECRET_KEY` is missing, the app generates a random key at startup.
- This breaks session persistence across restarts and weakens security.
- In production, `SECRET_KEY` must always be configured.

### 5. QR route exposure

- `/qr/generate/<token>` is publicly accessible without login.
- Anyone with a valid token can fetch the QR image and the embedded verification URL.
- This is acceptable if tokens are kept secret, but the route should still be treated as sensitive.

### 6. Weak password policy

- New participant passwords only require length >= 6.
- No complexity, no account lockout, no multi-factor.

### 7. Minor form / validation issues

- `peserta_form.html` uses `default="0"` on a number field instead of `value="0"`.
- `admin_scan` accepts manual token input but does not validate format before redirecting.
- `hamil` field is only enforced client-side for female participants; a crafted POST may submit an invalid or missing value.

### 8. Database storage and scaling

- Uses SQLite file storage, which is fine for prototype but not ideal for production concurrency.
- There is no database encryption or access control around the SQLite file.

## 🛡️ Recommended hardening actions

1. Use Flask-WTF or the built-in Flask session CSRF implementation instead of custom middleware.
2. Add login rate limiting with `Flask-Limiter`.
3. Enforce HTTPS and set secure HTTP headers with `Flask-Talisman`.
4. Keep `SECRET_KEY` in environment only; never use random fallback in production.
5. Protect sensitive routes with stronger role checks and logging.
6. Replace CDN dependency loading with locally hosted assets or locked subresource integrity.
7. Add stronger password policy and optional admin notifications.
8. Migrate to PostgreSQL/MySQL for production use.

## 📌 Notes for maintainers

- `app.py` contains the most important logic and should be reviewed before changing route behavior.
- `models.py` defines the schema; schema migrations are currently manual.
- `templates/peserta_form.html` is reused for both form entry and QR display; take care when editing.
- `admin_events.html` has inline forms for event actions and now includes CSRF tokens.

## 📌 Python dependencies

- Flask 3.0.2
- Flask-SQLAlchemy 3.1.1
- Flask-Login 0.6.3
- python-dotenv 1.0.0
- qrcode 7.4.2
- openpyxl 3.1.2
- Werkzug 3.0.1
- Pillow 10.2.0

## 🧠 Final summary

The project is a functioning donor management web app with a clean participant/admin split. It is still a prototype-level system with a few security gaps and a custom CSRF implementation that must be kept intact when the app evolves.

If you want, I can also produce a separate `SECURITY.md` with the same audit details and hardening checklist.

