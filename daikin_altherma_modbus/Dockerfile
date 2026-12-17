FROM python:3.13-alpine
RUN apk add --no-cache tzdata && pip install --no-cache-dir pymodbus==3.11.4 paho-mqtt==2.1.0 websocket-client==1.8.0
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=Europe/Amsterdam
WORKDIR /app
COPY main.py registers.py statistics_local.py entity_registry.py catalog.json /app/
CMD ["python", "/app/main.py"]
