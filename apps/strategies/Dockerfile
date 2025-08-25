FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY apps/strategies/ ./
COPY apps/shared/ ./shared/

# Create directories
RUN mkdir -p /app/data /app/artifacts /app/reports

# Run the strategy runner
CMD ["python", "runner.py"]