"""Synthetic test fixtures validate software behavior only, never published models."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import pandas as pd
from logic.real_training import validate_records,split_cohorts,train_cohort,publish,TARGET
from logic.erp_training import pair_records
from logic.model_registry import manifest,load_model

def fixture():
    rows=[]
    for y in range(2015,2024):
        for year in (1,2):
            for failures in (0,1,3):
                for i in range(35):
                    rows.append(dict(student_key=f"fixture-{y}-{year}-{failures}-{i}",study_year=year,
                        observed_at=f"{y}-01-01",outcome_at=f"{y}-06-01",
                        avg_attendance=95-20*failures+i%3,avg_marks=88-15*failures,
                        cgpa=8-failures,backlogs=failures,**{TARGET:failures}))
    return pd.DataFrame(rows)

class TrainingTests(unittest.TestCase):
    def test_temporal_groups_no_leakage(self):
        frame=validate_records(fixture())
        train,val,test,cutoffs=split_cohorts(frame)
        self.assertTrue(set(train.student_key).isdisjoint(val.student_key))
        self.assertTrue(set(train.student_key).isdisjoint(test.student_key))
        self.assertTrue(set(val.student_key).isdisjoint(test.student_key))
        self.assertLess(train.outcome_at.max(),val.observed_at.min())
        self.assertLess(val.outcome_at.max(),test.observed_at.min())
        self.assertNotIn("next_semester_failed_subjects", [x for x in train.columns if x.startswith("avg_")])

    def test_label_uses_future_outcomes_not_current_marks(self):
        rows=fixture().iloc[:2].copy()
        rows[TARGET]=[0,3]
        result=validate_records(rows)
        self.assertEqual(set(result.label),{"Low","High"})
        self.assertEqual(result.avg_marks.nunique(),1)

    def test_invalid_dates_duplicate_and_personal_columns(self):
        frame=fixture().iloc[:4].copy()
        with self.assertRaises(ValueError):validate_records(frame.assign(outcome_at="2010-01-01"))
        with self.assertRaises(ValueError):validate_records(pd.concat([frame,frame]))
        with self.assertRaises(ValueError):validate_records(frame.assign(name="private"))
        with self.assertRaises(ValueError):validate_records(frame.assign(avg_attendance=120))

    def test_erp_pairs_next_completed_semester_only(self):
        raw=[dict(student_key="private-id",semester=1,period_end="2022-01-01",actual_failed=5,avg_attendance=90,avg_marks=85),
             dict(student_key="private-id",semester=2,period_end="2022-06-01",actual_failed=0,avg_attendance=40,avg_marks=35),
             dict(student_key="private-id",semester=4,period_end="2023-06-01",actual_failed=2,avg_attendance=70,avg_marks=55)]
        data=pair_records(raw)
        self.assertEqual(len(data),1)
        self.assertEqual(data.iloc[0][TARGET],0)
        self.assertEqual(data.iloc[0].avg_attendance,90)
        self.assertNotEqual(data.iloc[0].student_key,"private-id")
        with self.assertRaises(ValueError):pair_records(raw+raw[:1])

    def test_training_and_manifest_gating(self):
        # Isolated fixture artifact only; do not claim accuracy on actual students.
        data=validate_records(fixture())
        from sklearn.linear_model import LogisticRegression
        with patch("logic.real_training.candidates",side_effect=lambda:{"fixture_logistic":LogisticRegression(max_iter=1000)}):
            for cohort in ("first_year","standard"):
                model,report=train_cohort(data,cohort)
                self.assertTrue(report["passed"])
                self.assertNotIn(TARGET,report["features"])
                self.assertNotIn("student_key",report["features"])
                with tempfile.TemporaryDirectory() as directory:
                    self.assertTrue(publish(directory,cohort,model,report))
                    meta=manifest(directory,cohort)
                    self.assertIsNotNone(load_model(directory,cohort))
                    self.assertFalse(publish(directory,cohort,model,dict(report,passed=False)))
                    self.assertEqual(manifest(directory,cohort)["sha256"],meta["sha256"])
                    path=Path(directory)/f"{cohort}-{meta['sha256']}.pkl"
                    path.write_bytes(b"corrupt")
                    self.assertIsNone(load_model(directory,cohort))
