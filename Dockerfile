# Used by AletCloud (and any other container host). Settings come from environment variables; see env.example.
FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --system --create-home app
USER app
EXPOSE 8080
CMD exec gunicorn 'app:create_app()' --worker-class gthread --workers ${WEB_CONCURRENCY:-1} --threads ${WEB_THREADS:-4} --timeout 60 --bind 0.0.0.0:${PORT}
