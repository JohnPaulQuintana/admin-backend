# -----------------------------
# Production-ready Python image
# -----------------------------
FROM python:3.12-slim

# Set working directory
WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the project
COPY . .

# Expose the port your server runs on
EXPOSE 8000

# Default environment variables
ENV PORT=8000
ENV WORKERS=4

# Run uvicorn with multiple workers
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port $PORT --workers $WORKERS"]
