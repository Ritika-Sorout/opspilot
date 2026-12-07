FROM python:3.11-slim
WORKDIR /code
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
# Each service overrides the command in docker-compose.yml, e.g.
#   uvicorn app.gateway.main:app --host 0.0.0.0 --port 8000
CMD ["uvicorn", "app.gateway.main:app", "--host", "0.0.0.0", "--port", "8000"]
