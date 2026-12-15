# Real student outcome training

Run on an authorized institution computer only. Never upload student records or the locally trained artifacts to public GitHub. The production model directory is specific to the institution and saved ERP mapping; legacy global synthetic models are not used by the main AdvancedRiskPredictor.

Install: python -m pip install pandas numpy scikit-learn joblib mysql-connector-python cryptography

CSV: python -m scripts.train_real_models --csv "C:/private/verified_history.csv" --confirm-real-data

ERP: python -m scripts.train_real_models --erp --period-end-column YOUR_FINALIZED_SEMESTER_DATE --failed-subjects-column YOUR_ACTUAL_NEW_FAILURES_COLUMN --confirm-real-data

The tool prompts for administrator credentials and reads the saved ERP mapping. ERP mode requires finalized academic records with strictly sequential semester numbers 1–8, reliable completion dates, and actual newly failed subject counts (not cumulative backlogs). Confirm that every predictor was available at its recorded observation date; if the ERP overwrites historical measures or stores repeated semesters, use a reviewed CSV instead. Missing future outcomes and non-consecutive pairs are excluded; no outcome is invented.

CSV metadata: student_key (pseudonym stable across periods), observed_at, outcome_at, study_year, next_semester_failed_subjects. Features: avg_attendance, avg_marks, cgpa, backlogs, tenth, inter, diploma, lab_performance, mid_exam_score, assignment_marks, consecutive_absences, leave_frequency. Percentages 0–100, CGPA 0–10. Do not include names, contact details, protected demographics or registration numbers. Missing optional features may be blank. The target is 0 failures = Low, 1 = Medium, 2+ = High (provisional policy; obtain institutional approval). First-year and standard models train separately. Future results must already be finalized.

Chronological student-disjoint train/validation/test; embargo outcomes completed after the next split begins. Minimum independent student support per risk class: 30 training, 10 validation, 10 test. Model selection on validation macro F1; test metrics measured once on the chosen model. Candidates: balanced logistic regression, random forest, gradient boosting. Missing-value imputation inside pipeline. Promotion requires beating majority baseline macro F1, balanced accuracy >= 0.50 and high-risk recall >= 0.60. These are initial engineering safeguards, not proof of deployment suitability. A rejected model does not replace a previous accepted one. Accuracy, balanced accuracy, macro F1, high recall and confusion matrix are shown from held-out results. Models do not estimate dropout or suitability for disciplinary decisions. Use supportive review only. The cache version incorporates accepted model digests.

No actual college data is available in the repository. No college accuracy has been established. This tool cannot verify source provenance itself; administrator attestation and independent institutional review are required. Production data and models remain local. Models should be periodically retrained after new finalized outcomes and evaluated across cohorts/departments; no unsupervised self-training on predictions.

## External public benchmark (not a production model)

GitHub Actions run 49612698202 trained on the public UCI 697 dataset: 4,424 real higher-education students (Realinho et al., 2021, DOI 10.24432/C5MC89, CC BY 4.0). Using first-semester academic features, validation selected balanced Random Forest. On 885 independent random held-out students: accuracy 66.67%, balanced accuracy 62.77%, macro F1 62.15%, dropout recall 59.86%, majority baseline accuracy 49.94%. The target was Dropout/Enrolled/Graduate, not next-semester failures. Dates are unavailable for chronological evaluation. No public benchmark model was installed. Results: https://github.com/i-am-abhinash/AcaDesk-Student-Risk-Prediction-System/actions/runs/49612698202.

The legacy scanner now requires an administrator and accepted institution models, reports aggregate review counts and does not send automated parent email. Manual review and notifications are separate. Models are local to the OS user/device; distribute validated artifacts only through an approved institutional process, never public GitHub.

## Updated goal

The institution-local training path is optional. See [portable-training.md](portable-training.md) for the general-purpose public-data path; do not confuse its different outcome with the historical failed-subject task.

## Revised core feature contract (academic-core-v2)

First year: attendance, internal marks, mid-exam marks, tenth-grade marks, prior higher education (intermediate OR diploma, when unambiguous), attendance change, internal marks change. Standard: attendance, CGPA, SGPA, backlogs, internal marks, mid-exam marks, SGPA change, attendance change, internal marks change, subject pass percentage, backlog growth. Four excluded fields are no longer accepted by the training contract or used by the main risk predictor; old optional ERP mappings remain for backwards-compatible reporting. Format-1 institution artifacts are rejected. Change is measured current minus previous consecutive finalized semester (percentage points, GPA points or count). Missing/ambiguous observations remain missing. No trends for unfinalized terms, first semester or missing prior period. Grade/attendance fields must already use percentages 0–100 and GPA 0–10. Prior qualifications are not guessed if both are populated. Historical dates must be finalized and reviewed. The CSV uses these canonical feature columns directly; optional unavailable fields may be omitted. The former 12-feature CSV is no longer accepted without migrating its headers. No synthetic training outcomes.
