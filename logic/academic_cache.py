"""Session-scoped, local SQLite academic snapshot.

A single in-memory SQLite database is shared by the authenticated desktop
session. An optional password-encrypted restart snapshot stores only authorized
academic records. Read transactions never contact the ERP.
"""
import json
import hashlib
import sqlite3
import threading
from datetime import datetime, timezone

CACHE_KEY = "_academic_session"
YEAR_NAMES = {"first year":"1","second year":"2","third year":"3","fourth year":"4",
              "1st year":"1","2nd year":"2","3rd year":"3","4th year":"4"}
FEATURES = ("avg_attendance","avg_marks","cgpa","backlogs","tenth","inter","diploma",
            "lab_performance","mid_exam_score","assignment_marks","consecutive_absences","leave_frequency")
from logic.risk_features import RAW_EXTRA, DERIVED, derive
STUDENT_FIELDS = ("id","name","year","branch","email","parent_email","parent_phone","semester")+RAW_EXTRA+FEATURES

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
        if type(item).__module__.startswith("numpy") and hasattr(item,"item"): return item.item()
        raise TypeError(f"Unsupported cache value: {type(item).__name__}")
    return json.dumps(value,allow_nan=False,separators=(",",":"),default=scalar)

class AcademicCache:
    def __init__(self, config, role, assignment=None):
        self.config = dict(config)
        self.role, self.assignment = role, assignment
        self._lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._prediction_lock = threading.RLock()
        self._store_lock = threading.RLock()
        self._generation = 0
        self._digest = None
        self.store = None
        self.model_dir = None
        self.persistence_error = ""
        self.restored = False
        self._conn = sqlite3.connect(":memory:",check_same_thread=False)
        self._conn.executescript("""
            PRAGMA temp_store=MEMORY;
            CREATE TABLE branches (id TEXT PRIMARY KEY,name TEXT NOT NULL);
            CREATE TABLE students (id TEXT PRIMARY KEY,branch TEXT NOT NULL,year TEXT NOT NULL,payload TEXT NOT NULL);
            CREATE INDEX student_branch_year ON students(branch,year,id);
            CREATE TABLE records (student_id TEXT NOT NULL,sequence INTEGER NOT NULL,semester INTEGER,payload TEXT NOT NULL,PRIMARY KEY(student_id,sequence));
            CREATE INDEX record_student_semester ON records(student_id,semester);
            CREATE TABLE predictions (cache_key TEXT PRIMARY KEY,payload TEXT NOT NULL);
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
                self.restored = False
                self._persist()
                return self.updated_at
            except Exception as exc:
                with self._lock:
                    self.last_error = str(exc)
                raise

    def replace(self, branches, students, records, saved_at=None):
        # Validate and prepare before replacing the previously usable snapshot.
        scoped = allowed_branches(branches,self.role,self.assignment)
        student_rows, record_rows, ids = [], [], set()
        history_by_student={}
        for record in records:
            history_by_student.setdefault(str(record.get("student_id")),[]).append(record)
        for row in students:
            if str(row.get("branch")) not in scoped:
                continue
            if row.get("id") is None or str(row["id"]) in ids:
                raise ValueError("Missing or duplicate public student identifier.")
            sid = str(row["id"]); ids.add(sid)
            payload = {key:row.get(key) for key in STUDENT_FIELDS}
            payload.update(id=sid,year=str(row["year"]),branch=str(row["branch"]),registration_no=sid,display_reg_no=sid,syear=str(row["year"]),
                           display_name=row.get("name"),branch_name=scoped[str(row["branch"])],current_year=str(row["year"]))
            payload.update({k:v for k,v in derive(payload,history_by_student.get(sid,[])).items() if k in DERIVED})
            student_rows.append((sid,str(row["branch"]),year_key(row["year"]),encode(payload)))
        for i,row in enumerate(records):
            sid = str(row.get("student_id"))
            if sid not in ids:
                continue
            semester = row.get("semester")
            payload = {k:row.get(k) for k in FEATURES+RAW_EXTRA}
            record_rows.append((sid,i,int(semester) if semester is not None else None,encode(payload)))
        digest=hashlib.sha256(encode([sorted(scoped.items()),sorted(student_rows),sorted((sid,semester if semester is not None else -1,payload) for sid,_,semester,payload in record_rows)]).encode()).hexdigest()
        with self._lock:
            if self.closed:
                raise RuntimeError("Academic session has ended.")
            with self._conn:
                if digest != self._digest:
                    self._conn.execute("DELETE FROM predictions")
                self._conn.execute("DELETE FROM records")
                self._conn.execute("DELETE FROM students")
                self._conn.execute("DELETE FROM branches")
                self._conn.executemany("INSERT INTO branches VALUES (?,?)",[(str(k),str(v)) for k,v in scoped.items()])
                self._conn.executemany("INSERT INTO students VALUES (?,?,?,?)",student_rows)
                self._conn.executemany("INSERT INTO records VALUES (?,?,?,?)",record_rows)
            if digest != self._digest:
                self._generation += 1
                self._digest = digest
            self.updated_at = datetime.fromtimestamp(saved_at,timezone.utc).astimezone() if saved_at is not None else datetime.now(timezone.utc).astimezone()
            self.last_error = ""
            self.ready = True

    def attach_store(self, college, username, password, directory=None):
        from logic.snapshot_store import SnapshotStore, scope_digest
        with self._lock:
            if self.closed:
                raise RuntimeError("Academic session has ended.")
            scope=scope_digest(self.config,college,username,self.role,self.assignment)
        store=SnapshotStore(scope,password,directory)
        with self._lock:
            if self.closed:
                store.close()
                raise RuntimeError("Academic session has ended.")
            self.store=store

    def restore(self):
        with self._lock:
            if not self.store or self.closed:
                return False
            try:
                obj=self.store.load()
                if not obj:
                    return False
                self.replace(obj["branches"],obj["students"],obj["records"],saved_at=obj["saved_at"])
                self.restored=True
                return True
            except Exception as exc:
                self.persistence_error=f"Saved snapshot unavailable: {type(exc).__name__}"
                return False

    def _persist(self):
        # Do not block view reads on encryption or filesystem writes.
        with self._store_lock:
            try:
                with self._lock:
                    if self.closed or not self.store or not self.ready:
                        return
                    store=self.store
                    branches=self.get_branch_map()
                    students=self.get_all_students()
                    records=[]
                    for sid,semester,payload in self._read("SELECT student_id,semester,payload FROM records ORDER BY student_id,sequence"):
                        row=json.loads(payload)
                        row.update(student_id=sid,semester=semester)
                        records.append(row)
                    stamp=self.updated_at.timestamp()
                store.save(branches,students,records,stamp)
                self.persistence_error=""
            except Exception as exc:
                self.persistence_error=f"Encrypted snapshot save failed: {type(exc).__name__}"

    def disable_persistence(self):
        with self._store_lock, self._lock:
            if self.store:
                try:
                    self.store.delete()
                finally:
                    self.store.close()
                    self.store=None

    def _matches(self, rows):
        for row in rows:
            if row.get("id") is None or self.get_student(row["id"]) != row:
                return False
        return True

    def cached_prediction(self, namespace, rows, version, arguments, compute):
        """Cache genuine, unmodified snapshot rows only; simulation stays uncached."""
        with self._prediction_lock:
            with self._lock:
                if self.closed:
                    raise RuntimeError('Academic session has ended.')
                if not self.ready or not rows or not self._matches(rows):
                    generation=None
                else:
                    generation=self._generation
                    key=hashlib.sha256(encode([namespace,version,arguments,rows]).encode()).hexdigest()
                    existing=self._read("SELECT payload FROM predictions WHERE cache_key=?",(key,))
                    if existing:
                        return json.loads(existing[0][0])
            result=compute()
            if generation is not None:
                try:
                    payload=encode(result)
                except (ValueError,TypeError):
                    return result
                with self._lock:
                    if not self.closed and self._generation==generation:
                        with self._conn:
                            self._conn.execute("INSERT OR REPLACE INTO predictions VALUES (?,?)",(key,payload))
                            # Bound cache storage; individual reports and batch summaries share it.
                            self._conn.execute("DELETE FROM predictions WHERE rowid IN (SELECT rowid FROM predictions ORDER BY rowid DESC LIMIT -1 OFFSET 20000)")
                        return json.loads(payload)
            return result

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
        with self._store_lock, self._lock:
            if not self.closed:
                self.closed=True
                self.ready=False
                self.config.clear()
                if self.store:
                    self.store.close()
                    self.store=None
                self._conn.close()
