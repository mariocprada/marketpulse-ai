import os
import json
from datetime import datetime
from zoneinfo import ZoneInfo
import requests
import yfinance as yf
from google import genai

# 1. Configuración desde Secrets de GitHub
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

STATE_FILE = "estado_alertas.json"
TZ_MADRID = ZoneInfo("Europe/Madrid")

# 2. Tu cartera y reglas de vigilancia (puedes ampliarlo con tus acciones)
CARTERA = {
    "SXR8.DE": {
        "nombre": "iShares Core S&P 500 UCITS ETF (Acc) [IE00B5BMR087]",
        "caida_alerta_pct": -1.5,   # Avisa si cae un 1,5% o más en el día
        "precio_objetivo": None     # Opcional: pon un número (ej. 540.0) si buscas un precio concreto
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
    """Comprueba si estamos entre las 16:00 y las 17:30 CET (máxima liquidez Europa + EE. UU.)."""
    minutos = ahora_madrid.hour * 60 + ahora_madrid.minute
    return (16 * 60) <= minutos <= (17 * 60 + 30)

def enviar_telegram(mensaje):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": mensaje,
        "parse_mode": "Markdown"
    }
    resp = requests.post(url, json=payload, timeout=15)
    resp.raise_for_status()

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
    
    Redacta un mensaje breve, directo y accionable (máximo 5 líneas) explicando qué ha pasado y qué debería vigilar antes de ejecutar una orden en Trade Republic.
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

    for ticker, config in CARTERA.items():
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

        # Evitar spam: solo avisar una vez al día por ticker y motivo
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
        cabecera = f"🔔 *Alerta Cartera ({ahora.strftime('%H:%M')} CET)*\n"
        detalle = "\n".join(
            f"• *{a['nombre']}*: {a['precio_actual']} € ({a['variacion_pct']}%)"
            for a in alertas_detectadas
        )
        enviar_telegram(f"{cabecera}\n{detalle}\n\n{analisis_ia}")
        guardar_estado(estado)
        print("Alerta enviada y estado actualizado.")
    else:
        print(f"[{ahora.strftime('%H:%M')}] Sin novedades que cumplan condiciones.")

if __name__ == "__main__":
    main()