

# M01 database contract

PHP reference commit `88f6fc8e54f6d04fc9db7948686e784eb3a52df5`. This review compares committed SQL and application source. Reporting totals have not been reconciled against a running PHP database.

## PHP findings

- In database/schema.sql the booking time check requires end_time > start_time on one date. owner/manual-booking.php rejects overnight bookings. customer/booking_engine.php writes a group, member bookings and links; its conflict check also reads an optional customer_booking_requests table. customer/turf-availability.php reads those requests too. Neither the schema dump nor the three incremental SQL files define those group/request tables.
- owner/facilities.php and owner/turfs.php update deleted_at, missing from the dump. The facility approval migration adds an independent review state. The staff assignment migration uses CREATE TABLE IF NOT EXISTS with assigned_by, so applying it after the dump cannot add that column to the existing table. The final SQL migration drops operating_hours.
- includes/auth.php checks session role and account state. staff/_init.php scopes operational access to facility assignments. Retain those checks when the portals land. Django technical admin access is separate from the venue staff role.
- The owner manual writer locks the turf, quotes the booking and records advances. Staff booking actions update group/member states. A single interval removes status synchronization and segmented report totals. Keep a single turf lock for future availability writers and use decimal pricing across boundaries.

## Agreed policies

Fresh demo records; one booking per interval; contact snapshots for walk-ins; omit group, request and operating-hours tables. PKR with two decimal places. Timezone-aware datetimes, local display in Asia/Karachi. Pending bookings block indefinitely. Authorized owners and assigned staff resolve them in later modules. Reject maintenance overlapping pending or confirmed bookings. Preserve history, archive facilities/turfs, use email login, and require reapproval on name, ownership or address changes. Cancellation/refund eligibility and inventory-expense linking await later module decisions.

## Approved field contract

All entities use bigint auto-generated primary keys. FKs use PROTECT for history. Monetary values use Decimal(10,2). Question marks indicate optional fields. Choice values have database checks. Rules on totals across rows require transactions.

| Entity | Fields and constraints |
|---|---|
| User | Unique case-insensitive email, name(100), phone(30, optional), password hash, role customer/owner/staff/super_admin, must_change_password, Django active/staff/superuser flags, date_joined, last_login and standard permissions. |
| Facility | owner FK, name(150), description optional, address(255), city(100) and phone(30) optional, is_active, approval_status pending/approved/rejected/suspended, reviewer User FK?, reviewed_at?, review_reason optional, deleted_at?, created_at, updated_at. |
| Turf | facility FK, name(150), sport cricket/football/padel/other, hourly_price >= 0, capacity? > 0, status active/inactive/maintenance, deleted_at?, created_at, updated_at. |
| PricingRule | turf FK, name(100), weekday? (0 Monday through 6 Sunday, null any day), start_time, end_time, valid_from?, valid_to?, hourly_price >= 0, is_active. Require ordered validity dates. Time range crosses midnight when end < start; reject equal endpoints. Check applicable overlaps under turf lock in M04. |
| StaffAssignment | facility FK, staff User FK, assigned_by User FK, assigned_at, is_active. Unique facility/staff; reactivate existing pair. |
| Booking | turf FK, customer User FK?, created_by User FK, customer_name(150), customer_phone(30), start_at, end_at, total_amount >= 0, status pending/confirmed/rejected/completed/cancelled, source online/walk_in/phone/whatsapp, notes optional, created_at, updated_at. Require end > start, customer for online source. Index turf/status/start_at. |
| InventoryItem | facility FK, name(150), category(100) optional, quantity >= 0, unit(30), reorder_level >= 0, cost_per_unit? >= 0, is_active, created_at, updated_at. |
| InventoryTransaction | item FK, created_by User FK, kind purchase/usage/adjustment, signed nonzero integer quantity_change, nullable non-negative unit_cost Decimal(10,2) (actual unit cost required for purchases), notes optional, created_at. Positive purchases, negative usage. Lock item when posting. |
| MaintenanceRecord | turf FK, created_by User FK, description(255), cost >= 0, start_at, end_at?, status planned/in_progress/completed, created_at. An open end blocks indefinitely while active. Require end > start when present; a completed record requires end_at. |
| Payment | booking FK, recorded_by User FK, amount > 0, method cash/jazzcash/easypaisa/bank_transfer/other, kind received/refunded, paid_at, notes optional. Store positive amount and derive sign from kind. Serialize payments/refunds on booking. |
| Expense | facility FK, created_by User FK, category(100), description(255) optional, amount >= 0, expense_date, created_at. No automatic stock or maintenance expense. |

