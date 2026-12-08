import streamlit as st
import pandas as pd
import yfinance as yf
from google import genai
import smtplib
from email.message import EmailMessage
from datetime import date, datetime
import json
import os
import re
import time
import base64
import requests

# ==============================================================================
# CONFIGURACIÓN DE PÁGINA
# ==============================================================================
st.set_page_config(
    page_title="MarketPulse AI",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# ==============================================================================
# CONFIGURACIÓN INTERNA Y LECTURA AUTOMÁTICA DE SECRETS
# ==============================================================================
DESTINATARIO_DEFAULT = st.secrets.get("DESTINATARIO_DEFAULT", "")
APP_PASSWORD_GMAIL = st.secrets.get("APP_PASSWORD_GMAIL", "")
GEMINI_API_KEY = st.secrets.get("GEMINI_API_KEY", "")
GITHUB_TOKEN = st.secrets.get("GITHUB_TOKEN", "")
GITHUB_REPO = st.secrets.get("GITHUB_REPO", "")

UMBRAL_ALERTA_DIARIA = 10.0
DEF_SL_INDIVIDUAL = -2.5
DEF_SL_GLOBAL = -1.8
DEF_MAX_SESIONES = 5
ARCHIVO_CARTERA_LOCAL = "/tmp/cartera_activa.json"
ARCHIVO_CARTERA_REPO = "cartera_activa.json"

BLOQUES_TICKERS = {
    "AAPL": "Tech & IA", "MSFT": "Tech & IA", "NVDA": "Tech & IA", "GOOGL": "Tech & IA",
    "AMZN": "Tech & IA", "META": "Tech & IA", "TSLA": "Tech & IA", "AVGO": "Tech & IA",
    "ORCL": "Tech & IA", "CRM": "Tech & IA", "AMD": "Tech & IA", "INTC": "Tech & IA",
    "QCOM": "Tech & IA", "NFLX": "Tech & IA", "ADBE": "Tech & IA", "PLTR": "Tech & IA",
    "SNOW": "Tech & IA", "UBER": "Tech & IA", "SHOP": "Tech & IA", "SPOT": "Tech & IA",

    "JPM": "Consumo & Ind.", "BAC": "Consumo & Ind.", "V": "Consumo & Ind.",
    "MA": "Consumo & Ind.", "WMT": "Consumo & Ind.", "COST": "Consumo & Ind.",
    "KO": "Consumo & Ind.", "PEP": "Consumo & Ind.", "MCD": "Consumo & Ind.",
    "NKE": "Consumo & Ind.", "LLY": "Consumo & Ind.", "UNH": "Consumo & Ind.",
    "JNJ": "Consumo & Ind.", "PFE": "Consumo & Ind.", "XOM": "Consumo & Ind.",
    "CVX": "Consumo & Ind.", "CAT": "Consumo & Ind.", "BA": "Consumo & Ind.",
    "GE": "Consumo & Ind.", "LMT": "Consumo & Ind.",

    "SPY": "ETFs & Índices", "QQQ": "ETFs & Índices", "DIA": "ETFs & Índices",
    "IWM": "ETFs & Índices", "EFA": "ETFs & Índices", "EEM": "ETFs & Índices",
    "VTI": "ETFs & Índices", "ARKK": "ETFs & Índices", "SMH": "ETFs & Índices",
    "XLF": "ETFs & Índices",

    "GLD": "Cripto & Mat.", "SLV": "Cripto & Mat.", "USO": "Cripto & Mat.",
    "BTC-USD": "Cripto & Mat.", "ETH-USD": "Cripto & Mat.", "SOL-USD": "Cripto & Mat.",
    "XRP-USD": "Cripto & Mat.", "ADA-USD": "Cripto & Mat."
}

TICKERS = list(BLOQUES_TICKERS.keys())

PLAZOS_OPCIONES = [
    "1 Semana (Impulso rápido)",
    "1 Mes (Táctico / Swing)",
    "3 - 6 Meses (Medio plazo)",
    "1+ Año (Estructural / Largo plazo)"
]

# ==============================================================================
# ESTILOS CSS PERSONALIZADOS (TEMA OSCURO MODERNO)
# ==============================================================================
st.markdown("""
<style>
    .stApp {
        background-color: #0f172a;
        color: #f8fafc;
    }
    div[data-testid="stMetric"] {
        background-color: #1e293b;
        border: 1px solid #334155;
        padding: 12px 16px;
        border-radius: 10px;
    }
    .stButton > button {
        border-radius: 8px;
        font-weight: 600;
        width: 100%;
    }
</style>
""", unsafe_allow_html=True)

# ==============================================================================
# SINCRONIZACIÓN CON GITHUB (CARTERA_ACTIVA.JSON)
# ==============================================================================
def sincronizar_cartera_github(config_cartera):
    """Guarda config_cartera en GitHub para que monitor.py la vigile 24/7."""
    if not GITHUB_TOKEN or not GITHUB_REPO:
        return False, "Faltan GITHUB_TOKEN o GITHUB_REPO en Secrets de Streamlit."

    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{ARCHIVO_CARTERA_REPO}"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json"
    }

    try:
        sha = None
        resp_get = requests.get(url, headers=headers, timeout=15)
        if resp_get.status_code == 200:
            sha = resp_get.json()["sha"]

        contenido_json = json.dumps(config_cartera, indent=2, ensure_ascii=False)
        contenido_b64 = base64.b64encode(contenido_json.encode("utf-8")).decode("utf-8")

        payload = {
            "message": f"Sync cartera [{config_cartera.get('modo', 'MANUAL')}] desde app_movil.py",
            "content": contenido_b64
        }
        if sha:
            payload["sha"] = sha

        resp_put = requests.put(url, headers=headers, json=payload, timeout=15)
        resp_put.raise_for_status()
        return True, "Sincronizada con GitHub Actions."
    except Exception as e:
        return False, f"Error sincronizando con GitHub: {e}"

