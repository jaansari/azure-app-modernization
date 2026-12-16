# Modernizing a Python Flask Application on Azure

## 1. Overview and architecture

This guide describes how to containerize an existing Python Flask application and deploy it to Azure Kubernetes Service (AKS). The implementation uses Docker and Gunicorn, Azure Container Registry (ACR), GitHub Actions for automated delivery, and Microsoft Entra Workload ID for passwordless access to Azure Key Vault.

The reference architecture separates application packaging, deployment automation, runtime identity and network access. It provides a repeatable starting point for modernizing a Flask application on Azure.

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

### Solution capabilities

- Containerized Flask application with a health endpoint and environment-based configuration.
- Versioned container images, automated Kubernetes rolling deployments and namespace-scoped CI/CD permissions.
- Load balancing, replica management, self-healing and workload monitoring.
- Passwordless retrieval of a sample Key Vault secret without exposing its value.

This reference deployment uses a single AKS worker node and a public HTTP endpoint to keep infrastructure requirements small. It is not a production-ready architecture; production considerations are described in Section 6.

## 2. Azure services and design choices

| Service | Role in the architecture |
|---|---|
| Resource Group | Organizes resources for lifecycle management and cleanup |
| Azure Virtual Machine Scale Sets | Provides AKS worker infrastructure |
| Virtual Network and Network Security Group | Network connectivity and traffic filtering |
| Azure Load Balancer | Exposes the application through a Kubernetes LoadBalancer service |
| Azure Container Registry (ACR) | Stores and distributes versioned container images |
| Azure Kubernetes Service (AKS) | Manages Kubernetes control plane and worker pools |
| Microsoft Entra ID and Azure RBAC | Authenticates identities and authorizes resource access |
| Workload Identity Federation and Managed Identity | Enables passwordless access to Azure services |
| Azure Key Vault | Stores application secrets |
| Kubernetes Metrics Server | Supplies recent CPU and memory metrics for workload inspection |

## 3. Application and configuration files — What, Why, How

Use the repository files alongside this guide. Each file has a distinct responsibility in the deployment architecture.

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
- Pod template label `azure.workload.identity/use: "true"`; `serviceAccountName: sa-app-modernization`. These settings enable workload identity for the application pods.
- `WorkloadIdentityCredential()` reads injected client/tenant IDs and projected token; `SecretClient.get_secret("app-config-secret")` reads Key Vault. The public test returns only success status, not value.
- The manifest contains an initial image tag. The workflow substitutes the freshly pushed Git SHA using `kubectl set image -f k8s/deployment.yaml ... --local -o yaml | kubectl apply -f -`. This avoids redeploying stale images.

## 4. Provision and deploy the application

Run the following commands in a Bash or Zsh terminal, checking each stage before proceeding. An active Azure subscription, sufficient permissions to create resources and assign roles, and a GitHub repository with write access are required. Azure CLI flags, SKU availability and costs may change. The provisioning sequence consolidates the reference implementation; validate it against the target environment before deployment.

### 4.1 Prerequisites and local verification

Install Python 3.12, Azure CLI, Docker, kubectl, kubelogin, Git and optionally GitHub CLI. Start the Docker engine. Fork the repository into a GitHub account with write access, or use an existing authorized copy.

```bash
az login
az account show --query "{name:name,state:state}" -o table
docker run --rm hello-world
kubectl version --client
kubelogin --version

# Clone the fork (replace OWNER with your GitHub username/organization).
git clone https://github.com/OWNER/azure-app-modernization.git
cd azure-app-modernization
# If already cloned, use the existing folder and confirm its remote and branch.
git status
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

Expect the application version, environment container, and a healthy status. The Key Vault endpoint requires Azure Workload Identity in AKS, so do not expect it to work locally. For Git HTTPS authentication use `gh auth login` / `gh auth setup-git` or a narrowly scoped, temporary PAT (repository Contents and Workflows write permissions).

### 4.2 Set variables and enable providers

Choose a dedicated resource group and globally unique registry/vault names. If a previously deleted vault is still in the soft-delete retention period, use a fresh name (24 characters maximum), or recover the vault and recreate role assignments. Do not purge a vault merely to reuse its name.

```bash
export RESOURCE_GROUP=rg-app-modernization
export LOCATION=eastus
export ACR_NAME=acrappmodernization12345  # Replace with globally unique name
export AKS_NAME=aks-app-modernization
export KEY_VAULT_NAME=kv-app-modern-12345  # Replace with globally unique name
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

