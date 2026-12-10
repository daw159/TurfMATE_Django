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

## Expenses & Inventory

Owners open **Expenses & Inventory** for the financial, inventory and maintenance summaries. Filter the **Overview** by facility and local date range. Staff open **Inventory** or **Maintenance** from their own sidebar. Their tabs show Inventory, Stock Transactions and Maintenance.

**Inventory** shows active items, low-stock items and total units. Owners also see unit costs and estimated stock value. Filter by facility, category, active status or stock status. Select **Low stock** to see active items at or below their reorder threshold, including items at zero. Search by item, category or facility. Use **Add Item** to create a zero-stock item, then **Adjust Stock** to record an opening balance. **Stock Transactions** shows movements and who recorded them.

Owners manage reference unit costs, record purchases with actual unit costs, and activate or deactivate items. Assigned staff can add items, update operational details, and record usage and stock adjustments without costs. Deactivation preserves balances and movement history. See the [inventory contract](docs/DATABASE.md#inventory-m07) for scope and locking rules.

Run `python manage.py test core.test_inventory` against MySQL for focused inventory checks.

## Maintenance

Open **Maintenance** and select **Schedule maintenance**. Choose the facility and turf, enter a description, and set the start and optional end in Asia/Karachi time. Owners can enter a maintenance cost. Assigned staff can schedule and update work at their assigned facilities. Use the record to start work, edit the schedule or mark the job complete with its end time. The dashboard includes maintenance history and filters for facility, turf, status, date range and search.

Planned and in-progress work blocks customer and manual bookings during its scheduled window. Leaving the end blank blocks time from the start onward until the record stops blocking. Scheduling and rescheduling reject pending or confirmed booking conflicts. See the [maintenance contract](docs/DATABASE.md#maintenance-m08).

Run `python manage.py test core.test_maintenance core.test_inventory core.test_booking` against MySQL for focused verification.

## Finance

On **Expenses**, select **Add Expense** and choose a facility, category, date and positive amount. Use the description to record a receipt or invoice reference. Filter and search expenses, then use **View** or **Edit** on a row.

On **Bookings**, the Owner **Received** column shows net receipts and current payment status. Select **Record Payment**, enter a positive amount and method, and use the optional reference for a receipt or transfer ID. Owner manual bookings also accept an optional advance. The booking and its advance save together. Customers can see the balance and payment status for their own bookings. Staff retain booking operations at assigned facilities and have no finance access.

The **Overview** distinguishes confirmed and completed booking value, gross receipts, net collections, current outstanding balances, and recorded expenses. Cash surplus is net collections less recorded expenses. Inventory value is a current estimate. Maintenance spending is the amount already recorded under the Maintenance expense category.

Run `python manage.py test core.test_finance` against MySQL for focused checks. See the [finance contract](docs/DATABASE.md#finance-m09) for date bases and transaction rules.

## Reports & Analytics

Owners open **Reports** for booking demand, financial performance, inventory and maintenance. Choose an owned facility and a reporting period. Booking and financial reports also accept a turf. A turf filter limits bookings and payments, while expenses cover the turf's whole facility. Use **Export & Custom Reports** to preview and download CSV or PDF with the same filters. Downloads include every matching row across the preview pages. The Financial Summary contains booking balances, payment transactions, and expense transactions. Its CSV lists these as separate tables after the summary.

Booking value uses the local scheduled start date. Collections use payment date and deduct refunds. Expenses use expense date. Current outstanding balances include payments and refunds from every date. Cash surplus is net collections less recorded facility expenses. Turf maintenance costs and current inventory values are separate figures.

Super Admins open **Reports** for platform activity by record creation date. Customers see their own booking status totals under **My Bookings**. Staff use their existing assignment-scoped dashboard. For focused MySQL verification, run `python manage.py test owner.test_reports`.

## Final integration smoke test

Use separate browser sessions for each role and a local MySQL test database with demo data. Check the following at desktop and phone widths.

1. As **Owner**, submit a facility. As **Super Admin**, approve it under **Facility approvals**. Return as Owner to add a turf and save and preview an overnight rate.
2. As **Customer**, open the turf and submit a future overnight request. Verify the quote, the pending status and the rejection of an overlapping request. Confirm the booking and record a payment as Owner.
3. As **Owner**, create a **Staff** account assigned to the facility. Sign in with the temporary password and change it. Complete the booking as Staff, then verify its completed status and payment summary in the customer's **My Bookings**. Try a booking at an unassigned facility and verify that the owner-only reports are inaccessible to Staff.
4. Record an inventory purchase as Owner and stock usage as Staff. Schedule maintenance, verify it blocks the customer's quote, then complete it. Record an expense as Owner and reconcile the financial report with the CSV and PDF downloads for the same facility and date range.
5. Use the keyboard to reach **Skip to content**, role navigation and scrollable tables. Check an empty filtered list, invalid form feedback, and a missing page. Set `DEBUG=False` to verify the production error pages.
