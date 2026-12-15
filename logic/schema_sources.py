"""Conservative relationship-based mapping for distributed ERP fields.

Only allowlisted scalar fields are projected. Foreign key paths are reconstructed
from current metadata; no stored SQL or user-supplied SQL is accepted.
"""
import json
from logic.schema_detector import FIELDS, normalize, quote_identifier as q, NUMERIC, TEXT

PLAN_KEY = "col_source_plan"
STATIC = {"col_tenth", "col_inter", "col_diploma", "col_email", "col_parent_email", "col_parent_phone"}
TEMPORAL = {"col_att", "col_marks", "col_cgpa", "col_sgpa", "col_backlogs", "col_lab_perf", "col_mid_exam", "col_assign_marks", "col_cons_abs", "col_leave_freq"}
SUPPORTED = STATIC | TEMPORAL | {"col_year"}
SPECS = {spec[0]: spec for group in FIELDS.values() for spec in group.values()}

def parse_plan(mapping):
    raw = mapping.get(PLAN_KEY)
    if not raw:
        return {}
    plan = json.loads(raw)
    if not isinstance(plan, dict) or set(plan) - SUPPORTED:
        raise ValueError("Invalid distributed ERP field plan")
    return plan

def dump_plan(plan):
    return json.dumps(plan, sort_keys=True, separators=(",", ":")) if plan else ""

def _edges(detector, table):
    # Composite or parallel FK relationships are not inferred as single joins.
    pairs = {}
    for f in detector.foreign_keys:
        pairs.setdefault((f["table"], f["ref_table"]), []).append(f)
    for (child, parent), links in sorted(pairs.items()):
        if len(links) != 1 or child == parent:
            continue
        f = links[0]
        if f["ref_column"] != detector._unique_primary(parent):
            continue
        if table == child:
            yield [parent, f["column"], f["ref_column"]], "lookup"
        if table == parent:
            yield [child, f["ref_column"], f["column"]], "dependent"

def _paths(detector, root, excluded, depth=2):
    def walk(table, path, seen):
        if len(path) == depth:
            return
        for edge, direction in _edges(detector, table):
            nxt = edge[0]
            if nxt in seen or nxt in excluded:
                continue
            new = path+[edge]
            yield new
            # Never walk back down from a shared lookup (year, course, etc.)
            # into an unrelated student or cohort record.
            if direction == "dependent":
                yield from walk(nxt,new,seen|{nxt})
    if root:
        yield from walk(root, [], {root})

def _valid_columns(detector, table, key):
    _, types, aliases = SPECS[key]
    aliases = aliases.split()
    name = normalize(table)
    if key == "col_parent_email" and any(x in name for x in ("parent","guardian")):
        aliases += ["email","email_address"]
    if key == "col_parent_phone" and any(x in name for x in ("parent","guardian")):
        aliases += ["phone","mobile","phone_number","mobile_number"]
    if key == "col_email" and any(x in name for x in ("parent","guardian","faculty","staff","teacher","hod")):
        return []
    if key == "col_year" and name in {"years","year","studyyears","academicyears","yearofstudy"}:
        aliases = ["year_name","name","label","year_number","study_year","year"]
        types = NUMERIC | TEXT
    elif key == "col_year":
        return []
    scores = {normalize(alias): 95-i for i,alias in enumerate(aliases)}
    return [(c["COLUMN_NAME"],scores[normalize(c["COLUMN_NAME"])]) for c in detector.columns.get(table,[])
            if c["DATA_TYPE"].lower() in types and normalize(c["COLUMN_NAME"]) in scores]

