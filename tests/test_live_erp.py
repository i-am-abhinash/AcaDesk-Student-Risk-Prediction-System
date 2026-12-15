"""Integration against an isolated MySQL/MariaDB instance, never a real ERP."""
import os
import uuid
import unittest
from logic.db_handler import DBHandler
from logic.schema_detector import SchemaDetector, flatten_mapping
from logic.schema_sources import parse_plan

HOST = os.getenv("ACADESK_TEST_MYSQL_HOST")
@unittest.skipUnless(HOST, "Disposable MySQL service not configured")
class LiveERPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import mysql.connector
        cls.config = dict(host=HOST,port=int(os.getenv("ACADESK_TEST_MYSQL_PORT","3306")),
            user=os.getenv("ACADESK_TEST_MYSQL_USER","root"),
            password=os.environ["ACADESK_TEST_MYSQL_PASSWORD"])
        cls.schema = "acadesk_ci_" + uuid.uuid4().hex[:12]
        cls.admin = mysql.connector.connect(**cls.config)
        cur = cls.admin.cursor()
        try:
            cur.execute("CREATE DATABASE "+cls.schema)
            cls.addClassCleanup(cls.drop_schema)
            cur.execute("USE "+cls.schema)
            ddl = [
                "CREATE TABLE Departments (DeptID INT PRIMARY KEY, DeptName VARCHAR(80))",
                "CREATE TABLE Years (YearID INT PRIMARY KEY, Name VARCHAR(80))",
                "CREATE TABLE Students (StudentID INT PRIMARY KEY, RegistrationNo VARCHAR(30) UNIQUE, FullName VARCHAR(80), DeptID INT, YearID INT, Address VARCHAR(100), FOREIGN KEY(DeptID) REFERENCES Departments(DeptID), FOREIGN KEY(YearID) REFERENCES Years(YearID))",
                "CREATE TABLE AcademicRecords (RecordID INT PRIMARY KEY, StudentID INT, Semester INT, CGPA DECIMAL(4,2), InternalMarks FLOAT, BacklogCount INT, FOREIGN KEY(StudentID) REFERENCES Students(StudentID))",
                "CREATE TABLE AttendanceSummary (SummaryID INT PRIMARY KEY, StudentID INT, Semester INT, AttendancePercentage FLOAT, FOREIGN KEY(StudentID) REFERENCES Students(StudentID))",
                "CREATE TABLE AssessmentDetails (AssessmentID INT PRIMARY KEY, RecordID INT, AssignmentMarks FLOAT, SecretFinancialScore FLOAT, FOREIGN KEY(RecordID) REFERENCES AcademicRecords(RecordID))",
                "CREATE TABLE AssessmentExtras (ExtraID INT PRIMARY KEY, AssessmentID INT, LabMarks FLOAT, FOREIGN KEY(AssessmentID) REFERENCES AssessmentDetails(AssessmentID))",
                "CREATE TABLE ParentContacts (ContactID INT PRIMARY KEY, StudentID INT, Email VARCHAR(80), Phone VARCHAR(20), FOREIGN KEY(StudentID) REFERENCES Students(StudentID))",
                "CREATE TABLE PriorEducation (EducationID INT PRIMARY KEY, StudentID INT, TenthPercentage FLOAT, FOREIGN KEY(StudentID) REFERENCES Students(StudentID))",
            ]
            for statement in ddl:
                cur.execute(statement)
            for statement in [
                "INSERT INTO Departments VALUES (5,'CSE')",
                "INSERT INTO Years VALUES (20,'Second Year')",
                "INSERT INTO Students VALUES (10,'REG-10','Test Student',5,20,'DO NOT IMPORT'),(11,'REG-11','Missing Student',5,20,'DO NOT IMPORT')",
                "INSERT INTO AcademicRecords VALUES (100,10,1,7.5,70,0),(90,10,2,6.25,60,1),(110,11,2,8,80,0)",
                "INSERT INTO AttendanceSummary VALUES (1,10,1,92),(2,10,2,72),(3,11,2,80),(4,11,2,90)",
                "INSERT INTO AssessmentDetails VALUES (1,100,95,999),(2,90,65,999)",
                "INSERT INTO AssessmentExtras VALUES (1,2,88)",
                "INSERT INTO ParentContacts VALUES (1,10,'parent@example.invalid','0000')",
                "INSERT INTO PriorEducation VALUES (1,10,85)"
            ]:
                cur.execute(statement)
            cls.admin.commit()
        finally:
            cur.close()
        cls.db = DBHandler(dict(cls.config,database=cls.schema))
        cls.addClassCleanup(cls.db.close)

    @classmethod
    def drop_schema(cls):
        cur=cls.admin.cursor()
        try:
            cur.execute("DROP DATABASE "+cls.schema)
        finally:
            cur.close()
            cls.admin.close()

    def test_live_metadata_and_validation(self):
        ok,msg=self.db.validate_tables()
        self.assertTrue(ok,msg)
        self.assertTrue(self.db.validate_join_data())
        plan=parse_plan(self.db.mapping)
        self.assertEqual(plan["col_att"]["path"][0][0].lower(),"attendancesummary")
        self.assertEqual(len(plan["col_lab_perf"]["path"]),2)
        self.assertEqual(self.db.get_branch_map(),{"5":"CSE"})

    def test_live_latest_period_and_whitelist(self):
        rows={row["id"]:row for row in self.db.get_all_students()}
        self.assertEqual(set(rows),{"REG-10","REG-11"},self.db.last_error)
        row=rows["REG-10"]
        self.assertEqual(row["avg_attendance"],72)
        self.assertEqual(row["cgpa"],6.25)
        self.assertEqual(row["assignment_marks"],65)
        self.assertEqual(row["lab_performance"],88)
        self.assertEqual(row["year"],"Second Year")
        self.assertEqual(row["parent_email"],"parent@example.invalid")
        self.assertEqual(row["tenth"],85)
        self.assertIsNone(row["email"])
        self.assertIsNone(rows["REG-11"]["avg_attendance"])
        self.assertNotIn("Address",row)
        self.assertNotIn("SecretFinancialScore",row)

    def test_live_filters_history_training(self):
        self.assertEqual(len(self.db.get_students("5","2")),2,self.db.last_error)
        hist=self.db.get_student_history("REG-10")
        self.assertEqual([r["attendance"] for r in hist],[92,72],self.db.last_error)
        training=self.db.get_training_data()
        self.assertEqual(len(training),3,self.db.last_error)
        self.assertEqual(sorted(r["avg_attendance"] for r in training if r["avg_attendance"] is not None),[72,92])
        self.assertTrue(all("name" not in row and "parent_email" not in row for row in training))

    def test_live_session_cache_and_role_scope(self):
        from logic.academic_cache import AcademicCache,CACHE_KEY
        from unittest.mock import patch
        cursor=self.admin.cursor()
        cursor.execute("USE "+self.schema)
        cursor.execute("INSERT INTO Departments VALUES (6,'ECE')")
        cursor.execute("INSERT INTO Students VALUES (12,'REG-12','Other Department',6,20,'DO NOT IMPORT')")
        cursor.execute("INSERT INTO AcademicRecords VALUES (120,12,2,9,90,0)")
        self.admin.commit()
        def remove_other():
            cursor=self.admin.cursor()
            try:
                cursor.execute("DELETE FROM AcademicRecords WHERE StudentID=12")
                cursor.execute("DELETE FROM Students WHERE StudentID=12")
                cursor.execute("DELETE FROM Departments WHERE DeptID=6")
                self.admin.commit()
            finally:
                cursor.close()
        self.addCleanup(remove_other)
        cursor.close()
        source=DBHandler(dict(self.config,database=self.schema))
        try:
            branches,students,records=source.read_academic_snapshot("Faculty","CSE")
            self.assertEqual(set(branches),{"5"})
            self.assertTrue(all(row["branch"]=="5" for row in students))
            self.assertNotIn("REG-12",{row["student_id"] for row in records})
        finally:
            source.close()
        cache=AcademicCache(dict(self.config,database=self.schema),"Faculty","CSE")
        self.addCleanup(cache.close)
        cache.refresh()
        self.assertEqual(cache.get_branch_map(),{"5":"CSE"})
        self.assertIsNone(cache.get_student("REG-12"))
        self.assertEqual(cache.get_student("REG-10")["avg_attendance"],72)
        self.assertEqual(len(cache.get_student_history("REG-10")),2)
        with patch.object(DBHandler,"connect",side_effect=AssertionError("Remote connection used by local read")):
            local=DBHandler({CACHE_KEY:cache})
            self.assertEqual(len(local.get_students("5","2nd Year")),2)
            self.assertEqual(len(local.get_training_data()),3)
            self.assertEqual(local.get_student("REG-10")["assignment_marks"],65)
