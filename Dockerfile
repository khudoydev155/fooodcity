# Stage 1: Build Telegram Mini App & Admin SPA
FROM node:20-alpine AS miniapp-builder
WORKDIR /miniapp-react

ARG VITE_SUPABASE_URL=
ARG VITE_SUPABASE_ANON_KEY=
ARG VITE_BOT_USERNAME=foood_city_official_bot

ENV VITE_SUPABASE_URL=$VITE_SUPABASE_URL
ENV VITE_SUPABASE_ANON_KEY=$VITE_SUPABASE_ANON_KEY
ENV VITE_BOT_USERNAME=$VITE_BOT_USERNAME

COPY miniapp-react/package.json miniapp-react/package-lock.json ./
RUN npm ci
COPY miniapp-react/ ./
RUN npm run build

# Stage 2: Production Python Bot + aiohttp API + Static Mini App
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

RUN useradd --create-home --shell /bin/bash appuser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot/ ./bot/
COPY --from=miniapp-builder /miniapp-react/dist ./miniapp-react/dist

RUN chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=4)"

CMD ["python", "-m", "bot.bot"]
