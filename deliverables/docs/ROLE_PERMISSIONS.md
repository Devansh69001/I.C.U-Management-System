# Roles and permissions (enforced on the server)

The effective role comes from `staff.Staff.role`. A Django superuser without a Staff profile is treated as an
**Administrator**. Every other account without a Staff profile (13 such accounts exist in the live database)
signs in to an **Access restricted** page and can only view its profile and settings. Its API calls get HTTP 403.

Implementation:
- `accounts/permissions.py`: `role_required`, `any_role`, `RoleApiPermission`.
- Every view is decorated. Menus and buttons are hidden as a convenience only.
- `monitoring/tests/test_pages.py` checks every page against every role.

| Function | Admin | Doctor | Nurse |
|---|:-:|:-:|:-:|
| Role dashboard (home) | Operations overview | Doctor dashboard | Nurse dashboard |
| ICU monitor board, patient monitor pages, trends | ✔ | ✔ | ✔ |
| Record observations | ✖ | ✔ | ✔ |
| Acknowledge / resolve alerts | ✖ | ✔ | ✔ |
| Alert history page | ✔ | ✔ | ✔ |
| Alert **audit log** (all events, filters) | ✔ | ✖ | ✖ |
| Patient list / detail | ✔ | ✔ | ✔ |
| Register / edit / admit patient | ✔ | ✖ | ✔ |
| Discharge patient (closes open alerts with an audit note) | ✔ | ✔ | ✔ |
| Delete patient | ✔ | ✖ | ✖ |
| Staff directory | ✔ | ✔ | ✔ |
| Create / edit staff, approve self-registered accounts | ✔ | ✖ | ✖ |
| Prescriptions & treatment plans: view | ✔ | ✔ | ✔ |
| Prescriptions & treatment plans: create | ✖ | ✔ | ✖ |
| Prescriptions & treatment plans: edit | ✖ | own records only | ✖ |
| Admission records: create | ✖ | ✖ | ✔ |
| Admission records: edit | ✔ | ✖ | ✔ |
| Nursing notes (treatment history): create | ✖ | ✖ | ✔ |
| Equipment: view | ✔ | ✔ | ✔ |
| Equipment: create / edit | ✔ | ✖ | ✖ |
| Reports, monitor simulator page | ✔ | ✔ | ✔ |
| Simulator "generate reading" (writes data) | ✖ | ✔ | ✔ |
| REST API `/api/…`: read | ✔ | ✔ | ✔ |
| REST API `/api/…`: write | ✔ | ✖ | ✖ |

**Account safety**
- Self-registration only offers Doctor or Nurse, enforces Django's password validators, and creates the account **inactive**. An administrator approves it on the Staff page.
- No user can change their own role.
- The login form rejects a selected role that does not match the staff profile.

*Exception: a Django **superuser** (system account) may also record observations and acknowledge or resolve alerts. Demo and staff administrators (`role = admin`) may not.*

## CarePulse record hub (added in iteration 3)

| Function | Admin | Doctor | Nurse |
|---|:-:|:-:|:-:|
| Patient search, master profile, timeline, documents list, open original file | ✔ | ✔ | ✔ |
| Upload a document | ✔ | ✔ | ✔ |
| Confirm the clinical content of a document | ✖ | ✔ | ✔ |
| Reject a document (with reason) | ✔ | ✔ | ✔ |
| Flag a possible duplicate patient | ✔ | ✔ | ✔ |
| Review duplicate flags (records are never merged) | ✔ | ✖ | ✖ |
| Record access audit | ✔ | ✖ | ✖ |
| Prepare or receive a shift handover (receiver ≠ preparer) | ✖ | ✔ | ✔ |
| View handovers, alert response tracker | ✔ | ✔ | ✔ |
