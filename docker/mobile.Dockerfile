FROM oven/bun:1-slim AS bun

FROM node:22-slim

COPY --from=bun /usr/local/bin/bun /usr/local/bin/bun
RUN ln -s /usr/local/bin/bun /usr/local/bin/bunx

WORKDIR /app

COPY package.json bun.lock ./
RUN bun install --frozen-lockfile

COPY . .

EXPOSE 8081

CMD ["npx", "expo", "start", "--host", "lan", "--port", "8081"]
