from datetime import datetime, timezone
import json
import pandas as pd
import streamlit as st

from db import fetch_history, init_db, save_assessment, upsert_athlete
from engine import AssessmentInput, build_prescription, load_benchmarks
from exporter import build_report_pdf

st.set_page_config(page_title="FV Fútbol Base", layout="wide")
init_db()

BENCH_VERSION, BENCHMARKS = load_benchmarks("benchmarks.json")

st.title("FV Fútbol Base — Evaluador y Prescriptor")
st.caption(f"Baremos activos: {BENCH_VERSION}")

tab_eval, tab_hist, tab_export = st.tabs(["Nueva evaluación", "Historial y re-test", "Ficha PDF / JSON"])

with tab_eval:
    with st.form("eval_form"):
        c_club, c_id, c_name = st.columns(3)
        club_code = c_club.text_input("Código club / academia", value="ACAD_YARACUY")
        athlete_id = c_id.text_input("ID atleta", value="ath_101")
        athlete_name = c_name.text_input("Nombre o alias", value="Jugador 101")

        col1, col2, col3 = st.columns(3)
        category = col1.selectbox("Categoría", list(BENCHMARKS.keys()), index=4)
        position = col2.selectbox("Posición", ["WINGER", "FW", "CM", "CB", "FB", "GK"])
        season_phase = col3.selectbox("Fase", ["COMPETITION", "PRESEASON", "OFFSEASON"])

        t1, t2, t3, t4, t5 = st.columns(5)
        t_10m = t1.number_input("10m (s)", min_value=0.5, max_value=5.0, value=1.85, step=0.01)
        t_30m = t2.number_input("30m (s)", min_value=1.0, max_value=9.0, value=4.45, step=0.01)
        cmj = t3.number_input("CMJ (cm)", min_value=5.0, max_value=80.0, value=32.0, step=0.5)
        hop_l = t4.number_input("Hop Izq (cm)", min_value=20.0, max_value=300.0, value=148.0, step=1.0)
        hop_r = t5.number_input("Hop Der (cm)", min_value=20.0, max_value=300.0, value=170.0, step=1.0)

        s1, s2, s3 = st.columns(3)
        sleep_n = s1.slider("Sueño (0-10)", 0.0, 10.0, 7.5, 0.5)
        rpe_f = s2.slider("Fatiga previa (0-10)", 0.0, 10.0, 3.0, 0.5)
        soreness = s3.slider("Dolor muscular (0-10)", 0.0, 10.0, 2.0, 0.5)

        pain = st.checkbox("Dolor articular agudo")
        spurt = st.checkbox("Pico de crecimiento / estirón activo")
        submitted = st.form_submit_button("Guardar y calcular prescripción")

    if submitted:
        now_iso = datetime.now(timezone.utc).isoformat()
        rx_id = f"rx_{datetime.now().strftime('%Y%m%d%H%M%S')}_{athlete_id}"
        upsert_athlete(athlete_id, athlete_name, category, position, club_code)

        inp = AssessmentInput(
            athlete_id=athlete_id,
            category=category,
            position=position,
            season_phase=season_phase,  # type: ignore[arg-type]
            t_10m_s=t_10m,
            t_30m_s=t_30m,
            cmj_cm=cmj,
            hop_left_cm=hop_l,
            hop_right_cm=hop_r,
            sleep_norm_0_10=sleep_n,
            rpe_fatigue_0_10=rpe_f,
            muscle_soreness_0_10=soreness,
            acute_joint_pain=pain,
            growth_spurt_flag=spurt,
        )
        rx = build_prescription(inp, BENCHMARKS[category], rx_id, now_iso)
        save_assessment(athlete_id, now_iso, BENCH_VERSION, rx)

        st.session_state["last_rx"] = rx
        st.session_state["last_athlete"] = (athlete_name, club_code)

        st.success(f"Guardado en SQLite — Estado: {rx['decision']['status']} | Fenotipo: {rx['decision']['phenotype']}")
        for note in rx["decision"]["guardrail_notes"]:
            st.warning(note)
        st.json(rx)

with tab_hist:
    h_col1, h_col2 = st.columns(2)
    lookup_id = h_col1.text_input("ID atleta a consultar", value="ath_101", key="hist_id")
    lookup_club = h_col2.text_input("Filtrar por club (o ALL)", value="ALL", key="hist_club")

    rows = fetch_history(lookup_id, None if lookup_club == "ALL" else lookup_club)
    if rows:
        df = pd.DataFrame(
            [
                {
                    "fecha": r["recorded_at"][:16],
                    "baremo": r["benchmark_version"],
                    "fenotipo": r["phenotype"],
                    "readiness": r["readiness_score"],
                    "asimetria_%": r["asymmetry_pct"],
                }
                for r in rows
            ]
        )
        st.dataframe(df, use_container_width=True)
        st.line_chart(df.set_index("fecha")[["asimetria_%", "readiness"]])
    else:
        st.info("No hay evaluaciones registradas con ese filtro.")

with tab_export:
    last_rx = st.session_state.get("last_rx")
    if not last_rx:
        st.info("Calcula una evaluación en la primera pestaña para exportar PDF o JSON.")
    else:
        name, club = st.session_state.get("last_athlete", ("Atleta", "DEFAULT"))
        pdf_bytes = build_report_pdf(name, club, last_rx)
        st.download_button(
            label="Descargar ficha PDF",
            data=pdf_bytes,
            file_name=f"{last_rx['prescription_id']}.pdf",
            mime="application/pdf",
        )
        st.download_button(
            label="Descargar prescripción JSON",
            data=json.dumps(last_rx, indent=2, ensure_ascii=False),
            file_name=f"{last_rx['prescription_id']}.json",
            mime="application/json",
        )
