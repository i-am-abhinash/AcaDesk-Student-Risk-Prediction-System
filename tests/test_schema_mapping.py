import unittest
from logic.schema_detector import SchemaDetector, flatten_mapping, quote_identifier
from logic.db_handler import DBHandler

def col(name, dtype="int", key=""):
    return {"COLUMN_NAME":name,"DATA_TYPE":dtype,"COLUMN_KEY":key}

def fixture():
    d = SchemaDetector(None,None,"test",None,None)
    d.columns = {
        "Students": [col("StudentID",key="PRI"),col("RegistrationNo","varchar","UNI"),col("FullName","varchar"),col("DeptID"),col("CurrentYear"),col("Gender","varchar"),col("Address","varchar")],
        "AcademicRecords": [col("RecordID",key="PRI"),col("StudentID"),col("Semester"),col("AttendancePercentage","decimal"),col("InternalMarks","float"),col("CGPA","float"),col("BacklogCount"),col("AssignmentMarks","float"),col("FinancialAid","float")],
        "Departments": [col("DeptID",key="PRI"),col("DeptName","varchar")],
        "AttendanceLogs": [col("ID",key="PRI"),col("StudentID"),col("Status","varchar")],
    }
    d.tables=list(d.columns)
    d.foreign_keys=[{"table":"AcademicRecords","column":"StudentID","ref_table":"Students","ref_column":"StudentID"},{"table":"Students","column":"DeptID","ref_table":"Departments","ref_column":"DeptID"}]
    return d

class SchemaTests(unittest.TestCase):
    def test_exact_identifiers_and_separate_fields(self):
        d=fixture(); m=flatten_mapping(d.detect_schema())
        self.assertEqual(d.validate_mapping(m),[])
        self.assertEqual(m["col_id"],"RegistrationNo")
        self.assertEqual(m["col_student_pk"],"StudentID")
        self.assertEqual(m["col_cgpa"],"CGPA")
        self.assertEqual(m["col_marks"],"InternalMarks")
        self.assertEqual(m["col_assign_marks"],"AssignmentMarks")
        self.assertEqual(m["col_parent_email"],"")
        self.assertNotIn("Gender",m.values())
        self.assertNotIn("FinancialAid",m.values())
    def test_wrong_mapping_rejected(self):
        d=fixture();m=flatten_mapping(d.detect_schema())
        m["col_marks"]="Address"
        self.assertTrue(d.validate_mapping(m))
    def test_projection_only_requested_fields(self):
        d=fixture();db=DBHandler();db.mapping=flatten_mapping(d.detect_schema())
        sql=db._projection()+" "+db._latest_join()
        self.assertIn(quote_identifier("StudentID"),sql)
        self.assertIn("NULL AS " + quote_identifier("parent_email"),sql)
        self.assertNotIn("SELECT *",sql)
        self.assertNotIn("FinancialAid",sql)
        self.assertNotIn("Address",sql)
    def test_missing_required_field_rejected(self):
        d=fixture();m=flatten_mapping(d.detect_schema())
        m["col_att"]=""
        self.assertTrue(d.validate_mapping(m))

if __name__ == "__main__":
    unittest.main()
