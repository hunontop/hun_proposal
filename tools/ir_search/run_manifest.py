#!/usr/bin/env python3
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

MANIFEST_SCHEMA_VERSION = 1
MANIFEST_NAME = "run_manifest.json"


def _reject_dup_keys(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"duplicate JSON key: {k!r}")
        d[k] = v
    return d
KST = timezone(timedelta(hours=9))
VALID_STATUS = ("ok", "partial", "manual", "inactive")


def make_run(source, status, exit_code, pages_fetched, collected, stop_reason,
             errors=None, reported_total=None, duplicates=None, cutoff=None):
    if status not in VALID_STATUS:
        raise ValueError(f"invalid status {status!r} (expected one of {VALID_STATUS})")


    exit_code = int(exit_code)
    if status == "ok" and exit_code != 0:
        raise ValueError(f"status=ok인데 exit_code={exit_code} (0이어야 함)")
    if status != "ok" and exit_code == 0:
        raise ValueError(f"status={status!r}인데 exit_code=0 (비-0이어야 함)")
    for label, val in (("pages_fetched", pages_fetched), ("collected", collected)):
        if int(val) < 0:
            raise ValueError(f"{label}가 음수({val}) — 불가")
    if reported_total is not None and int(reported_total) < 0:
        raise ValueError(f"reported_total 음수({reported_total}) — 불가")
    if duplicates is not None and int(duplicates) < 0:
        raise ValueError(f"duplicates 음수({duplicates}) — 불가")
    run = {
        "source": source,
        "status": status,
        "exit_code": int(exit_code),
        "pages_fetched": int(pages_fetched),
        "collected": int(collected),
        "stop_reason": stop_reason,
        "cutoff": cutoff,
        "errors": [str(e) for e in (errors or [])],
    }
    if reported_total is not None:
        run["reported_total"] = int(reported_total)
    if duplicates is not None:
        run["duplicates"] = int(duplicates)
    return run


def update_manifest(output_path, new_runs):
    out_dir = os.path.dirname(os.path.abspath(output_path))
    path = os.path.join(out_dir, MANIFEST_NAME)

    runs = []
    recovered_from = None
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f, object_pairs_hook=_reject_dup_keys)
            if not isinstance(old, dict):
                raise ValueError("manifest top level is not a JSON object")


            old_ver = old.get("manifest_schema_version")
            if old_ver != MANIFEST_SCHEMA_VERSION:
                raise ValueError(
                    f"unsupported manifest_schema_version {old_ver!r} "
                    f"(this writer emits v{MANIFEST_SCHEMA_VERSION})")
            old_runs = old.get("runs", [])
            if not isinstance(old_runs, list):
                raise ValueError('"runs" is not a list')
            runs = [r for r in old_runs if isinstance(r, dict)]
        except (json.JSONDecodeError, OSError, ValueError, AttributeError) as e:


            ts = datetime.now(KST).strftime("%Y%m%d-%H%M%S")
            corrupt_path = os.path.join(out_dir, f"{MANIFEST_NAME}.corrupt-{ts}")
            n = 1
            while os.path.exists(corrupt_path):
                corrupt_path = os.path.join(
                    out_dir, f"{MANIFEST_NAME}.corrupt-{ts}.{n}")
                n += 1
            try:
                os.replace(path, corrupt_path)
                recovered_from = os.path.basename(corrupt_path)
                print(
                    f"[ir-search] WARNING: corrupt {MANIFEST_NAME} ({e}) — "
                    f"preserved as {recovered_from}; starting a fresh manifest",
                    file=sys.stderr,
                )
            except OSError as move_err:
                print(
                    f"[ir-search] WARNING: corrupt {MANIFEST_NAME} ({e}) and "
                    f"could not preserve it ({move_err}); it will be overwritten",
                    file=sys.stderr,
                )
            runs = []

    new_sources = {r["source"] for r in new_runs}
    runs = [r for r in runs if r.get("source") not in new_sources]
    runs.extend(new_runs)

    manifest = {
        "manifest_schema_version": MANIFEST_SCHEMA_VERSION,
        "generated_at": datetime.now(KST).isoformat(timespec="seconds"),
        "runs": runs,
    }
    if recovered_from is not None:
        manifest["recovered_from_corrupt"] = recovered_from

    fd, tmp = tempfile.mkstemp(prefix=".run_manifest.", suffix=".tmp", dir=out_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path