The example uses Standard_D4as_v4 (4 vCPUs, 16 GiB) for one system node. Confirm regional quota, SKU availability and current charges before provisioning. Choose a supported x86-64 system node SKU if necessary.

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

This configuration enables Entra authentication, Azure RBAC and workload identity during cluster creation. ACR uses legacy RBAC mode (AcrPush/AcrPull). AKS's kubelet identity receives image pull rights through attach-acr. The local user Reader is for observation; it does not allow node listing or deployment writes. IAM propagation can take minutes.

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

Update `k8s/service-account.yaml` with the managed identity client ID and `k8s/deployment.yaml` with the vault name and registry hostname. Never embed secrets. The federated credential must be recreated for the new cluster issuer and new identity.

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

Replace the subject placeholders in the JSON **before** creating the credential. Use the exact OIDC subject for the authorized repository and main branch: repositories using immutable subjects include owner and repository IDs, while older configurations may use `repo:OWNER/REPOSITORY:ref:refs/heads/main`. Consult GitHub's OIDC reference below; a mismatched subject causes authentication failure.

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
  "subject": "repo:OWNER@OWNER_ID/REPOSITORY@REPOSITORY_ID:ref:refs/heads/main",
  "audiences": ["api://AzureADTokenExchange"]
}
JSON
az ad app federated-credential create --id "$CLIENT_ID" \
  --parameters /tmp/github-federated-credential.json
az ad app federated-credential list --id "$CLIENT_ID" -o table
```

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

These are identifiers/configuration, not passwords. No Azure client secret is required. Enable the **Azure Application CI-CD** workflow in GitHub Actions only after resources, roles, federation and variables are configured.

### 4.6 Trigger pipeline and verify

After checking the updated manifests:
```bash
git diff
git add k8s/service-account.yaml k8s/deployment.yaml
git commit -m "Configure Azure deployment resources"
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

Expected: the deployed application version, environment azure-aks, healthy, and `"secret_retrieved":true`. ACR tags are Git SHAs. The workflow automates image build, tag, push and deployment; the equivalent manual operations use `az acr login`, `docker tag`, `docker push` and `kubectl apply -f`.

## 5. Operations and troubleshooting

```bash
kubectl get pods -o wide
kubectl describe deployment app-modernization
kubectl logs -l app=app-modernization --prefix=true --tail=30
kubectl top pods
kubectl get events --sort-by='.lastTimestamp'
kubectl auth can-i list pods -n default
```

To validate workload behavior: loop over curl requests and compare hostname; delete one application pod and observe ReplicaSet replacement; scale deployment to 4 and back to 2 using `kubectl scale deployment app-modernization --replicas=4` / `--replicas=2`. These mutations require Writer or equivalent permissions (Reader cannot perform them). They demonstrate pod scaling, not HPA or node-level high availability. To perform these operations, temporarily grant the local user AKS RBAC Writer at the default namespace, wait for propagation, then remove the assignment when finished. For rollout rollback, first check `kubectl rollout history deployment/app-modernization`; a Writer can use `kubectl rollout undo deployment/app-modernization` if the previous image remains in ACR. Keep Git desired state aligned.

| Symptom or error | Diagnosis and resolution |
|---|---|
| MissingSubscriptionRegistration | Register the provider, then wait for registration. |
| No D2s_v3 results | Check SKU restrictions and regional vCPU quota; select a supported system-node size. |
| Git HTTPS password rejected | Use PAT or GitHub CLI rather than account password. |
| AADSTS700213 | GitHub OIDC subject does not match Entra; configure the exact subject claim. |
| kubelogin latest failed | azure/use-kubelogin@v1 needs env GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }} when resolving latest. This is the automatically supplied job token, not the PAT. |
| Forbidden after enabling Entra RBAC | Authentication succeeded; role is missing or propagating. Reader allows workload reads but not node enumeration. No broad admin escalation. |
| curl: No host part | APP_IP missing in new terminal; re-export variables and obtain IP from Service. |

