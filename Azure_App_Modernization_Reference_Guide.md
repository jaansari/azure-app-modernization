# Azure Application Modernization
## Project reference, rebuild guide and interview revision

**Completed:** 16 December 2026 | **Application version:** 1.2.0  
**Repository:** https://github.com/jaansari/azure-app-modernization  
**Local project:** `~/azure-projects/app-modernization`  
**Last verified commit:** `76c93ba` (Key Vault integration)

## 1. What we accomplished

We re-platformed a small Python Flask application for containers, deployed it to Azure Kubernetes Service (AKS), and automated deployment using GitHub Actions. We then added passwordless access to Azure Key Vault from the application, monitored the workloads, and removed the Azure infrastructure.

```text
Developer → GitHub → GitHub Actions → ACR → AKS pods
                         │                    │
                  GitHub OIDC           Kubernetes OIDC
                         ↓                    ↓
                  Entra service         Managed identity
                    principal                 │
                  ACR + AKS RBAC              ↓
                                          Key Vault

Client → Azure Load Balancer → Kubernetes Service → Flask pods
```

**Verified results:** Flask v1.0.0 ran locally and on AKS; CI/CD deployed v1.1.0; v1.2.0 retrieved a Key Vault test secret using Workload Identity. Two pods served requests (6/4 distribution in a ten-request test); a deleted pod was replaced; scaling 2 → 4 → 2 succeeded. Logs and CPU/memory metrics were inspected. Both project resource groups were deleted, the GitHub deployment identity removed, temporary PAT revoked, and workflow disabled.

**Scope:** Hands-on learning project, not production experience. SQL Server / Azure SQL was studied conceptually (5/5 quiz); no database was deployed. Azure Monitor was covered conceptually; native Kubernetes monitoring was tested. Phase 10 interview revision remains.

## 2. Azure services and GCP equivalents

| Azure | Closest GCP equivalent | Purpose in this project |
|---|---|---|
| Subscription / Resource Group | Project (approximate) / no direct equivalent | Billing boundary / group resources for lifecycle and cleanup |
| Azure CLI / resource providers | gcloud / service APIs | Provision and enable cloud services |
| Azure VM / VM Scale Set | Compute Engine / Managed Instance Group | AKS worker node infrastructure |
| Virtual Network / NSG | VPC / firewall rules | Network connectivity and filtering; VNet is regional |
| Azure Load Balancer | Network Load Balancer | External TCP traffic to application |
| ACR | Artifact Registry | Store tagged container images |
| AKS | GKE | Managed Kubernetes control plane and worker pools |
| Entra ID / Azure RBAC | Cloud Identity / Cloud IAM | Authentication / authorization |
| Service principal / managed identity | Service account (approximate) | Automation / workload identity |
| OIDC federation | Workload Identity Federation | Short-lived, passwordless authentication |
| Key Vault | Secret Manager + Cloud KMS | Secrets, keys and certificates |
| Azure Monitor / Log Analytics | Cloud Monitoring / Cloud Logging | Centralized observability (conceptual) |
| Azure SQL / Managed Instance | Cloud SQL for SQL Server (approximate) | Managed database (conceptual) |

## 3. Repository file review — What, Why, How

Read in this order. The existing GitHub repository contains the implementation; this guide explains its final design rather than duplicating every file.

