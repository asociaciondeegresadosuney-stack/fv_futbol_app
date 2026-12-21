from __future__ import annotations

from pathlib import Path
from typing import Any
from fpdf import FPDF

LOGO_PATH = Path("assets/logo.png")


def _safe_text(value: Any) -> str:
    """Normaliza texto para fuentes base Helvetica (Latin-1) sin romper el PDF."""
    text = str(value)
    replacements = {
        "—": "-",
        "–": "-",
        "“": '"',
        "”": '"',
        "’": "'",
        "•": "-",
        "á": "a",
        "é": "e",
        "í": "i",
        "ó": "o",
        "ú": "u",
        "Á": "A",
        "É": "E",
        "Í": "I",
        "Ó": "O",
        "Ú": "U",
        "ñ": "n",
        "Ñ": "N",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", errors="replace").decode("latin-1")


class CorporatePDF(FPDF):
    def __init__(self, club_code: str, logo_path: Path = LOGO_PATH) -> None:
        super().__init__()
        self.club_code = club_code
        self.logo_path = logo_path
        self.set_auto_page_break(auto=True, margin=16)

    def header(self) -> None:
        start_y = 10
        text_x = 12

        if self.logo_path.exists():
            try:
                self.image(str(self.logo_path), x=12, y=start_y, w=22)
                text_x = 38
            except Exception:
                text_x = 12

        self.set_xy(text_x, start_y)
        self.set_font("Helvetica", "B", 13)
        self.cell(0, 6, _safe_text("Lcdo. Carlos Pacheco"), ln=True)

        self.set_x(text_x)
        self.set_font("Helvetica", "", 9)
        self.set_text_color(80, 80, 80)
        self.cell(
            0,
            5,
            _safe_text(f"Ciencias del Deporte | Fuerza-Velocidad Futbol Base | Club: {self.club_code}"),
            ln=True,
        )
        self.set_text_color(0, 0, 0)

        line_y = max(self.get_y() + 2, start_y + 24)
        self.set_draw_color(30, 64, 120)
        self.set_line_width(0.6)
        self.line(12, line_y, 198, line_y)
        self.ln(6)

    def footer(self) -> None:
        self.set_y(-13)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(110, 110, 110)
        self.cell(
            0,
            8,
            _safe_text(
                f"Documento de apoyo al entrenamiento (no sustituye valoracion medica) - Pag. {self.page_no()}"
            ),
            align="C",
        )
        self.set_text_color(0, 0, 0)


def build_report_pdf(athlete_name: str, club_code: str, rx: dict[str, Any]) -> bytes:
    pdf = CorporatePDF(club_code=club_code)
    pdf.add_page()

    athlete = rx["athlete"]
    decision = rx["decision"]

    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, _safe_text("Ficha de Evaluacion Fuerza-Velocidad"), ln=True)
    pdf.ln(1)

    pdf.set_fill_color(242, 245, 250)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(
        0,
        6,
        _safe_text(
            f"Atleta: {athlete_name} ({athlete['athlete_id']})  |  Categoria: {athlete['category']}  |  Posicion: {athlete['position']}\n"
            f"ID Prescripcion: {rx['prescription_id']}  |  Estado: {decision['status']}  |  Semaforo: {decision['risk_traffic_light']}\n"
            f"Fenotipo: {decision['phenotype']}  |  Readiness: {athlete['readiness_score']}/10"
        ),
        fill=True,
    )
    pdf.ln(4)

    metrics = rx.get("metrics_computed")
    if metrics:
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, _safe_text("Metricas Calculadas"), ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(
            0,
            6,
            _safe_text(
                f"- Velocidades: v0-10 = {metrics['v_0_10_mps']} m/s | v10-30 = {metrics['v_10_30_mps']} m/s | v0-30 = {metrics['v_0_30_mps']} m/s\n"
                f"- Ratio Acel/Vel: {metrics['accel_vel_ratio']} | Asimetria: {metrics['asymmetry_pct']}% ({metrics['deficit_side']}) | CMJ: {metrics['cmj_cm']} cm"
            ),
        )
        pdf.ln(3)

    meso = rx.get("mesocycle")
    if meso:
        caps = meso["caps"]
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, _safe_text("Topes del Mesociclo (4 semanas)"), ln=True)
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(
            0,
            6,
            _safe_text(
                f"- Frecuencia: {meso['sessions_per_week']} sesiones/sem | Factor volumen: {caps['volume_modifier']}\n"
                f"- Tope sprint/sesion: {caps['max_sprint_meters_per_session']} m | Tope pliometria: {caps['max_plyo_contacts_per_session']} contactos"
            ),
        )
        pdf.ln(3)

    notes = decision.get("guardrail_notes") or []
    if notes:
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, _safe_text("Guardrails y Notas Tecnicas"), ln=True)
        pdf.set_font("Helvetica", "", 10)
        for note in notes:
            pdf.multi_cell(0, 6, _safe_text(f"- {note}"))
        pdf.ln(2)

    retest = rx.get("retest_rule") or {}
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(
        0,
        7,
        _safe_text(f"Proximo re-test sugerido: en {retest.get('next_assessment_days', 28)} dias."),
        ln=True,
    )

    out = pdf.output()
    return bytes(out) if isinstance(out, (bytes, bytearray)) else out.encode("latin-1")
