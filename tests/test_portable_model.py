import json
import tempfile
import unittest
from pathlib import Path
from logic.portable_model import ratio,row_ratio,predict,load_release,TARGET,FEATURE
from logic.risk_engine import AdvancedRiskPredictor
from unittest.mock import patch

class PortableTests(unittest.TestCase):
    def test_no_guessed_units_or_unfinalized_term(self):
        self.assertIsNone(ratio(0,0))
        self.assertIsNone(ratio(3,4))
        self.assertIsNone(row_ratio({"cgpa":8,"backlogs":2,"avg_marks":78}))
        row={"term_units_enrolled":6,"term_units_passed":4,"term_finalized":0}
        self.assertIsNone(row_ratio(row))
        row["term_finalized"]=1
        self.assertAlmostEqual(row_ratio(row),2/3)

    def test_release_gate_and_runtime(self):
        obj={"format":1,"target":TARGET,"feature":FEATURE,"model":"balanced_logistic","passed":True,
             "intercept":2.0,"coefficient":-4.0,
             "transfer_tests":[{"held_out":"site1","passed":True},{"held_out":"site2","passed":True}]}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"model.json"
            path.write_text(json.dumps(obj))
            release=load_release(path)
            self.assertIsNotNone(release)
            row={"term_finalized":1,"term_units_enrolled":6,"term_units_passed":1,"year":"2"}
            self.assertEqual(predict(row,release)["level"],"High")
            with patch("logic.portable_model.load_release",return_value=release):
                report=AdvancedRiskPredictor().analyze(row)
                self.assertEqual(report["source"],"portable_progression_model")
            obj["transfer_tests"][1]["passed"]=False
            path.write_text(json.dumps(obj))
            self.assertIsNone(load_release(path))