| File | What it does | Why implemented this way | How it integrates |
|---|---|---|---|
| `app.py` | Flask routes: `/` returns version, environment and hostname; `/health` returns healthy; `/keyvault` tests secret retrieval. | Stateless application, externalized configuration, observable health and safe demonstration without returning the secret value. | Gunicorn loads `app:app`; Kubernetes health probes call `/health`; Azure SDK exchanges a projected workload token and retrieves the secret. |
| `requirements.txt` | Flask, Gunicorn, azure-identity, azure-keyvault-secrets. | Separates dependencies from code; reproducible dependency installation within version ranges. | Dockerfile installs dependencies before copying application code. |
| `Dockerfile` | Uses python:3.12-slim, /app working directory, installs dependencies, copies app.py, sets APP_ENV, exposes 8080, starts Gunicorn with 2 workers. | Packages runtime + application consistently; uses production-oriented WSGI server rather than Flask dev server; lightweight base image. | Docker build creates image; ACR stores it; AKS runs it using containerd. |
| `.dockerignore` | Excludes .venv, .git, .idea, caches, .env, .DS_Store. | Reduces build context and accidental inclusion of local files/secrets. | Docker reads this before sending build context. |
| `.gitignore` | Excludes local Python environment, IDE settings, caches, .env and OS metadata. | Keep repository clean and prevent accidental credential commits. | Git uses it when staging files; never rely on it as the only secret protection. |
| `k8s/service-account.yaml` | Creates sa-app-modernization in default namespace; annotates it with managed identity client ID. | Gives application its own Azure identity without passwords. | Federated credential trusts this service account; pod references it in deployment.yaml. Recreate annotation with new client ID on rebuild. |
| `k8s/deployment.yaml` | Deployment with 2 replicas, matching labels, port 8080, APP_ENV, KEY_VAULT_NAME, service account, workload identity label, resource settings and probes. | Declarative desired state, self-healing, controlled resources and rolling updates. | ReplicaSet maintains pods; kubelet pulls ACR image; workload identity webhook injects token and Azure env vars; Service selects pods. |
| `k8s/service.yaml` | LoadBalancer service selecting app: app-modernization; port 80 → targetPort 8080. | Provides stable endpoint despite transient pod IPs. | AKS provisions Azure LB/public IP; routes to ready pods. |
| `.github/workflows/ci-cd.yaml` | On main push or manual dispatch, checkout → Azure OIDC login → ACR login → build/push Git SHA image → configure kubectl/kubelogin → apply manifests → verify rollout. | Repeatable deployment, image traceability, no long-lived Azure client secret. Concurrency prevents overlapping deploys. | Uses repository variables, service principal RBAC, ACR and AKS. Applies service account first, then replaces image in deployment YAML locally before applying it, then applies service. |

### Important configuration values

- CPU request 100m, limit 250m; memory request 128Mi, limit 256Mi per pod. Requests drive scheduling; CPU limits may throttle; exceeding memory limit can cause OOMKill.
- Readiness: /health, initial delay 5s, every 10s. Controls service traffic. Liveness: /health, initial delay 10s, every 15s. Restarts unhealthy container.
- Pod template label `azure.workload.identity/use: "true"`; `serviceAccountName: sa-app-modernization`. Both required for our identity implementation.
- `WorkloadIdentityCredential()` reads injected client/tenant IDs and projected token; `SecretClient.get_secret("app-config-secret")` reads Key Vault. The public test returns only success status, not value.
- The manifest's original image tag was 1.0.0. The workflow substitutes the freshly pushed Git SHA using `kubectl set image -f k8s/deployment.yaml ... --local -o yaml | kubectl apply -f -`. This avoids redeploying stale images.

## 4. Rebuild and run — practical runbook

The steps below consolidate the original work into a shorter replay using the final repository. They are based on the successful lab, not a second independently executed deployment. Run from your Mac terminal, checking each stage before proceeding. Azure CLI flags, available SKUs and costs may change.

### 4.1 Prerequisites and local verification

Install only missing tools: Homebrew, Python 3.12, Azure CLI, Docker Desktop, kubectl, kubelogin and optionally GitHub CLI. Start Docker Desktop.

```bash
az login
az account show --query "{name:name,state:state}" -o table
docker run --rm hello-world
kubectl version --client
kubelogin --version

# Reuse existing folder; clone only if it no longer exists.
cd ~/azure-projects/app-modernization
git status
git pull --ff-only
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
docker build -t app-modernization:local .
docker run --rm -d --name app-modernization \
  -p 127.0.0.1:8080:8080 app-modernization:local
curl http://localhost:8080/
curl http://localhost:8080/health
docker stop app-modernization
```

Expect v1.2.0, environment container, healthy. The Key Vault endpoint requires Azure Workload Identity in AKS, so do not expect it to work locally. For Git HTTPS authentication use `gh auth login` / `gh auth setup-git` or a narrowly scoped, temporary PAT (repository Contents and Workflows write permissions).

### 4.2 Set variables and enable providers

Choose a disposable resource group and unique registry/vault names. The original vault is soft-deleted; use a fresh globally unique name (24 characters maximum), or recover the original and recreate role assignments. Do not purge it just to reuse the name.

