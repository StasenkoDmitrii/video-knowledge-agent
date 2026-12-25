FROM python:3.12-slim
WORKDIR /service
ARG DEVICE=cpu
ENV PYTHONUNBUFFERED=1 HF_HOME=/models
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
RUN case "$DEVICE" in cpu) torch_index=cpu ;; cuda) torch_index=cu128 ;; *) exit 1 ;; esac && \
    pip install --no-cache-dir --index-url https://download.pytorch.org/whl/$torch_index torch==2.9.1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && pip check
ENV LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib:/usr/local/lib/python3.12/site-packages/nvidia/cuda_runtime/lib:/usr/local/nvidia/lib:/usr/local/nvidia/lib64
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev && rm -rf /var/lib/apt/lists/*
COPY *.py ml_service/
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "ml_service.api:app", "--host", "0.0.0.0", "--port", "8000"]
