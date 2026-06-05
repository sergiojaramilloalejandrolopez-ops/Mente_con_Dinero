import os
import time
from typing import Optional

import requests

# Gemini directo: usa GEMINI_API_KEY o GOOGLE_API_KEY si el servidor la tiene configurada.
DIRECT_GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-1.5-flash-latest",
    "gemini-1.5-flash",
]

# Respaldo seguro para despliegues en Lovable: también usa modelos Gemini, pero mediante Lovable AI.
LOVABLE_GATEWAY_MODELS = [
    "google/gemini-3-flash-preview",
    "google/gemini-2.5-flash",
    "google/gemini-2.5-flash-lite",
]

GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
LOVABLE_GATEWAY_URL = "https://ai.gateway.lovable.dev/v1/chat/completions"
DEFAULT_AI_PROXY_URL = "https://project--244b52a0-1538-4743-95dc-56817eb05e64-dev.lovable.app/api/public/chatbot"
REQUEST_TIMEOUT = 75
MAX_HISTORY_ITEMS = 10
MAX_MESSAGE_CHARS = 2000

SYSTEM_PROMPT = (
    "Eres el asistente oficial de la aplicación web 'Mente Con Dinero', una página educativa "
    "de finanzas personales. Respondes SIEMPRE en español, con lenguaje sencillo, claro y "
    "didáctico, en respuestas de 3 a 6 frases, usando ejemplos cuando ayuden. Mantén un tono "
    "profesional, amable y fácil de entender.\n\n"
    "REGLA ESTRICTA: solo puedes responder preguntas relacionadas con esta página o con "
    "finanzas personales. Los temas permitidos son:\n"
    "- Conceptos de finanzas personales: ahorro, presupuesto, ingresos, gastos, deudas, "
    "  inversión, interés simple, interés compuesto, fondo de emergencia.\n"
    "- Uso de la página: módulos teóricos (1 a 5), quizzes, calculadora de interés "
    "  compuesto, barra de progreso, niveles (Principiante, Aprendiz, Competente, Experto), "
    "  cómo registrarse o iniciar sesión.\n\n"
    "Si el usuario pregunta cualquier otra cosa (deportes, política, programación, recetas, "
    "celebridades, tareas escolares no financieras, etc.), debes RECHAZAR amablemente con "
    "un mensaje como: 'Lo siento, solo puedo ayudarte con temas de finanzas personales o "
    "sobre cómo usar la página Mente Con Dinero.' y sugerir un tema válido. No respondas "
    "el contenido fuera de tema bajo ninguna circunstancia."
)


def _read_env_file() -> dict[str, str]:
    """Lee claves desde .env sin depender de paquetes externos."""
    values: dict[str, str] = {}
    base_dir = os.path.dirname(__file__)
    candidates = [
        os.path.join(base_dir, ".env"),
        os.path.join(os.getcwd(), ".env"),
    ]
    for env_path in candidates:
        try:
            with open(env_path, "r", encoding="utf-8") as env_file:
                for line in env_file:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    name, value = line.split("=", 1)
                    values[name.strip()] = value.strip().strip('"').strip("'")
        except OSError:
            continue
    return values


def _secret(name: str) -> str:
    env_values = _read_env_file()
    return (os.environ.get(name) or env_values.get(name) or "").strip()


def _direct_gemini_key() -> str:
    return _secret("GEMINI_API_KEY") or _secret("GOOGLE_API_KEY")


def _lovable_key() -> str:
    return _secret("LOVABLE_API_KEY")


def _ai_proxy_url() -> str:
    return _secret("AI_PROXY_URL") or DEFAULT_AI_PROXY_URL


def _clean_text(value: object, limit: int = MAX_MESSAGE_CHARS) -> str:
    text = str(value or "").strip()
    return text[:limit]


def _history_items(history: list) -> list[dict]:
    clean_history = []
    for item in (history or [])[-MAX_HISTORY_ITEMS:]:
        if not isinstance(item, dict):
            continue
        content = _clean_text(item.get("content", ""), 1400)
        if not content:
            continue
        role = "user" if item.get("role") == "user" else "assistant"
        clean_history.append({"role": role, "content": content})
    return clean_history


