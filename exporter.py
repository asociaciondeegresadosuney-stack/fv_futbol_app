from __future__ import annotations

from typing import Any
from fpdf import FPDF


def build_report_pdf(athlete_name: str, club_code: str, rx: dict[str, Any]) -> bytes:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 10, "Ficha de Evaluacion Fuerza-Velocidad (Futbol Base)", ln=True)

    athlete = rx["athlete"]
    decision = rx["decision"]
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(
        0,
        7,
        f"Atleta: {athlete_name} ({athlete['athlete_id']}) | Club: {club_code} | Cat: {athlete['category']} | Pos: {athlete['position']}",
        ln=True,
    )
    pdf.cell(
        0,
        7,
        f"ID Prescripcion: {rx['prescription_id']} | Estado: {decision['status']} | Semaforo: {decision['risk_traffic_light']}",
        ln=True,
    )
    pdf.cell(0, 7, f"Fenotipo: {decision['phenotype']} | Readiness: {athlete['readiness_score']}/10", ln=True)
    pdf.ln(4)

    metrics = rx.get("metrics_computed")
    if metrics:
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "Metricas Calculadas", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(
            0,
            6,
            f"v0-10: {metrics['v_0_10_mps']} m/s | v10-30: {metrics['v_10_30_mps']} m/s | v0-30: {metrics['v_0_30_mps']} m/s\n"
            f"Ratio Acel/Vel: {metrics['accel_vel_ratio']} | Asimetria: {metrics['asymmetry_pct']}% ({metrics['deficit_side']}) | CMJ: {metrics['cmj_cm']} cm",
        )
        pdf.ln(3)

    meso = rx.get("mesocycle")
    if meso:
        caps = meso["caps"]
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "Topes del Mesociclo (4 semanas)", ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(
            0,
            6,
            f"Frecuencia: {meso['sessions_per_week']} sesiones/sem | Factor volumen: {caps['volume_modifier']}\n"
            f"Tope sprint/sesion: {caps['max_sprint_meters_per_session']} m | Tope pliometria: {caps['max_plyo_contacts_per_session']} contactos",
        )
        pdf.ln(3)

    notes = decision.get("guardrail_notes") or []
    if notes:
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "Guardrails y Notas", ln=True)
        pdf.set_font("Helvetica", "", 10)
        for note in notes:
            pdf.multi_cell(0, 6, f"- {note}")

    retest = rx.get("retest_rule") or {}
    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(
        0,
        5,
        f"Proximo re-test sugerido: en {retest.get('next_assessment_days', 28)} dias. "
        "Herramienta de apoyo al entrenamiento; no sustituye valoracion medica.",
    )

    out = pdf.output()
    return bytes(out) if isinstance(out, (bytes, bytearray)) else out.encode("latin-1")
