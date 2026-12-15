import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path
from logic.academic_cache import AcademicCache
from logic.risk_engine import AdvancedRiskPredictor
from logic.snapshot_store import SnapshotStore,scope_digest,MAX_AGE
from logic.sync_scheduler import SyncScheduler

def fixture(att=80):
    return {"1":"CSE","2":"ECE"},[
        dict(id="A",name="Sensitive Student Name",year="Second Year",branch="1",avg_attendance=att,avg_marks=70,cgpa=7,backlogs=0),
        dict(id="B",name="Other Student",year="First Year",branch="2",avg_attendance=60,avg_marks=50,tenth=82,inter=80,cgpa=6,backlogs=2)
    ],[dict(student_id="A",semester=1,avg_attendance=att,cgpa=7,backlogs=0)]

class CacheExtensions(unittest.TestCase):
    def cache(self,role="Admin",assignment=None):
        cache=AcademicCache(dict(host="localhost",database="erp"),role,assignment)
        self.addCleanup(cache.close)
        return cache

    def test_individual_prediction_reuse_and_invalidation(self):
        cache=self.cache();cache.replace(*fixture())
        first=AdvancedRiskPredictor(cache=cache)
        second=AdvancedRiskPredictor(cache=cache)
        with patch.object(first,"_analyze_uncached",wraps=first._analyze_uncached) as compute:
            row=cache.get_student("A")
            original=first.analyze(row)
            self.assertEqual(first.analyze(row),original)
            self.assertEqual(compute.call_count,1)
            with patch.object(second,"_analyze_uncached",side_effect=AssertionError("duplicate inference")):
                self.assertEqual(second.analyze(row),original)
            original["score"]=-100
            self.assertNotEqual(first.analyze(row)["score"],-100)
            cache.replace(*fixture())
            first.analyze(cache.get_student("A"))
            self.assertEqual(compute.call_count,1)
            cache.replace(*fixture(40))
            new=first.analyze(cache.get_student("A"))
            self.assertEqual(compute.call_count,2)
            self.assertGreater(new["score"],0)
            with patch.object(first,"_version",return_value=("changed",)):
                first.analyze(cache.get_student("A"))
            self.assertEqual(compute.call_count,3)

    def test_batch_and_simulation(self):
        cache=self.cache();cache.replace(*fixture())
        predictor=AdvancedRiskPredictor(cache=cache)
        with patch.object(predictor,"_batch_uncached",wraps=predictor._batch_uncached) as batch:
            rows=cache.get_all_students()
            stats=predictor.batch_analyze(rows)
            self.assertEqual(sum(stats[0].values()),2)
            self.assertEqual(predictor.batch_analyze(rows),stats)
            self.assertEqual(batch.call_count,1)
            cache.replace(*fixture(20))
            predictor.batch_analyze(cache.get_all_students())
            self.assertEqual(batch.call_count,2)
        with patch.object(predictor,"_analyze_uncached",wraps=predictor._analyze_uncached) as compute:
            altered=dict(cache.get_student("A"),avg_attendance=99)
            predictor.analyze(altered)
            predictor.analyze(altered)
            self.assertEqual(compute.call_count,2)

    def test_first_year_inputs_reach_model(self):
        cache=self.cache();cache.replace(*fixture())
        predictor=AdvancedRiskPredictor(cache=cache)
        from unittest.mock import Mock
        model=Mock()
        model.classes_=["Low","Medium","High"]
        model.predict_proba.return_value=[[0.2,0.3,0.5]]
        with patch.object(predictor,"_approved",return_value=(model,{"features":["avg_attendance","tenth","prior_higher_education"]})) as approved:
            report=predictor.analyze(cache.get_student("B"))
            row=model.predict_proba.call_args.args[0].iloc[0]
            self.assertEqual(row["avg_attendance"],60)
            self.assertEqual(row["tenth"],82)
            self.assertEqual(row["prior_higher_education"],80)
            self.assertEqual(report["source"],"historical_outcome_model")
            approved.assert_called_with("first_year")
            predictor.analyze(cache.get_student("B"))
            self.assertEqual(model.predict_proba.call_count,1)

    def test_encrypted_restart_and_role_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            one=self.cache("Faculty","CSE")
            one.attach_store("College","User","secret-password",directory)
            one.refresh(lambda *args:fixture())
            path=one.store.path;stamp=one.updated_at
            data=path.read_bytes()
            self.assertNotIn(b"Sensitive Student Name",data)
            self.assertNotIn(b"secret-password",data)
            self.assertNotIn(b"SQLite format",data)
            one.close()
            two=self.cache("Faculty","CSE")
            two.attach_store("College","User","secret-password",directory)
            self.assertTrue(two.restore())
            self.assertEqual(two.updated_at,stamp)
            self.assertEqual(two.get_student("A")["name"],"Sensitive Student Name")
            self.assertIsNone(two.get_student("B"))
            for college,user,role,assignment,pw in [
                ("College","Other","Faculty","CSE","secret-password"),
                ("College","User","Faculty","ECE","secret-password"),
                ("College","User","Admin",None,"secret-password"),
                ("OtherCollege","User","Faculty","CSE","secret-password"),
                ("College","User","Faculty","CSE","wrong-password")]:
                other=self.cache(role,assignment)
                other.attach_store(college,user,pw,directory)
                self.assertFalse(other.restore())
            two.disable_persistence()
            self.assertFalse(path.exists())

    def test_tamper_expiry_and_mapping_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            config={"host":"localhost","database":"erp","col_att":"att"}
            scope=scope_digest(config,"College","User","Admin",None)
            self.assertNotEqual(scope,scope_digest(dict(config,col_att="different"),"College","User","Admin",None))
            store=SnapshotStore(scope,"password",directory)
            store.save(*fixture(),time.time()-MAX_AGE-1)
            with self.assertRaises(ValueError):store.load()
            store.save(*fixture(),time.time())
            data=bytearray(store.path.read_bytes());data[-1]^=1;store.path.write_bytes(data)
            with self.assertRaises(Exception):store.load()
            store.close()

    def test_scheduler_immediate_periodic_and_logout(self):
        timers={};delays=[];runs=[];active=[True]
        def schedule(ms,fn):
            key=len(delays)+1;delays.append(ms);timers[key]=fn;return key
        scheduler=SyncScheduler(schedule,lambda key:timers.pop(key,None),lambda:active[0],lambda:runs.append(1))
        scheduler.start(immediate=True);scheduler.start()
        self.assertEqual(delays,[1000])
        timers.pop(1)()
        self.assertEqual(runs,[1])
        self.assertEqual(delays,[1000,300000])
        timers.pop(2)()
        self.assertEqual(runs,[1,1])
        scheduler.stop()
        self.assertEqual(timers,{})
        scheduler.start();active[0]=False;timers.pop(4)()
        self.assertEqual(runs,[1,1])
        self.assertEqual(timers,{})
