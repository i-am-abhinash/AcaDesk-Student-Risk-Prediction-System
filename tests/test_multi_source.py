import unittest
from logic.schema_detector import SchemaDetector, flatten_mapping
from logic.schema_sources import parse_plan, expression
from logic.db_handler import DBHandler

def c(name, kind="int", key=""):
    return {"COLUMN_NAME":name,"DATA_TYPE":kind,"COLUMN_KEY":key}

def split_fixture():
    d=SchemaDetector(None,None,"test",None,None)
    d.columns={
        "Students":[c("StudentID",key="PRI"),c("RegistrationNo","varchar"),c("FullName","varchar"),c("DeptID"),c("YearID"),c("Address","varchar")],
        "Departments":[c("DeptID",key="PRI"),c("DeptName","varchar")],
        "Years":[c("YearID",key="PRI"),c("Name","varchar")],
        "AcademicRecords":[c("RecordID",key="PRI"),c("StudentID"),c("Semester"),c("CGPA","float"),c("InternalMarks","float"),c("BacklogCount")],
        "AttendanceSummary":[c("SummaryID",key="PRI"),c("StudentID"),c("Semester"),c("AttendancePercentage","float")],
        "AssessmentDetails":[c("AssessmentID",key="PRI"),c("RecordID"),c("AssignmentMarks","float"),c("SecretFinancialScore","float")],
        "ParentContacts":[c("ContactID",key="PRI"),c("StudentID"),c("Email","varchar"),c("Phone","varchar")],
        "PriorEducation":[c("EducationID",key="PRI"),c("StudentID"),c("TenthPercentage","float")],
    }
    d.tables=list(d.columns)
    d.foreign_keys=[dict(table=t,column=f,ref_table=p,ref_column=k) for t,f,p,k in [
        ("Students","DeptID","Departments","DeptID"),("Students","YearID","Years","YearID"),
        ("AcademicRecords","StudentID","Students","StudentID"),("AttendanceSummary","StudentID","Students","StudentID"),
        ("AssessmentDetails","RecordID","AcademicRecords","RecordID"),("ParentContacts","StudentID","Students","StudentID"),
        ("PriorEducation","StudentID","Students","StudentID")]]
    return d

class MultiSourceTests(unittest.TestCase):
    def test_related_columns(self):
        d=split_fixture(); m=flatten_mapping(d.detect_schema())
        self.assertEqual(d.validate_mapping(m),[])
        plan=parse_plan(m)
        self.assertEqual(plan["col_att"]["path"][0][0],"AttendanceSummary")
        self.assertEqual(plan["col_att"]["period"],[0,"Semester"])
        self.assertEqual(plan["col_assign_marks"]["root"],"a")
        self.assertEqual(plan["col_year"]["column"],"Name")
        self.assertEqual(plan["col_parent_email"]["column"],"Email")
        self.assertEqual(plan["col_tenth"]["column"],"TenthPercentage")
        self.assertNotIn("col_email",plan)
    def test_missing_period_is_not_guessed(self):
        d=split_fixture();d.columns["AttendanceSummary"]=[c for c in d.columns["AttendanceSummary"] if c["COLUMN_NAME"]!="Semester"]
        m=flatten_mapping(d.detect_schema())
        self.assertNotIn("col_att",parse_plan(m))
        self.assertTrue(d.validate_mapping(m))
    def test_queries_are_period_aligned_and_allowlisted(self):
        d=split_fixture();m=flatten_mapping(d.detect_schema());db=DBHandler();db.mapping=m
        sql=db._projection()+" "+db._latest_join()
        self.assertIn("j0." + chr(96)+"Semester"+chr(96)+" = a."+chr(96)+"Semester"+chr(96),sql)
        self.assertIn("COUNT(*) = 1",sql)
        self.assertNotIn("SecretFinancialScore",sql)
        self.assertNotIn("Address",sql)
        self.assertNotIn("SELECT *",sql)
    def test_stale_plan_rejected(self):
        d=split_fixture();m=flatten_mapping(d.detect_schema());d.foreign_keys=[f for f in d.foreign_keys if f["table"]!="AttendanceSummary"]
        self.assertTrue(d.validate_mapping(m))
    def test_shared_lookup_does_not_leak_other_students(self):
        d=split_fixture()
        d.columns["OtherStudentEducation"]=[c("OtherID",key="PRI"),c("YearID"),c("TenthPercentage","float")]
        d.tables.append("OtherStudentEducation")
        d.foreign_keys.append(dict(table="OtherStudentEducation",column="YearID",ref_table="Years",ref_column="YearID"))
        m=flatten_mapping(d.detect_schema())
        self.assertEqual(parse_plan(m)["col_tenth"]["path"][0][0],"PriorEducation")
        from logic.schema_sources import choices
        self.assertFalse(any("OtherStudentEducation" in str(p) for _,p in choices(d,m,"col_tenth")))

    def test_duplicate_sources_need_review(self):
        d=split_fixture()
        d.columns["AttendanceOther"]=list(d.columns["AttendanceSummary"])
        d.tables.append("AttendanceOther")
        d.foreign_keys.append(dict(table="AttendanceOther",column="StudentID",ref_table="Students",ref_column="StudentID"))
        m=flatten_mapping(d.detect_schema())
        self.assertNotIn("col_att",parse_plan(m))

if __name__=="__main__":
    unittest.main()
