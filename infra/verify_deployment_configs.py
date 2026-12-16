"""Static deployment configuration validator for Docker Compose, Dockerfiles, and AWS ECS Fargate."""

from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def verify_configs() -> list[str]:
    errors: list[str] = []

    compose_path = ROOT / "docker-compose.yml"
    compose_txt = compose_path.read_text(encoding="utf-8")
    for required in ["db:", "redis:", "backend:", "worker_io:", "worker_ml:", "frontend:", "-Q io_queue", "-Q ml_queue", "01-schema.sql", "inspect ping"]:
        if required not in compose_txt:
            errors.append(f"docker-compose.yml missing '{required}'")

    be_docker = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    for required in ["FROM python:3.11-slim", "EXPOSE 8000", "HEALTHCHECK", "backend.src.main:app"]:
        if required not in be_docker:
            errors.append(f"backend/Dockerfile missing '{required}'")

    fe_docker = (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    for required in ["FROM node:20-alpine", "EXPOSE 3000", "npm run build", "server.js"]:
        if required not in fe_docker:
            errors.append(f"frontend/Dockerfile missing '{required}'")

    ecs_path = ROOT / "infra" / "aws" / "ecs-fargate-stack.json"
    ecs = json.loads(ecs_path.read_text(encoding="utf-8"))
    if "FARGATE" not in ecs.get("requiresCompatibilities", []):
        errors.append("ecs-fargate-stack.json must target FARGATE")
    names = {c["name"] for c in ecs.get("containerDefinitions", [])}
    expected = {"founderos-backend", "founderos-worker-io", "founderos-worker-ml", "founderos-frontend"}
    if not expected.issubset(names):
        errors.append(f"ecs-fargate-stack.json missing containers: {sorted(expected - names)}")

    return errors


if __name__ == "__main__":
    errs = verify_configs()
    if errs:
        for e in errs:
            print("CONFIG ERROR:", e, file=sys.stderr)
        sys.exit(1)
    print("DEPLOYMENT CONFIGS VERIFIED: docker-compose, Dockerfiles, and AWS ECS Fargate task definitions are valid.")
