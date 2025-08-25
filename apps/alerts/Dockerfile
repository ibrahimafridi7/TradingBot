FROM python:3.11-slim

WORKDIR /app

# Copy requirements
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY apps/alerts/ ./
COPY apps/shared/ ./shared/

# Run the alerts service
CMD ["python", "telegram_bot.py"]