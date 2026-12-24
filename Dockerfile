FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml /app/pyproject.toml
RUN mkdir -p /app/app && printf '' > /app/app/__init__.py \
  && pip install --no-cache-dir . \
  && rm -rf /app/app

COPY app /app/app
COPY data /app/data

ENV PYTHONPATH=/app
ENV SHIPSOPEN_DB=/data/shipsopen.db

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
