FROM python:3.12-slim AS backend-base
WORKDIR /app

# Build frontend
FROM node:22-slim AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM backend-base
COPY pyproject.toml alembic.ini ./
COPY backend/ ./backend/
COPY --from=frontend-build /app/frontend/dist ./frontend/dist
RUN pip install --no-cache-dir ".[postgres]"
RUN mkdir -p /app/data/uploads /app/data/exports /app/data/backups
EXPOSE 8000
CMD ["uvicorn", "careeros.main:app", "--host", "0.0.0.0", "--port", "8000"]
