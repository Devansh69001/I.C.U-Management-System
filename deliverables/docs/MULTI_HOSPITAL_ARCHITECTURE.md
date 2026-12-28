# Multi-hospital (SaaS) readiness: status and plan

**Status: planned only. Multi-hospital separation is NOT implemented or verified.** CarePulse currently runs as a single-hospital deployment, and every authenticated staff member sees all of that hospital's patients. Do not claim tenant isolation.

## What exists today

- There is no hospital or facility entity in the schema. Patients, staff, documents, alerts and handovers are global.
- Access control is role-based (admin, doctor, nurse) and enforced on the server for every view and API (`accounts/permissions.py`). That is the hook where facility scoping would be added.
- `records.MedicalDocument.source_facility` records the *issuing* hospital of a document as text. It describes provenance and is not a tenant boundary.

## Smallest safe path (additive, in order)

1. **Add a `Facility` model** (`name`, `code`, `is_active`, subscription fields later), and **`StaffMembership(user, facility, role)`**, so one user can work at several facilities with a role per facility. Keep `Staff.role` as the default during transition.
2. **Add a nullable `facility` FK** to the patient-owned roots: `Patient`, `Staff`, `Equipment`, `records.Handover` and `records.AuditEntry`. Child records (readings, alerts, alert events, documents, admissions, prescriptions, plans) inherit the facility through `patient`, which avoids a duplicated column that could disagree with it.
3. **Data migration:** create one facility for the existing hospital and assign all existing rows to it. Then make the FK non-nullable. This is reversible and leaves existing rows unchanged.
4. **Server-side scoping:** a middleware stores `request.facility`, taken from the user's membership and chosen at login (never from a URL parameter).
   - Every queryset goes through a scoped manager (`Patient.objects.for_facility(request.facility)`).
   - Object lookups use `get_object_or_404(Model.objects.for_facility(...), pk=...)`, so a URL id from another facility returns **404**.
   - DRF viewsets override `get_queryset()` the same way.
5. **Files:** store documents under `private_media/<facility_code>/…`, and check the facility in `document_file` before streaming.
6. **Tests to add before claiming isolation:**
   - for every view and API, a user of facility A requesting facility B's patient, document, alert or handover gets 404 or 403;
   - search never returns another facility's patients;
   - aggregate dashboards count only the user's facility;
   - the audit log shows only the user's facility.
7. **Later, not now:** subscription plans, billing and payment gateway, per-tenant configuration (thresholds, bed capacity), separate databases or schemas for large customers, and tenant onboarding and offboarding with data export.

## Risks to manage

- Global uniqueness constraints (e.g. `Patient.patient_id`, `Staff.employee_id`) would need to become unique *per facility*.
- Cross-facility referrals need an explicit, audited sharing model. Records must never be visible across facilities by default.
- Every new query must remember the facility scope. A lint or test sweep (step 6) is the safety net.
