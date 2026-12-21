from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path
from typing import Any, Literal


class Phenotype(str, Enum):
    BLOCKED = "BLOCKED"
    ASYMMETRY_PRIORITY = "ASYMMETRY_PRIORITY"
    GROWTH_SHIELD = "GROWTH_SHIELD"
    ACCEL_DEFICIT = "ACCEL_DEFICIT"
    MAX_VEL_DEFICIT = "MAX_VEL_DEFICIT"
    FORCE_JUMP_DEFICIT = "FORCE_JUMP_DEFICIT"
    BALANCED_PROGRESSION = "BALANCED_PROGRESSION"


class RiskTrafficLight(str, Enum):
    GREEN = "GREEN"
    AMBER = "AMBER"
    RED = "RED"


SideDeficit = Literal["LEFT", "RIGHT", "BALANCED"]
SeasonPhase = Literal["PRESEASON", "COMPETITION", "OFFSEASON"]


@dataclass(frozen=True)
class CategoryBenchmarks:
    v_0_10_p35: float
    v_10_30_p35: float
    cmj_p35: float
    ratio_min: float = 0.66
    ratio_max: float = 0.78


@dataclass(frozen=True)
class AssessmentInput:
    athlete_id: str
    category: str
    position: str
    season_phase: SeasonPhase
    t_10m_s: float
    t_30m_s: float
    cmj_cm: float
    hop_left_cm: float
    hop_right_cm: float
    sleep_norm_0_10: float
    rpe_fatigue_0_10: float
    muscle_soreness_0_10: float
    acute_joint_pain: bool = False
    growth_spurt_flag: bool = False
    schema_version: str = "1.0.0"


def load_benchmarks(path: str | Path = "benchmarks.json") -> tuple[str, dict[str, CategoryBenchmarks]]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    version = str(payload.get("version", "v1"))
    cats: dict[str, CategoryBenchmarks] = {}
    for code, vals in payload["categories"].items():
        cats[code] = CategoryBenchmarks(
            v_0_10_p35=float(vals["v_0_10_p35"]),
            v_10_30_p35=float(vals["v_10_30_p35"]),
            cmj_p35=float(vals["cmj_p35"]),
            ratio_min=float(vals.get("ratio_min", 0.66)),
            ratio_max=float(vals.get("ratio_max", 0.78)),
        )
    return version, cats


def compute_asymmetry(left_val: float, right_val: float) -> tuple[float, SideDeficit]:
    if left_val <= 0 or right_val <= 0:
        raise ValueError("Las mediciones unilaterales deben ser mayores que 0.")
    max_val = max(left_val, right_val)
    asym_pct = round((abs(left_val - right_val) / max_val) * 100.0, 2)
    if asym_pct < 5.0:
        deficit_side: SideDeficit = "BALANCED"
    elif left_val < right_val:
        deficit_side = "LEFT"
    else:
        deficit_side = "RIGHT"
    return asym_pct, deficit_side


def compute_readiness(sleep_norm: float, rpe_fatigue: float, soreness: float) -> float:
    score = sleep_norm * 0.35 + (10.0 - rpe_fatigue) * 0.40 + (10.0 - soreness) * 0.25
    return round(max(0.0, min(10.0, score)), 2)


def _estimate_percentile_proxy(value: float, p35: float) -> int:
    if p35 <= 0:
        return 50
    pct = 35.0 + ((value / p35) - 1.0) * 80.0
    return int(max(1, min(99, round(pct))))


