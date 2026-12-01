# Utilizza Python 3.11 Slim come base
FROM python:3.11-slim

# Evita la scrittura dei file .pyc e abilita l'output immediato nei log
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Variabili Streamlit / Cloud Run (Cloud Run inietta $PORT a runtime, default 8080)
ENV PORT=8080
ENV STREAMLIT_SERVER_PORT=8080
ENV STREAMLIT_SERVER_ADDRESS=0.0.0.0
ENV STREAMLIT_SERVER_HEADLESS=true

# Installa pacchetti di sistema necessari (ffmpeg per audio/video, curl per healthcheck)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copia solo requirements.txt per sfruttare la cache di Docker
COPY requirements.txt .

# Installa PyTorch ottimizzato CPU (molto più leggero di quello con CUDA, risparmia ~2GB)
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu && \
    pip install --no-cache-dir -r requirements.txt

# Copia il codice dell'applicazione e le configurazioni
COPY . .

# Crea cartella di output se non esiste
RUN mkdir -p output

# Esponi la porta
EXPOSE 8080

# Healthcheck per monitorare lo stato dell'app
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl --fail http://localhost:${PORT}/_stcore/health || exit 1

# Comando di avvio con supporto dinamico alla porta iniettata da Cloud Run
CMD ["sh", "-c", "streamlit run app/app.py --server.port=${PORT} --server.address=0.0.0.0"]
