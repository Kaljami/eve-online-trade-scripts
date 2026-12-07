FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=UTC
WORKDIR /app

# Install only the dependencies (the code runs from /app), before copying code so edits keep this layer cached.
COPY pyproject.toml README.md ./
RUN mkdir eve_trade && touch eve_trade/__init__.py \
    && pip install --no-cache-dir ".[web,jobs,server]" \
    && pip uninstall -y eve-trade && rm -rf eve_trade build *.egg-info

COPY eve_trade ./eve_trade
COPY docker ./docker
RUN mkdir -p cache logs static sessions_stats config

CMD ["python", "-m", "eve_trade.jobs", "--help"]
