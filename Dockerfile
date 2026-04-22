FROM python:3.13-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY web ./web
RUN mkdir -p /app/data/projects

EXPOSE 59100

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "59100"]
