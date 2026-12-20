terraform {
  required_version = ">= 1.8"
  required_providers {
    yandex = { source = "yandex-cloud/yandex", version = "~> 0.140" }
  }

}
variable "folder" { type = string }
variable "zone" { default = "ru-central1-a" }
variable "bucket" { type = string }
variable "admin_cidr" {
  type = string
  validation {
    condition     = can(cidrnetmask(var.admin_cidr)) && endswith(var.admin_cidr, "/32")
    error_message = "Use a trusted IPv4 /32."
  }
}

provider "yandex" {
  folder_id = var.folder
  zone      = var.zone
}
module "vpc" {
  source = "./vpc"
  folder = var.folder
  zone   = var.zone
  admin  = var.admin_cidr
}
module "storage" {
  source = "../modules/storage"
  folder = var.folder
  bucket = var.bucket
}
variable "enable_master_logs" {
  type    = bool
  default = false
}
module "monitoring" {
  count  = var.enable_master_logs ? 1 : 0
  source = "../modules/monitoring"
  folder = var.folder
}
module "kubernetes" {
  source             = "../modules/kubernetes"
  folder             = var.folder
  network            = module.vpc.network
  subnet             = module.vpc.subnet
  sg                 = module.vpc.sg
  zone               = var.zone
  gpu                = false
  demo_cpu           = true
  logs               = var.enable_master_logs ? module.monitoring[0].logs : null
  enable_master_logs = var.enable_master_logs
}
output "cluster_id" { value = module.kubernetes.id }
resource "yandex_container_registry" "demo" {
  name = "scoring-demo"
}
output "registry_id" { value = yandex_container_registry.demo.id }
