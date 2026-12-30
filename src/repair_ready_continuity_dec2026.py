"""Repair only independently verified JZ Yahoo sessions missing from rolling READY."""
from __future__ import annotations
import hashlib, io, json, os
import pandas as pd
import yfinance as yf
from bootstrap_ohlcv import make_s3_client, OHLCV_COLUMNS
from repair_yahoo_session_gap import normalize_target_session

SECURITY_ID = "US47737L3024"
TICKER = "JZ"
TARGETS = [pd.Timestamp("2026-12-22"), pd.Timestamp("2026-12-23")]
HISTORY_KEY = f"history/ohlcv/{SECURITY_ID}.parquet"

def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def main():
    bucket = os.environ["R2_BUCKET_NAME"]
    s3 = make_s3_client()
    candidate_raw = s3.get_object(Bucket=bucket, Key="production/rolling/latest.parquet")["Body"].read()
    candidate = pd.read_parquet(io.BytesIO(candidate_raw), columns=["security_id", "date"])
    candidate["date"] = pd.to_datetime(candidate["date"]).dt.normalize()
    sid_rows = candidate.loc[candidate.security_id.astype(str) == SECURITY_ID]
    if sid_rows.empty:
        raise RuntimeError(f"{SECURITY_ID} is absent from rolling candidate; refusing repair")
    missing = [d for d in TARGETS if d not in set(sid_rows.date)]
    if not missing:
        print("JZ_TARGET_SESSIONS_ALREADY_PRESENT; no write required")
        return
    if missing != TARGETS:
        raise RuntimeError(f"Unexpected partial gap; expected both sessions missing, got {[str(x.date()) for x in missing]}")

    yahoo = yf.Ticker(TICKER).history(
        start="2026-12-15", end="2026-12-25", interval="1d",
        auto_adjust=False, actions=False, repair=True
    )
    rows = pd.concat(
        [normalize_target_session(yahoo, SECURITY_ID, TICKER, target) for target in TARGETS],
        ignore_index=True
    )
    if len(rows) != 2 or rows.date.duplicated().any():
        raise RuntimeError("Yahoo did not provide exactly two unique target sessions")

    source_raw = s3.get_object(Bucket=bucket, Key=HISTORY_KEY)["Body"].read()
    source_sha = sha(source_raw)
    history = pd.read_parquet(io.BytesIO(source_raw))
    history["date"] = pd.to_datetime(history["date"]).dt.normalize()
    if set(history.security_id.astype(str)) != {SECURITY_ID}:
        raise RuntimeError("History object contains unexpected security IDs")
    if history.ticker.astype(str).nunique() != 1 or str(history.ticker.iloc[-1]) != TICKER:
        raise RuntimeError("History ticker identity mismatch")
    if set(rows.date).intersection(set(history.date)):
        raise RuntimeError("Target date appeared in history during preflight; refusing overwrite")

    merged = pd.concat([history[OHLCV_COLUMNS], rows[OHLCV_COLUMNS]], ignore_index=True)
    merged = merged.drop_duplicates(["security_id", "date"], keep="last").sort_values("date").reset_index(drop=True)
    if merged.duplicated(["security_id", "date"]).any():
        raise RuntimeError("Duplicate security/date after merge")
    from ohlcv_qc import validate_frame
    validate_frame(merged)

    backup_key = f"history/repairs/2026-12/{SECURITY_ID}-{source_sha}.parquet"
    try:
        backup = s3.get_object(Bucket=bucket, Key=backup_key)["Body"].read()
        if sha(backup) != source_sha:
            raise RuntimeError("Existing immutable backup does not match source")
    except s3.exceptions.NoSuchKey:
        s3.put_object(Bucket=bucket, Key=backup_key, Body=source_raw, ContentType="application/vnd.apache.parquet")
        if sha(s3.get_object(Bucket=bucket, Key=backup_key)["Body"].read()) != source_sha:
            raise RuntimeError("Backup verification failed")

    current_raw = s3.get_object(Bucket=bucket, Key=HISTORY_KEY)["Body"].read()
    if sha(current_raw) != source_sha:
        raise RuntimeError("History changed after backup; refusing write")
    out = io.BytesIO()
    merged.to_parquet(out, engine="pyarrow", index=False, compression="zstd")
    repaired_raw = out.getvalue()
    s3.put_object(Bucket=bucket, Key=HISTORY_KEY, Body=repaired_raw, ContentType="application/vnd.apache.parquet")
    verify_raw = s3.get_object(Bucket=bucket, Key=HISTORY_KEY)["Body"].read()
    if sha(verify_raw) != sha(repaired_raw):
        raise RuntimeError("Post-write history hash verification failed")
    verify = pd.read_parquet(io.BytesIO(verify_raw))
    verify["date"] = pd.to_datetime(verify.date).dt.normalize()
    for target in TARGETS:
        if int((verify.date == target).sum()) != 1:
            raise RuntimeError(f"Post-write verification failed for {target.date()}")
    print("JZ_TARGETED_REPAIR=" + json.dumps({
        "security_id": SECURITY_ID, "ticker": TICKER,
        "repaired_sessions": [d.date().isoformat() for d in TARGETS],
        "backup_key": backup_key, "source_sha256": source_sha,
        "repaired_sha256": sha(repaired_raw), "history_rows": len(verify),
        "note": "History only; rolling READY and canonical READY were not modified."
    }, sort_keys=True))

if __name__ == "__main__":
    main()
