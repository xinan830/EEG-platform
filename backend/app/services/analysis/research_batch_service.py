"""Versioned research batch execution service with dedupe, atomic publish, cancel & retry (G5)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from typing import Any
from uuid import uuid4

import numpy as np

from app.core.config import DATABASE_PATH, STORAGE_DIR
from app.models.research_batch import (
    RESEARCH_RECIPE_VERSION,
    ResearchBatchCreateRequest,
    ResearchBatchItemInput,
    ResearchBatchItemState,
    ResearchBatchSummaryResponse,
    ResearchRecipeSpec,
)
from app.models.signal_quality import SignalQualityAssessRequest
from app.persistence import connect_database
from .research_batch_execution import BatchWorkers
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.scientific.primitives import SourceLocalizationUnavailableError
from .research_batch_inputs import freeze_input, spectral_rows
from app.services.analysis.scientific_report_builder import COLUMN_DICTIONARY, build_scientific_report_bundle


def _sha256_json(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def _anon_key(raw: str, prefix: str) -> str:
    return f"{prefix}_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:12]}"


def _labels(batch_id, condition, window):
    return dict(condition_label=_anon_key(f"{batch_id}:{condition}", "cond"),
                window_key=_anon_key(f"{batch_id}:{window}", "win"))


class ResearchBatchService:
    """Executes deduplicated research recipes with staging-then-atomic-publish and crash recovery."""

    def __init__(
        self,
        recordings: Any,
        offline_preprocessing: Any,
        signal_quality_service: Any,
        *,
        database_path: Path = DATABASE_PATH,
        artifact_dir: Path | None = None,
        compute_coordinator: Any = None,
    ) -> None:
        self._recordings = recordings
        self._prep = offline_preprocessing
        self._quality = signal_quality_service
        self._workers = BatchWorkers(compute_coordinator)
        self._db_path = Path(database_path)
        self._artifact_dir = Path(artifact_dir or (STORAGE_DIR / "research-batch-artifacts"))
        self._artifact_dir.mkdir(parents=True, exist_ok=True)
        self._init_tables()

    def _connect(self) -> sqlite3.Connection:
        return connect_database(self._db_path)

    def _init_tables(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS research_batch_jobs (
                    batch_id TEXT PRIMARY KEY,
                    recipe_version TEXT NOT NULL,
                    recipe_sha256 TEXT NOT NULL,
                    recipe_json TEXT NOT NULL,
                    total_requested INTEGER NOT NULL,
                    deduplicated_count INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS research_batch_items (
                    batch_id TEXT NOT NULL,
                    item_key TEXT NOT NULL,
                    recording_id TEXT NOT NULL,
                    anonymous_recording_key TEXT NOT NULL,
                    subject_key TEXT NOT NULL,
                    session_key TEXT NOT NULL,
                    condition_label TEXT NOT NULL,
                    window_key TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    input_digest TEXT NOT NULL,
                    recipe_version TEXT NOT NULL,
                    attempt INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    failure_code TEXT,
                    failure_reason TEXT,
                    output_sha256 TEXT,
                    published_snapshot_id TEXT,
                    payload_json TEXT,
                    PRIMARY KEY (batch_id, item_key)
                )"""
            )

            conn.execute("""CREATE TABLE IF NOT EXISTS research_batch_inputs (
                batch_id TEXT, item_key TEXT, entry_json TEXT NOT NULL, PRIMARY KEY(batch_id, item_key))""")
            conn.execute("UPDATE research_batch_items SET status='failed', failure_code='INTERRUPTED' WHERE status='running'")

    def create_and_run(self, request: ResearchBatchCreateRequest) -> ResearchBatchSummaryResponse:
        batch_id = uuid4().hex[:16]
        recipe = request.recipe
        recipe_sha = _sha256_json(recipe.model_dump(mode="json"))
        now = datetime.now(timezone.utc).isoformat()

        total_requested = 0
        seen_keys: set[str] = set()
        dedup_count = 0
        unique_jobs: list[tuple[ResearchBatchItemState, ResearchBatchItemInput, float, float]] = []

        for entry in request.items:
            win_s = entry.window_start_s if entry.window_start_s is not None else recipe.window_start_s
            win_e = entry.window_end_s if entry.window_end_s is not None else recipe.window_end_s
            rec_sha = ""
            rec_exists = True
            try:
                rec = self._recordings.require_recording(entry.recording_id)
                rec_sha = str(getattr(rec, "source_sha256", "") or entry.recording_id)
            except KeyError:
                rec_exists = False
                rec_sha = entry.recording_id

            for metric in recipe.metrics:
                total_requested += 1
                error = None
                try:
                    input_digest, _, _ = freeze_input(self._recordings, recipe, entry, metric)
                except (KeyError, ValueError, SourceLocalizationUnavailableError) as exc:
                    error = str(exc)[:240]
                    input_digest = _sha256_json([recipe_sha, entry.model_dump(mode="json"), metric, "unresolved"])
                item_key = _sha256_json([input_digest, entry.subject_key, entry.session_key,
                                         entry.condition_label, entry.window_key])[:24]
                if item_key in seen_keys:
                    dedup_count += 1
                    continue
                seen_keys.add(item_key)
                init_status = "queued" if not error else ("blocked" if rec_exists else "failed")
                fail_code = ("INVALID_INPUT" if rec_exists else "RECORDING_NOT_FOUND") if error else None
                fail_reason = error
                state = ResearchBatchItemState(
                    batch_id=batch_id,
                    item_key=item_key,
                    recording_id=entry.recording_id,
                    anonymous_recording_key=_anon_key(rec_sha, "rec"),
                    subject_key=_anon_key(entry.subject_key, "subject"),
                    session_key=_anon_key(entry.session_key, "session"),
                    **_labels(batch_id, entry.condition_label, entry.window_key),
                    metric=metric,
                    input_digest=input_digest,
                    recipe_version=recipe.recipe_version,
                    attempt=1,
                    status=init_status,  # type: ignore[arg-type]
                    failure_code=fail_code,
                    failure_reason=fail_reason,
                )
                unique_jobs.append((state, entry, win_s, win_e))

        with self._connect() as conn:
            conn.execute(
                "INSERT INTO research_batch_jobs VALUES (?, ?, ?, ?, ?, ?, ?)",
                (batch_id, recipe.recipe_version, recipe_sha, recipe.model_dump_json(), total_requested, dedup_count, now),
            )
            for state, entry, _, _ in unique_jobs:
                conn.execute("INSERT INTO research_batch_inputs VALUES (?, ?, ?)",
                             (batch_id, state.item_key, entry.model_dump_json()))
                self._upsert_item(conn, state, None)

        if request.execute_immediately:
            queued = [(s, e, ws, we) for s, e, ws, we in unique_jobs if s.status == "queued"]
            with ThreadPoolExecutor(max_workers=min(request.max_workers, max(1, len(queued)))) as pool:
                futs = [pool.submit(self._execute_one, batch_id, recipe, s, e, ws, we) for s, e, ws, we in queued]
                for f in futs:
                    f.result()

        return self.get_summary(batch_id)

    def cancel_batch(self, batch_id: str) -> ResearchBatchSummaryResponse:
        with self._connect() as conn:
            conn.execute(
                "UPDATE research_batch_items SET status='cancelled', failure_code='CANCELLED', failure_reason='批次已取消' WHERE batch_id=? AND status IN ('queued','running')",
                (batch_id,),
            )
        self._workers.cancel(batch_id)
        return self.get_summary(batch_id)

    def retry_failed(self, batch_id: str) -> ResearchBatchSummaryResponse:
        with self._connect() as conn:
            job = conn.execute("SELECT recipe_json FROM research_batch_jobs WHERE batch_id=?", (batch_id,)).fetchone()
            if job is None:
                raise KeyError("research batch not found")
            recipe = ResearchRecipeSpec.model_validate_json(job["recipe_json"])
            rows = conn.execute("SELECT i.*, x.entry_json FROM research_batch_items i JOIN research_batch_inputs x USING(batch_id,item_key) WHERE i.batch_id=? AND i.status IN ('failed','queued')", (batch_id,)).fetchall()
        for r in rows:
            st = ResearchBatchItemState(
                batch_id=batch_id, item_key=r["item_key"], recording_id=r["recording_id"],
                anonymous_recording_key=r["anonymous_recording_key"], subject_key=r["subject_key"],
                session_key=r["session_key"], condition_label=r["condition_label"], window_key=r["window_key"],
                metric=r["metric"], input_digest=r["input_digest"], recipe_version=r["recipe_version"],
                attempt=int(r["attempt"]) + 1, status="queued",
            )
            entry = ResearchBatchItemInput.model_validate_json(r["entry_json"])
            start = recipe.window_start_s if entry.window_start_s is None else entry.window_start_s
            end = recipe.window_end_s if entry.window_end_s is None else entry.window_end_s
            self._execute_one(batch_id, recipe, st, entry, start, end)
        return self.get_summary(batch_id)

    def _execute_one(
        self, batch_id: str, recipe: ResearchRecipeSpec, state: ResearchBatchItemState,
        entry: ResearchBatchItemInput, win_s: float, win_e: float,
    ) -> None:
        with self._workers.register(batch_id) as control:
            self._run_claimed(batch_id, recipe, state, entry, win_s, win_e, control)

    def _run_claimed(self, batch_id, recipe, state, entry, win_s, win_e, control):
        with self._connect() as conn:
            claimed = conn.execute("""UPDATE research_batch_items SET status='running',
                    attempt=attempt+CASE WHEN status='failed' THEN 1 ELSE 0 END,
                    failure_code=NULL, failure_reason=NULL
                    WHERE batch_id=? AND item_key=? AND status IN ('queued','failed')""",
                    (batch_id, state.item_key))
            if not claimed.rowcount:
                return
            attempt = conn.execute("SELECT attempt FROM research_batch_items WHERE batch_id=? AND item_key=?",
                                   (batch_id, state.item_key)).fetchone()["attempt"]
        running = state.model_copy(update={"status": "running", "attempt": attempt})
        staging_path = self._artifact_dir / f"{batch_id}_{running.item_key}.staging"
        final_path = staging_path.with_suffix(".json")
        try:
            check = control.check_cancelled
            with self._workers.admit(check):
                check()
                rows = self._run_metric(recipe, running, entry, win_s, win_e, check)
                check()
            raw = json.dumps(rows, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
            sha = hashlib.sha256(raw).hexdigest()
            staging_path.write_bytes(raw)
            current, _, _ = freeze_input(self._recordings, recipe, entry, state.metric)
            if current != running.input_digest:
                raise ValueError("输入快照已变化，需重新创建批次")
            done = running.model_copy(update={"status": "succeeded", "output_sha256": sha,
                "published_snapshot_id": f"snap_{sha[:12]}", "failure_code": None, "failure_reason": None})
            with self._connect() as conn:
                if self._claim_publication(conn, running):
                    os.replace(staging_path, final_path)
                    self._upsert_item(conn, done, rows)
        except Exception as exc:
            blocked = isinstance(exc, (IcaReviewError, ValueError))
            failed = running.model_copy(update={"status": "blocked" if blocked else "failed",
                "failure_code": getattr(exc, "code", type(exc).__name__), "failure_reason": str(exc)[:300]})
            with self._connect() as conn:
                if self._claim_publication(conn, running):
                    final_path.unlink(missing_ok=True)
                    self._upsert_item(conn, failed, None)
        finally:
            staging_path.unlink(missing_ok=True)

    @staticmethod
    def _claim_publication(conn, state):
        # This transaction serializes publication with cancellation, including across connections.
        return conn.execute("""UPDATE research_batch_items SET status=status
            WHERE batch_id=? AND item_key=? AND attempt=? AND status='running'""",
            (state.batch_id, state.item_key, state.attempt)).rowcount

    def _run_metric(
        self, recipe: ResearchRecipeSpec, state: ResearchBatchItemState,
        entry: ResearchBatchItemInput, win_s: float, win_e: float, check,
    ) -> list[dict[str, Any]]:
        current, side, target = freeze_input(self._recordings, recipe, entry, state.metric)
        if current != state.input_digest:
            raise ValueError("输入快照已变化，需重新创建批次")
        if state.metric == "signal_quality":
            q_resp = self._quality.assess(
                entry.recording_id,
                SignalQualityAssessRequest(
                    start_s=win_s, end_s=win_e, montage_id=entry.montage_id,
                    low_hz=recipe.low_hz, high_hz=recipe.high_hz, notch_hz=recipe.notch_hz,
                    preprocessing=recipe.preprocessing,
                ), check_cancelled=check,
            )
            if not q_resp.channels:
                raise ValueError("无有效质量通道")
            cov = float(np.mean([c.effective_coverage_ratio for c in q_resp.channels]))
            duration = float(np.mean([c.effective_duration_s for c in q_resp.channels]))
            return [{
                "subject_key": state.subject_key, "session_key": state.session_key,
                "condition_label": state.condition_label, "window_key": state.window_key,
                "recording_anon_key": state.anonymous_recording_key, "start_s": win_s, "end_s": win_e,
                "metric": "signal_quality", "channel_or_edge": "all_channels", "band": "broadband",
                "value": cov, "unit": "ratio", "status": "succeeded",
                "effective_duration_s": duration,
                "missing_reason": "", "input_digest": state.input_digest,
            }]
        return spectral_rows(self._recordings, self._prep, state, entry, side, target, check)

    def get_summary(self, batch_id: str) -> ResearchBatchSummaryResponse:
        with self._connect() as conn:
            job = conn.execute("SELECT * FROM research_batch_jobs WHERE batch_id=?", (batch_id,)).fetchone()
            if job is None:
                raise KeyError("research batch not found")
            if job["recipe_version"] != RESEARCH_RECIPE_VERSION:
                raise ValueError("不支持的配方版本")
            snapshots = {row["item_key"]: json.loads(row["entry_json"]) for row in conn.execute(
                "SELECT item_key,entry_json FROM research_batch_inputs WHERE batch_id=?", (batch_id,))}
            rows = conn.execute("SELECT * FROM research_batch_items WHERE batch_id=? ORDER BY subject_key, window_key, metric, item_key", (batch_id,)).fetchall()

        counts = {k: 0 for k in ("queued", "running", "succeeded", "failed", "blocked", "cancelled")}
        items: list[ResearchBatchItemState] = []
        report_rows: list[dict[str, Any]] = []
        non_comp: list[str] = []

        for r in rows:
            st = ResearchBatchItemState(
                batch_id=r["batch_id"], item_key=r["item_key"], recording_id=r["recording_id"],
                anonymous_recording_key=r["anonymous_recording_key"], subject_key=r["subject_key"],
                session_key=r["session_key"], condition_label=r["condition_label"], window_key=r["window_key"],
                metric=r["metric"], input_digest=r["input_digest"], recipe_version=r["recipe_version"],
                attempt=int(r["attempt"]), status=r["status"], failure_code=r["failure_code"],
                failure_reason=r["failure_reason"], output_sha256=r["output_sha256"],
                published_snapshot_id=r["published_snapshot_id"],
            )
            snapshot = snapshots.get(st.item_key)
            # Rebuild labels from private input even for legacy snapshots with plaintext labels.
            source = snapshot or r
            labels = _labels(batch_id, source["condition_label"], source["window_key"])
            st = st.model_copy(update=labels)
            counts[st.status] += 1
            items.append(st)
            context = {**labels, "window_digest": _sha256_json([st.anonymous_recording_key, snapshot, job["recipe_sha256"]])}
            if snapshot:
                context.update(montage_digest=_sha256_json(snapshot.get("montage_id")),
                               comparison_start_s=snapshot.get("comparison_start_s"))
            if st.status == "succeeded":
                if not r["payload_json"] or hashlib.sha256(r["payload_json"].encode()).hexdigest() != st.output_sha256:
                    raise ValueError("冻结结果摘要不一致，已阻止导出")
                for pr in json.loads(r["payload_json"]):
                    pr.update(context)
                    pr["output_sha256"] = st.output_sha256
                    report_rows.append(pr)
            else:
                non_comp.append(f"{st.window_key}/{st.metric}:{st.status}({st.failure_code or ''})")
                report_rows.append({**context,
                    "subject_key": st.subject_key, "session_key": st.session_key,
                    "recording_anon_key": st.anonymous_recording_key, "metric": st.metric, "band": "",
                    "channel_or_edge": "all_channels", "value": None, "unit": "", "status": st.status,
                    "effective_duration_s": None, "missing_reason": st.failure_code or st.status,
                    "input_digest": st.input_digest, "output_sha256": "",
                })

        long_csv, wide_csv, sidecar_json, report_html, report_md, export_sha = build_scientific_report_bundle(
            batch_id=batch_id, recipe_version=str(job["recipe_version"]), recipe_sha256=str(job["recipe_sha256"]),
            rows=report_rows,
            methods_summary="Welch 频带平均谱密度 / RBP (1–50 Hz 五频段分母)；同录音 B−A；质量覆盖率和时长为通道均值。频谱有效时长为各导有限样本时长最小值。",
            limitations=["单人/夹具批处理不构成群体统计推断", "不含临床诊断或疗效宣称"],
            non_comparable_reasons=non_comp,
        )
        return ResearchBatchSummaryResponse(
            batch_id=batch_id, recipe_version=str(job["recipe_version"]), recipe_sha256=str(job["recipe_sha256"]),
            total_requested=int(job["total_requested"]), deduplicated_count=int(job["deduplicated_count"]),
            unique_item_count=len(items), status_counts=counts, items=items,
            long_csv=long_csv, wide_csv=wide_csv, column_dictionary=[dict(c) for c in COLUMN_DICTIONARY],
            sidecar_json=sidecar_json, report_html=report_html, report_markdown=report_md, export_sha256=export_sha,
        )

    @staticmethod
    def _upsert_item(conn: sqlite3.Connection, st: ResearchBatchItemState, payload: list[dict[str, Any]] | None) -> None:
        conn.execute(
            """INSERT OR REPLACE INTO research_batch_items
               (batch_id, item_key, recording_id, anonymous_recording_key, subject_key, session_key,
                condition_label, window_key, metric, input_digest, recipe_version, attempt, status,
                failure_code, failure_reason, output_sha256, published_snapshot_id, payload_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (st.batch_id, st.item_key, st.recording_id, st.anonymous_recording_key, st.subject_key, st.session_key,
             st.condition_label, st.window_key, st.metric, st.input_digest, st.recipe_version, st.attempt, st.status,
             st.failure_code, st.failure_reason, st.output_sha256, st.published_snapshot_id,
             json.dumps(payload, ensure_ascii=False, sort_keys=True) if payload is not None else None),
        )
