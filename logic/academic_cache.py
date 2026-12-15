"""Session-scoped, local SQLite academic snapshot.

A single in-memory SQLite database is shared by the authenticated desktop
session. No student records, credentials or contact details survive logout
on disk. Read transactions never contact the ERP. Refresh is all-or-nothing.
"""
import json
import sqlite3
import threading
from datetime import datetime, timezone

CACHE_KEY = "_academic_session"
YEAR_NAMES = {"first year":"1","second year":"2","third year":"3","fourth year":"4",
              "1st year":"1","2nd year":"2","3rd year":"3","4th year":"4"}
FEATURES = ("avg_attendance","avg_marks","cgpa","backlogs","tenth","inter","diploma",
            "lab_performance","mid_exam_score","assignment_marks","consecutive_absences","leave_frequency")
STUDENT_FIELDS = ("id","name","year","branch","email","parent_email","parent_phone")+FEATURES

def year_key(value):
    text = str(value).strip().lower()
    return YEAR_NAMES.get(text,text)

def allowed_branches(branches, role, assignment):
    if role == "Admin":
        return dict(branches)
    if role not in ("Faculty","HOD") or assignment is None or not str(assignment).strip():
        raise PermissionError("No authorized department is assigned.")
    target = str(assignment).strip().casefold()
    matches = {str(k):v for k,v in branches.items() if str(k).casefold()==target or str(v).strip().casefold()==target}
    if len(matches)!=1:
        raise PermissionError("Assigned department is missing or ambiguous in ERP.")
    return matches

def encode(value):
    from decimal import Decimal
    def scalar(item):
        if isinstance(item,Decimal): return float(item)
        raise TypeError(f"Unsupported cache value: {type(item).__name__}")
    return json.dumps(value,allow_nan=False,separators=(",",":"),default=scalar)

class AcademicCache:
    def __init__(self, config, role, assignment=None):
        self.config = dict(config)
        self.role, self.assignment = role, assignment
        self._lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._conn = sqlite3.connect(":memory:",check_same_thread=False)
        self._conn.executescript("""
            PRAGMA temp_store=MEMORY;
            CREATE TABLE branches (id TEXT PRIMARY KEY,name TEXT NOT NULL);
            CREATE TABLE students (id TEXT PRIMARY KEY,branch TEXT NOT NULL,year TEXT NOT NULL,payload TEXT NOT NULL);
            CREATE INDEX student_branch_year ON students(branch,year,id);
            CREATE TABLE records (student_id TEXT NOT NULL,sequence INTEGER NOT NULL,semester INTEGER,payload TEXT NOT NULL,PRIMARY KEY(student_id,sequence));
            CREATE INDEX record_student_semester ON records(student_id,semester);
        """)
        self.ready = False
        self.closed = False
        self.updated_at = None
        self.last_error = ""

    def refresh(self, loader=None):
        """Use a separate connection in the calling worker; publish in one transaction."""
        with self._refresh_lock:
            with self._lock:
                if self.closed:
                    raise RuntimeError("Academic session has ended.")
                config = dict(self.config)
            try:
                if loader is None:
                    from logic.db_handler import DBHandler
                    remote = DBHandler(config)
                    try:
                        snapshot = remote.read_academic_snapshot(self.role,self.assignment)
                    finally:
                        remote.close()
                else:
                    snapshot = loader(config,self.role,self.assignment)
                self.replace(*snapshot)
                return self.updated_at
            except Exception as exc:
                with self._lock:
                    self.last_error = str(exc)
                raise

    def replace(self, branches, students, records):
        # Validate and prepare before replacing the previously usable snapshot.
        scoped = allowed_branches(branches,self.role,self.assignment)
        student_rows, record_rows, ids = [], [], set()
        for row in students:
            if str(row.get("branch")) not in scoped:
                continue
            if row.get("id") is None or str(row["id"]) in ids:
                raise ValueError("Missing or duplicate public student identifier.")
            sid = str(row["id"]); ids.add(sid)
            payload = {key:row.get(key) for key in STUDENT_FIELDS}
            payload.update(id=sid,year=str(row["year"]),branch=str(row["branch"]),registration_no=sid,display_reg_no=sid,syear=str(row["year"]),
                           display_name=row.get("name"),branch_name=scoped[str(row["branch"])],current_year=str(row["year"]))
            student_rows.append((sid,str(row["branch"]),year_key(row["year"]),encode(payload)))
        for i,row in enumerate(records):
            sid = str(row.get("student_id"))
            if sid not in ids:
                continue
            semester = row.get("semester")
            payload = {k:row.get(k) for k in FEATURES}
            record_rows.append((sid,i,int(semester) if semester is not None else None,encode(payload)))
        with self._lock:
            if self.closed:
                raise RuntimeError("Academic session has ended.")
            with self._conn:
                self._conn.execute("DELETE FROM records")
                self._conn.execute("DELETE FROM students")
                self._conn.execute("DELETE FROM branches")
                self._conn.executemany("INSERT INTO branches VALUES (?,?)",[(str(k),str(v)) for k,v in scoped.items()])
                self._conn.executemany("INSERT INTO students VALUES (?,?,?,?)",student_rows)
                self._conn.executemany("INSERT INTO records VALUES (?,?,?,?)",record_rows)
            self.updated_at = datetime.now(timezone.utc).astimezone()
            self.last_error = ""
            self.ready = True

    def _read(self, sql, params=()):
        with self._lock:
            if self.closed or not self.ready:
                raise RuntimeError("Academic snapshot is not available.")
            return self._conn.execute(sql,params).fetchall()

    def get_branch_map(self):
        return dict(self._read("SELECT id,name FROM branches ORDER BY name,id"))

    def get_all_students(self):
        return [json.loads(row[0]) for row in self._read("SELECT payload FROM students ORDER BY id")]

    def get_students(self,branch,year):
        return [json.loads(row[0]) for row in self._read("SELECT payload FROM students WHERE branch=? AND year=? ORDER BY id",(str(branch),year_key(year)))]

    def get_department_students(self,branch):
        return [json.loads(row[0]) for row in self._read("SELECT payload FROM students WHERE branch=? ORDER BY id",(str(branch),))]

    def get_student(self,student_id):
        rows = self._read("SELECT payload FROM students WHERE id=?",(str(student_id),))
        return json.loads(rows[0][0]) if rows else None

    def get_training_data(self):
        return [json.loads(row[0]) for row in self._read("SELECT payload FROM records ORDER BY student_id,sequence")]

    def get_student_history(self,student_id):
        result = []
        for semester,payload in self._read("SELECT semester,payload FROM records WHERE student_id=? AND semester IS NOT NULL ORDER BY semester,sequence",(str(student_id),)):
            data=json.loads(payload)
            if all(data.get(k) is not None for k in ("cgpa","avg_attendance","backlogs")):
                result.append(dict(semester=semester,cgpa=data["cgpa"],attendance=data["avg_attendance"],backlogs=data["backlogs"]))
        return result

    def close(self):
        with self._lock:
            if not self.closed:
                self.closed=True
                self.ready=False
                self.config.clear()
                self._conn.close()
