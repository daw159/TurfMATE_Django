<div align="center">
  <img src="static/images/turf-hero.png" alt="TurfMate sports grounds" width="100%" />
  <h1>🏟️ TurfMate V2</h1>
  <p><strong>Online Turf Booking &amp; Sports Facility Management System</strong></p>
  <p><em>Your Game. Your Time. Your Turf.</em></p>
  <p>
    <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&amp;logoColor=white" />
    <img alt="Django 5.2" src="https://img.shields.io/badge/Django-5.2-092E20?logo=django" />
    <img alt="MySQL 8" src="https://img.shields.io/badge/MySQL-8.0-4479A1?logo=mysql&amp;logoColor=white" />
    <img alt="CSV and PDF reports" src="https://img.shields.io/badge/Exports-CSV%20%7C%20PDF-198754" />
    <img alt="Academic project" src="https://img.shields.io/badge/Project-Academic-52637A" />
  </p>
  <p>
    <a href="#overview">Overview</a> · <a href="#features-by-role">Features</a> ·
    <a href="#end-to-end-demo-walkthrough">Demo</a> · <a href="#system-architecture">Architecture</a> ·
    <a href="#installation-and-setup">Setup</a> · <a href="#testing-and-verification">Testing</a>
  </p>
</div>

---

## Overview

