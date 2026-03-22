from __future__ import annotations

from datetime import datetime
from dataclasses import dataclass
from pathlib import Path
import xml.etree.ElementTree as ET

from sqlalchemy import select
from telegram import File as TgFile

from kiney_bot.integrations.db import SessionLocal
from kiney_bot.models import Athlete, Upload, UploadBatch
from kiney_bot.services.storage.file_store import ensure_dir, ensure_upload_root, sha256_file
from kiney_bot.services.uploads.zip_utils import extract_supported_members


SUPPORTED_DOC_TYPES = {
    ".fit": "fit",
    ".tcx": "tcx",
    ".zip": "zip",
}


@dataclass(slots=True)
class UploadProcessResult:
    batch_id: int
    source_kind: str
    total_files: int
    accepted_files: int
    failed_files: int
    message: str


def detect_file_type(filename: str) -> str | None:
    suffix = Path(filename).suffix.lower()
    return SUPPORTED_DOC_TYPES.get(suffix)


@dataclass(slots=True)
class ActivityStream:
    timestamps: list[datetime | None]
    distance_m: list[float | None]
    speed_m_s: list[float | None]
    hr_bpm: list[float | None]
    cadence_raw_spm: list[float | None]
    cadence_eff_spm: list[float | None]
    gct_ms: list[float | None]
    vertical_ratio_pct: list[float | None]
    power_w: list[float | None]
    lr_balance_pct: list[float | None]
    lat_deg: list[float | None]
    lon_deg: list[float | None]


