"""Read-only local extraction from reviewed historical ERP semester records."""
import hashlib
import hmac
import secrets
import pandas as pd
from logic.schema_detector import quote_identifier as q,NUMERIC

def read_pairs(db,period_end_column,failed_subjects_column):
    db._require_mapping()
    m=db.mapping
    if not m.get("col_semester"):
        raise ValueError("A globally sequential historical semester field is required")
    table=m["tbl_academic"]
    cols={c["COLUMN_NAME"]:c["DATA_TYPE"].lower() for c in db.detector.columns[table]}
    if cols.get(period_end_column) not in {"date","datetime","timestamp"}:
        raise ValueError("Period end must be a verified date/datetime field on the academic record")
    if cols.get(failed_subjects_column) not in NUMERIC or failed_subjects_column==m.get("col_backlogs"):
        raise ValueError("Map actual newly failed subjects for that semester, not cumulative backlogs")
    from logic.schema_detector import FIELDS
    mapped={m.get(spec[0]) for spec in FIELDS["tbl_academic"].values()}
    if failed_subjects_column in mapped:
        raise ValueError("Outcome column cannot be a mapped predictor or identifier")
    sql=(f"SELECT {db._column('s','col_student_pk')} AS student_key, {db._column('a','col_semester')} AS semester, "
         f"a.{q(period_end_column)} AS period_end, a.{q(failed_subjects_column)} AS actual_failed, {db._projection(training=True)} "
         f"FROM {db._table('tbl_academic')} a JOIN {db._table('tbl_student')} s ON "
         f"{db._column('a','col_student_join')} = {db._column('s','col_student_pk')} WHERE a.{q(period_end_column)} IS NOT NULL")
    db.conn.rollback()
    db.conn.start_transaction(consistent_snapshot=True,isolation_level="REPEATABLE READ",readonly=True)
    try:rows=db._read(sql)
    finally:db.conn.rollback()
    return pair_records(rows)

def pair_records(rows):
    """Use next completed semester only. Reject ambiguous histories."""
    from logic.risk_features import derive,MODEL_FEATURES
    if not rows:raise ValueError("No historical academic records")
    frame=pd.DataFrame(rows)
    if frame.student_key.isna().any():raise ValueError("Historical record missing student key")
    frame["semester"]=pd.to_numeric(frame.semester,errors="raise")
    if frame.semester.isna().any() or (frame.semester%1!=0).any() or not frame.semester.between(1,8).all():
        raise ValueError("Semester must be a sequential integer 1–8")
    frame["period_end"]=pd.to_datetime(frame.period_end,utc=True,errors="raise")
    frame=frame[frame.period_end<=pd.Timestamp.now(tz="UTC")].copy()
    if frame.duplicated(["student_key","semester"]).any():
        raise ValueError("Duplicate semester records: resolve repeats or export a reviewed CSV")
    secret=secrets.token_bytes(32)
    output=[]
    for key,group in frame.groupby("student_key"):
        group=group.sort_values("semester")
        if not group.period_end.is_monotonic_increasing or group.period_end.duplicated().any():
            raise ValueError("Semester dates are not strictly chronological")
        identifier=hmac.new(secret,str(key).encode(),hashlib.sha256).hexdigest()
        rows=group.to_dict("records")
        # This extraction is administrator-attested finalized historical records.
        for row in rows:row["term_finalized"]=1
        for index,(earlier,later) in enumerate(zip(rows,rows[1:])):
            if later["semester"]!=earlier["semester"]+1 or pd.isna(later["actual_failed"]):continue
            values=derive(earlier,rows[:index+1])
            values.update(student_key=identifier,observed_at=earlier["period_end"],outcome_at=later["period_end"],
                          study_year=(int(earlier["semester"])+1)//2,next_semester_failed_subjects=later["actual_failed"])
            output.append(values)
    if not output:raise ValueError("No verified consecutive semester/outcome pairs")
    return pd.DataFrame(output)
