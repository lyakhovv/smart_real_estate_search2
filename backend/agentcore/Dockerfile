# Build context should be backend/ directory
FROM python:3.12-slim

WORKDIR /app

# Install dependencies
COPY agentcore/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy agent code
COPY agentcore/*.py ./

# Copy shared data modules from mcp_server
COPY mcp_server/property_data.py ./property_data.py
COPY mcp_server/area_data.py ./area_data.py

EXPOSE 8080

CMD ["python", "main.py"]