Future services share quote(turf, interval), availability(turf, interval) and create_booking(actor, turf, interval, contact, source). Save-time pricing and overlap checks run inside an atomic transaction after locking the turf. Intervals are half-open. Maintenance and booking writers use the same lock. Inventory and payment writers lock their own item or booking. No portal duplicates these operations.

## Pricing, identity and history

Weekdays and validity dates belong to the Asia/Karachi date on which a pricing window starts, including its hours after midnight. No matching rule uses the turf base price. M04 must reject ambiguous overlaps when editing schedules and when quoting inconsistent data. M05 stores the computed total_amount at booking creation. Future pricing changes never recalculate existing bookings.

Email uses an explicitly case-insensitive, accent-sensitive MySQL collation on the unique column. User manager and model saves trim and lowercase the address. Booking/maintenance conflicts, assignment authorization, payment balance limits, stock balance and facility reapproval on material edits need transactional services in their respective modules. Database checks enforce single-row invariants, including positive purchase quantities with a recorded purchase unit cost.

## Pricing service (M04)

- `core.services.pricing.quote(turf, start_at, end_at)` takes a saved turf and timezone-aware datetimes for a half-open interval. It returns a dictionary with `currency` (PKR), a Decimal `total`, and ordered `segments`. Each segment contains Asia/Karachi `start_at` and `end_at`, Decimal `hourly_price` and `amount`, and `rule_name` (None for the base rate). Invalid intervals and overlapping applicable active rules raise Django `ValidationError`. This service reads pricing and creates no booking.
- Prices are prorated by elapsed time. The final total uses two decimal places, rounding half up. Segment amounts are differences between rounded cumulative totals and sum to the quote total. Validity date endpoints are inclusive and apply to the local start date of the rate window.
- `replace_schedule(turf, rules, expected_revision=...)` accepts unsaved `PricingRule` instances. It locks the turf and validates the proposed active windows before replacing rows in one transaction. With `preserve_existing=True`, it validates against current rules and adds the new rows. The owner editor supplies the revision from `schedule_revision(rules)` to reject stale saves. Authorization belongs to the caller. The schedule stores one weekday per rule or a blank weekday for every day, and keeps overnight windows in one row.
- `weekly_rules(slots, weekend_days)` expands each slot to seven rules using the selected weekend days. The schema has no schedule provenance, so the weekly editor adds rules and saved rates are edited in the individual editor. Safe round-trip editing requires a nullable weekday/weekend source field on `PricingRule`. Existing rows would remain null and retain their manual status.
- M05 must acquire the same turf lock, reread the turf and call `quote` inside the booking transaction. Use the server-computed total for the booking price snapshot. Client previews never supply the saved price.

## Booking engine (M05)

- `core.services.booking.daily_slots(turf, day)` returns hourly availability in Asia/Karachi. `booking_quote(turf, start_at, end_at)` validates the interval, checks availability, and returns the M04 quote with `duration_minutes`. Both serve previews. Creation repeats the checks under lock.
- `create_booking(actor=..., turf=..., start_at=..., end_at=..., customer_phone=..., source=..., customer_name=..., notes=...)` locks and rereads the turf and facility before checking access, availability, and the actual price. Online requests use the signed-in customer's identity and are pending. Owners can record walk-in, phone, and WhatsApp contacts as confirmed bookings. All new requests use the PHP duration range of 30 minutes to 12 hours. Both paths accept overnight intervals stored as a single booking.
- `change_status(actor=..., booking=..., status=...)` locks the turf first, checks facility ownership, and rereads the booking before applying an allowed owner transition. Confirmation rechecks conflicts. Price and contact snapshots remain historical.
- Pending and confirmed bookings and planned or in-progress maintenance block overlapping intervals. Open-ended active maintenance blocks indefinitely. M08 writers must acquire the turf lock before checking for booking conflicts and saving a maintenance window.

## Staff access (M06)

Owners provision staff with a hashed temporary password and assign approved, active facilities. Edits disable deselected assignments and reactivate existing facility/staff pairs. Access controls change only the current owner’s grants. Staff with a shared account retain their other grants and shared identity. Revoking access preserves the account and booking history.

