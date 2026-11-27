FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py *.md ./
COPY static/ static/
COPY templates/ templates/
ENV WMS_HOST=0.0.0.0
EXPOSE 5000
VOLUME ["/app/data"]
CMD ["python", "app.py"]
