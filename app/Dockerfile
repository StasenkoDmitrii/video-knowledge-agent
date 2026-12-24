FROM python:3.12-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
COPY --from=build /install /usr/local
WORKDIR /bot
COPY *.py app/
COPY bot/*.py app/bot/
COPY database/*.py app/database/
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "app.main"]