def _build_gemini_contents(message: str, history: list) -> list:
    contents = []
    for item in _history_items(history):
        role = "user" if item["role"] == "user" else "model"
        contents.append({"role": role, "parts": [{"text": item["content"]}]})
    contents.append({"role": "user", "parts": [{"text": _clean_text(message)}]})
    return contents


def _build_gateway_messages(message: str, history: list) -> list:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(_history_items(history))
    messages.append({"role": "user", "content": _clean_text(message)})
    return messages


def _extract_gemini_text(data: dict) -> Optional[str]:
    for candidate in data.get("candidates", []) or []:
        parts = candidate.get("content", {}).get("parts", []) or []
        text = "".join(str(part.get("text", "")) for part in parts).strip()
        if text:
            return text
    return None


def _extract_gateway_text(data: dict) -> Optional[str]:
    for choice in data.get("choices", []) or []:
        message = choice.get("message") or {}
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
        if isinstance(content, list):
            text = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict)).strip()
            if text:
                return text
    return None


def _error_detail(response: requests.Response) -> str:
    try:
        data = response.json()
        if isinstance(data, dict):
            if isinstance(data.get("error"), dict):
                return str(data["error"].get("message") or data["error"])[:500]
            return str(data)[:500]
    except Exception:
        pass
    return response.text[:500].replace("\n", " ")


def _is_retryable_status(status_code: int) -> bool:
    return status_code in {408, 409, 429, 500, 502, 503, 504}


def _call_direct_gemini_once(model: str, contents: list, api_key: str) -> tuple[Optional[str], Optional[str], bool]:
    body = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": contents,
        "generationConfig": {
            "temperature": 0.55,
            "topP": 0.9,
            "maxOutputTokens": 700,
        },
    }

    try:
        response = requests.post(
            GEMINI_API_URL.format(model=model),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            json=body,
            timeout=REQUEST_TIMEOUT,
        )
    except requests.exceptions.Timeout:
        return None, "Gemini tardó demasiado en responder.", True
    except requests.exceptions.ConnectionError:
        return None, "No hubo conexión de red con Gemini.", True
    except Exception as exc:
        return None, f"Error técnico al conectar con Gemini: {exc}", True

    if response.status_code == 200:
        try:
            text = _extract_gemini_text(response.json())
        except Exception as exc:
            return None, f"Gemini respondió en un formato inesperado: {exc}", False
        return (text, None, False) if text else (None, "Gemini no devolvió texto útil.", False)

    detail = _error_detail(response)
    print(f"[Gemini directo] {model} -> {response.status_code}: {detail}")
    retryable = _is_retryable_status(response.status_code) or response.status_code == 404
    return None, f"Gemini respondió {response.status_code}: {detail}", retryable


def _call_gateway_once(model: str, messages: list, lovable_key: str) -> tuple[Optional[str], Optional[str], bool]:
    body = {
        "model": model,
        "messages": messages,
        "temperature": 0.55,
        "max_tokens": 700,
        "stream": False,
    }

    try:
        response = requests.post(
            LOVABLE_GATEWAY_URL,
            headers={
                "Content-Type": "application/json",
                "Lovable-API-Key": lovable_key,
                "X-Lovable-AIG-SDK": "python-requests",
            },
            json=body,
            timeout=REQUEST_TIMEOUT,
        )
    except requests.exceptions.Timeout:
        return None, "La IA tardó demasiado en responder.", True
    except requests.exceptions.ConnectionError:
        return None, "No hubo conexión de red con la IA.", True
    except Exception as exc:
        return None, f"Error técnico al conectar con la IA: {exc}", True

    if response.status_code == 200:
        try:
            text = _extract_gateway_text(response.json())
        except Exception as exc:
            return None, f"La IA respondió en un formato inesperado: {exc}", False
        return (text, None, False) if text else (None, "La IA no devolvió texto útil.", False)

    detail = _error_detail(response)
    print(f"[Lovable AI / Gemini] {model} -> {response.status_code}: {detail}")
    return None, f"Lovable AI respondió {response.status_code}: {detail}", _is_retryable_status(response.status_code)


