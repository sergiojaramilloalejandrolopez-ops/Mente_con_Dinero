# Mente Con Dinero

Aplicación web en Python (Flask) para aprender finanzas personales.

## Requisitos
- Python 3.9 o superior

## Instalación

```bash
pip install -r requirements.txt
```

## Ejecutar

```bash
python app.py
```

Abre tu navegador en: http://localhost:5000

## Funciones
- Registro e inicio de sesión
- 5 módulos teóricos de finanzas
- Quiz por cada módulo
- Calculadora de interés compuesto
- Chatbot de ayuda
- Barra de progreso y niveles (principiante → experto)

## Chatbot con IA real
El chatbot ya viene conectado a un puente seguro de IA del proyecto, por eso puede responder con inteligencia artificial desde cualquier computador, celular o tablet sin que el usuario tenga que poner claves en el navegador.

Si deseas ejecutar la aplicación con tu propia clave de Gemini en un servidor independiente, también puedes definirla antes de iniciar:

```bash
export GEMINI_API_KEY=tu_clave_aqui
python app.py
```

También puedes crear un archivo `.env` dentro de la carpeta del proyecto con esta línea:

```bash
GEMINI_API_KEY=tu_clave_aqui
```

Importante: la clave debe estar configurada en el servidor donde corre la página, no en el navegador del usuario. Así el chatbot funcionará desde celulares, tablets u otros computadores sin exponer la clave.

Opcionalmente puedes cambiar el puente seguro configurando `AI_PROXY_URL` en el servidor.

## Base de datos
SQLite local (`finanzas.db`), se crea automáticamente al iniciar.
