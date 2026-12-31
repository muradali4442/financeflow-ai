FROM python:3.12-slim-trixie
WORKDIR /demo
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements-playground.txt ./
RUN apt-get update && apt-get -y upgrade && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir --upgrade pip
RUN pip install --no-cache-dir -r requirements-playground.txt
# The runtime needs no package installer or bundled build tools.
RUN python -m pip check && python -m pip uninstall -y pip && rm -rf /usr/local/lib/python3.12/ensurepip
COPY evaluations/*.json ./evaluations/
COPY agency.py workspace.py workspace.html studio.py studio.html specialists.py knowledge.py routing.py contracts.py engineering.html playground.py playground.html investigation.py operations.py access.py integrations.py ./
RUN mkdir -p /state && chown 10001:10001 /state
ENV FLOW_DEMO_STATE=/state
USER 10001:10001
CMD ["uvicorn","playground:web","--host","0.0.0.0","--port","8790"]