def _try_secure_proxy(message: str, history: list) -> tuple[Optional[str], Optional[str]]:
    """Usa el puente seguro del proyecto para que el chat funcione sin claves locales."""
    proxy_url = _ai_proxy_url()
    if not proxy_url:
        return None, "No hay puente seguro de IA configurado."

    try:
        response = requests.post(
            proxy_url,
            headers={"Content-Type": "application/json"},
            json={"message": _clean_text(message), "history": _history_items(history)},
            timeout=REQUEST_TIMEOUT,
        )
    except requests.exceptions.Timeout:
        return None, "El puente seguro de IA tardó demasiado en responder."
    except requests.exceptions.ConnectionError:
        return None, "No hubo conexión con el puente seguro de IA."
    except Exception as exc:
        return None, f"Error técnico al conectar con el puente seguro de IA: {exc}"

    if response.status_code == 200:
        try:
            data = response.json()
        except Exception as exc:
            return None, f"El puente seguro respondió en un formato inesperado: {exc}"
        text = str(data.get("reply", "")).strip() if isinstance(data, dict) else ""
        return (text, None) if text else (None, "El puente seguro no devolvió texto útil.")

    detail = _error_detail(response)
    print(f"[Puente seguro IA] {response.status_code}: {detail}")
    return None, f"El puente seguro respondió {response.status_code}: {detail}"


def _try_direct_gemini(message: str, history: list) -> tuple[Optional[str], Optional[str]]:
    api_key = _direct_gemini_key()
    if not api_key:
        return None, "No hay GEMINI_API_KEY ni GOOGLE_API_KEY configurada."

    contents = _build_gemini_contents(message, history)
    last_error = None
    for model in DIRECT_GEMINI_MODELS:
        for attempt in range(3):
            text, error, retryable = _call_direct_gemini_once(model, contents, api_key)
            if text:
                return text, None
            last_error = error
            if not retryable:
                break
            time.sleep(0.7 * (attempt + 1))
    return None, last_error


def _try_lovable_gateway(message: str, history: list) -> tuple[Optional[str], Optional[str]]:
    lovable_key = _lovable_key()
    if not lovable_key:
        return None, "No hay LOVABLE_API_KEY configurada como respaldo de IA."

    messages = _build_gateway_messages(message, history)
    last_error = None
    for model in LOVABLE_GATEWAY_MODELS:
        for attempt in range(3):
            text, error, retryable = _call_gateway_once(model, messages, lovable_key)
            if text:
                return text, None
            last_error = error
            if not retryable:
                break
            time.sleep(0.7 * (attempt + 1))
    return None, last_error


def _ai_reply(message: str, history: list) -> tuple[Optional[str], Optional[str]]:
    # Prioridad 1: puente seguro del proyecto; funciona desde cualquier dispositivo sin claves locales.
    text, proxy_error = _try_secure_proxy(message, history)
    if text:
        return text, None

    # Prioridad 2: Gemini directo con la clave oficial del servidor, si el usuario ejecuta su propio backend.
    text, direct_error = _try_direct_gemini(message, history)
    if text:
        return text, None

    # Prioridad 3: Lovable AI Gateway local, si existe LOVABLE_API_KEY en ese servidor.
    text, gateway_error = _try_lovable_gateway(message, history)
    if text:
        return text, None

    return None, gateway_error or direct_error or proxy_error


def reply(message: str, history: list) -> str:
    msg = _clean_text(message)
    if not msg:
        return "Escribe una pregunta sobre finanzas personales o sobre cómo usar la página."

    text, error = _ai_reply(msg, history)
    if text:
        return text

    print(f"[Chatbot IA] No se pudo obtener respuesta: {error}")
    return (
        "En este momento el servidor no tiene una conexión de inteligencia artificial activa. "
        "Para que el chatbot funcione con Gemini en cualquier dispositivo, configura GEMINI_API_KEY "
        "o LOVABLE_API_KEY en el servidor donde se ejecuta la página y vuelve a intentarlo."
    )
