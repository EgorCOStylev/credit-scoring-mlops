terraform {
  required_providers {
    yandex = { source = "yandex-cloud/yandex", version = "~> 0.140" }
  }
}
variable "folder" {}
variable "network" {}
variable "subnet" {}
variable "sg" {}
variable "zone" {}
variable "gpu" {}
variable "logs" {}
variable "enable_master_logs" {
  type    = bool
  default = true
}
variable "demo_cpu" {
  type    = bool
  default = false
}
resource "yandex_iam_service_account" "account" {
  for_each = toset(["master", "node"])
  name     = "scoring-${each.key}"
}
resource "yandex_resourcemanager_folder_iam_member" "cluster" {
  for_each = merge(
    { "k8s.clusters.agent" = "master", "vpc.publicAdmin" = "master", "container-registry.images.puller" = "node" },
    var.enable_master_logs ? { "logging.writer" = "master" } : {}
  )
  folder_id = var.folder
  role      = each.key
  member    = "serviceAccount:${yandex_iam_service_account.account[each.value].id}"
}
resource "yandex_kubernetes_cluster" "main" {
  name                    = "credit"
  network_id              = var.network
  service_account_id      = yandex_iam_service_account.account["master"].id
  node_service_account_id = yandex_iam_service_account.account["node"].id
  cluster_ipv4_ranges     = ["10.112.0.0/16"]
  service_ipv4_range      = "10.96.0.0/16"
  network_policy_provider = "CALICO"
  master {
    public_ip          = true
    security_group_ids = [var.sg]
    zonal {
      zone      = var.zone
      subnet_id = var.subnet
    }
    dynamic "master_logging" {
      for_each = var.enable_master_logs ? [1] : []
      content {
        enabled                = true
        log_group_id           = var.logs
        kube_apiserver_enabled = true
        events_enabled         = true
      }
    }
  }
  depends_on = [yandex_resourcemanager_folder_iam_member.cluster]
}
resource "yandex_kubernetes_node_group" "pool" {
  for_each    = var.gpu ? toset(["cpu", "gpu"]) : toset(["cpu"])
  cluster_id  = yandex_kubernetes_cluster.main.id
  name        = each.key
  node_labels = { pool = each.key }
  node_taints = each.key == "gpu" ? ["nvidia.com/gpu=present:NoSchedule"] : []
  instance_template {
    platform_id = each.key == "gpu" ? "gpu-standard-v1" : "standard-v3"
    resources {
      cores  = each.key == "gpu" ? 8 : (var.demo_cpu ? 2 : 4)
      memory = each.key == "gpu" ? 48 : 8
      gpus   = each.key == "gpu" ? 1 : 0
    }
    boot_disk {
      type = each.key == "cpu" && var.demo_cpu ? "network-hdd" : "network-ssd"
      size = each.key == "cpu" && var.demo_cpu ? 30 : 96
    }
    network_interface {
      nat                = true
      subnet_ids         = [var.subnet]
      security_group_ids = [var.sg]
    }
    container_runtime { type = "containerd" }
  }
  scale_policy {
    dynamic "fixed_scale" {
      for_each = each.key == "cpu" && var.demo_cpu ? [1] : []
      content { size = 1 }
    }
    dynamic "auto_scale" {
      for_each = each.key == "cpu" && var.demo_cpu ? [] : [1]
      content {
        min     = each.key == "gpu" ? 0 : 2
        initial = each.key == "gpu" ? 0 : 2
        max     = each.key == "gpu" ? 1 : 5
      }
    }
  }
  allocation_policy {
    location { zone = var.zone }
  }
}
output "id" { value = yandex_kubernetes_cluster.main.id }
