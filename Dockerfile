# Image for our service (the FastAPI app on port 8000).
FROM python:3.12-slim

WORKDIR /code

# Install dependencies first, so Docker can reuse this layer when only app code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