```bash
export RESOURCE_GROUP=rg-app-modernization
export LOCATION=eastus
export ACR_NAME=acrappmodernizationja
export AKS_NAME=aks-app-modernization
export KEY_VAULT_NAME=kv-app-modern-ja2
export IDENTITY_NAME=id-app-modernization
export SP_NAME=sp-github-app-modernization
export SUBSCRIPTION_ID=$(az account show --query id -o tsv)
export TENANT_ID=$(az account show --query tenantId -o tsv)
export USER_OBJECT_ID=$(az ad signed-in-user show --query id -o tsv)

az group create -n "$RESOURCE_GROUP" -l "$LOCATION" -o table
for p in Microsoft.ContainerRegistry Microsoft.ContainerService \
 Microsoft.Compute Microsoft.Network Microsoft.ManagedIdentity Microsoft.KeyVault; do
  az provider register --namespace "$p"
done
# Check registrations; wait until each needed provider is Registered.
az provider show --namespace Microsoft.ContainerService --query registrationState -o tsv
az vm list-usage --location "$LOCATION" -o table
az vm list-skus --location "$LOCATION" --size Standard_D4as_v4 --resource-type virtualMachines -o table
az acr check-name --name "$ACR_NAME" -o table
```

Original trial quota was 4 vCPUs. Standard_D4as_v4 (4 vCPU, 16 GiB) was unrestricted and successfully allocated. It consumed the entire regional quota, so adding nodes was not possible. If unavailable now, choose a supported x86-64 system-node SKU within quota.

### 4.3 Create ACR and AKS

```bash
az acr create -g "$RESOURCE_GROUP" -n "$ACR_NAME" -l "$LOCATION" \
  --sku Basic --admin-enabled false --role-assignment-mode rbac -o table

export ACR_LOGIN_SERVER=$(az acr show -g "$RESOURCE_GROUP" -n "$ACR_NAME" --query loginServer -o tsv)
export ACR_ID=$(az acr show -g "$RESOURCE_GROUP" -n "$ACR_NAME" --query id -o tsv)

az aks create -g "$RESOURCE_GROUP" -n "$AKS_NAME" -l "$LOCATION" \
  --tier free --node-count 1 --node-vm-size Standard_D4as_v4 \
  --enable-managed-identity --attach-acr "$ACR_NAME" \
  --network-plugin azure --network-plugin-mode overlay \
  --enable-aad --enable-azure-rbac \
  --enable-oidc-issuer --enable-workload-identity \
  --generate-ssh-keys -o table

export AKS_ID=$(az aks show -g "$RESOURCE_GROUP" -n "$AKS_NAME" --query id -o tsv)
export NODE_RESOURCE_GROUP=$(az aks show -g "$RESOURCE_GROUP" -n "$AKS_NAME" --query nodeResourceGroup -o tsv)
az aks list -g "$RESOURCE_GROUP" -o table

az role assignment create --assignee-object-id "$USER_OBJECT_ID" \
  --assignee-principal-type User --role "Azure Kubernetes Service Cluster User Role" --scope "$AKS_ID"
az role assignment create --assignee-object-id "$USER_OBJECT_ID" \
  --assignee-principal-type User --role "Azure Kubernetes Service RBAC Reader" --scope "$AKS_ID"

az aks get-credentials -g "$RESOURCE_GROUP" -n "$AKS_NAME" --overwrite-existing
kubelogin convert-kubeconfig -l azurecli
kubectl config current-context
```

The original lab enabled Entra/Azure RBAC and workload identity after cluster creation; the consolidated command enables them immediately. ACR uses legacy RBAC mode (AcrPush/AcrPull). AKS's kubelet identity receives image pull rights through attach-acr. The local user Reader is for observation; it does not allow node listing or deployment writes. IAM propagation can take minutes.

### 4.4 Create Key Vault and runtime identity

