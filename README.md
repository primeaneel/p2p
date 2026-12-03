# P2P Processing Platform

```sh
docker compose --env-file .env -f infrastructure/docker-compose.dev.yml up -d --build

cloudflared tunnel --url http://localhost:80
```
