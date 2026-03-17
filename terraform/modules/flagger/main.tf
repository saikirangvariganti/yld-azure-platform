###############################################################################
# Flagger Module — Progressive Delivery Controller for Canary + Blue/Green
###############################################################################

terraform {
  required_providers {
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.12"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.24"
    }
  }
}

variable "namespace" {
  description = "Namespace for Flagger"
  type        = string
  default     = "flagger-system"
}

variable "mesh_provider" {
  description = "Service mesh provider (kubernetes, istio, linkerd)"
  type        = string
  default     = "kubernetes"
}

variable "prometheus_url" {
  description = "Prometheus URL for Flagger metrics"
  type        = string
  default     = "http://prometheus-server.monitoring:9090"
}

# --- Namespace ---
resource "kubernetes_namespace" "flagger" {
  metadata {
    name = var.namespace
    labels = {
      "app.kubernetes.io/managed-by" = "terraform"
    }
  }
}

# --- Flagger Helm Release ---
resource "helm_release" "flagger" {
  name       = "flagger"
  namespace  = kubernetes_namespace.flagger.metadata[0].name
  repository = "https://flagger.app"
  chart      = "flagger"
  version    = "1.37.0"

  set {
    name  = "meshProvider"
    value = var.mesh_provider
  }

  set {
    name  = "metricsServer"
    value = var.prometheus_url
  }

  set {
    name  = "prometheus.install"
    value = "false"
  }
}

# --- Flagger Loadtester (for automated traffic testing) ---
resource "helm_release" "flagger_loadtester" {
  name       = "flagger-loadtester"
  namespace  = kubernetes_namespace.flagger.metadata[0].name
  repository = "https://flagger.app"
  chart      = "loadtester"
  version    = "0.30.0"

  depends_on = [helm_release.flagger]
}

output "flagger_namespace" {
  value = kubernetes_namespace.flagger.metadata[0].name
}