def leer_cartera_github():
    """Recupera la última cartera guardada en GitHub si Streamlit se reinició."""
    if not GITHUB_TOKEN or not GITHUB_REPO:
        return None
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{ARCHIVO_CARTERA_REPO}"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json"
    }
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code == 200:
            contenido_b64 = resp.json()["content"]
            texto = base64.b64decode(contenido_b64).decode("utf-8")
            return json.loads(texto)
    except Exception:
        pass
    return None

# ==============================================================================
# LÓGICA DE CARTERA, DATOS Y GEMINI
# ==============================================================================
def estado_cartera_por_defecto():
    return {
        "activa": False,
        "modo": "MANUAL",
        "sl_individual": DEF_SL_INDIVIDUAL,
        "sl_global": DEF_SL_GLOBAL,
        "max_sesiones": DEF_MAX_SESIONES,
        "posiciones": []
    }

def cargar_cartera():
    # 1. Intentar leer copia local rápida
    if os.path.exists(ARCHIVO_CARTERA_LOCAL):
        try:
            with open(ARCHIVO_CARTERA_LOCAL, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and "posiciones" in data:
                    return data
        except Exception:
            pass

    # 2. Si Streamlit despertó de cero, recuperar desde GitHub
    data_gh = leer_cartera_github()
    if isinstance(data_gh, dict) and "posiciones" in data_gh:
        with open(ARCHIVO_CARTERA_LOCAL, "w", encoding="utf-8") as f:
            json.dump(data_gh, f, indent=2, ensure_ascii=False)
        return data_gh

    return estado_cartera_por_defecto()

def guardar_cartera(config_cartera):
    config_cartera["activa"] = len(config_cartera.get("posiciones", [])) > 0
    with open(ARCHIVO_CARTERA_LOCAL, "w", encoding="utf-8") as f:
        json.dump(config_cartera, f, indent=2, ensure_ascii=False)
    return sincronizar_cartera_github(config_cartera)

def contar_sesiones_bursatiles(fecha_entrada_str):
    try:
        f_entrada = datetime.strptime(fecha_entrada_str, "%Y-%m-%d").date()
        hoy = date.today()
        if hoy <= f_entrada:
            return 1
        dias_totales = (hoy - f_entrada).days
        return sum(
            1 for i in range(dias_totales + 1)
            if date.fromordinal(f_entrada.toordinal() + i).weekday() < 5
        )
    except Exception:
        return 1

@st.cache_data(ttl=300)
def analizar_mercado():
    datos = yf.download(
        TICKERS,
        period="3mo",
        interval="1d",
        auto_adjust=True,
        progress=False,
        threads=True
    )
    cierres = datos["Close"]
    resultados = []

    for ticker in TICKERS:
        if ticker not in cierres.columns:
            continue
        serie = cierres[ticker].dropna()
        if len(serie) < 2:
            continue

        precio_actual = float(serie.iloc[-1])
        precio_ayer = float(serie.iloc[-2])
        precio_3m = float(serie.iloc[0])
        idx_1s = -6 if len(serie) >= 6 else 0
        precio_1s = float(serie.iloc[idx_1s])

        if precio_3m <= 0 or precio_1s <= 0 or precio_ayer <= 0:
            continue

        rent_3m = ((precio_actual - precio_3m) / precio_3m) * 100
        rent_1s = ((precio_actual - precio_1s) / precio_1s) * 100
        var_diaria = ((precio_actual - precio_ayer) / precio_ayer) * 100

        resultados.append({
            "Activo": ticker,
            "Bloque": BLOQUES_TICKERS.get(ticker, "Otros"),
            "Precio 3M ($)": round(precio_3m, 2),
            "Actual ($)": round(precio_actual, 2),
            "Hoy (%)": round(var_diaria, 2),
            "1 Semana (%)": round(rent_1s, 2),
            "3 Meses (%)": round(rent_3m, 2)
        })

    resultados.sort(key=lambda x: x["3 Meses (%)"], reverse=True)
    return resultados

def enviar_correo(asunto, cuerpo):
    if not DESTINATARIO_DEFAULT or not APP_PASSWORD_GMAIL:
        raise ValueError("Faltan credenciales de correo en Secrets.")
    msg = EmailMessage()
    msg["Subject"] = asunto
    msg["From"] = DESTINATARIO_DEFAULT
    msg["To"] = DESTINATARIO_DEFAULT
    msg.set_content(cuerpo)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(DESTINATARIO_DEFAULT, APP_PASSWORD_GMAIL)
        smtp.send_message(msg)

def extraer_config_cartera(texto_respuesta, todos_activos):
    patron = r"===CONFIG_CARTERA===\s*(\{.*?\})\s*===FIN_CONFIG==="
    match = re.search(patron, texto_respuesta, re.DOTALL)
    texto_visible = re.sub(patron, "", texto_respuesta, flags=re.DOTALL).strip()

    if not match:
        return texto_visible, None

    try:
        raw_json = json.loads(match.group(1))
        precios_map = {a["Activo"]: a["Actual ($)"] for a in todos_activos}
        hoy_str = date.today().isoformat()

        posiciones_validas = []
        for p in raw_json.get("posiciones", []):
            tk_name = str(p.get("ticker", "")).strip().upper()
            peso_val = float(p.get("peso", 0))
            if tk_name in precios_map and peso_val > 0:
                posiciones_validas.append({
                    "ticker": tk_name,
                    "precio_entrada": round(precios_map[tk_name], 4),
                    "peso": peso_val,
                    "fecha_entrada": hoy_str
                })

        if not posiciones_validas:
            return texto_visible, None

        sl_ind = float(raw_json.get("sl_individual", DEF_SL_INDIVIDUAL))
        sl_glob = float(raw_json.get("sl_global", DEF_SL_GLOBAL))
        sesiones = int(raw_json.get("max_sesiones", DEF_MAX_SESIONES))
        if sl_ind > 0:
            sl_ind = -sl_ind
        if sl_glob > 0:
            sl_glob = -sl_glob

        return texto_visible, {
            "activa": True,
            "modo": "GEMINI AUTO",
            "sl_individual": round(sl_ind, 2),
            "sl_global": round(sl_glob, 2),
            "max_sesiones": max(1, sesiones),
            "posiciones": posiciones_validas
        }
    except Exception:
        return texto_visible, None

def generar_recomendacion_gemini(todos_activos, plazo_seleccionado):
    if not GEMINI_API_KEY:
        raise ValueError("Falta GEMINI_API_KEY en Secrets.")
    client = genai.Client(api_key=GEMINI_API_KEY)
    resumen_completo = "\n".join([
        f"{i}. {a['Activo']} [{a['Bloque']}] | Precio: ${a['Actual ($)']:.2f} | Hoy: {a['Hoy (%)']:+.2f}% | "
        f"1S: {a['1 Semana (%)']:+.2f}% | 3M: {a['3 Meses (%)']:+.2f}%"
        for i, a in enumerate(todos_activos, start=1)
    ])

    prompt = f"""Eres un gestor cuantitativo de carteras. Analiza estos {len(todos_activos)} activos ordenados por rentabilidad trimestral (3M) para un horizonte de **{plazo_seleccionado}**:
{resumen_completo}

Escribe un informe claro en español (sin saludos, ~350 palabras) con 3 apartados:
1. RADIOLOGÍA DEL MERCADO POR BLOQUES
2. CARTERA RECOMENDADA (100% DEL CAPITAL) PARA {plazo_seleccionado.upper()}
3. PARÁMETROS DE RIESGO ÓPTIMOS (Stop-Loss individual, Stop-Loss global y sesiones máximas).

Incluye al final este bloque JSON exacto con tickers válidos de la lista y pesos sumando 100:
===CONFIG_CARTERA===
{{
  "sl_individual": -2.5,
  "sl_global": -1.8,
  "max_sesiones": 5,
  "posiciones": [
    {{"ticker": "SPY", "peso": 40}},
    {{"ticker": "WMT", "peso": 35}},
    {{"ticker": "NVDA", "peso": 25}}
  ]
}}
===FIN_CONFIG==="""

    # <--- AQUÍ ES DONDE TIENES QUE CAMBIARLO (sustituye desde aquí hasta el final de la función) --->
    ultimo_error = ""
    for modelo in ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]:
        try:
            resp = client.models.generate_content(model=modelo, contents=prompt)
            texto_limpio, config_extraida = extraer_config_cartera(resp.text.strip(), todos_activos)
            return texto_limpio, config_extraida, modelo
        except Exception as e:
            ultimo_error = str(e)
            if any(c in ultimo_error for c in ("503", "429", "404")):
                time.sleep(1)
                continue
            raise e
    raise RuntimeError(f"No se pudo conectar con Gemini. Detalle: {ultimo_error}")