Common additional checks: ImagePullBackOff → image/tag and kubelet ACR permission; CrashLoopBackOff → container logs (including --previous), describe pod, configuration; FailedScheduling → resource requests and node capacity; Unhealthy → probe settings and endpoint; Key Vault 403 → runtime identity, vault RBAC and propagation; OIDC errors → exact issuer/subject/audience and token injection.

## 6. Identity, security and production considerations

| Identity | Permissions | Purpose |
|---|---|---|
| GitHub deployment service principal | AcrPush; AKS Cluster User; namespace RBAC Writer | Build/push/deploy through GitHub OIDC |
| AKS kubelet managed identity | AcrPull (registry scope) | Pull container image |
| Application user-assigned managed identity | Key Vault Secrets User | Read secret through AKS OIDC |
| Local Azure user | Key Vault Secrets Officer; AKS RBAC Reader | Secret administration and workload monitoring |

Authentication establishes identity; Azure RBAC grants operations. Cluster User role retrieves kubeconfig; AKS data-plane roles determine Kubernetes resource access. The Kubernetes service-account token is exchanged for a short-lived Entra access token. For production deployments, use dedicated namespaces, narrower permissions, private networking, TLS, monitoring/alerts, non-root containers, pinned dependencies/actions, image scanning, tests, controlled release approvals and multi-node/zone resilience. Remove or restrict the public /keyvault test route. For centralized monitoring, consider Azure Monitor and Log Analytics. For applications requiring persistent relational data, choose a compatible managed Azure database with private connectivity and least-privilege authentication; database provisioning is outside the scope of this guide.

## 7. Cleanup and cost control

AKS Free tier covers control plane only; nodes, registry, networking, disks and some Key Vault operations incur costs. Do not leave the cluster running. Use Azure Cost Management to inspect subscription-level usage (including AKS-managed resource group). Billing can lag. Disable the GitHub workflow before deleting infrastructure to avoid failed deployments.

```bash
# Before deletion: verify code pushed, correct subscription and resource inventory.
git status
az resource list -g "$RESOURCE_GROUP" -o table
az resource list -g "$NODE_RESOURCE_GROUP" -o table
# Delete only the dedicated project resource group after confirming ownership.
az group delete -n "$RESOURCE_GROUP" --yes --no-wait
# Repeat until both are false.
az group exists -n "$RESOURCE_GROUP"
az group exists -n "$NODE_RESOURCE_GROUP"

# Verify the app ID is the project-specific deployment identity before deleting.
az ad app list --display-name "$SP_NAME" --query "[].{name:displayName,clientId:appId}" -o table
az ad app delete --id "$CLIENT_ID"
az ad app list --display-name "$SP_NAME" -o table
az resource list -o table
az group list -o table
```

Revoke any temporary PAT used specifically for this deployment. Preserve the repository and source code. Key Vault is soft-deleted; do not purge unnecessarily. Azure may retain a regional Network Watcher; optional diagnostic features may incur charges. Confirm no active billable project resources remain.

## Reference links

- [Azure CLI ACR commands](https://learn.microsoft.com/en-us/cli/azure/acr)
- [Azure CLI AKS commands](https://learn.microsoft.com/en-us/cli/azure/aks)
- [AKS Workload Identity deployment](https://learn.microsoft.com/en-us/azure/aks/workload-identity-deploy-cluster)
- [AKS Entra authorization and Azure RBAC](https://learn.microsoft.com/en-us/azure/aks/entra-id-authorization)
- [GitHub OIDC claims and immutable subjects](https://docs.github.com/en/actions/reference/security/oidc)
- [Key Vault soft delete and recovery](https://learn.microsoft.com/en-us/azure/key-vault/general/soft-delete-overview)
