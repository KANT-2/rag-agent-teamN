FROM node:24-slim AS web-build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY frontend ./frontend
RUN npm run build

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HF_HOME=/models/hf
WORKDIR /lab

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY web ./web
COPY --from=web-build /src/web/react-app.js ./web/
COPY configs ./configs
COPY scripts ./scripts
COPY tests ./tests
COPY pytest.ini .

# data/ 와 artifacts/ 는 볼륨으로 마운트 (이미지에 포함하지 않음)
EXPOSE 8000