# ==============================================================================
# INTERFAZ WEB
# ==============================================================================
if "alertas_enviadas" not in st.session_state:
    st.session_state.alertas_enviadas = set()
if "informe_gemini" not in st.session_state:
    st.session_state.informe_gemini = ""
if "propuesta_gemini" not in st.session_state:
    st.session_state.propuesta_gemini = None

st.title("📈 MarketPulse AI")
st.caption("Ranking Top 20 · Cartera Manual / Gemini Auto · Vigilancia Stop-Loss 24/7")

col_top1, col_top2 = st.columns([2, 1])
with col_top1:
    activar_correo = st.toggle("Activar alertas Email en sesión (Stop-Loss / Sesiones / ±10%)", value=True)
with col_top2:
    if st.button("↻ Actualizar Mercado", type="primary"):
        st.cache_data.clear()
        st.rerun()

with st.spinner("Descargando cotizaciones en tiempo real..."):
    todos_activos = analizar_mercado()

config_cartera = cargar_cartera()
precios_map = {a["Activo"]: a["Actual ($)"] for a in todos_activos}
hoy_str = date.today().isoformat()

rent_cartera = None
alertas_cartera = []
posiciones = config_cartera.get("posiciones", [])
sl_ind = float(config_cartera.get("sl_individual", DEF_SL_INDIVIDUAL))
sl_glob = float(config_cartera.get("sl_global", DEF_SL_GLOBAL))
max_ses = int(config_cartera.get("max_sesiones", DEF_MAX_SESIONES))

