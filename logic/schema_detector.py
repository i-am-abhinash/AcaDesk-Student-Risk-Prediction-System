"""Metadata-only discovery of the fields AcaDesk supports.

No row data is read during discovery. Unknown or ambiguous fields are left
unmapped; the setup wizard must validate the resulting mapping.
"""
import re

NUMERIC = {"tinyint", "smallint", "mediumint", "int", "integer", "bigint",
           "decimal", "numeric", "float", "double", "real"}
TEXT = {"char", "varchar", "tinytext", "text", "mediumtext", "longtext", "enum"}
KEY = NUMERIC | TEXT | {"binary", "varbinary"}

# UI key: (persisted config key, allowed SQL types, aliases in priority order)
FIELDS = {
    "tbl_student": {
        "join_student": ("col_student_pk", KEY, "student_id learner_id pupil_id student_key id registration_no roll_no"),
        "col_id": ("col_id", KEY, "registration_no registration_number reg_no roll_no roll_number admission_no student_number student_code student_id id"),
        "col_name": ("col_name", TEXT, "student_name full_name learner_name pupil_name name"),
        "join_branch": ("col_branch_join", KEY, "department_id dept_id branch_id programme_id program_id department_code branch_code"),
        "col_year": ("col_year", KEY, "current_year study_year year_of_study student_year year_id year"),
        "col_email": ("col_email", TEXT, "student_email email_address email"),
        "col_p_phone": ("col_parent_phone", KEY, "parent_phone parent_mobile guardian_phone father_phone mother_phone"),
        "col_p_email": ("col_parent_email", TEXT, "parent_email guardian_email father_email mother_email"),
    },
    "tbl_academic": {
        "join_student": ("col_student_join", KEY, "student_id learner_id pupil_id student_key registration_no registration_number reg_no roll_no"),
        "col_record_id": ("col_record_id", KEY, "record_id academic_record_id result_id performance_id id"),
        "col_semester": ("col_semester", KEY, "semester semester_no semester_number term_no term_number sem"),
        "col_attendance": ("col_att", NUMERIC, "attendance_percentage attendance_percent avg_attendance attendance_pct attendance"),
        "col_marks": ("col_marks", NUMERIC, "internal_marks avg_marks average_marks internal_score marks_percentage marks"),
        "col_cgpa": ("col_cgpa", NUMERIC, "cgpa cumulative_gpa cumulative_grade_point_average"),
        "col_sgpa": ("col_sgpa", NUMERIC, "sgpa semester_gpa semester_grade_point_average term_gpa"),
        "col_backlogs": ("col_backlogs", NUMERIC, "backlog_count backlogs failed_subject_count failed_subjects arrears_count"),
        "col_tenth": ("col_tenth", NUMERIC, "tenth_percentage tenth_pct ssc_percentage 10th_percentage tenth ssc_marks"),
        "col_inter": ("col_inter", NUMERIC, "intermediate_percentage inter_percentage inter_pct hsc_percentage 12th_percentage inter"),
        "col_diploma": ("col_diploma", NUMERIC, "diploma_percentage diploma_pct diploma"),
        "col_lab": ("col_lab_perf", NUMERIC, "lab_performance lab_marks practical_marks lab_score lab"),
        "col_mid": ("col_mid_exam", NUMERIC, "mid_exam_score mid_exam_marks mid_marks midterm_score mid_exam mid"),
        "col_assign": ("col_assign_marks", NUMERIC, "assignment_marks assignment_score assignment_percentage assignments"),
        "col_cons_abs": ("col_cons_abs", NUMERIC, "consecutive_absences continuous_absences continuous_absent absence_streak"),
        "col_leave": ("col_leave_freq", NUMERIC, "leave_frequency leave_count leaves_taken leaves"),
        "col_term_enrolled": ("col_term_units_enrolled", NUMERIC, "semester_units_enrolled term_units_enrolled semester_subjects_enrolled semester_credits_enrolled"),
        "col_term_passed": ("col_term_units_passed", NUMERIC, "semester_units_passed term_units_passed semester_subjects_passed semester_credits_passed"),
        "col_term_finalized": ("col_term_finalized", NUMERIC | TEXT, "semester_finalized term_finalized results_finalized"),
    },
    "tbl_branch": {
        "join_branch": ("col_branch_pk", KEY, "department_id dept_id branch_id programme_id program_id department_code branch_code id"),
        "col_branch_name": ("col_branch_name", TEXT, "department_name dept_name branch_name programme_name program_name name"),
    },
}
REQUIRED = {
    "tbl_student": {"join_student", "col_id", "col_name", "join_branch", "col_year"},
    "tbl_academic": {"join_student", "col_record_id", "col_attendance", "col_marks", "col_backlogs"},
    "tbl_branch": {"join_branch", "col_branch_name"},
}
MAPPING_KEYS = frozenset(FIELDS) | frozenset(
    spec[0] for group in FIELDS.values() for spec in group.values()
) | {"col_source_plan"}
TABLE_ALIASES = {
    "tbl_student": "student students tbl_student student_master student_details student_info learners pupils",
    "tbl_academic": "academic academics academic_records student_academics student_results academic_performance results performance marks semester_records semester_enrollment enrollments",
    "tbl_branch": "branch branches tbl_branch department departments dept programme programmes programs",
}

