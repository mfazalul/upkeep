FROM python:3.13-slim
WORKDIR /app
COPY upkeep.py ./upkeep.py
COPY custom_components ./custom_components
ENV UPKEEP_DB=/data/upkeep.sqlite3 UPKEEP_HOST=127.0.0.1 UPKEEP_PORT=8765
CMD ["python", "upkeep.py"]
