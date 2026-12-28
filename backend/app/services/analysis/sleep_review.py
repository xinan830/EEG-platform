"""Review projections never mutate the cached automatic staging."""
from dataclasses import asdict
import json

from app.models.sleep_staging import SleepReview, SleepStagingResponse, SleepStagingStatistics
from app.scientific.primitives import SleepStagingUnavailableError, compute_sleep_statistics
from app.services.recordings.recording_samples import open_edf_bdf_header
from app.services.recordings.recording_calibration import inspect_physical_ranges


def review_projection(source: SleepStagingResponse, review: SleepReview) -> SleepStagingResponse:
    if review.original_digest != source.staging_digest:
        raise SleepStagingUnavailableError("SLEEP_REVIEW_EXPIRED", "信号或模型已变化，请重新复核。")
    start, end = review.first_epoch, review.end_exclusive
    if not (0 <= start < end <= len(source.epochs)) or any(
        not 0 <= i < len(source.epochs) for i in review.corrections
    ):
        raise SleepStagingUnavailableError("SLEEP_REVIEW_RANGE", "复核窗或卧床区间越界。", status_code=422)
    result = source.model_copy(deep=True)
    result.review = review
    for index, stage in review.corrections.items():
        epoch = result.epochs[index]
        epoch.original_stage = epoch.stage
        epoch.stage = stage
        epoch.confidence = epoch.probabilities[stage]
    stats = asdict(compute_sleep_statistics([e.stage for e in result.epochs[start:end]], None))
    if stats["rem_latency_min"] is not None:
        stats["rem_latency_min"] += result.epochs[start].start_s / 60
    result.statistics = SleepStagingStatistics(**stats)
    return result


def calibration_details(storage, recording):
    if not recording.import_physical_range_overrides_json:
        return []
    overrides = json.loads(recording.import_physical_range_overrides_json)
    with open_edf_bdf_header(storage / recording.stored_name) as raw:
        channels, _ = inspect_physical_ranges(raw)
    details = []
    for item in channels:
        key = item["channel"]
        if key in overrides:
            lo, hi = item["physical_min"], item["physical_max"]
            a, b = overrides[key]
            details.append(f"{key} [{lo:g}, {hi:g}] → [{a:g}, {b:g}] {item['unit']} ×{(b-a)/(hi-lo):g}")
    return details
