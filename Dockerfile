FROM python:3.12-slim AS backend-base
WORKDIR /app

# Build frontend
FROM node:24-slim AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM backend-base
ENV PYTHONPATH=/app/backend PYTHONDONTWRITEBYTECODE=1
COPY README.md pyproject.toml alembic.ini ./
COPY backend/ ./backend/
COPY --from=frontend-build /app/frontend/dist ./frontend/dist
RUN pip install --no-cache-dir ".[postgres]"
RUN useradd --system --create-home careeros && mkdir -p /app/data && chown careeros:careeros /app/data
USER careeros
EXPOSE 8000
CMD ["sh", "-ec", "alembic upgrade head && exec uvicorn careeros.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
