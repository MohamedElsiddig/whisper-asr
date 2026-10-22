# Review/screenshot tools image: patched Node (2026-10-21 security release) + Playwright Chromium.
# Build: docker build -t whisper-asr-tools design/whisper-ui/tools
FROM node:22.23.4-bookworm
WORKDIR /tools
RUN npm init -y >/dev/null && npm install --no-audit --no-fund playwright@1.64.1 \
 && npx playwright install --with-deps chromium && rm -rf /root/.npm
ENV PLAYWRIGHT=/tools/node_modules/playwright APP_HOST=host.docker.internal
# Why not mcr.microsoft.com/playwright: as of 2026-10-22 its newest image (v1.64.1, built 2026-10-14) ships Node 24.21.0,
# which predates the 2026-10-21 Node security release (fixed in 24.22.1). Revisit when a newer official image ships.
