terraform {
  required_version = ">= 1.8"
  required_providers {
    yandex = { source = "yandex-cloud/yandex", version = "~> 0.140" }
  }
  backend "s3" {
    endpoints                   = { s3 = "https://storage.yandexcloud.net" }
    key                         = "credit/terraform.tfstate"
    region                      = "ru-central1"
    skip_credentials_validation = true
    skip_region_validation      = true
    skip_requesting_account_id  = true
    skip_s3_checksum            = true
    skip_metadata_api_check     = true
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
variable "gpu" { default = false }
provider "yandex" {
  folder_id = var.folder
  zone      = var.zone
}
module "vpc" {
  source = "./modules/vpc"
  zone   = var.zone
  admin  = var.admin_cidr
}
module "storage" {
  source = "./modules/storage"
  folder = var.folder
  bucket = var.bucket
}
module "monitoring" {
  source = "./modules/monitoring"
  folder = var.folder
}
module "kubernetes" {
  source  = "./modules/kubernetes"
  folder  = var.folder
  network = module.vpc.network
  subnet  = module.vpc.subnet
  sg      = module.vpc.sg
  zone    = var.zone
  gpu     = var.gpu
  logs    = module.monitoring.logs
}
output "cluster_id" { value = module.kubernetes.id }
