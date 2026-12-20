terraform {
  required_providers {
    yandex = { source = "yandex-cloud/yandex", version = "~> 0.140" }
  }
}
variable "folder" {}
resource "yandex_logging_group" "k8s" {
  folder_id        = var.folder
  name             = "credit-control-plane"
  retention_period = "168h"
}
output "logs" { value = yandex_logging_group.k8s.id }
