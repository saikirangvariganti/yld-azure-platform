# YLD Azure Platform

Azure AKS multi-cluster platform with Terraform IaC, advanced deployment strategies (Blue/Green, Canary with Flagger), Python SLO monitoring, and CI/CD pipeline.

## Architecture

```
Azure Cloud
├── AKS Cluster (Primary)
│   ├── Flagger (Canary Controller)
│   ├── App Deployments (Blue/Green + Canary)
│   └── Prometheus + Grafana (Observability)
├── AKS Cluster (Staging)
│   └── Pre-production validation
├── VNet Peering (Cross-cluster networking)
└── Key Vault (Secrets Management)
```

## Components

### Terraform Modules
- **aks/**: Azure Kubernetes Service cluster with multi-cluster support, stateful workloads
- **vnet/**: Virtual network with peering for cross-cluster communication
- **flagger/**: Flagger deployment for progressive delivery (Canary + Blue/Green)

### Kubernetes Manifests
- **deployments/**: Base application deployment with health checks
- **canary/**: Flagger Canary resource with traffic-weighted progressive rollout
- **blue-green/**: Blue/Green deployment strategy with service switching

### Python SLO Monitoring
- **slo_monitor/**: Prometheus-integrated SLO monitoring with Error Budget burn-rate alerts
- **tests/**: Unit tests for SLO calculations and alerting logic

### CI/CD Pipeline
- GitHub Actions workflow with Terraform plan validation, infrastructure testing, and GitOps sync

## Quick Start

```bash
# Provision infrastructure
cd terraform/environments/dev
terraform init && terraform plan && terraform apply

# Deploy application with Canary strategy
kubectl apply -f kubernetes/canary/

# Run SLO monitoring
cd python
pip install -r requirements.txt
python -m slo_monitor.monitor --prometheus-url http://localhost:9090

# Run tests
pytest python/tests/ -v
```

## Tech Stack

| Component | Technology |
|-----------|-----------|
| Cloud | Azure (AKS, VNet, Key Vault) |
| IaC | Terraform |
| Container Orchestration | Kubernetes (AKS) |
| Progressive Delivery | Flagger (Canary + Blue/Green) |
| Observability | Prometheus, Grafana |
| SLO Monitoring | Python + PromQL |
| CI/CD | GitHub Actions |
| GitOps | ArgoCD |
