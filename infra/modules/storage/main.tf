terraform {
  required_providers {
    yandex = { source = "yandex-cloud/yandex", version = "~> 0.140" }
  }
}
variable "bucket" {}
variable "folder" { type = string }
resource "yandex_storage_bucket" "artifacts" {
  folder_id = var.folder
  bucket    = var.bucket
  versioning { enabled = true }
  anonymous_access_flags {
    read        = false
    list        = false
    config_read = false
  }
}
