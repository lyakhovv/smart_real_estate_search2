# Build context: backend/agentcore/ (uploaded by agentcore CLI)
FROM python:3.12-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy all Python files (agent code + shared data modules)
COPY *.py ./

EXPOSE 8080

CMD ["python", "main.py"]