TurfMate helps players find and book sports turfs and gives facility teams one place to manage reservations, staff, stock, maintenance and financial records. V2 migrates the original university Web Technologies project from PHP to Django and MySQL. It retains the four-role operating model and expands the booking, pricing, reporting and verification workflows. [Original TurfMate V1 repository](https://github.com/daw159/TurfMate-)

> [!NOTE]
> TurfMate is an academic project. Payment records represent money handled outside the application. Cash, JazzCash, Easypaisa and bank transfer are recording methods. TurfMate has no live payment gateway.

## TurfMate V1 vs V2

| Area | V1 · PHP | V2 · Django |
| --- | --- | --- |
| Architecture | PHP pages and MySQL with shared PHP includes | Modular, server-rendered Django MVT, shared Python services and ORM migrations |
| Operations | Role portals for bookings, facilities, inventory and other daily operations | Shared pricing and reservation rules, coordinated maintenance blocks and transactional stock updates |
| UI and UX | PHP landing, booking and workspace pages | Redesigned public homepage, personalized customer portal and Explore Turfs, plus role-specific profiles and operational dashboards |
| Security | PHP session-based role access | Django authentication and CSRF, role guards, owner and assignment scoping, and database constraints |
| Reporting | PHP reporting pages | Django dashboards and filtered reports with seven CSV and PDF export types for owners |
| Verification | Historical manual checks and HTTP testing | Django test suite backed by MySQL and browser checks across four roles |

## Problem and solution

| Problem | How TurfMate helps |
| --- | --- |
| Players have to call or message multiple venues to compare options | Explore Turfs brings listings searchable by turf, facility or location, with a sport filter, rates and availability into one browsing flow. |
| Booking calendars, repairs and rate changes can conflict | Shared booking and pricing services quote by slot, check reservations and maintenance windows, and apply the same rules to online and manual bookings. |
| Owners rely on separate records for staff, stock and finances | The owner workspace combines facility operations with payment and expense records, filtered reports and statement downloads. |
| Staff need access to their venues and tasks | Facility assignments scope operational work, while facility approvals and platform reporting stay with Super Admin. |

## Features by role

| Role | What the portal provides |
| --- | --- |
| **Customer** | Personalized home with booking counts and upcoming reservations, Explore Turfs, facility and turf details, slot availability and price quotes, online requests, booking history and profile. |
| **Owner** | Workspace dashboard, facilities and turfs, pricing schedules, staff accounts and assignments, booking desk, inventory, maintenance, payments and expenses, reporting and exports. |
| **Staff** | Assigned facilities, operational dashboard, manual reservations and booking status actions, stock usage and adjustments, maintenance schedules and status updates. |
| **Super Admin** | Facility submissions and review actions, platform dashboard, aggregate activity and registration reports, and profile. |

## Role permission matrix

| Action or data | Customer | Owner | Staff | Super Admin |
| --- | --- | --- | --- | --- |
| Sign up through public registration | Customer account | Owner account | Provisioned by owner | Provisioned outside public registration |
| Browse public turf and facility listings | Yes | Yes | Yes | Yes |
| Submit online booking requests | Yes | — | — | — |
| Read individual reservations | Own bookings | Owned facilities | Eligible assigned facilities | — |
| Create manual bookings and manage allowed status transitions | — | Owned facilities | Eligible assigned facilities | — |
| Manage facilities, turfs, pricing and staff assignments | — | Owned facilities | Read assigned operational context | Review submitted facilities |
| Maintain inventory and maintenance records | — | Owned facilities, including cost fields | Eligible assigned facilities, operational fields | — |
| Record booking payments and manage expenses | — | Owned facilities | — | — |
| View owner reports and export CSV/PDF | — | Owned facilities | — | — |
| Approve, reject or suspend facilities and view platform aggregates | — | — | — | Yes |
| Manage own profile and log out | Yes | Yes | Yes | Yes |

## Module completion

| Module | Implemented scope |
| --- | --- |
| **M01 · Foundation** | Django project, MySQL configuration, initial migrations, shared assets and demo seed. |
| **M02 · Accounts and access** | Email-based login, Customer and Owner registration, four role routes, profiles, password changes and logout. |
| **Super Admin account management** | Searchable Owner Management and User Management pages, facility counts and account activation controls. Super Admins appear as protected rows. Deactivating an owner pauses public booking and staff access at their facilities while preserving approvals, assignments and history. |
| **M03 · Facilities and turfs** | Owner catalog and archive controls, Super Admin review and eligible public listings. |
| **M04 · Pricing** | Base rates and day/time overrides, schedule validation and shared slot quotes. |
| **M05 · Booking** | Online requests, manual reservations, availability, status transitions and history. |
| **M06 · Staff management** | Owner provisioning, temporary password changes and facility assignments. |
| **M07 · Inventory** | Item balances, reorder levels, stock movements and role-scoped operations. |
| **M08 · Maintenance** | Turf maintenance schedules and status, reservation conflict checks and owner cost fields. |
| **M09 · Finance** | Payment recording, manual advances, expense records and balances. |
| **M10 · Reporting** | Role dashboards, owner report sections, CSV/PDF statements and platform reporting. |
| **M11 · UI integration** | Public and customer redesigns, role profiles, workspace consistency, responsive pages and regression checks. |

## System workflows

- **Facility approval** — An Owner creates a facility and its turfs. A Super Admin reviews the submission. Catalog and booking eligibility depend on approval, activity and archive state. Changes to key facility identity fields can trigger another review.
- **Dynamic pricing** — Owners maintain a base hourly rate and optional day/time overrides. The pricing service splits an interval at rate boundaries, handles overnight schedules and calculates PKR amounts with decimal arithmetic. A quote is recalculated when the booking is saved, and the resulting booking amount is stored.
- **Booking lifecycle** — Customer requests begin **Pending**. Owner or assigned Staff may confirm or reject them. Manual reservations begin **Confirmed**. Confirmed reservations may be completed or cancelled. The shared service validates slots and checks conflicts under a turf lock, including across midnight.
- **Inventory** — Owners manage items and purchases. Authorized Staff can record operational movements such as usage and adjustments. The inventory service updates the balance and movement history together and prevents negative stock.
- **Maintenance** — Owner or assigned Staff schedules a turf maintenance window. Scheduled and in-progress windows participate in availability checks. Owners control cost fields. A maintenance cost or stock purchase does not automatically create an expense.
- **Financial operations** — Owners record received payments and expenses. A manual booking can include an advance saved in the same transaction. Reports distinguish confirmed booking value, received payments, recorded refunds, outstanding balances and cash surplus after recorded expenses. Cancellation leaves refund handling separate.
- **Reporting** — Owner filters apply within owned facilities and relevant date ranges. Seven report types support both CSV and statement-style PDF exports: Financial Summary, Booking Reservations, Payments and Refunds, Expense History, Inventory Snapshot, Stock Transactions and Maintenance History. Financial Summary includes booking-level and payment detail along with expense and collection totals. Booking value follows the scheduled start date, payment totals follow transaction dates, and expenses follow their expense dates.

## End-to-end demo walkthrough

After running the [demo seed](#seed-and-run), sign in as each role in turn. Use separate browser profiles if you want parallel sessions.

1. **Owner** · Sign in as `owner@demo.example`. Create a facility and a turf, set a rate, and open **Staff** to assign the demo Staff member to the new facility.
2. **Super Admin** · Sign in as `super_admin@demo.example`. Open **Facilities**, review and approve the new submission, then check platform reporting.
3. **Customer** · Sign in as `customer@demo.example`. Open **Explore Turfs**, locate the approved turf, choose a future slot, review the quote and submit a request. Check its pending status in **My Bookings**.
4. **Staff** · Sign in as `staff@demo.example`. Find the request in the assigned facility and confirm it. Try a manual reservation in a separate slot and schedule a non-conflicting maintenance window.
5. **Owner** · Reopen the reservation and record a payment. Log an expense in **Expenses & Inventory**. Filter **Reports** to the same facility and an appropriate date range, then preview and download the Financial Summary as CSV and PDF.
6. **Customer** · Return to the personalized homepage and verify that the confirmed reservation appears under upcoming reservations when its slot is still in the future. Sign out to return to the public homepage.

The seed includes an approved Lahore venue and example pricing, booking, inventory, maintenance and financial data. Its sample overnight booking begins on **12 December 2026** in local time. Use a fresh future slot for the walkthrough and select report dates that include the records you want to see.

## Screenshots and demo video

| Showcase | What to capture |
| --- | --- |
| **Public homepage** | Sports hero, categories, booking process and footer |
| **Customer homepage and Explore Turfs** | Personalized stats and reservations, filters, result counts and turf cards |
| **Role workspaces and profiles** | Owner operations, Staff dashboard, Super Admin approvals and role-specific profiles |
| **Reports and exports** | Owner KPI overview, filtered Financial Summary and a redacted PDF statement |

<!-- Add reviewed screenshots to version control before enabling these links.
![Public homepage](docs/screenshots/public-home.png)
![Customer homepage](docs/screenshots/customer-home.png)
![Explore Turfs](docs/screenshots/explore-turfs.png)
![Role workspace and profile](docs/screenshots/role-workspace.png)
![Reports and exports](docs/screenshots/owner-reports.png)
Add the demo video link after a recording is published.
-->

## Technology stack

| Layer | Technology |
| --- | --- |
| Runtime and web | Python 3.13 (verified locally), Django 5.2.20 |
| Database | MySQL 8 with InnoDB, Django ORM and mysqlclient 2.3.2 |
| Interface | Django templates, HTML, CSS and vanilla JavaScript |
| Reporting | Python CSV support, ReportLab 4.4.10 for PDFs, and Pillow among the pinned dependencies |
| Configuration and time | python-dotenv, tzdata, Asia/Karachi local dates and times, PKR monetary values |
| Tests | Django test runner against MySQL |

Exact versions are pinned in [requirements.txt](requirements.txt).

## System architecture

TurfMate V2 is a modular, server-rendered **Django Model–View–Template (MVT)** application. Configuration and URL routing live in `config`. `accounts` owns identity and session behavior. `customer`, `owner`, `staff` and `super_admin` organize the role-specific HTTP entry points. Views handle requests and prepare responses, forms validate input, and permission helpers and scoped queries enforce access. Models represent persistent data and constraints. Shared services in `core/services/` centralize rules such as pricing, booking conflicts and stock movements so different portals enforce the same behavior. Common templates and frontend assets keep navigation and components consistent while allowing each role its own workspace.

```mermaid
flowchart TD
    Browser["Browser · HTML, CSS and JavaScript"] --> Router["Django middleware and URL routing"]
    Router --> Views["Public, account and role-specific views"]
    Views --> Forms["Forms · input validation"]
    Views --> Access["Role guards and scoped querysets"]
    Views --> Services["Shared core services · pricing, booking, staff, inventory, maintenance, finance and reporting"]
    Views --> ORM["Django ORM · accounts and core models"]
    Forms --> ORM
    Services --> ORM
    ORM --> DB[("MySQL · InnoDB")]
    Views --> Templates["Server-rendered templates and shared components"]
    Views --> Downloads["Owner CSV and ReportLab PDF responses"]
    Templates --> Browser
    Downloads --> Browser
```

At revision `3c17d54`, the repository contained **197 tracked files**, **86 reachable commits**, **six project apps**, **11 domain models** and **14 Python test modules**. The full suite discovered **124 tests**. File and commit counts describe that revision.

## Project folder structure

<details>
<summary>Expand the repository tree</summary>

```text
TurfMATE_Django/
├── config/                  # Settings, root URLs, WSGI and ASGI
├── accounts/                # User model, authentication, profiles, inactivity middleware
├── core/
│   ├── models/              # Catalog, booking, inventory, maintenance and finance models
│   ├── services/            # Shared domain rules and report queries
│   ├── permissions.py       # Reusable access checks
│   ├── management/commands/
│   │   └── seed_demo.py    # Repeatable local demonstration data
│   └── migrations/         # Domain schema baseline
├── customer/                # Discovery, availability, quotes and reservations
├── owner/                   # Catalog, team, operations, finance and CSV/PDF reporting
├── staff/                   # Assigned-facility booking and operations workspace
├── super_admin/             # Facility review and platform reports
├── templates/               # Public, account and role pages; shared components
├── static/                  # Stylesheets, images and JavaScript
├── docs/DATABASE.md         # Schema and database behavior
├── .env.example            # Environment variable template
├── requirements.txt        # Pinned Python dependencies
└── manage.py               # Django command entry point
```

Account migrations live in `accounts/migrations/`. Tests are colocated with the applications they exercise.

</details>

## Database design

`accounts.User` is the custom email-based user model. Facilities own turfs, inventory items and expenses. Booking, pricing and maintenance records relate to turfs, while payments relate to bookings and stock movements relate to inventory items. `StaffAssignment` links a Staff account to a facility. The diagram shows the domain foreign keys, including optional facility reviewers and optional customer accounts for manual bookings. [Database contract](docs/DATABASE.md)

```mermaid
erDiagram
    USER ||--o{ FACILITY : owns
    USER |o--o{ FACILITY : reviews
    FACILITY ||--o{ TURF : contains
    TURF ||--o{ PRICING_RULE : has
    FACILITY ||--o{ STAFF_ASSIGNMENT : scopes
    USER ||--o{ STAFF_ASSIGNMENT : receives
    USER ||--o{ STAFF_ASSIGNMENT : assigns
    TURF ||--o{ BOOKING : reserved_for
    USER |o--o{ BOOKING : customer_for
    USER ||--o{ BOOKING : creates
    BOOKING ||--o{ PAYMENT : has
    USER ||--o{ PAYMENT : records
    FACILITY ||--o{ EXPENSE : incurs
    USER ||--o{ EXPENSE : enters
    FACILITY ||--o{ INVENTORY_ITEM : stocks
    INVENTORY_ITEM ||--o{ INVENTORY_TRANSACTION : tracks
    USER ||--o{ INVENTORY_TRANSACTION : logs
    TURF ||--o{ MAINTENANCE_RECORD : scheduled_for
    USER ||--o{ MAINTENANCE_RECORD : schedules
```

## Installation and setup

Use Git, Python 3.13 and a local MySQL 8 server. Run the commands from the repository root.

```bash
git clone https://github.com/daw159/TurfMATE_Django.git
cd TurfMATE_Django
```

### Windows · PowerShell

Install and start MySQL Server and make its client available on `PATH`. Use the Windows Python launcher to create the environment.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
mysql -u root -p
```

If local policy blocks script activation, use `.\.venv\Scripts\python.exe` in place of `python` for the Python commands.

### Ubuntu · Bash

Install MySQL and the build tools used by mysqlclient. Have Python 3.13, its `venv` support and matching development headers installed for your Ubuntu release.

```bash
sudo apt update
sudo apt install mysql-server build-essential pkg-config default-libmysqlclient-dev
sudo systemctl start mysql
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
sudo mysql
```

### MySQL and environment

In the MySQL administrative shell, create a dedicated local database and account. Replace the SQL password placeholder before running it, then use the same value in `.env`. The second grant is for the disposable database Django creates and drops during testing.

```sql
CREATE DATABASE turfmate_django CHARACTER SET utf8mb4;
CREATE USER 'turfmate_dev'@'127.0.0.1' IDENTIFIED BY '<choose-a-local-password>';
GRANT ALL PRIVILEGES ON `turfmate\_django`.* TO 'turfmate_dev'@'127.0.0.1';
GRANT ALL PRIVILEGES ON `test\_turfmate\_django`.* TO 'turfmate_dev'@'127.0.0.1';
```

| Variable | Local setting |
| --- | --- |
| `SECRET_KEY` | Required. Generate and store a unique value locally. |
| `DEBUG` | Set `True` for this local HTTP walkthrough. |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` |
| `DB_NAME`, `DB_USER` | `turfmate_django`, `turfmate_dev` for the example grants above |
| `DB_PASSWORD` | The local MySQL account password you chose |
| `DB_HOST`, `DB_PORT` | `127.0.0.1`, `3306` for the example local server |
| `DEMO_PASSWORD` | Set a local password before the first seed if you want to sign in with the demo accounts. |

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

> [!IMPORTANT]
> Copy `.env.example` only during initial setup. Keep `.env`, generated keys, local passwords and database dumps out of Git.

### Seed and run

```bash
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Open `http://127.0.0.1:8000/`. `seed_demo` runs inside a transaction, creates the four demo users and sample facility data, and preserves values on existing records. New demo accounts receive unusable passwords if `DEMO_PASSWORD` is unset. Set it before the first run on a fresh development database, or use Django's `changepassword` command for an existing demo account.

## Security and data privacy

- Django hashes passwords and manages sessions. Login uses email, includes throttling, and supports an inactivity timeout. All four portals use CSRF-protected POST logout and return to the public homepage.
- Views enforce role permissions and scope object queries by ownership, active staff assignment or booking customer. Form choices and report exports follow the same access boundaries. Archived records preserve operational history.
- Forms validate input and services enforce business rules before writes. Atomic transactions, row locks and MySQL constraints protect booking conflicts, inventory changes and linked booking advances. Monetary values use decimal arithmetic.
- Keep local secrets and database dumps private. Use disposable demo data for walkthroughs and redact personal or financial details from any screenshots or exported examples you share.

## Testing and verification

**Verified on Python 3.13.0 and MySQL 8.0.43** — the full suite passed **124 tests**. Django system checks reported zero issues and the migration consistency check found no changes.

```bash
python manage.py test --noinput
python manage.py check
python manage.py makemigrations --check --dry-run
git diff --check
```

The suite exercises role restrictions, catalog visibility, pricing boundaries, reservations and conflicts, stock and maintenance, finance calculations, report filtering and exports, and all-role logout. M11 browser checks used Microsoft Edge to exercise all four role workflows, including all seven owner report types in both CSV and PDF. Responsive checks covered the public homepage, customer homepage and Explore Turfs at 320, 390, 768 and 1440 pixels, plus role navigation and the Owner Current/Archived tabs.

## Git collaboration

Use a focused feature branch from an updated base, keep commits scoped by concern, and open a pull request with the change summary and verification results. Include browser evidence for UI changes and note any schema or environment impact. Review the diff and test on MySQL before merging. Share schema changes through Django migrations and keep each teammate's database and environment local.

## Known limitations and future roadmap

| Current limitation | Possible next step |
| --- | --- |
| Payments are recorded manually. No live gateway or automated refunds are available. | Add a gateway integration and a reconciliation and refund workflow. |
| Booking status is visible in the portal. Automated reminders are unavailable. | Add email or messaging notifications and reminders. |
| The demo seed creates Django sample records. Existing PHP records require a separate migration. | Design a V1 importer with validation and reconciliation. |
| PDF layout uses the current statement fonts and formatting. | Expand language and right-to-left text support. |
| The repository documents local academic use. | Develop CI, deployment, monitoring and backup procedures as separate work. |

## Academic project and contributors

**Course context** · University Web Technologies. V1 established the PHP application; V2 continues the same academic project with Django and MySQL.

| Contributor | Verified Git attribution |
| --- | --- |
| Muhammad Dawood | Muhammad Dawood, `daw159` |
| Anus Toqeer | Anus Toqeer, `anus-toqeer` |

Contributor attribution comes from the V2 repository history. [TurfMate V2 repository](https://github.com/daw159/TurfMATE_Django)

---

<div align="center"><strong>TurfMate · Your Game. Your Time. Your Turf.</strong></div>
