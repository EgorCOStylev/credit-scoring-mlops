terraform {
  required_providers {
    yandex = { source = "yandex-cloud/yandex", version = "~> 0.140" }
  }
}
variable "zone" {}
variable "admin" {}
resource "yandex_vpc_network" "main" { name = "scoring" }
resource "yandex_vpc_subnet" "main" {
  network_id     = yandex_vpc_network.main.id
  zone           = var.zone
  v4_cidr_blocks = ["10.10.0.0/20"]
}
resource "yandex_vpc_security_group" "main" {
  network_id = yandex_vpc_network.main.id
  ingress {
    protocol          = "ANY"
    predefined_target = "self_security_group"
  }
  ingress {
    protocol       = "ANY"
    v4_cidr_blocks = ["10.112.0.0/16", "10.96.0.0/16", "10.10.0.0/20"]
  }
  ingress {
    protocol          = "TCP"
    predefined_target = "loadbalancer_healthchecks"
    from_port         = 0
    to_port           = 65535
  }
  dynamic "ingress" {
    for_each = [443, 6443]
    content {
      protocol       = "TCP"
      port           = ingress.value
      v4_cidr_blocks = [var.admin]
    }
  }
  egress {
    protocol       = "ANY"
    v4_cidr_blocks = ["0.0.0.0/0"]
  }
}
output "network" { value = yandex_vpc_network.main.id }
output "subnet" { value = yandex_vpc_subnet.main.id }
output "sg" { value = yandex_vpc_security_group.main.id }
