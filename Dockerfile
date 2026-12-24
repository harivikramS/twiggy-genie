FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py index.html ./
COPY data ./data
COPY static ./static
CMD ["sh", "-c", "SELF_URL=http://127.0.0.1:${PORT:-8000} uvicorn server:app --host 0.0.0.0 --port ${PORT:-8000}"]
