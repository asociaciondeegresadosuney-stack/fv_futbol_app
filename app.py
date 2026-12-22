from __future__ import annotations

import csv
from datetime import date, datetime, timezone
import io
import json
import os
from pathlib import Path
import pandas as pd
import streamlit as st

from auth import (
    SessionUser,
    authenticate,
    create_club,
    create_club_and_admin,
    create_club_user,
    list_club_users,
    list_clubs,
    log_audit,
    renew_club_license,
)
from db import (
    _sql,
    fetch_history,
    get_conn,
    init_db,
    is_postgres,
    save_assessment,
    upsert_athlete,
)
from engine import AssessmentInput, build_prescription, load_benchmarks
from exporter import build_report_pdf

LOGO_PATH = Path("assets/logo.png")
DB_PATH = Path("data/fv_app.db")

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
    query = _sql("SELECT COUNT(*) AS total FROM athletes WHERE club_code = ?")
    with get_conn() as conn:
        row = conn.execute(query, (club_code,)).fetchone()
    return int(row["total"]) if row else 0


def _athlete_exists_in_club(athlete_id: str, club_code: str) -> bool:
    query = _sql("SELECT 1 FROM athletes WHERE athlete_id = ? AND club_code = ?")
    with get_conn() as conn:
        row = conn.execute(query, (athlete_id, club_code)).fetchone()
    return row is not None


def build_club_assessments_csv(club_code: str) -> tuple[bytes, int]:
    query = _sql(
        """
        SELECT
            a.id AS assessment_id,
            a.recorded_at,
            a.athlete_id,
            at.name AS athlete_name,
            at.category,
            at.position,
            at.club_code,
            a.benchmark_version,
            a.status,
            a.phenotype,
            a.readiness_score,
            a.asymmetry_pct,
            a.prescription_json
        FROM assessments a
        JOIN athletes at ON at.athlete_id = a.athlete_id
        WHERE at.club_code = ?
        ORDER BY a.recorded_at DESC, a.id DESC
        """
    )
    with get_conn() as conn:
        rows = conn.execute(query, (club_code,)).fetchall()

    buffer = io.StringIO()
    fieldnames = [
        "assessment_id",
        "recorded_at",
        "club_code",
        "athlete_id",
        "athlete_name",
        "category",
        "position",
        "benchmark_version",
        "status",
        "phenotype",
        "readiness_score",
        "asymmetry_pct",
        "risk_traffic_light",
        "prescription_id",
    ]
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()

    for r in rows:
        rx_raw = r["prescription_json"]
        rx = json.loads(rx_raw) if isinstance(rx_raw, str) else (rx_raw or {})
        decision = rx.get("decision") or {}
        writer.writerow(
            {
                "assessment_id": r["assessment_id"],
                "recorded_at": r["recorded_at"],
                "club_code": r["club_code"],
                "athlete_id": r["athlete_id"],
                "athlete_name": r["athlete_name"],
                "category": r["category"],
                "position": r["position"],
                "benchmark_version": r["benchmark_version"],
                "status": r["status"],
                "phenotype": r["phenotype"],
                "readiness_score": r["readiness_score"],
                "asymmetry_pct": r["asymmetry_pct"],
                "risk_traffic_light": decision.get("risk_traffic_light", ""),
                "prescription_id": rx.get("prescription_id", ""),
            }
        )

    return buffer.getvalue().encode("utf-8-sig"), len(rows)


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
is_admin = user.role == "ADMIN"
can_write = user.role in ("ADMIN", "COACH")
current_athletes = _count_club_athletes(user.club_code)
storage_label = "Supabase PostgreSQL" if is_postgres() else "SQLite local"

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
    st.caption(f"Almacenamiento: {storage_label}")
    if st.button("Cerrar sesión", key="logout_btn"):
        log_audit(user.email, user.club_code, "LOGOUT")
        st.session_state.pop("auth_user", None)
        st.rerun()

_render_brand_header(
    f"Baremos activos: {BENCH_VERSION} | Club: {user.club_code} | {storage_label}"
)

tab_labels = ["Nueva evaluación", "Historial y re-test", "Ficha PDF / JSON"]
if is_admin:
    tab_labels.append("Administración B2B")

tabs = st.tabs(tab_labels)
tab_eval, tab_hist, tab_export = tabs[0], tabs[1], tabs[2]
tab_admin = tabs[3] if is_admin else None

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

            st.success(
                f"Guardado en {storage_label} ({user.club_code}) — "
                f"Estado: {rx['decision']['status']} | Fenotipo: {rx['decision']['phenotype']}"
            )
            for note in rx["decision"]["guardrail_notes"]:
                st.warning(note)
            st.json(rx)

