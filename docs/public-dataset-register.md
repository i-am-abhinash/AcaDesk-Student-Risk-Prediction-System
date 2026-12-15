# Public academic data register

Research only; never redistribute raw student records or collect names/demographic identifiers. A dataset with accessible records is not automatically compatible with the approved feature contract.

| Source | Status | Scope / limitations |
|---|---|---|
| UCI 697 (DOI 10.24432/C5MC89), CC BY 4.0 | Verified, integrated | Portugal 4,244 eligible students, first-to-second semester; completion fraction, normalized grade and previous qualification in separate ablation |
| OULAD (DOI 10.1038/sdata.2017.171), CC BY 4.0 | Verified, integrated | UK 1,128 eligible students with repeated annual presentations, course outcomes not classroom attendance |
| UPV (DOI 10.5281/zenodo.17239943), CC BY 4.0 | Verified, integrated | 35,316 paired eligible students. Previously external, now development only; annual pending-grade checks; no full attendance/SGPA contract |
| European University of Canary Islands (DOI 10.5061/dryad.69p8cz99z) | New independent test adapter | 116 first-year students, six subject blocks, documented attendance and grades. Dryad public data; verify actual download and outcome counts. Grade >=5/10 pass under Spanish grading scale. Use first-semester features only, second-semester outcome. |
| IITR-APE (https://hbachchas.github.io/data.html) | Access application required | Over 1,000 Indian student course records; not downloaded. Do not use unauthorized mirrors. |
| NetSense (https://olizardo.github.io/NetSense-Codebook/academics.html) | License unresolved | 111 students, 898 student-semesters; no reuse license confirmed for the raw academic panel. |
| Vietnam automotive engineering (DOI 10.17632/66m55bj4zp.5) | Temporal alignment unresolved | 1,656 harmonized real-derived records, distinct synthetic mock file excluded; 50 course grades but original cohort-specific semester mappings not released. Do not infer chronological labels from pooled course names. |

## Previously completed experiments

- Run 49620477605: single-site Portugal ablation, 849 held-out students, selected pass-only logistic model accuracy 81.27%, balanced accuracy 80.93%, incomplete recall 82.30%. No new institution test.
- Run 49620330096: selected logistic baseline trained on Portugal and UK, tested on 35,316 UPV students, accuracy 79.52%, balanced accuracy 77.12%, incomplete recall 65.04%. Overall gate failed because of the UK development result.

## Expansion experiment

Train on 40,688 eligible records from Portugal, UK and UPV. Compare logistic regression, Random Forest, monotone XGBoost, CatBoost and two fixed blends. Select threshold and candidate via worst-site development metrics. Fourth site held out entirely until selection; if retrieval or schema fails report only development results. Keep grades and attendance observed in fourth site as coverage audit, not fabricated shared predictors. No production model released. Real attendance cannot be substituted by online platform interactions. No student-level records stored in reports. Further compatible grade/attendance source required for full-feature model.
