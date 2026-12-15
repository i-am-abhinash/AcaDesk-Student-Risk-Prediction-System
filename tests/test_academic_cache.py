import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from logic.academic_cache import AcademicCache, CACHE_KEY
from logic.db_handler import DBHandler

BRANCHES={"1":"CSE","2":"ECE"}
def fixture(att=80):
    students=[dict(id="A",name="Alice",year="Second Year",branch="1",avg_attendance=att,cgpa=8,backlogs=0,address="private"),
              dict(id="B",name="Bob",year="1",branch="2",avg_attendance=50,cgpa=6,backlogs=2)]
    records=[dict(student_id="A",semester=1,avg_attendance=90,cgpa=9,backlogs=0),
             dict(student_id="A",semester=2,avg_attendance=att,cgpa=8,backlogs=0),
             dict(student_id="B",semester=1,avg_attendance=50,cgpa=6,backlogs=2)]
    return BRANCHES,students,records

class CacheTests(unittest.TestCase):
    def create(self,role="Admin",assignment=None):
        cache=AcademicCache({},role,assignment)
        self.addCleanup(cache.close)
        cache.replace(*fixture())
        return cache

    def test_read_views_do_not_connect(self):
        cache=self.create()
        with patch.object(DBHandler,"connect",side_effect=AssertionError("Remote connection used")):
            db=DBHandler({CACHE_KEY:cache})
            self.assertTrue(db.connected)
            self.assertEqual(len(db.get_all_students()),2)
            self.assertEqual(db.get_students("1","2nd Year")[0]["id"],"A")
            self.assertEqual(db.get_student("A")["branch_name"],"CSE")
            self.assertNotIn("address",db.get_student("A"))
            self.assertIsNone(db.get_student("A")["parent_email"])
            self.assertEqual(len(db.get_training_data()),3)
            self.assertEqual(len(db.get_student_history("A")),2)
            self.assertEqual(db.get_branch_map(),BRANCHES)
            db.close()
            self.assertEqual(len(DBHandler({CACHE_KEY:cache}).get_all_students()),2)

    def test_faculty_hod_scope(self):
        for role in ("Faculty","HOD"):
            with self.subTest(role=role):
                cache=self.create(role,"cse")
                self.assertEqual(cache.get_branch_map(),{"1":"CSE"})
                self.assertIsNone(cache.get_student("B"))
                self.assertEqual(cache.get_students("2","1"),[])
                self.assertEqual(cache.get_student_history("B"),[])
                self.assertEqual(len(cache.get_training_data()),2)

    def test_unknown_assignment_fails(self):
        for assignment in (None,"unknown"):
            cache=AcademicCache({},"Faculty",assignment)
            self.addCleanup(cache.close)
            with self.assertRaises(PermissionError): cache.replace(*fixture())

    def test_refresh_failure_keeps_snapshot(self):
        cache=self.create()
        stamp=cache.updated_at
        def broken(*args): raise OSError("offline")
        with self.assertRaises(OSError): cache.refresh(broken)
        self.assertEqual(cache.updated_at,stamp)
        self.assertEqual(cache.get_student("A")["avg_attendance"],80)
        self.assertEqual(cache.last_error,"offline")
        cache.refresh(lambda *args: fixture(95))
        self.assertEqual(cache.get_student("A")["avg_attendance"],95)
        self.assertEqual(cache.last_error,"")

    def test_replacement_removes_deleted_rows(self):
        cache=self.create()
        branches,students,records=fixture()
        cache.replace(branches,students[:1],records)
        self.assertIsNone(cache.get_student("B"))
        self.assertEqual(cache.get_student_history("B"),[])

    def test_duplicate_rows_rejected_without_losing_data(self):
        cache=self.create()
        branches,students,records=fixture()
        with self.assertRaises(ValueError): cache.replace(branches,students+students,records)
        self.assertEqual(len(cache.get_all_students()),2)

    def test_cross_thread_reads(self):
        cache=self.create()
        with ThreadPoolExecutor(max_workers=6) as pool:
            counts=list(pool.map(lambda _:len(cache.get_all_students()),range(60)))
        self.assertEqual(counts,[2]*60)

    def test_logout_invalidates_every_handler(self):
        cache=self.create();db=DBHandler({CACHE_KEY:cache})
        cache.close()
        with self.assertRaises(RuntimeError): db.get_student("A")
        self.assertFalse(db.validate_tables()[0])
        self.assertFalse(DBHandler({CACHE_KEY:cache}).connected)
