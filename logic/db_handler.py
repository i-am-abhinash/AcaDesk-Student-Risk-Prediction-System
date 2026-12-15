import sys
import os

class DBHandler:
    def __init__(self, config_dict=None):
        self.config = config_dict or {}
        from logic.academic_cache import CACHE_KEY
        self.cache = self.config.get(CACHE_KEY)
        self.last_error = ""
        self.connected = False
        self.conn = None
        self.cursor = None

        if self.cache is not None:
            self.connected = self.cache.ready and not self.cache.closed
            self.map = {}
            return
        if not self.config: return

        # Explicit saved mappings are authoritative. No guessed optional columns.
        from logic.schema_detector import FIELDS, MAPPING_KEYS
        self.mapping = {key: self.config.get(key) or "" for key in MAPPING_KEYS}
        self.map = {}
        self.last_error = ""
        self.connect()

    def connect(self):
        host = self.config.get('host', 'localhost')
        user = self.config.get('user', 'root')
        password = self.config.get('password', '')
        database = self.config.get('database', 'engineering_college')
        port = int(self.config.get('port', 3306))

        if not password:
            print(f"❌ ERP Connection Warning: No password provided for user '{user}' on {host}")
            # We still try to connect because some local dev environments might not have a password
            # but we log it clearly.

        try:
            import mysql.connector
            self.conn = mysql.connector.connect(
                host=host,
                user=user,
                password=password,
                database=database,
                port=port,
                connect_timeout=10
            )
            self.cursor = self.conn.cursor(dictionary=True)
            self.connected = True
            self._load_schema_mapping()
        except mysql.connector.Error as err:
            print(f"❌ ERP Database Connection Failed: {err.msg} (Code: {err.errno})")
            if err.errno == 1045:
                print(f"   Hint: Access denied for '{user}'@'{host}'. Please verify ERP database credentials.")
            self.connected = False
        except Exception as e:
            print(f"❌ ERP Unexpected Connection Error: {e}")
            self.connected = False

    def close(self):
        if self.cache is not None:
            # Closing a view handler must not close the shared session snapshot.
            self.connected = False
            return
        if self.cursor:
            try: self.cursor.close()
            except: pass
        if self.conn:
            try: self.conn.close()
            except: pass
        self.connected = False

    def _load_schema_mapping(self):
        from logic.schema_detector import SchemaDetector, flatten_mapping
        detector = SchemaDetector(None, None, self.config.get("database", "engineering_college"), None, None)
        detector.conn = self.conn
        self.detector = detector
        if not detector.scan_schema():
            self.last_error = detector.error or "Cannot read ERP metadata"
            return
        if not any(self.mapping.get(k) for k in ("tbl_student", "tbl_academic", "tbl_branch")):
            self.mapping = flatten_mapping(detector.detect_schema())
        self.map = {
            "tbl_student": self.mapping["tbl_student"], "tbl_academic": self.mapping["tbl_academic"],
            "tbl_branch": self.mapping["tbl_branch"], "id": self.mapping["col_id"],
            "name": self.mapping["col_name"], "year": self.mapping["col_year"],
            "join_student": self.mapping["col_student_join"], "join_branch": self.mapping["col_branch_join"],
            "branch_name": self.mapping["col_branch_name"], "att": self.mapping["col_att"],
            "marks": self.mapping["col_marks"], "backlogs": self.mapping["col_backlogs"],
            "cgpa": self.mapping["col_cgpa"], "assign_marks": self.mapping["col_assign_marks"],
            "tenth": self.mapping["col_tenth"], "inter": self.mapping["col_inter"],
            "diploma": self.mapping["col_diploma"], "lab_perf": self.mapping["col_lab_perf"],
            "mid_exam": self.mapping["col_mid_exam"], "cons_abs": self.mapping["col_cons_abs"],
            "leave_freq": self.mapping["col_leave_freq"], "parent_phone": self.mapping["col_parent_phone"],
            "parent_email": self.mapping["col_parent_email"], "email": self.mapping["col_email"],
            "col_semester": self.mapping["col_semester"],
        }

    def validate_tables(self):
        if self.cache is not None:
            return (True, "Local academic snapshot") if self.cache.ready and not self.cache.closed else (False, "Local academic snapshot unavailable")
        if not self.connected or not self.conn:
            return False, "Not connected to database."
        if not getattr(self, "detector", None) or self.detector.error:
            return False, self.last_error or "ERP metadata unavailable"
        problems = self.detector.validate_mapping(self.mapping)
        return (False, "\n".join(problems)) if problems else (True, "Valid")

    def validate_join_data(self):
        """Check that populated child tables have at least one linked parent.
        Read only a constant; never expose unrelated columns in setup previews.
        """
        self._require_mapping()
        for child, parent, fk, pk in (
            ("tbl_academic","tbl_student","col_student_join","col_student_pk"),
            ("tbl_student","tbl_branch","col_branch_join","col_branch_pk"),
        ):
            ct, pt = self._table(child), self._table(parent)
            fk_col, pk_col = self._column("c",fk), self._column("p",pk)
            has_rows = self._read(f"SELECT 1 AS present FROM {ct} c WHERE {fk_col} IS NOT NULL LIMIT 1")
            if has_rows and not self._read(f"SELECT 1 AS present FROM {ct} c JOIN {pt} p ON {fk_col} = {pk_col} LIMIT 1"):
                raise ValueError(f"{child}: no matching records in {parent}; check join columns.")
        return True

    def _require_mapping(self):
        valid, message = self.validate_tables()
        if not valid:
            raise ValueError(message)

    def _table(self, key):
        from logic.schema_detector import quote_identifier
        return quote_identifier(self.mapping[key])

    def _column(self, alias, key):
        from logic.schema_detector import quote_identifier
        return f"{alias}.{quote_identifier(self.mapping[key])}"

    def _field_expression(self, alias, key):
        from logic.schema_sources import expression
        return expression(self.mapping, key, alias)

    def _projection(self, training=False):
        # Only allowlisted fields, never SELECT * or arbitrary ERP columns.
        student = {
            "id": "col_id", "name": "col_name", "year": "col_year", "branch": "col_branch_join",
            "email": "col_email", "parent_email": "col_parent_email", "parent_phone": "col_parent_phone",
        }
        academic = {
            "avg_attendance": "col_att", "avg_marks": "col_marks", "cgpa": "col_cgpa",
            "backlogs": "col_backlogs", "tenth": "col_tenth", "inter": "col_inter",
            "diploma": "col_diploma", "lab_performance": "col_lab_perf",
            "mid_exam_score": "col_mid_exam", "assignment_marks": "col_assign_marks",
            "consecutive_absences": "col_cons_abs", "leave_frequency": "col_leave_freq",
        }
        academic.update(sgpa="col_sgpa",term_units_enrolled="col_term_units_enrolled",term_units_passed="col_term_units_passed",term_finalized="col_term_finalized")
        if not training:
            academic["semester"]="col_semester"
        fields = [] if training else [( "s", key, output) for output,key in student.items()]
        fields += [("a",key,output) for output,key in academic.items()]
        from logic.schema_detector import quote_identifier
        return ", ".join(f"{self._field_expression(alias,key)} AS {quote_identifier(output)}" for alias,key,output in fields)

    def _latest_join(self):
        s, a = self._table("tbl_student"), self._table("tbl_academic")
        pk = self._column("s","col_student_pk")
        a_id = self._column("a","col_record_id")
        a2_id = self._column("a2","col_record_id")
        order = (self._column("a2","col_semester") + " DESC, " if self.mapping.get("col_semester") else "") + a2_id + " DESC"
        return (f"FROM {s} s LEFT JOIN {a} a ON {a_id} = "
                f"(SELECT {a2_id} FROM {a} a2 WHERE {self._column('a2','col_student_join')} = {pk} ORDER BY {order} LIMIT 1)")

    def _read(self, sql, params=()):
        self._require_mapping()
        self.last_error = ""
        self.cursor.execute(sql, params)
        return self.cursor.fetchall()

    def _format_students(self, rows):
        for row in rows:
            row["registration_no"] = row["display_reg_no"] = row["id"]
            row["syear"] = row["year"] = str(row["year"])
            row["branch"] = str(row["branch"])
            for k in ("avg_attendance","avg_marks","cgpa","tenth","inter","diploma","lab_performance","mid_exam_score","assignment_marks","term_units_enrolled","term_units_passed","sgpa"):
                if row.get(k) is not None:
                    row[k] = float(row[k])
            for k in ("backlogs","consecutive_absences","leave_frequency"):
                if row.get(k) is not None:
                    row[k] = int(row[k])
        return rows

    def get_branch_map(self):
        if self.cache is not None:
            return self.cache.get_branch_map()
        try:
            self._require_mapping()
            sql = f"SELECT {self._column('b','col_branch_pk')} AS bid, {self._column('b','col_branch_name')} AS bname FROM {self._table('tbl_branch')} b"
            return {str(r["bid"]): str(r["bname"]).upper() for r in self._read(sql)}
        except Exception as exc:
            self.last_error = str(exc)
            print(f"Branch map error: {exc}")
            return {}

    def get_all_branches(self):
        return list(self.get_branch_map())

    def get_students(self, branch_id, year):
        if self.cache is not None:
            return self.cache.get_students(branch_id, year)
        try:
            self._require_mapping()
            text = str(year).strip().lower()
            year_aliases = {"first year":1,"second year":2,"third year":3,"fourth year":4,"1st year":1,"2nd year":2,"3rd year":3,"4th year":4}
            n = year_aliases.get(text, year)
            if str(n) in ("1","2","3","4"):
                i = int(n)
                variants = (str(year),str(i),("First Year","Second Year","Third Year","Fourth Year")[i-1],("1st Year","2nd Year","3rd Year","4th Year")[i-1])
            else:
                variants = (str(year),)*4
            sql = f"SELECT {self._projection()} {self._latest_join()} WHERE {self._column('s','col_branch_join')} = %s AND CAST({self._field_expression('s','col_year')} AS CHAR) IN (%s,%s,%s,%s)"
            return self._format_students(self._read(sql,(branch_id,*variants)))
        except Exception as exc:
            self.last_error = str(exc)
            print(f"Fetch students error: {exc}")
            return []

    def get_all_students(self):
        if self.cache is not None:
            return self.cache.get_all_students()
        try:
            self._require_mapping()
            return self._format_students(self._read(f"SELECT {self._projection()} {self._latest_join()}"))
        except Exception as exc:
            self.last_error = str(exc)
            print(f"Fetch all students error: {exc}")
            return []

    def get_training_data(self):
        if self.cache is not None:
            return self.cache.get_training_data()
        try:
            self._require_mapping()
            sql = f"SELECT {self._projection(training=True)} FROM {self._table('tbl_academic')} a JOIN {self._table('tbl_student')} s ON {self._column('a','col_student_join')} = {self._column('s','col_student_pk')}"
            rows = self._read(sql)
            return [{key: float(value) if value is not None else None for key,value in row.items()} for row in rows]
        except Exception as exc:
            self.last_error = str(exc)
            print(f"Fetch training data error: {exc}")
            return []

    def get_student_history(self, student_id):
        if self.cache is not None:
            return self.cache.get_student_history(student_id)
        try:
            self._require_mapping()
            if not self.mapping.get("col_semester"):
                return []
            keys = {"semester":"col_semester","cgpa":"col_cgpa","attendance":"col_att","backlogs":"col_backlogs"}
            fields = ", ".join(f"{self._field_expression('a',key)} AS {name}" for name,key in keys.items())
            sql = f"SELECT {fields} FROM {self._table('tbl_academic')} a JOIN {self._table('tbl_student')} s ON {self._column('a','col_student_join')} = {self._column('s','col_student_pk')} WHERE {self._column('s','col_id')} = %s ORDER BY {self._column('a','col_semester')}"
            rows = self._read(sql,(student_id,))
            return [dict(semester=int(row["semester"]), cgpa=float(row["cgpa"]), attendance=float(row["attendance"]), backlogs=int(row["backlogs"])) for row in rows if all(row.get(k) is not None for k in keys)]
        except Exception as exc:
            self.last_error = str(exc)
            print(f"Fetch history error: {exc}")
            return []

    def get_department_students(self, branch):
        if self.cache is not None:
            return self.cache.get_department_students(branch)
        return [r for r in self.get_all_students() if str(r["branch"]) == str(branch)]

    def get_student(self, student_id):
        if self.cache is not None:
            return self.cache.get_student(student_id)
        return next((r for r in self.get_all_students() if str(r["id"])==str(student_id)),None)

    def read_academic_snapshot(self, role, assignment=None):
        """Three bulk reads in a consistent remote transaction; never used by views."""
        from logic.academic_cache import allowed_branches
        from logic.schema_detector import quote_identifier as q
        self._require_mapping()
        if self.cache is not None:
            raise RuntimeError("Cannot reload from a local handler.")
        self.conn.rollback()
        self.conn.start_transaction(consistent_snapshot=True,isolation_level="REPEATABLE READ",readonly=True)
        try:
            branch_sql=f"SELECT {self._column('b','col_branch_pk')} AS bid, {self._column('b','col_branch_name')} AS bname FROM {self._table('tbl_branch')} b"
            branches={str(r["bid"]):str(r["bname"]).upper() for r in self._read(branch_sql)}
            scope=allowed_branches(branches,role,assignment)
            where=""
            params=()
            if role!="Admin":
                where=f" WHERE {self._column('s','col_branch_join')} = %s"
                params=(next(iter(scope)),)
            students=self._format_students(self._read(f"SELECT {self._projection()} {self._latest_join()}{where}",params))
            semester=self._field_expression("a","col_semester")
            sql=(f"SELECT {self._column('s','col_id')} AS student_id, {semester} AS semester, {self._projection(training=True)} "
                 f"FROM {self._table('tbl_academic')} a JOIN {self._table('tbl_student')} s "
                 f"ON {self._column('a','col_student_join')} = {self._column('s','col_student_pk')}{where}")
            records=self._read(sql,params)
            for row in records:
                for k in row:
                    if k not in ("student_id","semester","term_finalized") and row[k] is not None:
                        row[k]=float(row[k])
            return scope,students,records
        finally:
            self.conn.rollback()

    def _remote_operation(self, method, *args):
        # Preserve the existing intervention workflow; academic data stays local.
        if self.cache.closed:
            raise RuntimeError("Academic session has ended.")
        with self.cache._lock:
            if self.cache.closed: raise RuntimeError("Academic session has ended.")
            config=dict(self.cache.config)
        remote=DBHandler(config)
        try:
            return getattr(remote,method)(*args)
        finally:
            remote.close()

    def get_interventions(self, student_id):
        if self.cache is not None:
            if not self.cache.get_student(student_id): return []
            rows=self._remote_operation('get_interventions',student_id)
            self._visible_interventions={row['id'] for row in rows}
            return rows
        if not self.conn: return []
        try:
            sql = "SELECT id, recommendation_text, priority, status, reason, date_created FROM interventions WHERE student_id = %s ORDER BY priority ASC, date_created DESC"
            self.cursor.execute(sql, (student_id,))
            return self.cursor.fetchall()
        except Exception as e:
            print(f"Error fetching interventions: {e}")
            return []

    def save_intervention(self, student_id, text, priority, status, reason):
        if self.cache is not None:
            if not self.cache.get_student(student_id): return False
            return self._remote_operation('save_intervention',student_id,text,priority,status,reason)
        if not self.conn: return False
        try:
            sql = "INSERT INTO interventions (student_id, recommendation_text, priority, status, reason) VALUES (%s, %s, %s, %s, %s)"
            self.cursor.execute(sql, (student_id, text, priority, status, reason))
            self.conn.commit()
            return self.cursor.lastrowid
        except Exception as e:
            print(f"Error saving intervention: {e}")
            return None

    def update_intervention_status(self, intervention_id, status):
        if self.cache is not None:
            # Only intervention IDs previously displayed by this handler may be updated.
            if intervention_id not in getattr(self,'_visible_interventions',set()): return False
            return self._remote_operation('update_intervention_status',intervention_id,status)
        if not self.conn: return False
        try:
            sql = "UPDATE interventions SET status = %s WHERE id = %s"
            self.cursor.execute(sql, (status, intervention_id))
            self.conn.commit()
            return True
        except Exception as e:
            print(f"Error updating intervention status: {e}")
            return False
    def save_monthly_snapshot(self, branch_id, month_str, health_score, att_avg, cgpa_avg, risk_dist):
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS monthly_trends (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    branch_id VARCHAR(50),
                    snapshot_month VARCHAR(20),
                    health_score FLOAT,
                    att_avg FLOAT,
                    cgpa_avg FLOAT,
                    high_risk INT,
                    med_risk INT,
                    low_risk INT,
                    UNIQUE KEY unique_snapshot (branch_id, snapshot_month)
                )
            """)
            self.conn.commit()
            
            cursor.execute("""
                INSERT INTO monthly_trends (branch_id, snapshot_month, health_score, att_avg, cgpa_avg, high_risk, med_risk, low_risk)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE 
                    health_score=VALUES(health_score), 
                    att_avg=VALUES(att_avg), 
                    cgpa_avg=VALUES(cgpa_avg),
                    high_risk=VALUES(high_risk),
                    med_risk=VALUES(med_risk),
                    low_risk=VALUES(low_risk)
            """, (branch_id, month_str, health_score, att_avg, cgpa_avg, risk_dist.get('High', 0), risk_dist.get('Medium', 0), risk_dist.get('Low', 0)))
            self.conn.commit()
            return True
        except Exception as e:
            print(f"Error saving monthly snapshot: {e}")
            return False
            
    def get_monthly_trends(self, branch_id=None):
        try:
            cursor = self.conn.cursor(dictionary=True)
            if branch_id:
                cursor.execute("SELECT * FROM monthly_trends WHERE branch_id=%s ORDER BY snapshot_month ASC", (branch_id,))
            else:
                cursor.execute("SELECT * FROM monthly_trends ORDER BY snapshot_month ASC")
            return cursor.fetchall()
        except:
            return []

    def initialize_notes_table(self):
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS faculty_notes (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    student_id VARCHAR(50),
                    faculty_username VARCHAR(100),
                    department VARCHAR(50),
                    note_text TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                    status VARCHAR(20) DEFAULT 'Active'
                )
            """)
            self.conn.commit()
            return True
        except Exception as e:
            print(f"Error initializing faculty_notes: {e}")
            return False

    def create_note(self, student_id, faculty_username, department, note_text):
        try:
            cursor = self.conn.cursor()
            cursor.execute("""
                INSERT INTO faculty_notes (student_id, faculty_username, department, note_text)
                VALUES (%s, %s, %s, %s)
            """, (student_id, faculty_username, department, note_text))
            self.conn.commit()
            return True, "Note Saved Successfully"
        except Exception as e:
            return False, str(e)

    def update_note(self, note_id, note_text):
        try:
            cursor = self.conn.cursor()
            cursor.execute("UPDATE faculty_notes SET note_text=%s WHERE id=%s", (note_text, note_id))
            self.conn.commit()
            return True, "Note Updated"
        except Exception as e:
            return False, str(e)

    def delete_note(self, note_id):
        try:
            cursor = self.conn.cursor()
            cursor.execute("DELETE FROM faculty_notes WHERE id=%s", (note_id,))
            self.conn.commit()
            return True, "Note Deleted"
        except Exception as e:
            return False, str(e)

    def get_student_notes(self, student_id):
        try:
            cursor = self.conn.cursor(dictionary=True)
            cursor.execute("SELECT * FROM faculty_notes WHERE student_id=%s ORDER BY created_at DESC", (student_id,))
            return cursor.fetchall()
        except:
            return []
            
    def get_all_notes_filtered(self, department=None):
        try:
            cursor = self.conn.cursor(dictionary=True)
            if department:
                cursor.execute("SELECT * FROM faculty_notes WHERE department=%s ORDER BY created_at DESC", (department,))
            else:
                cursor.execute("SELECT * FROM faculty_notes ORDER BY created_at DESC")
            return cursor.fetchall()
        except:
            return []
