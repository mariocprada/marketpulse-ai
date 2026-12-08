import os
import json
import smtplib
from email.message import EmailMessage
from datetime import datetime, date
from zoneinfo import ZoneInfo
import yfinance as yf
from google import genai

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
EMAIL_REMITENTE = os.environ["EMAIL_REMITENTE"]
EMAIL_PASSWORD = os.environ["EMAIL_PASSWORD"]
EMAIL_DESTINO = os.environ["EMAIL_DESTINO"]

CARTERA_FILE = "cartera_activa.json"
STATE_FILE = "estado_alertas.json"
TZ_MADRID = ZoneInfo("Europe/Madrid")

def cargar_json(ruta):
    if os.path.exists(ruta):
        with open(ruta, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def guardar_estado(estado):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(estado, f, indent=2, ensure_ascii=False)

def contar_sesiones_bursatiles(fecha_entrada_str):
    try:
        f_entrada = datetime.strptime(fecha_entrada_str, "%Y-%m-%d").date()
        hoy = date.today()
        if hoy <= f_entrada:
            return 1
        dias = (hoy - f_entrada).days
        return sum(1 for i in range(dias + 1) if date.fromordinal(f_entrada.toordinal() + i).weekday() < 5)
    except Exception:
        return 1

def enviar_correo(asunto, cuerpo):
    msg = EmailMessage()
    msg["Subject"] = asunto
    msg["From"] = EMAIL_REMITENTE
    msg["To"] = EMAIL_DESTINO
    msg.set_content(cuerpo)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(EMAIL_REMITENTE, EMAIL_PASSWORD)
        smtp.send_message(msg)

def consultar_gemini(alertas_texto, modo):
    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = f"""
    Eres mi gestor cuantitativo de MarketPulse AI (Cartera modo {modo}).
    Se han disparado estas alertas de riesgo en mis posiciones:
    {alertas_texto}

    Redacta en español, en máximo 5 líneas y sin formato Markdown complejo, qué significa esto para la cartera y qué acción operativa recomiendas (ejecutar stop-loss, mantener o ajustar).
    """
    resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    return resp.text.strip()

def main():
    ahora = datetime.now(TZ_MADRID)
    hoy_str = ahora.strftime("%Y-%m-%d")
    config = cargar_json(CARTERA_FILE)

    if not config or not config.get("activa", False) or not config.get("posiciones"):
        print(f"[{ahora.strftime('%H:%M')}] Sin cartera activa en {CARTERA_FILE}.")
        return

    posiciones = config["posiciones"]
    sl_ind = float(config.get("sl_individual", -2.5))
    sl_glob = float(config.get("sl_global", -1.8))
    max_ses = int(config.get("max_sesiones", 5))
    modo = config.get("modo", "AUTO")

    tickers = [p["ticker"] for p in posiciones]
    datos = yf.download(tickers, period="5d", interval="1d", auto_adjust=True, progress=False)
    cierres = datos["Close"]

    estado = cargar_json(STATE_FILE)
    alertas_nuevas = []
    suma_pesos, suma_pond = 0.0, 0.0

    for p in posiciones:
        tk = p["ticker"]
        serie = cierres[tk].dropna() if len(tickers) > 1 else cierres.dropna()
        if serie.empty:
            continue

        precio_actual = float(serie.iloc[-1])
        precio_entrada = float(p["precio_entrada"])
        peso = float(p["peso"])
        var_pct = ((precio_actual - precio_entrada) / precio_entrada) * 100
        sesiones = contar_sesiones_bursatiles(p.get("fecha_entrada", hoy_str))

        suma_pesos += peso
        suma_pond += var_pct * peso

        # 1. Comprobar Stop-Loss Individual
        clave_sl = f"{hoy_str}_SL_IND_{tk}"
        if var_pct <= sl_ind and not estado.get(clave_sl):
            alertas_nuevas.append(f"[SL INDIVIDUAL {sl_ind}%] {tk}: {var_pct:+.2f}% (Entrada: ${precio_entrada:.2f} -> Actual: ${precio_actual:.2f})")
            estado[clave_sl] = True

        # 2. Comprobar Máximo de Sesiones
        clave_ses = f"{hoy_str}_SES_{tk}"
        if sesiones >= max_ses and not estado.get(clave_ses):
            alertas_nuevas.append(f"[MÁX SESIONES ({sesiones}/{max_ses})] {tk}: {var_pct:+.2f}%")
            estado[clave_ses] = True

    # 3. Comprobar Stop-Loss Global de Cartera
    if suma_pesos > 0:
        rent_global = suma_pond / suma_pesos
        clave_glob = f"{hoy_str}_SL_GLOB"
        if rent_global <= sl_glob and not estado.get(clave_glob):
            alertas_nuevas.append(f"[SL GLOBAL {sl_glob}%] Rentabilidad total cartera: {rent_global:+.2f}%")
            estado[clave_glob] = True

    if alertas_nuevas:
        bloque_alertas = "\n".join(f"- {a}" for a in alertas_nuevas)
        analisis_ia = consultar_gemini(bloque_alertas, modo)
        asunto = f"🚨 MarketPulse AI ({modo}): {len(alertas_nuevas)} alerta(s) de cartera"
        cuerpo = (
            f"Se han activado las siguientes reglas en tu cartera ({ahora.strftime('%H:%M')} CET):\n\n"
            f"{bloque_alertas}\n\n"
            f"--- Análisis de Gemini ---\n"
            f"{analisis_ia}"
        )
        enviar_correo(asunto, cuerpo)
        guardar_estado(estado)
        print("Correo enviado y estado guardado.")
    else:
        print(f"[{ahora.strftime('%H:%M')}] Todo dentro de parámetros.")

if __name__ == "__main__":
    main()
