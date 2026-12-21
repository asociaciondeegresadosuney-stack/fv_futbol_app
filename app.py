from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pandas as pd
import streamlit as st

from auth import SessionUser, authenticate, create_club_and_admin, log_audit
from db import fetch_history, get_conn, init_db, save_assessment, upsert_athlete
from engine import AssessmentInput, build_prescription, load_benchmarks
from exporter import build_report_pdf

LOGO_PATH = Path("assets/logo.png")

st.set_page_config(
    page_title="FV Fútbol Base | Lcdo. Carlos Pacheco",
    page_icon=str(LOGO_PATH) if LOGO_PATH.exists() else "⚽",
    layout="wide",
)

init_db()


def _get_secret_or_env(key: str) -> str | None:
    try:
        if key in st.secrets:
            val = str(st.secrets[key]).strip()
            if val:
                return val
    except Exception:
        pass
    env_val = os.getenv(key)
    return env_val.strip() if env_val else None


def bootstrap_admin() -> None:
    admin_email = _get_secret_or_env("BOOTSTRAP_ADMIN_EMAIL")
    admin_pass = _get_secret_or_env("BOOTSTRAP_ADMIN_PASSWORD")
    if admin_email and admin_pass:
        create_club_and_admin(
            club_code="PLATFORM",
            club_name="Lcdo. Carlos Pacheco — Administración",
            admin_email=admin_email,
            admin_password=admin_pass,
            max_athletes=500,
            active_until="2030-12-31",
        )


bootstrap_admin()

BENCH_VERSION, BENCHMARKS = load_benchmarks("benchmarks.json")


def _render_brand_header(subtitle: str) -> None:
    col_logo, col_title = st.columns([1, 6], vertical_alignment="center")
    with col_logo:
        if LOGO_PATH.exists():
            st.image(str(LOGO_PATH), width=92)
    with col_title:
        st.markdown("## FV Fútbol Base — Lcdo. Carlos Pacheco")
        st.caption(subtitle)
    st.divider()


def _count_club_athletes(club_code: str) -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total FROM athletes WHERE club_code = ?",
            (club_code,),
        ).fetchone()
    return int(row["total"]) if row else 0


def _athlete_exists_in_club(athlete_id: str, club_code: str) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM athletes WHERE athlete_id = ? AND club_code = ?",
            (athlete_id, club_code),
        ).fetchone()
    return row is not None


def _render_login() -> SessionUser:
    _render_brand_header("Acceso B2B | Evaluación y Prescripción Fuerza-Velocidad")
    st.subheader("Iniciar sesión")

    with st.form("login_form"):
        email = st.text_input("Correo electrónico")
        password = st.text_input("Contraseña", type="password")
        submitted = st.form_submit_button("Ingresar")

    if submitted:
        user = authenticate(email, password)
        if user is None:
            st.error("Credenciales inválidas, usuario inactivo o licencia vencida.")
            st.stop()
        st.session_state["auth_user"] = user
        log_audit(user.email, user.club_code, "LOGIN_SUCCESS")
        st.rerun()

    st.stop()


def _require_user() -> SessionUser:
    user: SessionUser | None = st.session_state.get("auth_user")
    if user is None:
        return _render_login()
    return user


user = _require_user()
can_write = user.role in ("ADMIN", "COACH")
current_athletes = _count_club_athletes(user.club_code)

with st.sidebar:
    if LOGO_PATH.exists():
        st.image(str(LOGO_PATH), width=150)
    st.markdown("### Lcdo. Carlos Pacheco")
    st.divider()
    st.markdown(f"**Club:** {user.club_name} (`{user.club_code}`)")
    st.markdown(f"**Usuario:** {user.email}")
    st.markdown(f"**Rol:** `{user.role}`")
    st.markdown(f"**Cupo atletas:** {current_athletes} / {user.max_athletes}")
    st.markdown(f"**Licencia vigente hasta:** {user.active_until}")
    if st.button("Cerrar sesión"):
        log_audit(user.email, user.club_code, "LOGOUT")
        st.session_state.pop("auth_user", None)
        st.session_state.pop("last_rx", None)
        st.session_state.pop("last_athlete", None)
        st.rerun()

_render_brand_header(f"Baremos activos: {BENCH_VERSION} | Club: {user.club_code}")

tab_eval, tab_hist, tab_export = st.tabs(
    ["Nueva evaluación", "Historial y re-test", "Ficha PDF / JSON"]
)

with tab_eval:
    if not can_write:
        st.info(
            "Tu rol es VIEWER (solo lectura). Puedes revisar el historial y descargar fichas "
            "en las otras pestañas, pero no registrar nuevas evaluaciones."
        )
    else:
        with st.form("eval_form"):
            c_id, c_name = st.columns(2)
            athlete_id = c_id.text_input("ID atleta", value="ath_101").strip()
            athlete_name = c_name.text_input("Nombre o alias", value="Jugador 101").strip()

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
            if not athlete_id or not athlete_name:
                st.error("Debes indicar ID y nombre/alias del atleta.")
                st.stop()

            is_existing = _athlete_exists_in_club(athlete_id, user.club_code)
            if not is_existing and current_athletes >= user.max_athletes:
                log_audit(user.email, user.club_code, "QUOTA_EXCEEDED", athlete_id)
                st.error(
                    f"Cupo alcanzado ({current_athletes}/{user.max_athletes} atletas) para "
                    f"{user.club_name}. Solicita ampliación de licencia para dar de alta a {athlete_id}."
                )
                st.stop()

            now_iso = datetime.now(timezone.utc).isoformat()
            rx_id = f"rx_{datetime.now().strftime('%Y%m%d%H%M%S')}_{athlete_id}"

            upsert_athlete(
                athlete_id=athlete_id,
                name=athlete_name,
                category=category,
                position=position,
                club_code=user.club_code,
            )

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
            log_audit(user.email, user.club_code, "SAVE_ASSESSMENT", rx_id)

            st.session_state["last_rx"] = rx
            st.session_state["last_athlete"] = (athlete_name, user.club_code)

            st.success(
                f"Guardado en SQLite ({user.club_code}) — "
                f"Estado: {rx['decision']['status']} | Fenotipo: {rx['decision']['phenotype']}"
            )
            for note in rx["decision"]["guardrail_notes"]:
                st.warning(note)
            st.json(rx)

with tab_hist:
    lookup_id = st.text_input("ID atleta a consultar", value="ath_101", key="hist_id").strip()
    rows = fetch_history(lookup_id, user.club_code)
    if rows:
        df = pd.DataFrame(
            [
                {
                    "fecha": r["recorded_at"][:16],
                    "atleta": r["name"],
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
        st.info("No hay evaluaciones registradas para este atleta en tu club.")

with tab_export:
    last_rx = st.session_state.get("last_rx")
    if not last_rx:
        st.info("Calcula una evaluación en la primera pestaña para exportar PDF o JSON.")
    else:
        name, club = st.session_state.get("last_athlete", ("Atleta", user.club_code))
        pdf_bytes = build_report_pdf(name, club, last_rx)

        if st.download_button(
            label="Descargar ficha PDF corporativa",
            data=pdf_bytes,
            file_name=f"{last_rx['prescription_id']}.pdf",
            mime="application/pdf",
        ):
            log_audit(user.email, user.club_code, "EXPORT_PDF", last_rx["prescription_id"])

        st.download_button(
            label="Descargar prescripción JSON",
            data=json.dumps(last_rx, indent=2, ensure_ascii=False),
            file_name=f"{last_rx['prescription_id']}.json",
            mime="application/json",
        )