if posiciones:
    suma_pesos, suma_pond = 0.0, 0.0
    for p in posiciones:
        tk = p["ticker"]
        if tk not in precios_map:
            continue
        p_hoy = precios_map[tk]
        var_p = ((p_hoy - p["precio_entrada"]) / p["precio_entrada"]) * 100
        sesiones = contar_sesiones_bursatiles(p["fecha_entrada"])
        suma_pesos += p["peso"]
        suma_pond += var_p * p["peso"]

        if var_p <= sl_ind and (hoy_str, "SL_IND", tk) not in st.session_state.alertas_enviadas:
            alertas_cartera.append(((hoy_str, "SL_IND", tk), f"[SL INDIVIDUAL {sl_ind}%] {tk}: {var_p:+.2f}%"))
        if sesiones >= max_ses and (hoy_str, "SES", tk) not in st.session_state.alertas_enviadas:
            alertas_cartera.append(((hoy_str, "SES", tk), f"[MÁX SESIONES] {tk}: {sesiones} sesiones ({var_p:+.2f}%)"))

    if suma_pesos > 0:
        rent_cartera = suma_pond / suma_pesos
        if rent_cartera <= sl_glob and (hoy_str, "SL_GLOB", "ALL") not in st.session_state.alertas_enviadas:
            alertas_cartera.append(((hoy_str, "SL_GLOB", "ALL"), f"[SL GLOBAL {sl_glob}%] Cartera: {rent_cartera:+.2f}%"))