```bash
az keyvault create -g "$RESOURCE_GROUP" -n "$KEY_VAULT_NAME" \
  -l "$LOCATION" --sku standard --enable-rbac-authorization true
export KEY_VAULT_ID=$(az keyvault show -n "$KEY_VAULT_NAME" --query id -o tsv)
az role assignment create --assignee-object-id "$USER_OBJECT_ID" \
  --assignee-principal-type User --role "Key Vault Secrets Officer" --scope "$KEY_VAULT_ID"
# Wait for role propagation, then create a dummy secret.
az keyvault secret set --vault-name "$KEY_VAULT_NAME" \
  --name app-config-secret --value "Azure-Key-Vault-Demo" \
  --query "{name:name,enabled:attributes.enabled}" -o json

az identity create -g "$RESOURCE_GROUP" -n "$IDENTITY_NAME" -l "$LOCATION"
export MI_CLIENT_ID=$(az identity show -g "$RESOURCE_GROUP" -n "$IDENTITY_NAME" --query clientId -o tsv)
export MI_PRINCIPAL_ID=$(az identity show -g "$RESOURCE_GROUP" -n "$IDENTITY_NAME" --query principalId -o tsv)
export AKS_OIDC_ISSUER=$(az aks show -g "$RESOURCE_GROUP" -n "$AKS_NAME" --query oidcIssuerProfile.issuerUrl -o tsv)
az role assignment create --assignee-object-id "$MI_PRINCIPAL_ID" \
  --assignee-principal-type ServicePrincipal --role "Key Vault Secrets User" --scope "$KEY_VAULT_ID"
az identity federated-credential create -g "$RESOURCE_GROUP" \
  --identity-name "$IDENTITY_NAME" --name fic-app-modernization \
  --issuer "$AKS_OIDC_ISSUER" \
  --subject "system:serviceaccount:default:sa-app-modernization" \
  --audiences "api://AzureADTokenExchange"
```

Update `k8s/service-account.yaml` (new client ID) and `k8s/deployment.yaml` (new vault name and registry hostname if changed). Never embed secrets. The federated credential must be recreated for the new cluster issuer and new identity.

```bash
cat > k8s/service-account.yaml <<YAML
apiVersion: v1
kind: ServiceAccount
metadata:
  name: sa-app-modernization
  namespace: default
  annotations:
    azure.workload.identity/client-id: "$MI_CLIENT_ID"
YAML
# In deployment.yaml, set KEY_VAULT_NAME to the value of $KEY_VAULT_NAME.
# Ensure image refers to the current ACR login server.
```

### 4.5 Create GitHub CI/CD identity and federation

```bash
export CLIENT_ID=$(az ad sp create-for-rbac --name "$SP_NAME" \
  --create-password false --query appId -o tsv)
export SP_OBJECT_ID=$(az ad sp show --id "$CLIENT_ID" --query id -o tsv)

az role assignment create --assignee-object-id "$SP_OBJECT_ID" \
  --assignee-principal-type ServicePrincipal --role AcrPush --scope "$ACR_ID"
az role assignment create --assignee-object-id "$SP_OBJECT_ID" \
  --assignee-principal-type ServicePrincipal \
  --role "Azure Kubernetes Service Cluster User Role" --scope "$AKS_ID"
az role assignment create --assignee-object-id "$SP_OBJECT_ID" \
  --assignee-principal-type ServicePrincipal \
  --role "Azure Kubernetes Service RBAC Writer" --scope "$AKS_ID/namespaces/default"

cat > /tmp/github-federated-credential.json <<'JSON'
{
  "name": "github-app-modernization-main",
  "issuer": "https://token.actions.githubusercontent.com",
  "subject": "repo:jaansari@41095229/azure-app-modernization@1498815236:ref:refs/heads/main",
  "audiences": ["api://AzureADTokenExchange"]
}
JSON
az ad app federated-credential create --id "$CLIENT_ID" \
  --parameters /tmp/github-federated-credential.json
az ad app federated-credential list --id "$CLIENT_ID" -o table
```

The subject above is the actual immutable subject observed during the successful lab. For a different/new repository, verify its actual OIDC subject including owner/repository IDs and branch; do not reuse this one blindly.

In GitHub: repository → Settings → Secrets and variables → Actions → Variables. Replace all seven values with the current environment values:

| GitHub variable | Current shell value |
|---|---|
| AZURE_CLIENT_ID | CLIENT_ID |
| AZURE_TENANT_ID | TENANT_ID |
| AZURE_SUBSCRIPTION_ID | SUBSCRIPTION_ID |
| RESOURCE_GROUP | RESOURCE_GROUP |
| ACR_NAME | ACR_NAME |
| ACR_LOGIN_SERVER | ACR_LOGIN_SERVER |
| AKS_NAME | AKS_NAME |