with tab_hist:
    export_club_code = user.club_code
    if is_admin and user.club_code == "PLATFORM":
        club_codes = [str(c["club_code"]) for c in list_clubs()]
        if club_codes:
            export_club_code = st.selectbox(
                "Club para consulta y exportación CSV",
                club_codes,
                index=club_codes.index("PLATFORM") if "PLATFORM" in club_codes else 0,
                key="hist_club_select",
            )

    csv_bytes, total_rows = build_club_assessments_csv(export_club_code)
    if total_rows > 0:
        if st.download_button(
            label=f"Descargar todas las evaluaciones ({export_club_code}) en CSV",
            data=csv_bytes,
            file_name=f"evaluaciones_{export_club_code}_{date.today().isoformat()}.csv",
            mime="text/csv",
            key="dl_club_csv",
        ):
            log_audit(user.email, user.club_code, "EXPORT_CLUB_CSV", export_club_code)
    else:
        st.caption(f"No hay evaluaciones para exportar en el club {export_club_code}.")

    st.divider()
    lookup_id = st.text_input("ID atleta a consultar", value="ath_101", key="hist_id").strip()
    rows = fetch_history(lookup_id, export_club_code)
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
    st.subheader("Exportar fichas guardadas")

    with get_conn() as conn:
        query = _sql(
            "SELECT athlete_id, name FROM athletes WHERE club_code = ? ORDER BY athlete_id ASC"
        )
        club_athletes = conn.execute(query, (user.club_code,)).fetchall()

    if not club_athletes:
        st.info("Aún no hay atletas con evaluaciones guardadas en tu club.")
    else:
        athlete_map = {
            f"{r['athlete_id']} — {r['name']}": (r["athlete_id"], r["name"])
            for r in club_athletes
        }
        selected_label = st.selectbox("Seleccionar atleta", list(athlete_map.keys()), key="exp_ath")
        sel_id, sel_name = athlete_map[selected_label]

        hist_rows = fetch_history(sel_id, user.club_code)
        if not hist_rows:
            st.info("Este atleta aún no tiene evaluaciones registradas.")
        else:
            eval_options = {
                f"{r['recorded_at'][:16]} | {r['phenotype']} | Readiness {r['readiness_score']}": r
                for r in reversed(hist_rows)
            }
            selected_eval_label = st.selectbox(
                "Seleccionar evaluación", list(eval_options.keys()), key="exp_eval"
            )
            chosen_row = eval_options[selected_eval_label]
            chosen_rx = json.loads(chosen_row["prescription_json"])

            pdf_bytes = build_report_pdf(sel_name, user.club_code, chosen_rx)
            c_pdf, c_json = st.columns(2)
            with c_pdf:
                if st.download_button(
                    label="Descargar ficha PDF corporativa",
                    data=pdf_bytes,
                    file_name=f"{chosen_rx['prescription_id']}.pdf",
                    mime="application/pdf",
                    key="dl_pdf_chosen",
                ):
                    log_audit(user.email, user.club_code, "EXPORT_PDF", chosen_rx["prescription_id"])
            with c_json:
                st.download_button(
                    label="Descargar prescripción JSON",
                    data=json.dumps(chosen_rx, indent=2, ensure_ascii=False),
                    file_name=f"{chosen_rx['prescription_id']}.json",
                    mime="application/json",
                    key="dl_json_chosen",
                )