def build_prescription(
    data: AssessmentInput,
    benchmarks: CategoryBenchmarks,
    prescription_id: str,
    generated_at: str,
) -> dict[str, Any]:
    guardrail_notes: list[str] = []
    readiness = compute_readiness(data.sleep_norm_0_10, data.rpe_fatigue_0_10, data.muscle_soreness_0_10)

    invalid_data = (
        data.t_10m_s <= 0.8
        or data.t_30m_s <= data.t_10m_s
        or data.cmj_cm <= 0.0
        or data.hop_left_cm <= 0.0
        or data.hop_right_cm <= 0.0
    )
    if invalid_data or data.acute_joint_pain or data.muscle_soreness_0_10 >= 7.0:
        reason = (
            "Datos de test inválidos o inconsistentes."
            if invalid_data
            else "Dolor articular agudo o dolor muscular >= 7/10: bloqueo preventivo."
        )
        return {
            "schema_version": data.schema_version,
            "prescription_id": prescription_id,
            "generated_at": generated_at,
            "athlete": {
                "athlete_id": data.athlete_id,
                "category": data.category,
                "position": data.position,
                "growth_spurt_flag": data.growth_spurt_flag,
                "readiness_score": readiness,
            },
            "decision": {
                "status": "HOLD_MEDICAL_REVIEW",
                "phenotype": Phenotype.BLOCKED.value,
                "secondary_focus": None,
                "risk_traffic_light": RiskTrafficLight.RED.value,
                "guardrail_notes": [reason],
            },
            "mesocycle": None,
            "retest_rule": {"next_assessment_days": 7, "required_tests": ["READINESS_CHECK"]},
        }

    v_0_10 = round(10.0 / data.t_10m_s, 2)
    v_10_30 = round(20.0 / (data.t_30m_s - data.t_10m_s), 2)
    v_0_30 = round(30.0 / data.t_30m_s, 2)
    accel_vel_ratio = round(v_0_10 / v_10_30, 3)
    asym_pct, deficit_side = compute_asymmetry(data.hop_left_cm, data.hop_right_cm)

    pct_v_0_10 = _estimate_percentile_proxy(v_0_10, benchmarks.v_0_10_p35)
    pct_v_10_30 = _estimate_percentile_proxy(v_10_30, benchmarks.v_10_30_p35)
    pct_cmj = _estimate_percentile_proxy(data.cmj_cm, benchmarks.cmj_p35)

    secondary_focus: str | None = None
    traffic_light = RiskTrafficLight.GREEN

    if asym_pct >= 15.0:
        phenotype = Phenotype.ASYMMETRY_PRIORITY
        traffic_light = RiskTrafficLight.AMBER
        guardrail_notes.append(f"Asimetría {asym_pct}% >= 15%: priorizar unilateral y control excéntrico.")
        if data.growth_spurt_flag:
            secondary_focus = Phenotype.GROWTH_SHIELD.value
    elif data.growth_spurt_flag:
        phenotype = Phenotype.GROWTH_SHIELD
        traffic_light = RiskTrafficLight.AMBER
        guardrail_notes.append("Ventana de crecimiento activa: limitar impactos máximos.")
    elif pct_v_0_10 < 35 and accel_vel_ratio < benchmarks.ratio_min:
        phenotype = Phenotype.ACCEL_DEFICIT
    elif pct_v_10_30 < 35 and accel_vel_ratio > benchmarks.ratio_max:
        phenotype = Phenotype.MAX_VEL_DEFICIT
    elif pct_cmj < 35:
        phenotype = Phenotype.FORCE_JUMP_DEFICIT
    else:
        phenotype = Phenotype.BALANCED_PROGRESSION

    volume_modifier = 1.0
    sessions_per_week = 2 if data.season_phase == "COMPETITION" else 3
    max_sprint_m = 180 if phenotype == Phenotype.ASYMMETRY_PRIORITY else 240
    max_plyo_contacts = 48 if data.growth_spurt_flag else 80

    if readiness < 5.5:
        volume_modifier *= 0.75
        max_sprint_m = min(max_sprint_m, 120)
        traffic_light = RiskTrafficLight.AMBER
        guardrail_notes.append("Readiness < 5.5: volumen reducido -25% y sin sprints máx.")

    return {
        "schema_version": data.schema_version,
        "prescription_id": prescription_id,
        "generated_at": generated_at,
        "athlete": {
            "athlete_id": data.athlete_id,
            "category": data.category,
            "position": data.position,
            "growth_spurt_flag": data.growth_spurt_flag,
            "readiness_score": readiness,
        },
        "metrics_computed": {
            "v_0_10_mps": v_0_10,
            "v_10_30_mps": v_10_30,
            "v_0_30_mps": v_0_30,
            "accel_vel_ratio": accel_vel_ratio,
            "asymmetry_pct": asym_pct,
            "deficit_side": deficit_side,
            "cmj_cm": data.cmj_cm,
            "percentile_ref": {"v_0_10": pct_v_0_10, "v_10_30": pct_v_10_30, "cmj": pct_cmj},
        },
        "decision": {
            "status": "ACTIVE",
            "phenotype": phenotype.value,
            "secondary_focus": secondary_focus,
            "risk_traffic_light": traffic_light.value,
            "guardrail_notes": guardrail_notes,
        },
        "mesocycle": {
            "duration_weeks": 4,
            "sessions_per_week": sessions_per_week,
            "caps": {
                "max_sprint_meters_per_session": max_sprint_m,
                "max_plyo_contacts_per_session": max_plyo_contacts,
                "volume_modifier": round(volume_modifier, 2),
            },
        },
        "retest_rule": {
            "next_assessment_days": 28,
            "required_tests": ["10m", "30m", "CMJ", "SINGLE_LEG_HOP_L_R"],
        },
    }
