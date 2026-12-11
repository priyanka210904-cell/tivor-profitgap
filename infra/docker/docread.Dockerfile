# The docread sandbox image (02 §6.1): legacy Word .doc files read directly by two engines.
# Engine A: Apache POI HWPF (Java, built here from services/docread/poi). Engine B: docexact (Python, pg.parsers_b.doc_b).
# No LibreOffice, no converter of any kind (CLAUDE.md §9.2 item 112). No secrets in this image or its environment.
# Deploy as a Render private service with outbound network denied; each engine run is a fresh process (pg.docread).

FROM maven:3.9-eclipse-temurin-17 AS poi
WORKDIR /build
COPY services/docread/poi/pom.xml .
RUN mvn -q -B dependency:go-offline
COPY services/docread/poi/src ./src
RUN mvn -q -B package && cp target/docread-poi.jar /docread-poi.jar

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless nsjail \
    || apt-get install -y --no-install-recommends openjdk-17-jre-headless \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --system --create-home --uid 10001 docread
COPY --from=poi /docread-poi.jar /opt/docread/docread-poi.jar
WORKDIR /app
COPY packages/py /app/packages/py
COPY services/__init__.py /app/services/__init__.py
COPY services/docread /app/services/docread
RUN pip install --no-cache-dir "fastapi==0.115.*" "uvicorn==0.30.*" "lxml==5.*"
ENV PYTHONPATH=/app/packages/py:/app DOCREAD_POI_JAR=/opt/docread/docread-poi.jar
USER docread
EXPOSE 8090
CMD ["uvicorn", "services.docread.main:app", "--host", "0.0.0.0", "--port", "8090", "--workers", "1"]
