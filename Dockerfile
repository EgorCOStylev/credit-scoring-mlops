FROM python:3.12-slim AS train
WORKDIR /app
COPY requirements-*.txt ./
RUN pip install --no-cache-dir -r requirements-mlops.txt "dvc[s3]>=3.60,<4"
COPY src src
COPY .dvc/config .dvc/config
COPY data/raw/*.dvc data/raw/
RUN sed -i '/^\[core\]/a\    no_scm = true' .dvc/config && dvc version
ENV EVIDENTLY_NO_TELEMETRY=1
CMD ["python","-m","src.models.release","data/raw/uci.csv"]

FROM python:3.12-slim AS build
COPY requirements-serving.txt .
RUN pip install --no-cache-dir --prefix=/opt/runtime -r requirements-serving.txt

FROM python:3.12-slim AS api
WORKDIR /app
COPY --from=build /opt/runtime /usr/local
COPY src/api/ src/api/
COPY release/*.onnx release/
USER 10001
EXPOSE 8000
CMD ["uvicorn","src.api.serve:app","--host","0.0.0.0","--port","8000","--no-access-log"]

