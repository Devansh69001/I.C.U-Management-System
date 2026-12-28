# Limitations and open items (disclose honestly)

| Category | What |
|---|---|
| **Implemented and tested** | Patient record hub (search, identity display, duplicate flagging with human review, master profile, timeline); secure document intake (validation, private storage, local OCR, unverified suggestions, human confirmation, explicit append); shift handover with two-person receipt; alert-response tracker with demonstration targets; ICU command centre filter, sort and search; three role workspaces; explainable rule-based monitoring with alert lifecycle and audible notifications; audit trails |
| **Simulated / synthetic** | All monitoring readings are typed or simulated (no device feed). All `DEMO-*` patients, documents and equipment are fictional. |
| **Not implemented** | Multi-hospital tenancy (plan only, see `MULTI_HOSPITAL_ARCHITECTURE.md`); merging duplicate patient records; machine learning; EHR, lab or device integration; task lists; billing and subscriptions |

## Record hub and documents

- **OCR** uses the engine built into Windows 10/11. It was tested only on this machine, with typed synthetic English documents. Handwriting, poor scans, other languages and non-Windows servers are not supported or tested. When OCR is unavailable, the app falls back to manual entry.
- OCR output **contains errors**, e.g. "3.4" read as "34" and "11.2" as "112". All values are unverified until a clinician corrects and confirms them. Nothing is inferred from the text.
- Only the first 5 pages of a PDF are OCR'd, and only PDF, PNG, JPEG and TXT are accepted (no DOCX or DICOM). The maximum file size is 10 MB.
- Suggestions are simple keyword and line rules that miss content in unusual layouts, for example tables split by OCR.
- Duplicate detection only compares exact name + date of birth, or the same phone number. Spelling variants are not detected, and there is no merge tool.
- There is no per-patient access restriction: all clinical staff see all patients (unit-level access). There is no consent management.
- Documents are stored on the local disk (`private_media/`) without encryption at rest. A production deployment would need encrypted storage, backups and retention policies.

## Clinical and evidence limitations

- Monitoring thresholds and response targets are **demonstration values**. Nothing is clinically validated.
- There is no measured improvement in response time, outcomes or efficiency. The response tracker reports recorded activity, including demo activity.
- This is not a medical device and has no regulatory approval or compliance assessment (for example ABDM, DPDP Act or HIPAA). It is **not production-ready**.

## Technical limitations

- Runs on the Django development server only; production settings are untested.
- Polling every 5 s, not server push.
- Browser autoplay needs one click per page load. **Speaker output has not been physically verified.**
- The 13 legacy accounts without a staff profile have no access until an admin assigns a staff role.
- All work is **uncommitted** on branch `icu-monitoring-upgrade`.
