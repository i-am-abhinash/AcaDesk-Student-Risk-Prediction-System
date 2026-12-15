import unittest
from logic.risk_features import FIRST,STANDARD,EXCLUDED,derive
from logic.academic_cache import AcademicCache
from logic.risk_engine import AdvancedRiskPredictor

class CoreFeatureTests(unittest.TestCase):
    def test_feature_contract(self):
        self.assertTrue(EXCLUDED.isdisjoint(FIRST+STANDARD))
        self.assertNotIn("cgpa",FIRST)
        self.assertIn("sgpa",STANDARD)
        self.assertIsNone(derive({"inter":60,"diploma":80})["prior_higher_education"])
        self.assertEqual(derive({"inter":80})["prior_higher_education"],80)
    def test_real_trends_and_invalid_history(self):
        now=dict(semester=3,term_finalized=1,avg_attendance=65,avg_marks=55,sgpa=6,backlogs=3,term_units_enrolled=6,term_units_passed=4)
        previous=dict(semester=2,term_finalized=1,avg_attendance=90,avg_marks=80,sgpa=8,backlogs=1)
        future=dict(semester=4,term_finalized=1,avg_attendance=100,sgpa=10)
        result=derive(now,[previous,now,future])
        self.assertEqual(result["attendance_change"],-25)
        self.assertEqual(result["internal_marks_change"],-25)
        self.assertEqual(result["sgpa_change"],-2)
        self.assertEqual(result["backlog_growth"],2)
        self.assertAlmostEqual(result["subject_pass_percentage"],100*4/6)
        self.assertIsNone(derive(now,[previous,previous])["sgpa_change"])
        self.assertIsNone(derive(now,[future])["sgpa_change"])
        self.assertIsNone(derive(dict(now,term_finalized=0),[previous])["subject_pass_percentage"])
        self.assertIsNone(derive(dict(now,term_units_passed=8),[previous])["subject_pass_percentage"])
    def test_cache_scope_and_prediction_invariance(self):
        cache=AcademicCache({"database":"test"},"Faculty","CSE")
        self.addCleanup(cache.close)
        latest=dict(id="A",year="2",branch="1",semester=2,term_finalized=1,avg_attendance=60,avg_marks=50,sgpa=6,backlogs=2)
        records=[dict(student_id="A",semester=1,term_finalized=1,avg_attendance=90,avg_marks=80,sgpa=8,backlogs=0),
                 dict(student_id="A",semester=2,term_finalized=1,avg_attendance=60,avg_marks=50,sgpa=6,backlogs=2),
                 dict(student_id="B",semester=1,term_finalized=1,avg_attendance=100)]
        cache.replace({"1":"CSE","2":"ECE"},[latest,dict(latest,id="B",branch="2")],records)
        row=cache.get_student("A")
        self.assertEqual(row["attendance_change"],-30)
        self.assertIsNone(cache.get_student("B"))
        predictor=AdvancedRiskPredictor()
        a=predictor.analyze(latest)
        b=predictor.analyze(dict(latest,assignment_marks=0,lab_performance=0,leave_frequency=99,consecutive_absences=99))
        self.assertEqual(a["score"],b["score"])
