# Deliverables: ICU monitoring prototype and Pitch Pulse deck

| What | Where |
|---|---|
| Completed official 5-slide deck (editable) | `presentation/ICU_Monitoring_Pitch_Pulse.pptx` |
| PDF export (5 pages, via PowerPoint) | `presentation/ICU_Monitoring_Pitch_Pulse.pdf` |
| Seven-minute speaker script (also in slide notes) | `presentation/SPEAKER_SCRIPT.md` |
| Five jury questions and answers | `presentation/JURY_QA.md` |
| Deck generator (re-run with `--team`) | `presentation/build_deck.py` |
| Rendered slide previews | `presentation/render/` |
| Genuine application screenshots | `verification/screenshots/` |
| Test + check output | `verification/django_checks_and_tests.txt`, `verification/e2e_results.json` |
| Verification report (passed / failed / not tested) | `docs/VERIFICATION_REPORT.md` |
| Windows setup and launch | `docs/SETUP_WINDOWS.md` |
| Demonstration runbook + manual audio checklist | `docs/DEMO_RUNBOOK.md` |
| Engine rules, thresholds, notification policy | `docs/MONITORING_ENGINE.md` |
| Changelog of fixes and new features | `docs/CHANGELOG_ICU_UPGRADE.md` |
| Incomplete features and limitations | `docs/LIMITATIONS.md` |
| CarePulse record hub - how it works | `docs/RECORD_HUB.md` |
| Roles and permissions matrix | `docs/ROLE_PERMISSIONS.md` |
| Multi-hospital architecture (plan only, not implemented) | `docs/MULTI_HOSPITAL_ARCHITECTURE.md` |
| Record-hub browser check results + screenshots | `verification/e2e_records_results.json`, `verification/screenshots_records/` |

Application code lives in `../hospital_icu_management/`. The new `monitoring` app, the extended `alerts`
model, and the audio files in `static/audio/icu_alert*.wav` are there.

## Sources cited on slide 1

1. Andersen LW, Kim WY, Chase M, et al. *The prevalence and significance of abnormal vital signs prior to
   in-hospital cardiac arrest.* Resuscitation. 2016;98:112-117. Reports 7,851 adults; 59.4% had at least one abnormal vital
   sign 1–4 h before arrest. <https://pmc.ncbi.nlm.nih.gov/articles/PMC4715919/>
2. Drew BJ, Harris P, Zègre-Hemsey JK, et al. *Insights into the problem of alarm fatigue with physiologic
   monitor devices.* PLoS ONE. 2014;9(10):e110274. The study covered 461 adults in 5 ICUs over 31 days. It reports 187 audible alarms per bed per day, and 88.8% of 12,671 annotated arrhythmia alarms were false positives. <https://doi.org/10.1371/journal.pone.0110274>
3. The Joint Commission. *Sentinel Event Alert, Issue 50: Medical device alarm safety in hospitals.* 8 April 2013.
   It describes 98 voluntarily reported alarm-related events (Jan 2009 to Jun 2012), 80 of which resulted in death.

These figures describe the problem. They are not results from this prototype.