def _fmt_num(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "нет данных"
    return f"{value:.{digits}f}"


def _fmt_int(value: float | None) -> str:
    if value is None:
        return "нет данных"
    return str(int(round(value)))


def _fmt_pace(seconds_per_km: float | None) -> str:
    if seconds_per_km is None or seconds_per_km <= 0:
        return "нет данных"
    total = int(round(seconds_per_km))
    mm = total // 60
    ss = total % 60
    return f"{mm}:{ss:02d}/км"


def detect_cadence_half_from_raw(cadence_raw_spm: list[float | None]) -> bool:
    values = [v for v in cadence_raw_spm if v is not None and v > 0]
    if not values:
        return False
    avg = sum(values) / len(values)
    return avg < 120


def apply_cadence_effective(cadence_raw_spm: list[float | None], cadence_half_applied: bool) -> list[float | None]:
    if cadence_half_applied:
        return [v * 2 if v is not None else None for v in cadence_raw_spm]
    return cadence_raw_spm[:]


def compute_moving_mask(stream: ActivityStream, speed_threshold_m_s: float = 0.5) -> list[bool]:
    n = len(stream.timestamps)
    mask = [False] * n
    if n == 0:
        return mask

    for i in range(n):
        speed = stream.speed_m_s[i]
        if speed is not None and speed > speed_threshold_m_s:
            mask[i] = True
            continue
        if i == 0:
            continue
        t0 = stream.timestamps[i - 1]
        t1 = stream.timestamps[i]
        d0 = stream.distance_m[i - 1]
        d1 = stream.distance_m[i]
        if t0 is None or t1 is None or d0 is None or d1 is None:
            continue
        dt = (t1 - t0).total_seconds()
        dd = d1 - d0
        if dt > 0 and (dd / dt) > speed_threshold_m_s:
            mask[i] = True
    return mask


def sum_moving_time(timestamps: list[datetime | None], moving_mask: list[bool]) -> float | None:
    if len(timestamps) < 2:
        return None
    total = 0.0
    for i in range(1, len(timestamps)):
        if i >= len(moving_mask) or not moving_mask[i]:
            continue
        t0 = timestamps[i - 1]
        t1 = timestamps[i]
        if t0 is None or t1 is None:
            continue
        dt = (t1 - t0).total_seconds()
        if dt > 0:
            total += dt
    return total if total > 0 else None


def distance_km_from_stream(distance_m: list[float | None]) -> float | None:
    values = [v for v in distance_m if v is not None]
    if not values:
        return None
    start = values[0]
    end = values[-1]
    dist = end - start
    if dist < 0:
        dist = end
    return dist / 1000.0


def time_weighted_mean(
    values: list[float | None],
    timestamps: list[datetime | None],
    moving_mask: list[bool] | None = None,
) -> float | None:
    n = min(len(values), len(timestamps))
    if n < 2:
        return None

    weighted_sum = 0.0
    total_w = 0.0
    for i in range(1, n):
        if moving_mask is not None and (i >= len(moving_mask) or not moving_mask[i]):
            continue
        t0 = timestamps[i - 1]
        t1 = timestamps[i]
        v = values[i - 1]
        if t0 is None or t1 is None or v is None:
            continue
        dt = (t1 - t0).total_seconds()
        if dt <= 0:
            continue
        weighted_sum += v * dt
        total_w += dt

    if total_w == 0:
        return None
    return weighted_sum / total_w


def _slice_list(items: list[float | datetime | None], idxs: list[int]) -> list[float | datetime | None]:
    return [items[i] for i in idxs]


def _slice_stream(stream: ActivityStream, idxs: list[int]) -> ActivityStream:
    return ActivityStream(
        timestamps=_slice_list(stream.timestamps, idxs),  # type: ignore[arg-type]
        distance_m=_slice_list(stream.distance_m, idxs),  # type: ignore[arg-type]
        speed_m_s=_slice_list(stream.speed_m_s, idxs),  # type: ignore[arg-type]
        hr_bpm=_slice_list(stream.hr_bpm, idxs),  # type: ignore[arg-type]
        cadence_raw_spm=_slice_list(stream.cadence_raw_spm, idxs),  # type: ignore[arg-type]
        cadence_eff_spm=_slice_list(stream.cadence_eff_spm, idxs),  # type: ignore[arg-type]
        gct_ms=_slice_list(stream.gct_ms, idxs),  # type: ignore[arg-type]
        vertical_ratio_pct=_slice_list(stream.vertical_ratio_pct, idxs),  # type: ignore[arg-type]
        power_w=_slice_list(stream.power_w, idxs),  # type: ignore[arg-type]
        lr_balance_pct=_slice_list(stream.lr_balance_pct, idxs),  # type: ignore[arg-type]
        lat_deg=_slice_list(stream.lat_deg, idxs),  # type: ignore[arg-type]
        lon_deg=_slice_list(stream.lon_deg, idxs),  # type: ignore[arg-type]
    )


def slice_by_moving_time(stream: ActivityStream, moving_mask: list[bool], start_frac: float, end_frac: float) -> ActivityStream:
    n = len(stream.timestamps)
    if n == 0:
        return _slice_stream(stream, [])

    cum = [0.0] * n
    for i in range(1, n):
        cum[i] = cum[i - 1]
        if i < len(moving_mask) and moving_mask[i]:
            t0 = stream.timestamps[i - 1]
            t1 = stream.timestamps[i]
            if t0 is None or t1 is None:
                continue
            dt = (t1 - t0).total_seconds()
            if dt > 0:
                cum[i] += dt

    total = cum[-1]
    if total <= 0:
        mid = n // 2
        if start_frac < 0.5:
            return _slice_stream(stream, list(range(0, mid or n)))
        return _slice_stream(stream, list(range(mid, n)))

    start_t = total * max(0.0, min(1.0, start_frac))
    end_t = total * max(0.0, min(1.0, end_frac))
    idxs = [i for i, v in enumerate(cum) if start_t <= v <= end_t]
    if not idxs:
        idxs = list(range(n))
    return _slice_stream(stream, idxs)


def compute_segment_metrics(stream: ActivityStream) -> dict:
    moving_mask = compute_moving_mask(stream)
    moving_time_s = sum_moving_time(stream.timestamps, moving_mask)
    distance_km = distance_km_from_stream(stream.distance_m)

    pace = None
    if moving_time_s is not None and distance_km and distance_km > 0:
        pace = moving_time_s / distance_km

    return {
        "avg_hr_bpm": time_weighted_mean(stream.hr_bpm, stream.timestamps, moving_mask),
        "avg_pace_s_per_km": pace,
        "avg_cadence_spm_raw": time_weighted_mean(stream.cadence_raw_spm, stream.timestamps, moving_mask),
        "avg_cadence_spm": time_weighted_mean(stream.cadence_eff_spm, stream.timestamps, moving_mask),
        "avg_vertical_ratio_pct": time_weighted_mean(stream.vertical_ratio_pct, stream.timestamps, moving_mask),
        "avg_gct_ms": time_weighted_mean(stream.gct_ms, stream.timestamps, moving_mask),
        "avg_lr_balance_pct": time_weighted_mean(stream.lr_balance_pct, stream.timestamps, moving_mask),
    }


def compute_decoupling(stream: ActivityStream) -> float | None:
    moving_mask = compute_moving_mask(stream)
    first = slice_by_moving_time(stream, moving_mask, 0.0, 0.5)
    second = slice_by_moving_time(stream, moving_mask, 0.5, 1.0)

    def _eff(s: ActivityStream) -> float | None:
        hr = time_weighted_mean(s.hr_bpm, s.timestamps, compute_moving_mask(s))
        speed = time_weighted_mean(s.speed_m_s, s.timestamps, compute_moving_mask(s))
        if hr is None or speed is None or hr <= 0:
            return None
        return speed / hr

    e1 = _eff(first)
    e2 = _eff(second)
    if e1 is None or e2 is None or e1 == 0:
        return None
    return ((e2 - e1) / e1) * 100.0


def compute_activity_metrics(filename: str, stream: ActivityStream, dq: dict | None = None) -> dict:
    dq = dq or {}
    n = len(stream.timestamps)
    moving_mask = compute_moving_mask(stream)

    duration_s = None
    t_values = [t for t in stream.timestamps if t is not None]
    if len(t_values) >= 2:
        duration_s = (t_values[-1] - t_values[0]).total_seconds()

    distance_km = distance_km_from_stream(stream.distance_m)
    moving_time_s = sum_moving_time(stream.timestamps, moving_mask)
    avg_pace = None
    if moving_time_s is not None and distance_km and distance_km > 0:
        avg_pace = moving_time_s / distance_km

    hr_values = [v for v in stream.hr_bpm if v is not None]
    cadence_raw_values = [v for v in stream.cadence_raw_spm if v is not None]

    first_half = slice_by_moving_time(stream, moving_mask, 0.0, 0.5)
    second_half = slice_by_moving_time(stream, moving_mask, 0.5, 1.0)
    first_metrics = compute_segment_metrics(first_half)
    second_metrics = compute_segment_metrics(second_half)

    hr_drift_halves = None
    h1 = first_metrics.get("avg_hr_bpm")
    h2 = second_metrics.get("avg_hr_bpm")
    if h1 is not None and h2 is not None and h1 > 0:
        hr_drift_halves = ((h2 - h1) / h1) * 100.0

    hr_drift_last30 = None
    if duration_s is not None and duration_s >= 3600:
        start_cut = duration_s - 1800
        idxs = []
        t0 = t_values[0] if t_values else None
        if t0 is not None:
            for i, t in enumerate(stream.timestamps):
                if t is None:
                    continue
                if (t - t0).total_seconds() >= start_cut:
                    idxs.append(i)
        if idxs:
            last30 = _slice_stream(stream, idxs)
            h_last = time_weighted_mean(last30.hr_bpm, last30.timestamps, compute_moving_mask(last30))
            h_base = time_weighted_mean(stream.hr_bpm, stream.timestamps, moving_mask)
            if h_last is not None and h_base is not None and h_base > 0:
                hr_drift_last30 = ((h_last - h_base) / h_base) * 100.0

    cadence_half_detected = detect_cadence_half_from_raw(stream.cadence_raw_spm)
    cadence_half_applied = dq.get("cadence_half_applied", cadence_half_detected)

    totals = {
        "duration_s": duration_s,
        "distance_km": distance_km,
        "avg_pace_s_per_km": avg_pace,
        "avg_hr_bpm": time_weighted_mean(stream.hr_bpm, stream.timestamps, moving_mask),
        "max_hr_bpm": max(hr_values) if hr_values else None,
        "avg_cadence_spm_raw": time_weighted_mean(stream.cadence_raw_spm, stream.timestamps, moving_mask),
        "avg_cadence_spm": time_weighted_mean(stream.cadence_eff_spm, stream.timestamps, moving_mask),
        "avg_vertical_ratio_pct": time_weighted_mean(stream.vertical_ratio_pct, stream.timestamps, moving_mask),
        "avg_power_w": time_weighted_mean(stream.power_w, stream.timestamps, moving_mask),
        "avg_gct_ms": time_weighted_mean(stream.gct_ms, stream.timestamps, moving_mask),
        "avg_lr_balance_pct": time_weighted_mean(stream.lr_balance_pct, stream.timestamps, moving_mask),
    }

    derived = {
        "hr_drift_halves_pct": hr_drift_halves,
        "hr_drift_last30_pct": hr_drift_last30,
        "cardiac_decoupling_pct": compute_decoupling(stream),
        "delta_cadence_second_half_spm_raw": (
            None
            if first_metrics.get("avg_cadence_spm_raw") is None or second_metrics.get("avg_cadence_spm_raw") is None
            else second_metrics["avg_cadence_spm_raw"] - first_metrics["avg_cadence_spm_raw"]
        ),
        "delta_cadence_second_half_spm": (
            None
            if first_metrics.get("avg_cadence_spm") is None or second_metrics.get("avg_cadence_spm") is None
            else second_metrics["avg_cadence_spm"] - first_metrics["avg_cadence_spm"]
        ),
        "delta_vertical_ratio_second_half_pct": (
            None
            if first_metrics.get("avg_vertical_ratio_pct") is None or second_metrics.get("avg_vertical_ratio_pct") is None
            else second_metrics["avg_vertical_ratio_pct"] - first_metrics["avg_vertical_ratio_pct"]
        ),
        "delta_gct_second_half_ms": (
            None
            if first_metrics.get("avg_gct_ms") is None or second_metrics.get("avg_gct_ms") is None
            else second_metrics["avg_gct_ms"] - first_metrics["avg_gct_ms"]
        ),
        "delta_lr_balance_second_half_pct": (
            None
            if first_metrics.get("avg_lr_balance_pct") is None or second_metrics.get("avg_lr_balance_pct") is None
            else second_metrics["avg_lr_balance_pct"] - first_metrics["avg_lr_balance_pct"]
        ),
    }

    out_dq = {
        "missing_hr_stream": len(hr_values) == 0,
        "missing_gct": not any(v is not None for v in stream.gct_ms),
        "missing_lr_balance": not any(v is not None for v in stream.lr_balance_pct),
        "cadence_half_detected": cadence_half_detected,
        "cadence_half_applied": cadence_half_applied,
        "lap_only_tcx": dq.get("lap_only_tcx", n == 0),
    }

    return {
        "filename": filename,
        "totals": totals,
        "halves": {"first": first_metrics, "second": second_metrics},
        "derived": derived,
        "dq": out_dq,
    }


def _interpretation(metrics: dict) -> str:
    d = metrics.get("derived", {})
    lines = []
    drift = d.get("hr_drift_halves_pct")
    if drift is None:
        lines.append("Недостаточно данных для оценки дрифта пульса.")
    elif drift < 3:
        lines.append("Пульс устойчивый, нагрузка контролируемая.")
    elif drift <= 6:
        lines.append("Дрифт пульса в нормальном диапазоне.")
    else:
        lines.append("Выраженный дрифт пульса к концу тренировки.")

    dc = d.get("cardiac_decoupling_pct")
    if dc is not None and dc < -5:
        lines.append("Эффективность снижается по ходу тренировки.")

    d_cad = d.get("delta_cadence_second_half_spm")
    if d_cad is not None and d_cad < -3:
        lines.append("Техника проседает к концу тренировки (каденс снижается).")

    return " ".join(lines)


def build_workout_report(activity_metrics: dict) -> str:
    filename = activity_metrics.get("filename", "unknown")
    totals = activity_metrics.get("totals", {})
    halves = activity_metrics.get("halves", {})
    derived = activity_metrics.get("derived", {})
    dq = activity_metrics.get("dq", {})

    first = halves.get("first", {})
    second = halves.get("second", {})

    return (
        "Тренировка обработана\n\n"
        f"Файл: {filename}\n\n"
        "Основные данные:\n"
        f"- Дистанция: {_fmt_num(totals.get('distance_km'), 2)} км\n"
        f"- Длительность: {_fmt_int(totals.get('duration_s'))} сек\n"
        f"- Темп: {_fmt_pace(totals.get('avg_pace_s_per_km'))}\n"
        f"- Пульс: {_fmt_int(totals.get('avg_hr_bpm'))} / {_fmt_int(totals.get('max_hr_bpm'))}\n\n"
        "Каденс:\n"
        f"- Raw: {_fmt_int(totals.get('avg_cadence_spm_raw'))}\n"
        f"- Effective: {_fmt_int(totals.get('avg_cadence_spm'))}\n"
        f"- Half-detection: {'да' if dq.get('cadence_half_detected') else 'нет'}\n\n"
        "Половины:\n"
        f"- 1-я половина: HR {_fmt_int(first.get('avg_hr_bpm'))} / pace {_fmt_pace(first.get('avg_pace_s_per_km'))} / cad {_fmt_int(first.get('avg_cadence_spm'))}\n"
        f"- 2-я половина: HR {_fmt_int(second.get('avg_hr_bpm'))} / pace {_fmt_pace(second.get('avg_pace_s_per_km'))} / cad {_fmt_int(second.get('avg_cadence_spm'))}\n\n"
        "Дрифт и эффективность:\n"
        f"- HR drift halves: {_fmt_num(derived.get('hr_drift_halves_pct'), 2)}%\n"
        f"- HR drift last 30 min: {_fmt_num(derived.get('hr_drift_last30_pct'), 2)}%\n"
        f"- Cardiac decoupling: {_fmt_num(derived.get('cardiac_decoupling_pct'), 2)}%\n\n"
        "Динамика:\n"
        f"- Vertical ratio: {_fmt_num(derived.get('delta_vertical_ratio_second_half_pct'), 2)}\n"
        f"- GCT: {_fmt_num(derived.get('delta_gct_second_half_ms'), 2)}\n"
        f"- LR balance: {_fmt_num(derived.get('delta_lr_balance_second_half_pct'), 2)}\n\n"
        "Качество данных:\n"
        f"- HR stream: {'missing' if dq.get('missing_hr_stream') else 'ok'}\n"
        f"- GCT: {'missing' if dq.get('missing_gct') else 'ok'}\n"
        f"- LR balance: {'missing' if dq.get('missing_lr_balance') else 'ok'}\n\n"
        "Вывод:\n"
        f"- {_interpretation(activity_metrics)}"
    )


def _find_first_text(node: ET.Element, paths: list[str], ns: dict[str, str]) -> str | None:
    for path in paths:
        found = node.find(path, ns)
        if found is not None and found.text:
            value = found.text.strip()
            if value:
                return value
    return None


def _parse_tcx_file(path: Path, filename: str) -> str:
    tree = ET.parse(path)
    root = tree.getroot()
    ns = {"tcx": "http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"}

    trackpoints = root.findall(".//tcx:Trackpoint", ns)
    if not trackpoints:
        trackpoints = root.findall(".//Trackpoint")

    timestamps: list[datetime | None] = []
    distance_m: list[float | None] = []
    speed_m_s: list[float | None] = []
    hr_bpm: list[float | None] = []
    cadence_raw_spm: list[float | None] = []
    gct_ms: list[float | None] = []
    vertical_ratio_pct: list[float | None] = []
    power_w: list[float | None] = []
    lr_balance_pct: list[float | None] = []
    lat_deg: list[float | None] = []
    lon_deg: list[float | None] = []

    for point in trackpoints:
        time_text = _find_first_text(point, ["./tcx:Time", "./Time"], ns)
        t_val = None
        if time_text is not None:
            try:
                t_val = datetime.fromisoformat(time_text.replace("Z", "+00:00"))
            except ValueError:
                pass
        timestamps.append(t_val)

        distance_text = _find_first_text(point, ["./tcx:DistanceMeters", "./DistanceMeters"], ns)
        d_val = None
        if distance_text is not None:
            try:
                d_val = float(distance_text)
            except ValueError:
                pass
        distance_m.append(d_val)

        hr_text = _find_first_text(point, ["./tcx:HeartRateBpm/tcx:Value", "./HeartRateBpm/Value"], ns)
        hr_val = None
        if hr_text is not None:
            try:
                hr_val = float(hr_text)
            except ValueError:
                pass
        hr_bpm.append(hr_val)

        cadence_text = _find_first_text(point, ["./tcx:Cadence", "./Cadence"], ns)
        c_val = None
        if cadence_text is not None:
            try:
                c_val = float(cadence_text)
            except ValueError:
                pass
        cadence_raw_spm.append(c_val)

        lat_text = _find_first_text(point, ["./tcx:Position/tcx:LatitudeDegrees", "./Position/LatitudeDegrees"], ns)
        lon_text = _find_first_text(point, ["./tcx:Position/tcx:LongitudeDegrees", "./Position/LongitudeDegrees"], ns)
        lat_val = None
        lon_val = None
        if lat_text is not None:
            try:
                lat_val = float(lat_text)
            except ValueError:
                pass
        if lon_text is not None:
            try:
                lon_val = float(lon_text)
            except ValueError:
                pass
        lat_deg.append(lat_val)
        lon_deg.append(lon_val)

        vertical_ratio_pct.append(None)
        gct_ms.append(None)
        power_w.append(None)
        lr_balance_pct.append(None)
        speed_m_s.append(None)

    for i in range(1, len(timestamps)):
        if speed_m_s[i] is not None:
            continue
        t0 = timestamps[i - 1]
        t1 = timestamps[i]
        d0 = distance_m[i - 1]
        d1 = distance_m[i]
        if t0 is None or t1 is None or d0 is None or d1 is None:
            continue
        dt = (t1 - t0).total_seconds()
        dd = d1 - d0
        if dt > 0 and dd >= 0:
            speed_m_s[i] = dd / dt

    cadence_half_detected = detect_cadence_half_from_raw(cadence_raw_spm)
    cadence_eff_spm = apply_cadence_effective(cadence_raw_spm, cadence_half_detected)

    stream = ActivityStream(
        timestamps=timestamps,
        distance_m=distance_m,
        speed_m_s=speed_m_s,
        hr_bpm=hr_bpm,
        cadence_raw_spm=cadence_raw_spm,
        cadence_eff_spm=cadence_eff_spm,
        gct_ms=gct_ms,
        vertical_ratio_pct=vertical_ratio_pct,
        power_w=power_w,
        lr_balance_pct=lr_balance_pct,
        lat_deg=lat_deg,
        lon_deg=lon_deg,
    )

    metrics = compute_activity_metrics(
        filename,
        stream,
        dq={
            "cadence_half_applied": cadence_half_detected,
            "lap_only_tcx": len(trackpoints) == 0,
        },
    )
    return build_workout_report(metrics)


def parse_fit_file(path: str, filename: str) -> str:
    try:
        from fitparse import FitFile  # type: ignore
    except Exception:
        return (
            f"Файл: {filename}\n"
            "Формат: FIT\n"
            "Статус: файл сохранён\n\n"
            "Для разбора FIT не установлена библиотека fitparse.\n"
            "Для полного отчёта используйте TCX."
        )

    try:
        fit_file = FitFile(path)
        timestamps: list[datetime | None] = []
        distance_m: list[float | None] = []
        speed_m_s: list[float | None] = []
        hr_bpm: list[float | None] = []
        cadence_raw_spm: list[float | None] = []
        gct_ms: list[float | None] = []
        vertical_ratio_pct: list[float | None] = []
        power_w: list[float | None] = []
        lr_balance_pct: list[float | None] = []
        lat_deg: list[float | None] = []
        lon_deg: list[float | None] = []

        for msg in fit_file.get_messages("record"):
            values = msg.get_values()

            def _to_float(v):
                try:
                    return float(v) if v is not None else None
                except (TypeError, ValueError):
                    return None

            timestamps.append(values.get("timestamp"))
            distance_m.append(_to_float(values.get("distance")))
            speed_m_s.append(_to_float(values.get("speed") or values.get("enhanced_speed")))
            hr_bpm.append(_to_float(values.get("heart_rate")))
            cadence_raw_spm.append(_to_float(values.get("cadence")))
            power_w.append(_to_float(values.get("power") or values.get("enhanced_power")))
            vertical_ratio_pct.append(_to_float(values.get("vertical_ratio")))
            gct_ms.append(_to_float(values.get("ground_contact_time")))
            lr_balance_pct.append(
                _to_float(
                    values.get("stance_time_balance")
                    or values.get("left_right_balance")
                    or values.get("lr_balance")
                )
            )
            lat_deg.append(_to_float(values.get("position_lat")))
            lon_deg.append(_to_float(values.get("position_long")))

        cadence_half_detected = detect_cadence_half_from_raw(cadence_raw_spm)
        cadence_eff_spm = apply_cadence_effective(cadence_raw_spm, cadence_half_detected)

        stream = ActivityStream(
            timestamps=timestamps,
            distance_m=distance_m,
            speed_m_s=speed_m_s,
            hr_bpm=hr_bpm,
            cadence_raw_spm=cadence_raw_spm,
            cadence_eff_spm=cadence_eff_spm,
            gct_ms=gct_ms,
            vertical_ratio_pct=vertical_ratio_pct,
            power_w=power_w,
            lr_balance_pct=lr_balance_pct,
            lat_deg=lat_deg,
            lon_deg=lon_deg,
        )
        metrics = compute_activity_metrics(filename, stream, dq={"cadence_half_applied": cadence_half_detected})
        return build_workout_report(metrics)
    except Exception as exc:
        return f"Ошибка обработки файла:\n{exc}"


def get_or_create_athlete(tg_user_id: int) -> int:
    with SessionLocal() as session:
        athlete = session.scalar(select(Athlete).where(Athlete.telegram_id == tg_user_id))
        if athlete:
            return athlete.id

        athlete = Athlete(telegram_id=tg_user_id)
        session.add(athlete)
        session.commit()
        session.refresh(athlete)
        return athlete.id


async def _save_telegram_file(tg_file: TgFile, dst_path: Path) -> Path:
    ensure_dir(dst_path.parent)
    await tg_file.download_to_drive(custom_path=str(dst_path))
    return dst_path


async def process_uploaded_document(
    *,
    tg_user_id: int,
    telegram_file_id: str,
    original_filename: str,
    tg_file: TgFile,
) -> UploadProcessResult:
    athlete_id = get_or_create_athlete(tg_user_id)
    file_type = detect_file_type(original_filename)

    if not file_type:
        raise ValueError("Поддерживаются только .fit, .tcx и .zip")

    storage_root = ensure_upload_root()
    athlete_dir = ensure_dir(storage_root / str(athlete_id))

    with SessionLocal() as session:
        batch = UploadBatch(
            athlete_id=athlete_id,
            source_kind="zip" if file_type == "zip" else "single",
            original_filename=original_filename,
            status="processing",
            total_files=0,
            accepted_files=0,
            failed_files=0,
        )
        session.add(batch)
        session.commit()
        session.refresh(batch)

        incoming_dir = ensure_dir(athlete_dir / f"batch_{batch.id}" / "incoming")
        extracted_dir = ensure_dir(athlete_dir / f"batch_{batch.id}" / "extracted")

        incoming_path = incoming_dir / original_filename
        await _save_telegram_file(tg_file, incoming_path)

        root_upload = Upload(
            batch_id=batch.id,
            athlete_id=athlete_id,
            telegram_file_id=telegram_file_id,
            original_filename=original_filename,
            file_type=file_type,
            storage_path=str(incoming_path),
            file_hash=sha256_file(incoming_path),
            status="uploaded",
        )
        session.add(root_upload)
        session.commit()

        if file_type == "tcx":
            batch.total_files = 1
            batch.accepted_files = 1
            batch.failed_files = 0
            batch.status = "parsing"
            session.add(batch)
            session.commit()
            parse_summary = process_uploaded_batch(batch.id)
            batch.status = "failed" if parse_summary.startswith("Ошибка") else "done"
            session.add(batch)
            session.commit()

            return UploadProcessResult(
                batch_id=batch.id,
                source_kind="single",
                total_files=1,
                accepted_files=1,
                failed_files=0,
                message=parse_summary,
            )

        if file_type == "fit":
            batch.total_files = 1
            batch.accepted_files = 1
            batch.failed_files = 0
            batch.status = "parsing"
            session.add(batch)
            session.commit()

            parse_summary = process_uploaded_batch(batch.id)
            batch.status = "failed" if parse_summary.startswith("Ошибка") else "done"
            session.add(batch)
            session.commit()

            return UploadProcessResult(
                batch_id=batch.id,
                source_kind="single",
                total_files=1,
                accepted_files=1,
                failed_files=0,
                message=parse_summary,
            )

        extracted_files = extract_supported_members(incoming_path, extracted_dir)

        accepted = 0
        failed = 0

        for extracted in extracted_files:
            inner_type = detect_file_type(extracted.name)
            if not inner_type:
                failed += 1
                continue

            upload = Upload(
                batch_id=batch.id,
                athlete_id=athlete_id,
                telegram_file_id=None,
                original_filename=extracted.name,
                file_type=inner_type,
                storage_path=str(extracted),
                file_hash=sha256_file(extracted),
                status="uploaded",
            )
            session.add(upload)
            accepted += 1

        batch.total_files = len(extracted_files)
        batch.accepted_files = accepted
        batch.failed_files = failed
        batch.status = "done" if failed == 0 else "partial_failed"

        session.add(batch)
        session.commit()

        return UploadProcessResult(
            batch_id=batch.id,
            source_kind="zip",
            total_files=len(extracted_files),
            accepted_files=accepted,
            failed_files=failed,
            message=(
                f"Архив принят: {original_filename}\n"
                f"Найдено файлов: {len(extracted_files)}\n"
                f"Принято: {accepted}\n"
                f"Ошибок: {failed}"
            ),
        )


def process_uploaded_batch(batch_id: int) -> str:
    with SessionLocal() as session:
        upload = session.scalar(
            select(Upload)
            .where(Upload.batch_id == batch_id, Upload.file_type.in_(["tcx", "fit"]))
            .order_by(Upload.id.asc())
        )
        if not upload:
            return "Ошибка обработки файла:\nTCX/FIT файл не найден в batch"

        path = Path(upload.storage_path)
        filename = upload.original_filename

    try:
        if upload.file_type == "fit":
            return parse_fit_file(str(path), filename)
        return _parse_tcx_file(path, filename)
    except Exception as exc:
        return f"Ошибка обработки файла:\n{exc}"