These are identifiers/configuration, not passwords. No Azure client secret is required. Re-enable the disabled **Azure Application CI-CD** workflow in GitHub Actions only after resources, roles, federation and variables are configured.

### 4.6 Trigger pipeline and verify

After checking the updated manifests:
```bash
git diff
git add k8s/service-account.yaml k8s/deployment.yaml
git commit -m "Refresh Azure lab resource configuration"
git push origin main
```

If there are no changes to commit, run the workflow manually (Actions → Azure Application CI-CD → Run workflow → main). Watch build-and-deploy until successful.

```bash
az acr repository show-tags -n "$ACR_NAME" --repository app-modernization -o table
kubectl get deployments,replicasets,pods,services -n default
kubectl rollout status deployment/app-modernization -n default
# Wait for the service external IP to be assigned.
kubectl get svc app-modernization-service -n default -w
# Ctrl+C once an IP appears.
export APP_IP=$(kubectl get svc app-modernization-service -n default \
  -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
curl "http://$APP_IP/"
curl "http://$APP_IP/health"
curl "http://$APP_IP/keyvault"
```

Expected: version 1.2.0, environment azure-aks, healthy, and `"secret_retrieved":true`. ACR tags are Git SHAs. The earlier lab also performed manual image tag/push via `az acr login`, `docker tag`, `docker push` and `kubectl apply -f`; the final workflow now automates this process.

## 5. Operations and troubleshooting

```bash
kubectl get pods -o wide
kubectl describe deployment app-modernization
kubectl logs -l app=app-modernization --prefix=true --tail=30
kubectl top pods
kubectl get events --sort-by='.lastTimestamp'
kubectl auth can-i list pods -n default
```

Original tests: loop over curl requests and compare hostname; delete one application pod and observe ReplicaSet replacement; scale deployment to 4 and back to 2 using `kubectl scale deployment app-modernization --replicas=4` / `--replicas=2`. These mutations require Writer or equivalent permissions (Reader cannot perform them). They demonstrate pod scaling, not HPA or node-level high availability. To repeat, temporarily grant the local user AKS RBAC Writer at the default namespace, wait for propagation, then remove the assignment when finished. For rollout rollback, first check `kubectl rollout history deployment/app-modernization`; a Writer can use `kubectl rollout undo deployment/app-modernization` if the previous image remains in ACR. Keep Git desired state aligned.

| Symptom / issue actually encountered | Diagnosis and resolution |
|---|---|
| MissingSubscriptionRegistration | Register the provider, then wait for registration. |
| No D2s_v3 results | Check SKU restrictions and regional vCPU quota; we selected D4as_v4. |
| Git HTTPS password rejected | Use PAT or GitHub CLI rather than account password. |
| AADSTS700213 | GitHub OIDC subject did not match Entra; corrected to immutable owner/repo ID form above. |
| kubelogin latest failed | azure/use-kubelogin@v1 needs env GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }} when resolving latest. This is the automatically supplied job token, not the PAT. |
| Forbidden after enabling Entra RBAC | Authentication worked; role missing or propagating. Reader allowed pods but not node enumeration. No broad admin escalation. |
| curl: No host part | APP_IP missing in new terminal; re-export variables and obtain IP from Service. |

Common additional checks: ImagePullBackOff → image/tag and kubelet ACR permission; CrashLoopBackOff → container logs (including --previous), describe pod, configuration; FailedScheduling → resource requests and node capacity; Unhealthy → probe settings and endpoint; Key Vault 403 → runtime identity, vault RBAC and propagation; OIDC errors → exact issuer/subject/audience and token injection.

## 6. Identity and security: three separate trust paths

| Identity | Permissions | Purpose |
|---|---|---|
| GitHub deployment service principal | AcrPush; AKS Cluster User; namespace RBAC Writer | Build/push/deploy through GitHub OIDC |
| AKS kubelet managed identity | AcrPull (registry scope) | Pull container image |
| Application user-assigned managed identity | Key Vault Secrets User | Read secret through AKS OIDC |
| Local Azure user | Key Vault Secrets Officer; AKS RBAC Reader | Secret administration and workload monitoring |

