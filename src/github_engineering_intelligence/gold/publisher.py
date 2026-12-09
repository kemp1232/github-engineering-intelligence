"""Versioned snapshot publication (plan section 4, Gold steps 7-10).

Order: upload immutable objects -> validate them (HEAD size/sha256, row counts, payload
bounds, dbt result) -> manifest (put_if_absent) -> metadata ``staged`` -> ``validated`` ->
CAS of gold/current.json (If-Match previous etag, or If-None-Match for the first) ->
metadata ``published``. Readers only follow current.json, so a failure at any point leaves
them on the previous snapshot; ``reconcile_publications`` repairs metadata on the next run.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from github_engineering_intelligence.gold.dbt_runner import DbtResult
from github_engineering_intelligence.gold.reader import PointerState, read_current
from github_engineering_intelligence.gold.serialize import (
    JSON_CONTENT_TYPE,
    ObjectPayload,
    canonical_json,
)
from github_engineering_intelligence.metadata.models import CoverageWeekRow, PublicationRecord
from github_engineering_intelligence.metadata.store import MetadataStore
from github_engineering_intelligence.ops.budgets import UploadBudget
from github_engineering_intelligence.ops.failpoints import failpoint
from github_engineering_intelligence.storage.base import (
    ObjectStore,
    PreconditionFailedError,
    sha256_bytes,
)
from github_engineering_intelligence.storage.keys import (
    CURRENT_POINTER_KEY,
    snapshot_manifest_key,
)
from github_engineering_intelligence.timeutil import iso_z, utcnow

MANIFEST_VERSION = 1


class SnapshotValidationError(RuntimeError):
    def __init__(self, errors: Sequence[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = list(errors)


@dataclass(frozen=True)
class PublishOutcome:
    status: Literal["published", "cas_lost"]
    version_id: str
    manifest_key: str
    uploaded_objects: int = 0
    uploaded_bytes: int = 0
    errors: list[str] = field(default_factory=list)


def iter_refs(manifest: Mapping[str, Any]):
    """Every object reference in a manifest (state months, datasets, shards)."""
    for months in manifest.get("state", {}).values():
        yield from months.values()
    yield from manifest.get("datasets", {}).values()
    yield from manifest.get("repo_shards", {}).get("objects", {}).values()


def manifest_row_counts(manifest: Mapping[str, Any]) -> dict[str, int]:
    counts = {name: int(ref["row_count"]) for name, ref in manifest["datasets"].items()}
    for name, months in manifest["state"].items():
        counts[name] = sum(int(ref["row_count"]) for ref in months.values())
    return dict(sorted(counts.items()))


def coverage_rows_from_manifest(manifest: Mapping[str, Any]) -> list[CoverageWeekRow]:
    return [
        CoverageWeekRow(
            week_start=w["week_start"],
            ingested_hours=int(w["ingested_hours"]),
            transformed_hours=int(w["transformed_hours"]),
            verified_hours=int(w["verified_hours"]),
            verified_pct=float(w["verified_pct"]),
            status=w["status"],
        )
        for w in manifest["coverage"]["weeks"]
    ]


def folded_versions(manifest: Mapping[str, Any]) -> dict[str, int]:
    return {d: int(p["version"]) for d, p in manifest["source"]["silver_partitions"].items()}


def record_from_manifest(manifest: Mapping[str, Any], manifest_sha: str) -> PublicationRecord:
    return PublicationRecord(
        version_id=manifest["version_id"],
        manifest_key=snapshot_manifest_key(manifest["version_id"]),
        manifest_sha256=manifest_sha,
        status="staged",
        strategy=manifest["strategy"],
        created_at=manifest["created_at"],
        row_counts=manifest_row_counts(manifest),
        model_fingerprint=manifest["model_fingerprint"],
        coverage_fingerprint=manifest["coverage_fingerprint"],
        previous_version_id=manifest.get("previous_version_id"),
        run_id=manifest.get("run_id"),
    )


def validate_objects(
    store: ObjectStore,
    payloads: Sequence[ObjectPayload],
    *,
    dbt: DbtResult | None,
    expected_counts: Mapping[str, int] | None = None,
    max_payload_bytes: int | None = None,
) -> list[str]:
    errors: list[str] = []
    if dbt is not None and not dbt.ok:
        errors.append(
            f"dbt build failed: failed={dbt.failed} errored={dbt.errored} rc={dbt.returncode}"
        )
    for payload in payloads:
        info = store.head(payload.key)
        if info is None:
            errors.append(f"{payload.key}: missing after upload")
            continue
        if info.size != payload.size:
            errors.append(f"{payload.key}: size {info.size} != {payload.size}")
        stored_sha = info.sha256 or (info.metadata or {}).get("sha256")
        if stored_sha != payload.sha256:
            errors.append(f"{payload.key}: sha256 {stored_sha} != {payload.sha256}")
        if (
            max_payload_bytes is not None
            and payload.ext == "json"
            and payload.size > max_payload_bytes
        ):
            errors.append(f"{payload.key}: {payload.size} bytes above {max_payload_bytes}")
    for dataset, expected in (expected_counts or {}).items():
        actual = sum(p.row_count for p in payloads if p.dataset == dataset)
        if actual != expected:
            errors.append(f"{dataset}: payload rows {actual} != expected {expected}")
    return errors


def upload_objects(
    store: ObjectStore, payloads: Sequence[ObjectPayload], budget: UploadBudget | None
) -> tuple[int, int]:
    unique = {p.key: p for p in payloads}
    pending = [p for key, p in sorted(unique.items()) if store.head(key) is None]
    planned = sum(p.size for p in pending)
    if budget is not None and pending:
        budget.reserve(planned)
    for payload in pending:
        try:
            store.put_if_absent(
                payload.key,
                payload.path,
                content_type=payload.content_type,
                metadata={"sha256": payload.sha256},
            )
        except PreconditionFailedError:
            pass  # written concurrently; validation checks the stored content
    return len(pending), planned


def publish(
    store: ObjectStore,
    meta: MetadataStore,
    manifest: dict[str, Any],
    payloads: Sequence[ObjectPayload],
    *,
    previous_pointer: PointerState | None,
    dbt: DbtResult | None,
    budget: UploadBudget | None = None,
    expected_counts: Mapping[str, int] | None = None,
    max_payload_bytes: int | None = None,
    clock: Callable[[], datetime] = utcnow,
    log: Callable[[str], None] = lambda _: None,
) -> PublishOutcome:
    version_id = manifest["version_id"]
    manifest_key = snapshot_manifest_key(version_id)

    uploaded, uploaded_bytes = upload_objects(store, payloads, budget)
    failpoint("after_gold_upload")

    errors = validate_objects(
        store,
        payloads,
        dbt=dbt,
        expected_counts=expected_counts,
        max_payload_bytes=max_payload_bytes,
    )
    if errors:
        raise SnapshotValidationError(errors)

    manifest_bytes = canonical_json(manifest)
    manifest_sha = sha256_bytes(manifest_bytes)
    if budget is not None:
        budget.reserve(len(manifest_bytes))
    store.put_if_absent(
        manifest_key,
        manifest_bytes,
        content_type=JSON_CONTENT_TYPE,
        metadata={"sha256": manifest_sha},
    )
    meta.record_publication(record_from_manifest(manifest, manifest_sha))
    info = store.head(manifest_key)
    stored_sha = info.sha256 or (info.metadata or {}).get("sha256") if info else None
    if info is None or info.size != len(manifest_bytes) or stored_sha != manifest_sha:
        meta.set_publication_status(version_id, "staged", "failed", "manifest verification")
        raise SnapshotValidationError([f"{manifest_key}: stored manifest does not verify"])
    if not meta.set_publication_status(version_id, "staged", "validated"):
        raise SnapshotValidationError([f"publication {version_id} left the staged state"])
    failpoint("before_pointer")

    pointer_body = {
        "pointer_version": 1,
        "version_id": version_id,
        "manifest_key": manifest_key,
        "manifest_sha256": manifest_sha,
        "published_at": iso_z(clock()),
    }
    pointer_bytes = json.dumps(pointer_body, sort_keys=True, separators=(",", ":")).encode()
    try:
        if previous_pointer is None:
            store.put_if_absent(CURRENT_POINTER_KEY, pointer_bytes, content_type=JSON_CONTENT_TYPE)
        else:
            store.put_if_match(
                CURRENT_POINTER_KEY,
                pointer_bytes,
                previous_pointer.etag,
                content_type=JSON_CONTENT_TYPE,
            )
    except PreconditionFailedError:
        meta.set_publication_status(version_id, "validated", "failed", "cas_lost")
        log(f"publication {version_id} lost the current.json compare-and-set")
        return PublishOutcome("cas_lost", version_id, manifest_key, uploaded, uploaded_bytes)
    failpoint("after_pointer")

    meta.publish(
        version_id,
        manifest.get("previous_version_id"),
        coverage_rows_from_manifest(manifest),
        folded_versions(manifest),
    )
    return PublishOutcome("published", version_id, manifest_key, uploaded, uploaded_bytes)


def reconcile_publications(store: ObjectStore, meta: MetadataStore) -> list[str]:
    """Bring metadata in line with current.json (run at the start of every Gold run)."""
    actions: list[str] = []
    pointer, manifest = read_current(store)
    current = pointer.version_id if pointer else None
    if pointer is not None and manifest is not None:
        record = meta.get_publication(current)
        if record is None:
            meta.record_publication(record_from_manifest(manifest, pointer.body["manifest_sha256"]))
            record = meta.get_publication(current)
            actions.append(f"recorded missing publication {current}")
        if record.status != "published":
            if record.status != "validated":
                meta.set_publication_status(current, record.status, "validated")
            meta.publish(
                current,
                manifest.get("previous_version_id"),
                coverage_rows_from_manifest(manifest),
                folded_versions(manifest),
            )
            actions.append(f"marked {current} published (pointer was already advanced)")
    for record in meta.list_publications(limit=1000, statuses=("staged", "validated")):
        if record.version_id != current:
            meta.set_publication_status(
                record.version_id, record.status, "failed", "abandoned: not the current pointer"
            )
            actions.append(f"marked abandoned publication {record.version_id} failed")
    return actions
