# Modernizing a Python Flask Application on Azure

A reference implementation of application modernization on Microsoft Azure using containerization, managed Kubernetes, automated CI/CD, and passwordless access to cloud services.

The application is packaged as a Docker container, published to Azure Container Registry (ACR), deployed to Azure Kubernetes Service (AKS) through GitHub Actions, and integrated with Azure Key Vault using Microsoft Entra Workload ID.

## Architecture

```mermaid
flowchart TD
    Git["GitHub repository"] --> CI["GitHub Actions CI/CD"]
    CI -. "OIDC authentication" .-> SP["Microsoft Entra deployment identity"]
    CI -->|"Build and push image"| ACR["Azure Container Registry"]
    CI -->|"Apply Kubernetes manifests"| AKS
    SP -. "Scoped Azure RBAC" .-> ACR
    SP -. "Scoped Azure RBAC" .-> AKS

    Client["Application client"] --> LB["Azure Load Balancer"]

    subgraph AKS["Azure Kubernetes Service"]
        SVC["Kubernetes LoadBalancer Service"]
        P1["Flask / Gunicorn pod"]
        P2["Flask / Gunicorn pod"]
        SA["Kubernetes Service Account"]
        SVC --> P1
        SVC --> P2
        P1 -.-> SA
        P2 -.-> SA
    end

    LB --> SVC
    ACR -->|"Image pull via kubelet identity"| P1
    ACR -->|"Image pull via kubelet identity"| P2
    SA -. "OIDC federation" .-> MI["User-assigned Managed Identity"]
    MI -. "Key Vault Secrets User" .-> KV["Azure Key Vault"]
    P1 -->|"Authenticated secret retrieval"| KV
    P2 -->|"Authenticated secret retrieval"| KV
```

## Key capabilities

- Containerization of a stateless Python Flask application with Docker and Gunicorn.
- Declarative Kubernetes deployment with resource requests, limits, readiness and liveness probes.
- Load balancing, pod replication, self-healing, and horizontal scaling.
- Automated container image builds and rolling deployments using GitHub Actions and Git commit SHA image tags.
- Passwordless Azure authentication through OIDC federation and scoped Azure RBAC.
- Secure application secret retrieval through AKS Workload Identity and Azure Key Vault.
- Workload monitoring and troubleshooting using Kubernetes logs, events, and resource metrics.

## Technology stack

| Area | Technology |
|---|---|
| Application | Python 3.12, Flask, Gunicorn |
| Containerization | Docker |
| Container registry | Azure Container Registry |
| Orchestration | Azure Kubernetes Service, Kubernetes |
| Networking | Azure Virtual Network, Azure Load Balancer |
| CI/CD | GitHub Actions |
| Identity and security | Microsoft Entra ID, Azure RBAC, OIDC, AKS Workload Identity, Azure Key Vault |
| Operations | Azure CLI, kubectl, Kubernetes Metrics Server |

## Repository structure

```text
azure-app-modernization/
├── .github/
│   └── workflows/
│       └── ci-cd.yaml
├── k8s/
│   ├── deployment.yaml
│   ├── service.yaml
│   └── service-account.yaml
├── app.py
├── requirements.txt
├── Dockerfile
├── .dockerignore
├── .gitignore
├── Azure_App_Modernization_Reference_Guide.md
└── README.md
```

## Run locally

Prerequisites: Docker and a running Docker engine.

From the repository root:

```bash
docker build -t app-modernization:local .
docker run --rm -d --name app-modernization \
  -p 127.0.0.1:8080:8080 app-modernization:local

curl http://localhost:8080/
curl http://localhost:8080/health

docker stop app-modernization
```

| Endpoint | Purpose |
|---|---|
| `/` | Returns application version, environment, and hostname |
| `/health` | Returns application health status |
| `/keyvault` | Verifies secret retrieval using workload identity; requires the deployed Azure configuration |

## Deploy to Azure

The deployment involves provisioning ACR and AKS, configuring Key Vault and federated identities, setting GitHub Actions variables, and applying Kubernetes manifests through the CI/CD workflow.

See the [Azure Application Modernization Reference Guide](Azure_App_Modernization_Reference_Guide.md) for:

- Detailed architecture and configuration-file explanations.
- Azure provisioning and deployment commands.
- GitHub Actions and workload identity configuration.
- Monitoring, troubleshooting, and resource cleanup.

The reference infrastructure has been removed after validation, and the CI/CD workflow is disabled until the target Azure environment and deployment credentials are configured. Replace environment-specific resource names and identity identifiers before deploying. Azure resources can incur charges.

## Production considerations

The reference deployment uses a single AKS worker node and a public HTTP endpoint. A production deployment should consider multi-node and zone resilience, TLS, private connectivity, dedicated namespaces, least-privilege roles, automated tests, image scanning, and centralized monitoring. Remove or restrict the public Key Vault verification endpoint before production use.
