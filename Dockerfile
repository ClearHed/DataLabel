FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY common.py services.py worker.py ./
ENV DATA_DIR=/data PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
CMD ["uvicorn", "services:app", "--host", "0.0.0.0", "--port", "8000"]
