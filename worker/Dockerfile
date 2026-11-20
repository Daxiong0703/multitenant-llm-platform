FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1
RUN useradd --system --uid 10001 app
WORKDIR /app
COPY pyproject.toml .
RUN mkdir app \
    && touch app/__init__.py \
    && python -m pip install . \
    && rm -rf app
COPY app app
RUN python -m pip install --no-build-isolation --no-deps --force-reinstall .
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