if activar_correo and alertas_cartera:
    try:
        cuerpo = "\n".join([f"• {txt}" for _, txt in alertas_cartera])
        enviar_correo(f"🚨 ALERTA CARTERA: {len(alertas_cartera)} regla(s)", cuerpo)
        for clave, _ in alertas_cartera:
            st.session_state.alertas_enviadas.add(clave)
        st.toast("Alerta de Stop-Loss enviada por correo.", icon="🚨")
    except Exception as e:
        st.error(f"Error enviando correo: {e}")

k1, k2, k3 = st.columns(3)
if todos_activos:
    lider = todos_activos[0]
    k1.metric("Líder 3 Meses", lider["Activo"], f"{lider['3 Meses (%)']:+.2f}%")

modo_lbl = config_cartera.get("modo", "MANUAL")
if rent_cartera is not None:
    k2.metric(f"Cartera [{modo_lbl}]", f"{len(posiciones)} activos", f"{rent_cartera:+.2f}%")
else:
    k2.metric(f"Cartera [{modo_lbl}]", "Sin posiciones", "0.00%")

k3.metric("Reglas Activas", f"SL {sl_ind}% / {sl_glob}%", f"Máx {max_ses} sesiones")

tab_tabla, tab_gemini, tab_cartera = st.tabs(["📊 Top 20 Mercado", "✦ Cartera Gemini AI", "💼 Mi Cartera / Manual"])

with tab_tabla:
    df_top20 = pd.DataFrame(todos_activos[:20])
    df_top20.index = range(1, len(df_top20) + 1)

    def colorear_porcentaje(val):
        color = "#ef4444" if val < 0 else "#22c55e"
        return f"color: {color}; font-weight: bold;"

    styled_df = df_top20.style.map(
        colorear_porcentaje,
        subset=["Hoy (%)", "1 Semana (%)", "3 Meses (%)"]
    ).format({
        "Precio 3M ($)": "${:.2f}",
        "Actual ($)": "${:.2f}",
        "Hoy (%)": "{:+.2f}%",
        "1 Semana (%)": "{:+.2f}%",
        "3 Meses (%)": "{:+.2f}%"
    })

    st.dataframe(styled_df, use_container_width=True, height=580)

