FROM python:3.12-slim

WORKDIR /app

COPY maintenance/install_dependencies.py ./maintenance/install_dependencies.py
RUN python maintenance/install_dependencies.py --mode all
RUN python -m playwright install --with-deps chromium

COPY . /app

ENV OUTPUT_DIR=/app/data
ENV SCRAPER_CONCURRENCY=8
ENV SCRAPE_INTERVAL_HOURS=6

VOLUME ["/app/data"]

EXPOSE 8000

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