def choices(detector, mapping, key):
    """Return ranked candidates with a deterministic source descriptor."""
    if key not in SUPPORTED:
        return []
    student, academic, branch = (mapping.get(k) for k in ("tbl_student","tbl_academic","tbl_branch"))
    candidates = []
    if key in STATIC:
        # Prior education may be stored on the student row itself.
        if key in {"col_tenth","col_inter","col_diploma"}:
            for col,score in _valid_columns(detector,student,key):
                candidates.append((score+20,{"root":"s","path":[],"column":col,"period":None}))
        roots = [("s",student,{academic,branch})]
    elif key == "col_year":
        roots = [("s",student,{academic,branch})]
    else:
        roots = [("a",academic,{student,branch}),("s",student,{academic,branch})]
    for root, table, excluded in roots:
        for path in _paths(detector,table,excluded):
            target = path[-1][0]
            if key in TEMPORAL and not all(any(f["table"]==edge[0] and f["ref_table"]==(table if i==0 else path[i-1][0]) and f["column"]==edge[2] and f["ref_column"]==edge[1] for f in detector.foreign_keys) for i,edge in enumerate(path)):
                continue
            # A lookup for year must use the exact mapped FK, not an unrelated year.
            if key == "col_year":
                if len(path)!=1 or path[0][1]!=mapping.get("col_year"):
                    continue
                if not any(f["table"]==table and f["ref_table"]==target and f["column"]==path[0][1] and f["ref_column"]==path[0][2] for f in detector.foreign_keys):
                    continue
            period = None
            if key in TEMPORAL and root == "s":
                # A student-level record is not sufficient evidence of the academic period.
                if not mapping.get("col_semester"):
                    continue
                period_options = []
                for i,edge in enumerate(path):
                    match = detector._match(edge[0],"tbl_academic","col_semester")["name"]
                    if match:
                        period_options.append([i,match])
                if len(period_options)!=1:
                    continue
                period = period_options[0]
            for col, score in _valid_columns(detector,target,key):
                # Avoid staff identifiers and names through indirect paths.
                candidates.append((score + (15 if root=="a" else 0) - 10*len(path),
                    {"root":root,"path":path,"column":col,"period":period}))
    # Eliminate identical plans, but preserve different paths for manual review.
    distinct = {}
    for score, plan in candidates:
        token = json.dumps(plan,sort_keys=True)
        distinct[token] = (score,plan)
    return sorted(distinct.values(),key=lambda x:(-x[0],json.dumps(x[1],sort_keys=True)))

def auto_plan(detector,mapping):
    result = {}
    for key in sorted(SUPPORTED):
        if mapping.get(key) and key!="col_year":
            continue
        ranked = choices(detector,mapping,key)
        if ranked and (len(ranked)==1 or ranked[0][0]>ranked[1][0]):
            result[key]=ranked[0][1]
    return result

def validate_plan(detector,mapping):
    try:
        plan = parse_plan(mapping)
    except (TypeError,ValueError) as exc:
        return [str(exc)]
    problems=[]
    year_fk = any(f["table"] == mapping.get("tbl_student") and f["column"] == mapping.get("col_year") for f in detector.foreign_keys)
    if year_fk and "col_year" not in plan:
        problems.append("col_year: a foreign-key year must have a reviewed year lookup source")
    for key, source in plan.items():
        if mapping.get(key) and key!="col_year":
            problems.append(f"{key}: direct and related source both selected")
        elif not any(source==candidate for _,candidate in choices(detector,mapping,key)):
            problems.append(f"{key}: related source no longer matches ERP metadata")
    return problems

def describe(plan):
    return " / ".join([plan["root"]]+[edge[0] for edge in plan["path"]])+"."+plan["column"]+(" (same semester)" if plan["period"] is not None else "")

def expression(mapping,key,alias):
    plan = parse_plan(mapping).get(key)
    if not plan:
        return f"{alias}.{q(mapping[key])}" if mapping.get(key) else "NULL"
    root = plan["root"]
    path = plan["path"]
    if not path:
        return f"{root}.{q(plan['column'])}"
    first = path[0]
    joins = f"{q(first[0])} j0"
    predicates = [f"j0.{q(first[2])} = {root}.{q(first[1])}"]
    for i,(table,left,right) in enumerate(path[1:],1):
        joins += f" JOIN {q(table)} j{i} ON j{i}.{q(right)} = j{i-1}.{q(left)}"
    if plan["period"] is not None:
        i,col = plan["period"]
        predicates.append(f"j{i}.{q(col)} = a.{q(mapping['col_semester'])}")
    value = f"j{len(path)-1}.{q(plan['column'])}"
    # Multiple matching records are ambiguous, not an excuse to select a random one.
    # MAX is used only when there is exactly one matching row.
    return f"(SELECT CASE WHEN COUNT(*) = 1 THEN MAX({value}) ELSE NULL END FROM {joins} WHERE {' AND '.join(predicates)})"