with tab_gemini:
    plazo_sel = st.selectbox("Horizonte de inversión:", PLAZOS_OPCIONES, index=1)
    c_gen, c_act, c_can = st.columns(3)

    with c_gen:
        if st.button("✦ Construir Cartera Gemini", type="primary"):
            with st.spinner("Analizando los 58 activos con Gemini..."):
                try:
                    txt, cfg, mod = generar_recomendacion_gemini(todos_activos, plazo_sel)
                    st.session_state.informe_gemini = f"**Modelo usado:** `{mod}`\n\n{txt}"
                    st.session_state.propuesta_gemini = cfg
                except Exception as e:
                    st.error(f"Error con Gemini: {e}")

    with c_act:
        if st.button("⚡ Activar Propuesta 24/7", disabled=st.session_state.propuesta_gemini is None):
            ok, msg = guardar_cartera(st.session_state.propuesta_gemini)
            if ok:
                st.success(f"Cartera Gemini activada y {msg}")
            else:
                st.warning(f"Activada localmente, pero: {msg}")
            time.sleep(1)
            st.rerun()

    with c_can:
        if st.button("✕ Cancelar Cartera"):
            st.session_state.propuesta_gemini = None
            ok, msg = guardar_cartera(estado_cartera_por_defecto())
            st.warning(f"Cartera cancelada. {msg}")
            time.sleep(1)
            st.rerun()

    if st.session_state.informe_gemini:
        st.markdown("---")
        st.markdown(st.session_state.informe_gemini)

with tab_cartera:
    st.subheader("Configuración Manual de Posiciones y Reglas")
    c_r1, c_r2, c_r3 = st.columns(3)
    in_sl_ind = c_r1.number_input("SL Individual (%)", value=float(sl_ind), step=0.1)
    in_sl_glob = c_r2.number_input("SL Global (%)", value=float(sl_glob), step=0.1)
    in_ses = c_r3.number_input("Máx. Sesiones", value=int(max_ses), min_value=1, step=1)

    df_pos = pd.DataFrame(posiciones) if posiciones else pd.DataFrame(
        [{"ticker": "", "precio_entrada": 0.0, "peso": 0.0, "fecha_entrada": hoy_str}]
    )
    edited_df = st.data_editor(
        df_pos,
        num_rows="dynamic",
        use_container_width=True,
        column_config={
            "ticker": st.column_config.SelectboxColumn("Activo", options=[""] + TICKERS),
            "precio_entrada": st.column_config.NumberColumn("Precio Entrada ($)", min_value=0.0, format="%.2f"),
            "peso": st.column_config.NumberColumn("Peso (%)", min_value=0.0, max_value=100.0, format="%.1f"),
            "fecha_entrada": st.column_config.TextColumn("Fecha (AAAA-MM-DD)")
        }
    )

    if st.button("💾 Guardar Cartera Manual 24/7", type="primary"):
        nuevas = []
        for _, row in edited_df.iterrows():
            tk = str(row.get("ticker", "")).strip().upper()
            if tk and float(row.get("peso", 0)) > 0:
                p_ent = float(row.get("precio_entrada", 0))
                if p_ent <= 0 and tk in precios_map:
                    p_ent = precios_map[tk]
                nuevas.append({
                    "ticker": tk,
                    "precio_entrada": p_ent,
                    "peso": float(row.get("peso", 0)),
                    "fecha_entrada": str(row.get("fecha_entrada", hoy_str)).strip()
                })
        ok, msg = guardar_cartera({
            "activa": len(nuevas) > 0,
            "modo": "MANUAL",
            "sl_individual": -abs(in_sl_ind),
            "sl_global": -abs(in_sl_glob),
            "max_sesiones": int(in_ses),
            "posiciones": nuevas
        })
        if ok:
            st.success(f"Cartera manual guardada y {msg}")
        else:
            st.warning(f"Guardada localmente, pero: {msg}")
        time.sleep(1)
        st.rerun()
