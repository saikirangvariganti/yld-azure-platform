###############################################################################
# Dev Environment — AKS Multi-Cluster with Flagger
###############################################################################

terraform {
  required_version = ">= 1.5"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 3.80"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.12"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.24"
    }
  }

  backend "azurerm" {
    resource_group_name  = "yld-platform-tfstate"
    storage_account_name = "yldtfstate"
    container_name       = "tfstate"
    key                  = "dev.terraform.tfstate"
  }
}

provider "azurerm" {
  features {}
}

locals {
  environment = "dev"
  location    = "uksouth"
  tags = {
    environment = local.environment
    project     = "yld-platform"
    managed_by  = "terraform"
  }
}

# --- Resource Group ---
resource "azurerm_resource_group" "platform" {
  name     = "yld-platform-${local.environment}"
  location = local.location
  tags     = local.tags
}

# --- Primary VNet ---
module "vnet_primary" {
  source              = "../../modules/vnet"
  vnet_name           = "yld-vnet-primary-${local.environment}"
  resource_group_name = azurerm_resource_group.platform.name
  location            = local.location
  address_space       = ["10.1.0.0/16"]
  aks_subnet_prefix   = "10.1.0.0/20"
  tags                = local.tags
}

# --- Staging VNet ---
module "vnet_staging" {
  source              = "../../modules/vnet"
  vnet_name           = "yld-vnet-staging-${local.environment}"
  resource_group_name = azurerm_resource_group.platform.name
  location            = local.location
  address_space       = ["10.2.0.0/16"]
  aks_subnet_prefix   = "10.2.0.0/20"
  peer_vnet_id        = module.vnet_primary.vnet_id
  tags                = local.tags
}

# --- Primary AKS Cluster ---
module "aks_primary" {
  source              = "../../modules/aks"
  cluster_name        = "yld-aks-primary-${local.environment}"
  resource_group_name = azurerm_resource_group.platform.name
  location            = local.location
  vnet_subnet_id      = module.vnet_primary.aks_subnet_id
  node_count          = 3
  enable_stateful_pool = true
  tags                = local.tags
}

# --- Staging AKS Cluster ---
module "aks_staging" {
  source              = "../../modules/aks"
  cluster_name        = "yld-aks-staging-${local.environment}"
  resource_group_name = azurerm_resource_group.platform.name
  location            = local.location
  vnet_subnet_id      = module.vnet_staging.aks_subnet_id
  node_count          = 2
  node_vm_size        = "Standard_D2s_v3"
  enable_stateful_pool = false
  tags                = local.tags
}

# --- Flagger on Primary Cluster ---
provider "helm" {
  kubernetes {
    host                   = module.aks_primary.cluster_fqdn
    client_certificate     = base64decode(module.aks_primary.kube_config)
    cluster_ca_certificate = base64decode(module.aks_primary.kube_config)
  }
}

provider "kubernetes" {
  host                   = module.aks_primary.cluster_fqdn
  cluster_ca_certificate = base64decode(module.aks_primary.kube_config)
}

module "flagger" {
  source         = "../../modules/flagger"
  namespace      = "flagger-system"
  mesh_provider  = "kubernetes"
  prometheus_url = "http://prometheus-server.monitoring:9090"
}

# --- Outputs ---
output "primary_cluster_name" {
  value = module.aks_primary.cluster_name
}

output "staging_cluster_name" {
  value = module.aks_staging.cluster_name
}

output "primary_cluster_id" {
  value = module.aks_primary.cluster_id
}
