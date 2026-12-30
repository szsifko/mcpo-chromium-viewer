# Headless Chromium render service for JS-heavy pages.
# Base image pinned to bookworm: Playwright 1.49.1 does not support Debian
# trixie yet (its --with-deps package list references packages removed there,
# e.g. ttf-unifont / ttf-ubuntu-font-family).
FROM python:3.12-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
        wget ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Pin versions to keep builds reproducible.
RUN pip install --no-cache-dir \
        fastapi \
        "uvicorn[standard]" \
        playwright==1.49.1 \
        "fastmcp>=2,<3"

# Install Chromium together with its system dependencies.
RUN python -m playwright install --with-deps chromium

WORKDIR /app
COPY app.py /app/app.py

EXPOSE 8012
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8012"]