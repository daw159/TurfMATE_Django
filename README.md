# TurfMate V2

Server-rendered Django and MySQL for the TurfMate university project. See [PRD.md](PRD.md), [AGENTS.md](AGENTS.md) and the [database contract](docs/DATABASE.md). Run commands from TurfMATE_Django.

## Windows setup

Use Python 3.13 and MySQL 8 with InnoDB. Each developer uses a separate virtual environment and local database.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m pip check
```

For a new checkout, copy .env.example to .env. Keep any existing .env. Generate a local secret with Python's secrets.token_urlsafe(48). Set SECRET_KEY and DB_PASSWORD privately, DEBUG=True for local development, and retain the localhost hosts. The app reads .env with python-dotenv.

## MySQL setup

In administrator PowerShell start the existing server, then log in interactively as a MySQL account with database/user creation privileges.

```powershell
Start-Service MySQL80
& 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe' -u root -p
```

On a fresh installation run the following SQL, substituting a unique local password privately. If the database or account already exists, inspect it before making changes. The second grant permits Django to create and remove its isolated test database. Backslashes escape wildcard underscores in database-level grants.

```sql
CREATE DATABASE turfmate_django CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER 'turfmate_dev'@'127.0.0.1' IDENTIFIED BY '<local password>';
GRANT ALL ON `turfmate\_django`.* TO 'turfmate_dev'@'127.0.0.1';
GRANT ALL ON `test\_turfmate\_django`.* TO 'turfmate_dev'@'127.0.0.1';
```

Set DB_HOST=127.0.0.1, DB_PORT=3306, DB_NAME=turfmate_django and DB_USER=turfmate_dev in .env. Use a dedicated database separate from PHP. The homepage reuses the PHP stylesheet, hero, sports cards, photos and booking walkthrough. Management roles have protected workspaces. Customers sign in to the main website.

## Initialize and run

From the project directory, run these commands in PowerShell with the local database and test grants configured.

```powershell
.\.venv\Scripts\python manage.py check
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py seed_demo
.\.venv\Scripts\python manage.py seed_demo
.\.venv\Scripts\python manage.py makemigrations --check --dry-run
.\.venv\Scripts\python manage.py test
.\.venv\Scripts\python manage.py runserver
```

Open http://127.0.0.1:8000/. The seed creates customer, owner, staff and super_admin users at the demo.example domain, an approved Lahore facility with two turfs, a Saturday overnight booking, an advance, inventory, a purchase, maintenance and an expense. To enable demo passwords, set DEMO_PASSWORD privately in .env before the first seed. Without it, accounts have unusable passwords. Subsequent runs preserve passwords and existing record values. The application super_admin role does not grant Django technical admin access.

The full test suite requires MySQL and creates a separate test database. Access-denied error 1045 means the configured MySQL account, password or host grant needs attention. Check DB_PASSWORD locally without sharing its value.

## Accounts

Use the homepage links to register as a customer or owner, or sign in with an existing email. Profile editing covers name and phone. Password changes require the current password. Accounts flagged for a temporary password must change it before accessing their portal. Sessions expire after 30 minutes of inactivity.

Login accepts up to ten submissions per client IP in each five-minute window. The local development server uses Django's in-memory cache, so counters reset on restart and are per process. Use a shared cache and configure the trusted proxy/client IP boundary before running multiple workers. Test secure cookies over HTTPS outside local DEBUG mode.

## Facilities and turfs

Owners manage facilities and turfs from their navigation. Use the Archived tab to restore a record. Archiving a facility hides its turfs. Restoring the facility leaves individually archived turfs in the Archived tab. A turf keeps its original facility to preserve the links used by historical records.

New facilities and changes to facility name, owner or address require approval. Super Admins use Facility approvals to review, reject or suspend a facility. Customers and visitors can explore the approved, active catalog from the homepage.

## Pricing

Sign in as an owner and select **Pricing** in the workspace. Choose a turf from **Select Turf**. In **Set Pricing Schedule**, customize the suggested slots, set weekday and weekend prices, and mark which days count as weekends. Friday, Saturday, and Sunday are selected on a new draft. Remove any suggested slots you do not want to use. Saving adds the submitted slots as day-specific rules and preserves existing rules. Use **Individual Pricing Rules** below the schedule editor to edit, deactivate, or remove saved rates. Save changes before running a price preview.

For a smoke test with demo data, preview **Cricket One** from Saturday 23:30 to Sunday 00:30 in Asia/Karachi. The total is PKR 2,400.00 with the seeded schedule. Add an active Sunday rule for 01:00–03:00 to verify that the overlap is rejected and the saved schedule is preserved. Run `python manage.py test core.test_pricing owner.tests` in the project virtual environment against MySQL for focused verification. See [the pricing service contract](docs/DATABASE.md#pricing-service-m04).

## Bookings

Sign in as a customer and open an eligible turf from **Explore Turfs**. Use **Quick Booking** to select consecutive hourly slots, or **Custom Booking** to enter both dates and times for partial-hour or overnight requests. Enter a contact phone and select **Book Now**. **My Bookings** shows the pending request and its saved price.

Sign in as the turf's owner and open **Bookings**. Filter by turf, dates, or status. Open a pending booking to confirm or reject it. Use **Add Booking** for a walk-in, phone, or WhatsApp reservation. Manual bookings are saved as confirmed. Both paths accept future intervals of 30 minutes to 12 hours in Asia/Karachi.

For a smoke test, book a future slot, confirm it as the owner, and refresh the public availability grid to check that it is booked. Create a second request and reject it to release the slot. Run `python manage.py test core.test_booking customer.tests owner.test_booking` in the project virtual environment against MySQL for focused checks, including the concurrent reservation test.

## Staff

As an owner, open **Staff → Add Staff**, select at least one approved, active facility, and set a temporary password. Share it privately. Staff sign in through the usual sign-in page and change the temporary password before entering their workspace. Use **Edit** to change an employee’s contact details and selected facilities. **Disable access** revokes your grants, and **Enable access** restores your eligible saved grants. Shared accounts keep their contact details and any other owner’s grants.

For a smoke test, sign in as a new staff member, change the temporary password, and open **Bookings**. Create a manual reservation or resolve a pending request at an assigned facility. Disable access as the owner, then refresh the same staff session to verify the facility and its bookings are no longer available.

## Inventory

Select **Inventory** to see item totals and reorder alerts across all accessible facilities. Filter by facility, category, or stock status, or search by item, category, or facility name. Use **Add Item** to create a zero-stock item, then **Adjust Stock** to record an opening balance. **Stock History** shows movements and who recorded them. Active items at or below their reorder threshold count as low stock, including out-of-stock items.

Owners manage reference unit costs, record purchases with actual unit costs, and activate or deactivate items. Assigned staff can add items, update operational details, and record usage and stock adjustments without costs. Deactivation preserves balances and movement history. See the [inventory contract](docs/DATABASE.md#inventory-m07) for scope and locking rules.

Run `python manage.py test core.test_inventory` against MySQL for focused inventory checks.
