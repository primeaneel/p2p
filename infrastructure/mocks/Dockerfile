FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY infrastructure/mocks/mock_server.py /app/mock_server.py

EXPOSE 8090

CMD ["python", "/app/mock_server.py"]
