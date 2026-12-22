# ADR-0008 — Containers on managed cloud services

**Status:** Proposed · **Date:** 2026-12-22

## Decision
Every app is a Docker image. Local: Docker Compose. Staging/prod: managed container runtime with managed data services. Default target **[CONFIRM AA-01]**: AWS — ECS Fargate, RDS PostgreSQL (Multi-AZ, PITR), ElastiCache Redis, Amazon MQ for RabbitMQ, S3, Secrets Manager/KMS, ALB + CloudFront + WAF; Temporal Cloud. Infrastructure as code (Terraform or OpenTofu) in `deployment/`. Production deploys require manual approval (Prompt 8).

## Alternatives considered
| Option | Why not (MVP) |
|---|---|
| Kubernetes (EKS/GKE) | More operational burden than a small team needs now; revisit at evolution triggers |
| PaaS for everything (e.g. hosting web separately on a frontend platform) | Viable for `web`; kept on the same runtime initially to keep one network boundary and one deploy pipeline. Can move `web` later without app changes |
| Other clouds (Azure/GCP) | Equivalent services exist; choice depends on design partner preference (customers on Microsoft stacks may prefer Azure) |

## Consequences
Managed services raise baseline cost; acceptable versus ops headcount. Cloud choice affects IdP and data-residency options.
