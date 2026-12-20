FROM apache/airflow:slim-2.10.5-python3.12
COPY requirements-mlops.txt requirements-serving.txt /tmp/
RUN python -m venv /home/airflow/ml && /home/airflow/ml/bin/python -m pip install --no-cache-dir --timeout 120 -r /tmp/requirements-mlops.txt
ENV SCORING_PYTHON=/home/airflow/ml/bin/python PYTHONPATH=/opt/project EVIDENTLY_NO_TELEMETRY=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
COPY src /opt/project/src
COPY dags/scoring.py /opt/airflow/dags/scoring.py
RUN mkdir -p /opt/airflow/state
