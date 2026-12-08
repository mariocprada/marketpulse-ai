import os
import json
import smtplib
from email.message import EmailMessage
from datetime import datetime
from zoneinfo import ZoneInfo
import yfinance as yf
from google import genai

# 1. Configuración desde Secrets de GitHub
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
EMAIL_REMITENTE = os.environ["EMAIL_REMITENTE"]      # Tu cuenta de Gmail (ej. tunombre@gmail.com)
EMAIL_PASSWORD = os.environ["EMAIL_PASSWORD"]        # Contraseña de aplicación de 16 letras de Google
EMAIL_DESTINO = os.environ["EMAIL_DESTINO"]          # Correo donde quieres recibir la alerta

STATE_FILE = "estado_alertas.json"
TZ_MADRID = ZoneInfo("Europe/Madrid")

# 2. Tu cartera y reglas de vigilancia
CARTERA_FILE = "cartera_activa.json"

def cargar_cartera():
    if os.path.exists(CARTERA_FILE):
        with open(CARTERA_FILE, "r", encoding="utf-8") as f:
            datos = json.load(f)
            # Si desde Streamlit desactivas el seguimiento, no vigila nada
            if not datos.get("activa", True):
                return {}
            return datos.get("activos", {})
    # Cartera por defecto si aún no has guardado ninguna desde Streamlit
    return {
        "SXR8.DE": {
            "nombre": "iShares Core S&P 500 UCITS ETF (Acc) [IE00B5BMR087]",
            "caida_alerta_pct": -1.5,
            "precio_objetivo": None
        }
    }

def cargar_estado():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def guardar_estado(estado):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(estado, f, indent=2)

def en_ventana_optima(ahora_madrid):
    """Comprueba si estamos entre las 16:00 y las 17:30 CET."""
    minutos = ahora_madrid.hour * 60 + ahora_madrid.minute
    return (16 * 60) <= minutos <= (17 * 60 + 30)

def enviar_correo(asunto, cuerpo):
    msg = EmailMessage()
    msg["Subject"] = asunto
    msg["From"] = EMAIL_REMITENTE
    msg["To"] = EMAIL_DESTINO
    msg.set_content(cuerpo)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as smtp:
        smtp.login(EMAIL_REMITENTE, EMAIL_PASSWORD)
        smtp.send_message(msg)

def consultar_gemini(datos_mercado, ventana_optima):
    client = genai.Client(api_key=GEMINI_API_KEY)
    nota_liquidez = (
        "Estamos en la ventana óptima de liquidez (16:00-17:30 CET, Europa y EE. UU. abiertos)."
        if ventana_optima
        else "Fuera de la ventana óptima (16:00-17:30 CET): recomendar orden limitada si decide operar."
    )
    prompt = f"""
    Eres mi asistente financiero personal en Trade Republic. Analiza brevemente esta alerta de mercado:
    {json.dumps(datos_mercado, ensure_ascii=False, indent=2)}
    Contexto operativo: {nota_liquidez}
    
    Redacta un análisis breve, directo y accionable (máximo 5 líneas) explicando qué ha pasado y qué debería vigilar antes de ejecutar una orden en Trade Republic. Sin formato Markdown complejo, en texto plano limpio para correo electrónico.
    """
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
    )
    return response.text.strip()

def main():
    ahora = datetime.now(TZ_MADRID)
    hoy_str = ahora.strftime("%Y-%m-%d")
    ventana = en_ventana_optima(ahora)
    estado = cargar_estado()
    alertas_detectadas = []

    cartera = cargar_cartera()
    if not cartera:
        print("Seguimiento desactivado o cartera vacía.")
        return

    for ticker, config in cartera.items():
        data = yf.Ticker(ticker).history(period="2d")
        if len(data) < 2:
            continue

        cierre_anterior = float(data["Close"].iloc[-2])
        precio_actual = float(data["Close"].iloc[-1])
        cambio_pct = ((precio_actual - cierre_anterior) / cierre_anterior) * 100

        motivo = None
        if config["caida_alerta_pct"] is not None and cambio_pct <= config["caida_alerta_pct"]:
            motivo = f"Caída diaria de {cambio_pct:.2f}% (umbral {config['caida_alerta_pct']}%)"
        elif config["precio_objetivo"] is not None and precio_actual <= config["precio_objetivo"]:
            motivo = f"Precio objetivo alcanzado ({precio_actual:.2f} € <= {config['precio_objetivo']} €)"

        clave_alerta = f"{hoy_str}_{ticker}_{motivo}"
        if motivo and not estado.get(clave_alerta):
            alertas_detectadas.append({
                "ticker": ticker,
                "nombre": config["nombre"],
                "precio_actual": round(precio_actual, 2),
                "variacion_pct": round(cambio_pct, 2),
                "motivo": motivo
            })
            estado[clave_alerta] = True

    if alertas_detectadas:
        analisis_ia = consultar_gemini(alertas_detectadas, ventana)
        asunto = f"🔔 Alerta Cartera Trade Republic ({ahora.strftime('%H:%M')} CET)"
        detalle = "\n".join(
            f"- {a['nombre']}: {a['precio_actual']} € ({a['variacion_pct']}%) -> {a['motivo']}"
            for a in alertas_detectadas
        )
        cuerpo = (
            f"Se han cumplido las siguientes condiciones en tu cartera:\n\n"
            f"{detalle}\n\n"
            f"--- Análisis de Gemini ---\n"
            f"{analisis_ia}"
        )
        enviar_correo(asunto, cuerpo)
        guardar_estado(estado)
        print("Correo de alerta enviado y estado actualizado.")
    else:
        print(f"[{ahora.strftime('%H:%M')}] Sin novedades que cumplan condiciones.")

if __name__ == "__main__":
    main()
