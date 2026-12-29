FROM hashicorp/terraform:1.12.2 AS terraform
FROM eclipse-temurin:17-jre AS java
FROM apache/airflow:2.10.5-python3.11
COPY --from=terraform /bin/terraform /usr/local/bin/terraform
COPY --from=java /opt/java/openjdk /opt/java/openjdk
ENV JAVA_HOME=/opt/java/openjdk
WORKDIR /opt/towersense
COPY requirements.txt .
# Keep the Airflow version supplied by the standalone Docker image.
RUN grep -v '^apache-airflow' requirements.txt > /tmp/pipeline.txt && \
    pip install --no-cache-dir apache-airflow==2.10.5 -r /tmp/pipeline.txt
COPY pipeline.py ./
COPY src src
COPY ai-ml ai-ml
COPY dags/towersense.py /opt/airflow/dags/towersense.py
