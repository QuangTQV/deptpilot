# ADR-0004: MinIO image

**Status:** accepted · M0

The spec asks for MinIO. In December 2026 `minio/minio` (Docker Hub) and `quay.io/minio/minio` no longer allow anonymous pulls. Compose uses `bitnamilegacy/minio:2025.7.23`, which runs the same MinIO server and S3 API. Only the image line, the data path (`/bitnami/minio/data`) and the healthcheck depend on this choice; the application talks to it through the S3 API, so swapping in another S3-compatible server later changes only `deploy/docker-compose.yml`.
