FROM python:3.10-slim
WORKDIR /demo
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt requirements-playground.txt ./
RUN pip install --no-cache-dir -r requirements-playground.txt
COPY evaluations/*.json ./evaluations/
COPY contracts.py engineering.html playground.py playground.html investigation.py operations.py storage.py access.py integrations.py ./
USER 10001:10001
CMD ["uvicorn","playground:web","--host","0.0.0.0","--port","8790"]
