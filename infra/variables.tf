variable "region" {
  type    = string
  default = "ap-southeast-2"
}

variable "project" {
  type    = string
  default = "gdelt-telco"
}

variable "feeds" {
  type    = string
  default = "eng,translation"
}

variable "lookback_slots" {
  type    = number
  default = 12
}

variable "lag_minutes" {
  type    = number
  default = 30
}

variable "ingest_schedule" {
  type    = string
  default = "rate(1 hour)"
}

variable "schedule_enabled" {
  type    = bool
  default = true
}

variable "force_destroy_bucket" {
  description = "Kalau true, terraform destroy ikut menghapus semua objek di bucket."
  type        = bool
  default     = true
}
