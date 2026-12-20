"""PostgreSQL transactions for snapshots, approvals, and audit records."""

import logging
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .data import DataError, profile, restore, snapshot
from .operations import PlanBody, analyze, transform, validate_analysis

logger = logging.getLogger(__name__)


class MissingRecord(LookupError):
    pass


class Conflict(RuntimeError):
    pass


class Store:
    def __init__(self, url):
        self.url = url

    def connect(self):
        return psycopg.connect(self.url, row_factory=dict_row)

    def initialize(self):
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(84512061)")
            conn.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))

    def datasets(self):
        with self.connect() as conn:
            return conn.execute("SELECT * FROM datasets ORDER BY created_at DESC").fetchall()

    def upload(self, name, size, frame, definitions=None):
        dataset_id = uuid4()
        with self.connect() as conn:
            dataset = conn.execute(
                "INSERT INTO datasets (id,name,source_bytes) VALUES (%s,%s,%s) RETURNING *",
                (dataset_id, name, size),
            ).fetchone()
            self.insert_version(conn, dataset_id, 1, None, snapshot(frame), profile(frame), "Original upload")
            for column, definition in (definitions or {}).items():
                self.write_definition(conn, dataset_id, 1, column, definition)
            self.log(conn, dataset_id, None, 1, 1, "uploaded", 0, {"label": "Dataset uploaded"})
            return dataset

    def insert_version(self, conn, dataset_id, version, parent, content, metadata, label):
        conn.execute(
            "INSERT INTO versions (dataset_id,version,parent_version,content,digest,profile,label) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (dataset_id, version, parent, content, sha256(content).hexdigest(), Jsonb(metadata), label),
        )

    def get_version(self, conn, dataset_id, version, content=False):
        query = (
            "SELECT v.dataset_id,v.version,v.parent_version,v.digest,v.profile,v.label,v.created_at,"
            "d.current_version,d.name,d.source_bytes" + (",v.content " if content else " ") +
            "FROM versions v JOIN datasets d ON d.id=v.dataset_id "
            "WHERE v.dataset_id=%s AND v.version=COALESCE(%s,d.current_version)"
        )
        result = conn.execute(query, (dataset_id, version)).fetchone()
        if not result:
            raise MissingRecord("Dataset version was not found.")
        return result

    def version(self, dataset_id, version=None, content=False):
        with self.connect() as conn:
            return self.get_version(conn, dataset_id, version, content)

    def versions(self, dataset_id):
        with self.connect() as conn:
            self.get_version(conn, dataset_id, None)
            return conn.execute(
                "SELECT version,parent_version,digest,label,created_at FROM versions WHERE dataset_id=%s ORDER BY version",
                (dataset_id,),
            ).fetchall()

    def get_definitions(self, conn, dataset_id, version):
        rows = conn.execute("SELECT * FROM definitions WHERE dataset_id=%s AND version=%s",
                            (dataset_id, version)).fetchall()
        return {row["column_name"]: row["definition"] for row in rows}

    def context(self, dataset_id, version):
        with self.connect() as conn:
            saved = self.get_version(conn, dataset_id, version)
            return saved, self.get_definitions(conn, dataset_id, saved["version"])

    def write_definition(self, conn, dataset_id, version, column, definition):
        conn.execute(
            "INSERT INTO definitions (dataset_id,version,column_name,definition) VALUES (%s,%s,%s,%s) "
            "ON CONFLICT (dataset_id,version,column_name) DO UPDATE SET definition=EXCLUDED.definition",
            (dataset_id, version, column, Jsonb(definition)),
        )

    def save_definition(self, dataset_id, version, column, definition):
        with self.connect() as conn:
            head = conn.execute("SELECT current_version FROM datasets WHERE id=%s FOR UPDATE", (dataset_id,)).fetchone()
            if not head:
                raise MissingRecord("Dataset was not found.")
            if head["current_version"] != version:
                raise Conflict("Open the current version to confirm a semantic definition.")
            saved = self.get_version(conn, dataset_id, version)
            if column not in [field["name"] for field in saved["profile"]["columns"]]:
                raise DataError("Choose a column from the current dataset version.")
            self.write_definition(conn, dataset_id, version, column, definition)

    def propose(self, dataset_id, version, plan, origin, request, semantic_context=None):
        with self.connect() as conn:
            saved = self.get_version(conn, dataset_id, version, content=True)
            before = saved["profile"]
            definitions = semantic_context if semantic_context is not None else self.get_definitions(conn, dataset_id, version)
            frame = restore(saved["content"])
            if plan.operations[0].reads_only:
                validate_analysis(frame, plan.operations[0], definitions)
                preview = {"before": before, "after": None}
            else:
                preview = {"before": before, "after": profile(transform(frame, plan.operations))}
            return self.insert_plan(conn, saved, plan.model_dump()["operations"], origin, request, preview, definitions)

    def propose_restore(self, dataset_id, target, current):
        with self.connect() as conn:
            saved = self.get_version(conn, dataset_id, current)
            if current != saved["current_version"] or target >= current:
                raise Conflict("Open the current version and select an earlier version to restore.")
            earlier = self.get_version(conn, dataset_id, target)
            preview = {"before": saved["profile"], "after": earlier["profile"]}
            return self.insert_plan(conn, saved, [{"action": "restore_version", "version": target}],
                                    "manual", f"Restore contents of v{target}", preview, {})

    def insert_plan(self, conn, saved, operations, origin, request, preview, definitions):
        return conn.execute(
            "INSERT INTO plans (id,dataset_id,input_version,input_digest,origin,request,operations,preview,semantic_context) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (uuid4(), saved["dataset_id"], saved["version"], saved["digest"], origin, request,
             Jsonb(operations), Jsonb(preview), Jsonb(definitions)),
        ).fetchone()

    def decide(self, plan_id, approve):
        with self.connect() as conn:
            plan = conn.execute("SELECT * FROM plans WHERE id=%s FOR UPDATE", (plan_id,)).fetchone()
            if not plan:
                raise MissingRecord("Plan was not found.")
            if plan["status"] != "pending":
                existing = conn.execute("SELECT * FROM execution_log WHERE plan_id=%s", (plan_id,)).fetchone()
                if (approve and plan["status"] in {"executed", "failed"}) or (not approve and plan["status"] == "rejected"):
                    return existing
                raise Conflict("This plan already has a decision.")
            start = perf_counter()
            if not approve:
                status, output, detail = "rejected", None, {"label": "Plan rejected"}
            else:
                try:
                    with conn.transaction():
                        output, detail = self.execute(conn, plan)
                    status = "executed"
                except (DataError, Conflict) as exc:
                    status, output, detail = "failed", None, {"label": "Execution blocked", "error": str(exc)}
                except Exception:
                    logger.exception("Operation plan %s failed", plan_id)
                    status, output = "failed", None
                    detail = {"label": "Execution failed", "error": "The engine could not finish this operation."}
            conn.execute("UPDATE plans SET status=%s WHERE id=%s", (status, plan_id))
            return self.log(conn, plan["dataset_id"], plan_id, plan["input_version"], output,
                            status, round((perf_counter() - start) * 1000, 2), detail)

    def execute(self, conn, plan):
        dataset_id, version = plan["dataset_id"], plan["input_version"]
        operation = plan["operations"][0]
        is_restore = operation["action"] == "restore_version"
        body = None if is_restore else PlanBody.model_validate({"operations": plan["operations"]})
        read_only = body is not None and body.operations[0].reads_only
        if not read_only:
            head = conn.execute("SELECT current_version FROM datasets WHERE id=%s FOR UPDATE", (dataset_id,)).fetchone()
            if head["current_version"] != version:
                raise Conflict("This plan targets an older version. Propose it again on the current version.")
        saved = self.get_version(conn, dataset_id, version, content=True)
        detail = {"label": operation["action"].replace("_", " ").capitalize(), "input_digest": saved["digest"]}
        if saved["digest"] != plan["input_digest"] or sha256(saved["content"]).hexdigest() != saved["digest"]:
            raise Conflict("The input snapshot failed its checksum check.")
        if read_only:
            detail["result"] = analyze(restore(saved["content"]), body.operations[0], saved["profile"], plan["semantic_context"])
            return None, detail
        if is_restore:
            earlier = self.get_version(conn, dataset_id, operation["version"], content=True)
            content, metadata = earlier["content"], earlier["profile"]
            if sha256(content).hexdigest() != earlier["digest"]:
                raise Conflict("The restore snapshot failed its checksum check.")
            detail["label"] = f"Restored v{earlier['version']}"
        else:
            frame = transform(restore(saved["content"]), body.operations)
            content, metadata = snapshot(frame), profile(frame)
        if metadata != plan["preview"]["after"]:
            raise Conflict("The result differs from the approved preview. Create a fresh plan.")
        output = version + 1
        self.insert_version(conn, dataset_id, output, version, content, metadata, detail["label"])
        changed = {column for op in plan["operations"] if op["action"] in {"scale", "encode", "drop_columns"}
                   for column in op["columns"]}
        inherited = self.get_definitions(conn, dataset_id, operation["version"] if is_restore else version)
        for column, definition in inherited.items():
            if column not in changed:
                self.write_definition(conn, dataset_id, output, column, definition)
        conn.execute("UPDATE datasets SET current_version=%s WHERE id=%s", (output, dataset_id))
        detail["output_digest"] = sha256(content).hexdigest()
        return output, detail

    def log(self, conn, dataset_id, plan_id, version, output, status, duration, detail):
        return conn.execute(
            "INSERT INTO execution_log (id,dataset_id,plan_id,input_version,output_version,status,duration_ms,detail) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (uuid4(), dataset_id, plan_id, version, output, status, duration, Jsonb(detail)),
        ).fetchone()

    def history(self, dataset_id):
        with self.connect() as conn:
            self.get_version(conn, dataset_id, None)
            return conn.execute(
                "SELECT e.*, p.origin,p.request,p.operations,p.preview,p.semantic_context FROM execution_log e "
                "LEFT JOIN plans p ON p.id=e.plan_id WHERE e.dataset_id=%s ORDER BY e.created_at DESC,e.id",
                (dataset_id,),
            ).fetchall()

    def pending(self, dataset_id, version):
        with self.connect() as conn:
            self.get_version(conn, dataset_id, version)
            return conn.execute("SELECT * FROM plans WHERE dataset_id=%s AND input_version=%s "
                                "AND status='pending' ORDER BY created_at DESC LIMIT 20", (dataset_id, version)).fetchall()