Authentication establishes identity; Azure RBAC grants operations. Cluster User role retrieves kubeconfig; AKS data-plane roles determine Kubernetes resource access. The Kubernetes service-account token is exchanged for a short-lived Entra access token. In production, use dedicated namespaces, narrower permissions, private networking, TLS, monitoring/alerts, non-root containers, pinned dependencies/actions, image scanning, tests, controlled release approvals and multi-node/zone resilience. Remove or protect the public /keyvault test route.

## 7. SQL Server revision (conceptual only)

- SQL Server on Azure VM: IaaS, maximum OS/engine control; customer responsible for configuration and much of HA/DR.
- Azure SQL Managed Instance: PaaS, high instance compatibility including Agent and cross-database queries; useful for legacy migrations.
- Azure SQL Database: PaaS database-level service for cloud-native applications, lower infrastructure maintenance.
- In-place upgrade updates the existing instance; side-by-side migration builds target, assesses compatibility, tests backup/restore, synchronizes, cuts over and preserves rollback options (plan for post-cutover writes).
- Always On AG: database-level replication/failover; synchronized replicas can minimize data loss. FCI: instance-level failover, usually shared storage. Log shipping: backup/copy/restore log sequence, typically manual failover.
- Full + latest applicable differential + required log backups and STOPAT support point-in-time recovery when the log chain covers the desired time. RPO = tolerable data loss; RTO = tolerable downtime.
- AKS → Azure SQL: Workload Identity + Entra database user + granular SQL permissions + private endpoint/private DNS + disable public access. Azure resource RBAC is not equivalent to SQL data permissions.

## 8. Cleanup and cost control

AKS Free tier covers control plane only; nodes, registry, networking, disks and some Key Vault operations incur costs. Do not leave the cluster running. Use Azure Cost Management to inspect subscription-level usage (including AKS-managed resource group). Billing can lag.

```bash
# Before deletion: verify code pushed, correct subscription and resource inventory.
git status
az resource list -g "$RESOURCE_GROUP" -o table
az resource list -g "$NODE_RESOURCE_GROUP" -o table
# Delete only the disposable lab group after confirming ownership.
az group delete -n "$RESOURCE_GROUP" --yes --no-wait
# Repeat until both are false.
az group exists -n "$RESOURCE_GROUP"
az group exists -n "$NODE_RESOURCE_GROUP"

# Verify the app ID is the newly created lab identity before deleting.
az ad app list --display-name "$SP_NAME" --query "[].{name:displayName,clientId:appId}" -o table
az ad app delete --id "$CLIENT_ID"
az ad app list --display-name "$SP_NAME" -o table
az resource list -o table
az group list -o table
```

Disable GitHub workflow; revoke the temporary PAT; optionally clear cached Git credentials and remove local kubeconfig context. Preserve repository and source code. Key Vault is soft-deleted; do not purge unnecessarily. NetworkWatcherRG remained after the original lab; the regional watcher itself did not require removal (optional diagnostic features may cost). Confirm no active billable lab resources remain.

## 9. Interview-ready summary

“I containerized a Flask application with Docker and Gunicorn, pushed images to ACR, and deployed to AKS using declarative manifests. I implemented automated GitHub Actions deployment with OIDC federation and scoped Azure RBAC, using Git commit SHA image tags. I enabled AKS Workload Identity to retrieve a Key Vault secret without storing credentials. I tested scaling, pod replacement, load distribution, logging and resource monitoring, and cleaned up all lab infrastructure.”

Be explicit that this was a hands-on lab, not two years of production AKS experience. Focus on the transferable architecture, migration and troubleshooting skills demonstrated.

## Reference links

- [Azure CLI ACR commands](https://learn.microsoft.com/en-us/cli/azure/acr)
- [Azure CLI AKS commands](https://learn.microsoft.com/en-us/cli/azure/aks)
- [AKS Workload Identity deployment](https://learn.microsoft.com/en-us/azure/aks/workload-identity-deploy-cluster)
- [AKS Entra authorization and Azure RBAC](https://learn.microsoft.com/en-us/azure/aks/entra-id-authorization)
- [GitHub OIDC claims and immutable subjects](https://docs.github.com/en/actions/reference/security/oidc)
- [Key Vault soft delete and recovery](https://learn.microsoft.com/en-us/azure/key-vault/general/soft-delete-overview)