if tab_admin is not None:
    with tab_admin:
        st.subheader("Gestión de licencias, clubes y usuarios")

        clubs = list_clubs()
        club_codes = [str(c["club_code"]) for c in clubs]

        col_create_club, col_renew_club = st.columns(2)

        with col_create_club:
            st.markdown("#### 1. Crear nuevo club")
            with st.form("create_club_form"):
                new_code = st.text_input("Código club (ej. ACAD_YARACUY)")
                new_name = st.text_input("Nombre comercial del club")
                new_plan = st.selectbox("Plan", ["PILOT", "B2B_BASE", "B2B_PRO", "B2B_ENTERPRISE"])
                new_max = st.number_input("Cupo máximo de atletas", min_value=5, max_value=2000, value=40, step=5)
                new_until = st.date_input("Vigente hasta", value=date(2027, 12, 31))
                create_club_btn = st.form_submit_button("Crear club")

            if create_club_btn:
                if not new_code.strip() or not new_name.strip():
                    st.error("Indica código y nombre del club.")
                else:
                    try:
                        create_club(
                            club_code=new_code,
                            name=new_name,
                            plan_tier=new_plan,
                            max_athletes=int(new_max),
                            active_until=new_until.isoformat(),
                        )
                        log_audit(user.email, user.club_code, "CREATE_CLUB", new_code.strip().upper())
                        st.success(f"Club {new_code.strip().upper()} creado.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"No se pudo crear el club: {exc}")

        with col_renew_club:
            st.markdown("#### 2. Renovar vigencia / cupo de club")
            if not club_codes:
                st.info("Aún no hay clubes registrados.")
            else:
                selected_club = st.selectbox("Seleccionar club", club_codes, key="renew_club_select")
                current_row = next(c for c in clubs if c["club_code"] == selected_club)
                try:
                    default_date = date.fromisoformat(str(current_row["active_until"])[:10])
                except Exception:
                    default_date = date(2027, 12, 31)

                with st.form("renew_club_form"):
                    renew_until = st.date_input("Nueva fecha active_until", value=default_date)
                    renew_max = st.number_input(
                        "Cupo atletas",
                        min_value=1,
                        max_value=5000,
                        value=int(current_row["max_athletes"]),
                        step=5,
                    )
                    renew_active = st.checkbox("Licencia activa", value=bool(current_row["is_active"]))
                    renew_btn = st.form_submit_button("Guardar renovación")

                if renew_btn:
                    renew_club_license(
                        club_code=selected_club,
                        active_until=renew_until.isoformat(),
                        max_athletes=int(renew_max),
                        is_active=renew_active,
                    )
                    log_audit(
                        user.email,
                        user.club_code,
                        "RENEW_LICENSE",
                        f"{selected_club}:{renew_until.isoformat()}",
                    )
                    st.success(f"Licencia de {selected_club} actualizada hasta {renew_until.isoformat()}.")
                    st.rerun()

        st.divider()
        st.markdown("#### 3. Crear usuario COACH o VIEWER")
        if not club_codes:
            st.info("Crea primero un club para asignar usuarios.")
        else:
            with st.form("create_user_form"):
                u_col1, u_col2, u_col3, u_col4 = st.columns(4)
                u_email = u_col1.text_input("Correo usuario")
                u_pass = u_col2.text_input("Contraseña inicial", type="password")
                u_role = u_col3.selectbox("Rol", ["COACH", "VIEWER"])
                u_club = u_col4.selectbox("Club asignado", club_codes, key="user_club_select")
                create_user_btn = st.form_submit_button("Crear usuario")

            if create_user_btn:
                if not u_email.strip() or len(u_pass) < 8:
                    st.error("Indica un correo válido y contraseña de al menos 8 caracteres.")
                else:
                    try:
                        create_club_user(
                            email=u_email,
                            password=u_pass,
                            role=u_role,  # type: ignore[arg-type]
                            club_code=u_club,
                        )
                        log_audit(user.email, user.club_code, "CREATE_USER", f"{u_email.strip().lower()}@{u_club}")
                        st.success(f"Usuario {u_email.strip().lower()} ({u_role}) creado en {u_club}.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"No se pudo crear el usuario: {exc}")

        st.divider()
        st.markdown("#### Clubes registrados")
        if clubs:
            st.dataframe(pd.DataFrame(clubs), use_container_width=True)

        st.markdown("#### Usuarios registrados")
        users_rows = list_club_users()
        if users_rows:
            st.dataframe(pd.DataFrame(users_rows), use_container_width=True)

        st.divider()
        if is_postgres():
            st.success("Persistencia activa en Supabase PostgreSQL. No depende del disco local.")
        else:
            st.markdown("#### Respaldo de base de datos (SQLite local)")
            if DB_PATH.exists():
                st.download_button(
                    label="Descargar respaldo fv_app.db",
                    data=DB_PATH.read_bytes(),
                    file_name=f"fv_app_backup_{date.today().isoformat()}.db",
                    mime="application/octet-stream",
                    key="dl_db_backup",
                )

            uploaded_db = st.file_uploader("Restaurar respaldo (.db)", type=["db"], key="upload_db_backup")
            if uploaded_db is not None and st.button("Restaurar base de datos", key="restore_db_btn"):
                DB_PATH.parent.mkdir(parents=True, exist_ok=True)
                DB_PATH.write_bytes(uploaded_db.getvalue())
                st.success("Base de datos restaurada. Recarga la página.")
                st.rerun()