def normalize(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())

def quote_identifier(value):
    if not isinstance(value, str) or not value or "\x00" in value:
        raise ValueError("Missing or invalid database identifier")
    return chr(96) + value.replace(chr(96), chr(96)*2) + chr(96)

def flatten_mapping(results):
    mapping = {}
    for role, specs in FIELDS.items():
        group = results[role]
        mapping[role] = group.get("name") or ""
        for key, spec in specs.items():
            mapping[spec[0]] = group["columns"].get(key, {}).get("name") or ""
    from logic.schema_sources import dump_plan
    if "_source_plan" in results:
        mapping["col_source_plan"] = dump_plan(results["_source_plan"])
    return mapping

class SchemaDetector:
    def __init__(self, host, port, db, user, pwd):
        self.host, self.port, self.db, self.user, self.pwd = host, port, db, user, pwd
        self.conn = None
        self.tables, self.columns, self.foreign_keys = [], {}, []
        self.error = ""

    def connect(self):
        try:
            import mysql.connector
            self.conn = mysql.connector.connect(host=self.host, port=int(self.port),
                database=self.db, user=self.user, password=self.pwd, connect_timeout=10)
            return True, "Connected successfully"
        except Exception as exc:
            return False, str(exc)

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    def scan_schema(self):
        if not self.conn:
            return False
        cursor = self.conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME", (self.db,))
            self.tables = [row["TABLE_NAME"] for row in cursor.fetchall()]
            cursor.execute("SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE, COLUMN_KEY FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME, ORDINAL_POSITION", (self.db,))
            self.columns = {table: [] for table in self.tables}
            for row in cursor.fetchall():
                if row["TABLE_NAME"] in self.columns:
                    self.columns[row["TABLE_NAME"]].append(row)
            cursor.execute("""SELECT TABLE_NAME AS 'table', COLUMN_NAME AS 'column',
                REFERENCED_TABLE_NAME AS ref_table, REFERENCED_COLUMN_NAME AS ref_column
                FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
                WHERE REFERENCED_TABLE_SCHEMA = %s AND TABLE_SCHEMA = %s
                AND REFERENCED_TABLE_NAME IS NOT NULL""", (self.db, self.db))
            self.foreign_keys = cursor.fetchall()
            return True
        except Exception as exc:
            self.error = str(exc)
            return False
        finally:
            cursor.close()

    def _metadata(self, table, column):
        return next((c for c in self.columns.get(table, []) if c["COLUMN_NAME"] == column), None)

    def column_choices(self, table, role, key):
        types = FIELDS[role][key][1]
        return [c["COLUMN_NAME"] for c in self.columns.get(table, [])
                if c["DATA_TYPE"].lower() in types]

    def _unique_primary(self, table):
        cols = [c["COLUMN_NAME"] for c in self.columns.get(table, []) if c.get("COLUMN_KEY") == "PRI"]
        return cols[0] if len(cols) == 1 else ""

    def _match(self, table, role, key):
        _, types, aliases = FIELDS[role][key]
        aliases = [normalize(a) for a in aliases.split()]
        primary = self._unique_primary(table)
        candidates = []
        for col in self.columns.get(table, []):
            name = col["COLUMN_NAME"]
            if col["DATA_TYPE"].lower() not in types:
                continue
            if (role, key) in {("tbl_student", "join_student"), ("tbl_branch", "join_branch"), ("tbl_academic", "col_record_id")} and name == primary:
                candidates.append((100, name))
            elif normalize(name) in aliases:
                candidates.append((95-aliases.index(normalize(name)), name))
        candidates.sort(key=lambda c: (-c[0], c[1]))
        if not candidates or (len(candidates)>1 and candidates[0][0] == candidates[1][0]):
            return {"name": "", "confidence": 0}
        score, name = candidates[0]
        return {"name": name, "confidence": score}

    def map_table(self, role, table):
        columns = {k: self._match(table, role, k) for k in FIELDS[role]}
        return {"name": table, "columns": columns, "confidence": self._table_score(role, table, columns)}

    def _table_score(self, role, table, cols):
        coverage = sum(bool(cols[k]["name"]) for k in REQUIRED[role])
        if role == "tbl_academic":
            # A semester enrollment can anchor split performance tables.
            if not (cols["join_student"]["name"] and cols["col_record_id"]["name"]):
                return 0
            if not (cols["col_semester"]["name"] or any(cols[k]["name"] for k in ("col_attendance","col_marks","col_backlogs"))):
                return 0
        elif coverage < len(REQUIRED[role]) - 1:
            return 0
        named = normalize(table) in {normalize(n) for n in TABLE_ALIASES[role].split()}
        return min(100, round(65*coverage/len(REQUIRED[role])) +
                   (25 if named else 0) + min(10, sum(bool(v["name"]) for v in cols.values())))

    def _link(self, left, right):
        links = [(f["column"], f["ref_column"]) for f in self.foreign_keys
                 if f["table"] == left and f["ref_table"] == right]
        return links[0] if len(links) == 1 else None

    def detect_schema(self):
        # Rank complete role candidates jointly; declared FK relationships outrank name matches.
        options = {}
        for role in FIELDS:
            groups = [self.map_table(role, t) for t in self.tables]
            options[role] = sorted((g for g in groups if g["confidence"]),
                                   key=lambda g: (-g["confidence"], g["name"]))[:12]
        combinations = []
        for s in options["tbl_student"]:
            for a in options["tbl_academic"]:
                for b in options["tbl_branch"]:
                    names = (s["name"], a["name"], b["name"])
                    if len(set(names)) != 3:
                        continue
                    score = sum(g["confidence"] for g in (s,a,b))
                    score += 40*bool(self._link(names[1],names[0]))
                    score += 40*bool(self._link(names[0],names[2]))
                    combinations.append((score, s,a,b))
        result = {}
        if combinations:
            combinations.sort(key=lambda c: -c[0])
            best = combinations[0]
            tied = [c for c in combinations if c[0] == best[0]]
            for idx, role in enumerate(FIELDS, 1):
                group = best[idx]
                result[role] = group if len({c[idx]["name"] for c in tied}) == 1 else self.map_table(role, "")
        else:
            for role, choices in options.items():
                result[role] = choices[0] if choices and (len(choices)==1 or choices[0]["confidence"]>choices[1]["confidence"]) else self.map_table(role, "")
        s,a,b = (result[role] for role in FIELDS)
        for child, parent, child_key, parent_key in ((a,s,"join_student","join_student"),(s,b,"join_branch","join_branch")):
            link = self._link(child["name"],parent["name"])
            if link:
                child["columns"][child_key] = {"name":link[0],"confidence":100}
                parent["columns"][parent_key] = {"name":link[1],"confidence":100}
        # Public ID can legitimately equal the internal key; other data fields must not overlap.
        from logic.schema_sources import auto_plan
        result["_source_plan"] = auto_plan(self, flatten_mapping(result))
        return result

    def validate_mapping(self, mapping):
        from logic.schema_sources import parse_plan, validate_plan
        problems = validate_plan(self, mapping)
        try:
            plan = parse_plan(mapping)
        except (ValueError, TypeError):
            plan = {}
        tables = [mapping.get(role) for role in FIELDS]
        if len(set(tables)) != len(tables):
            problems.append("Student, academic and department tables must be distinct.")
        for role, specs in FIELDS.items():
            table = mapping.get(role)
            if table not in self.columns:
                problems.append(f"{role}: select an existing table")
                continue
            used = {}
            for key, (config_key, types, _) in specs.items():
                name = mapping.get(config_key)
                if not name:
                    if key in REQUIRED[role] and config_key not in plan:
                        problems.append(f"{role}: missing {key}")
                    continue
                col = self._metadata(table, name)
                if not col or col["DATA_TYPE"].lower() not in types:
                    problems.append(f"{role}: invalid {key} ({name})")
                    continue
                if name in used and {used[name], key} != {"join_student","col_id"}:
                    problems.append(f"{role}: {name} mapped to multiple fields")
                used[name] = key
            pk_key = {"tbl_student":"col_student_pk","tbl_academic":"col_record_id","tbl_branch":"col_branch_pk"}[role]
            pk = mapping.get(pk_key)
            if pk and pk != self._unique_primary(table):
                # Conservatively require a single-column primary key for deterministic joins.
                problems.append(f"{role}: {pk} must be the single-column primary key")
        for child, parent, fk, pk in (
                ("tbl_academic","tbl_student","col_student_join","col_student_pk"),
                ("tbl_student","tbl_branch","col_branch_join","col_branch_pk")):
            left, right = mapping.get(child), mapping.get(parent)
            link = self._link(left,right)
            if link and link != (mapping.get(fk),mapping.get(pk)):
                problems.append(f"{child}: mapping conflicts with declared foreign key to {parent}")
            f = self._metadata(left,mapping.get(fk))
            p = self._metadata(right,mapping.get(pk))
            if f and p:
                ft, pt = f["DATA_TYPE"].lower(),p["DATA_TYPE"].lower()
                if not (ft == pt or (ft in NUMERIC and pt in NUMERIC) or (ft in TEXT and pt in TEXT)):
                    problems.append(f"{child}: join column types do not match {parent}")
        return problems