Staff operations require an active account, a changed temporary password, an active grant issued by the facility’s current owner, and an approved, active, unarchived facility with an active owner. Staff detail, availability, and quote routes check grants on each request. The public browse lists show the same venue cards to every visitor. Grant changes and staff booking writes lock the staff account first. Booking writes then use the M05 turf lock and recheck access before writing.

Assigned staff can preview prices, create confirmed manual reservations, and apply the M05 status transitions. The staff portal shows operational counts and booking details. Historical booking totals, owner reports, and payments stay in their respective authorized portals.

## Inventory (M07)

Inventory uses the existing item and transaction schema. New items start at zero. Stock changes record a signed delta, responsible user, and optional notes. The shared inventory service locks the item, rechecks facility access, then writes the balance and movement in one transaction. Staff mutations first lock the staff account as in M06. Stock movements require an active item and a nonnegative resulting balance. Reference item costs and recorded purchase costs are independent.

Owners have access at their own unarchived facilities. Staff use the M06 assignment and facility checks for all reads and writes. The PHP staff stock-in operation maps to a positive adjustment because the Django purchase contract requires an actual unit cost. Owners can record purchases with that cost. Staff cannot see or edit costs, record purchases, or toggle activation. Stock entries create no expenses.

Items keep their original facility so movement history retains its facility and access scope. Owners can deactivate and reactivate items. Deactivation preserves item balances and movement history. Dashboard counts reflect facility, category, and search filters. The stock-status filter narrows the rows and the low-stock count includes active items at zero.

The M08 Inventory tab also filters rows by active status. Totals use active items. Estimated stock value sums quantity times known reference unit cost and is visible to owners. Stock Transactions reuses M07 movement history. The Owner Overview uses the same inventory aggregates and the maintenance dashboard counts.

## Maintenance (M08)

- The existing description identifies each job. Records use the existing turf and creator references, Asia/Karachi date and time inputs, optional end, and owner-only cost. The facility selection must match the turf. Owners manage records at their own unarchived facilities. Staff require a current M06 assignment and eligible facility. Staff writes keep the saved cost and default new costs to zero. Maintenance creates no expenses.
- New records are planned. Planned work can start or complete directly. In-progress work can complete. Completion requires an end after the start. The dashboard retains completed records, and date filters match windows overlapping the selected local dates.
- The shared maintenance service locks the staff account before taking turf locks. Booking and maintenance writers use the same turf lock. Moving a record locks the original and target turfs in primary-key order and checks access to both. The service rechecks the record before updating it.
- Creating or editing a block rejects overlaps with pending and confirmed bookings. Existing booking status and history are preserved. Planned and in-progress maintenance block the half-open interval `[start_at, end_at)`. With no end, the block extends indefinitely. Completing the record releases the block. Availability, customer quotes and requests, and owner and staff manual bookings all use M05's shared availability check.

## Finance (M09)

- The Owner Overview follows the PHP financial report's date bases in Asia/Karachi. Booking revenue sums confirmed and completed booking prices by scheduled start date. Gross receipts and refunds use payment date, and net collections subtract refunds from receipts. Recorded expenses use expense date. Cash surplus or deficit is net collections less recorded expenses. Each booking price enters booking revenue once.
- Overview outstanding balances use confirmed and completed bookings scheduled in the selected period and include payments and refunds from any date. A booking's outstanding amount is its price less its net received amount, floored at zero. Cancelled and rejected bookings have no payable balance and retain their cash history. Cancellation creates no refund entry. Existing refunds reduce net receipts. Refund entry eligibility still needs a decision.
- The owner-specific finance service checks facility ownership and locks the turf and booking before recording a payment. Positive Decimal amounts cannot exceed the outstanding balance. A manual advance and its booking save in one transaction. Financial entries record the authenticated owner and preserve the booking price. Customers can read their own payment summary. Staff receive no finance data, including on assigned bookings.
- Valid payment, advance and expense forms use signed request tokens. The existing Django database session store holds a receipt keyed to the form until expiry. The receipt and finance write commit together so parallel or repeated submissions from the same form record a single transaction. Django's standard expired-session cleanup removes expired receipts.
- New or edited expense amounts must be positive. The original database constraint continues to permit existing zero amounts. The description and payment notes support references. Expense records and their creator attribution remain available, including expenses of archived facilities in the Expenses tab. The Owner Overview follows PHP and uses unarchived facilities. Expense removal is pending agreement on how to preserve the record.
- Only explicit expense entries affect expense totals. Maintenance category expenses are a subset of those entries. Inventory stock value is a current snapshot. Stock movements and maintenance record costs do not generate expense entries.
