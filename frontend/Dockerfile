FROM python:3.12-alpine AS build
WORKDIR /site
COPY frontend/index.html .
COPY tests/data/example_request.json example.json
RUN python -m json.tool example.json > sample.json

FROM nginxinc/nginx-unprivileged:alpine
COPY --from=build /site/index.html /site/sample.json /usr/share/nginx/html/
COPY frontend/default.conf /etc/nginx/conf.d/default.conf
