# M5: antrean SQS untuk backfill. Satu pesan berisi {"slots": [...]} untuk 24 slot.

variable "backfill_max_concurrency" {
  description = "Batas eksekusi ingest yang berjalan bersamaan dari antrean backfill. Batas akun ini 10 total."
  type        = number
  default     = 5
}

variable "backfill_enabled" {
  description = "Kalau false, Lambda ingest berhenti membaca antrean backfill."
  type        = bool
  default     = true
}

resource "aws_sqs_queue" "backfill_dlq" {
  name                      = "${var.project}-backfill-dlq"
  message_retention_seconds = 1209600
}

resource "aws_sqs_queue" "backfill" {
  name = "${var.project}-backfill"

  # Enam kali timeout fungsi, sesuai rekomendasi dokumentasi AWS Lambda untuk SQS.
  visibility_timeout_seconds = aws_lambda_function.ingest.timeout * 6
  message_retention_seconds  = 345600

  # Dokumentasi AWS menyarankan maxReceiveCount minimal 5.
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.backfill_dlq.arn
    maxReceiveCount     = 5
  })
}

# Izin membaca antrean. Kebijakan terkelola ini berlaku untuk semua antrean di akun.
resource "aws_iam_role_policy_attachment" "ingest_sqs" {
  role       = aws_iam_role.ingest.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaSQSQueueExecutionRole"
}

resource "aws_lambda_event_source_mapping" "backfill" {
  event_source_arn = aws_sqs_queue.backfill.arn
  function_name    = aws_lambda_function.ingest.arn
  batch_size       = 1
  enabled          = var.backfill_enabled

  scaling_config {
    maximum_concurrency = var.backfill_max_concurrency
  }

  depends_on = [aws_iam_role_policy_attachment.ingest_sqs]
}

output "backfill_queue_url" {
  value = aws_sqs_queue.backfill.url
}

output "backfill_dlq_url" {
  value = aws_sqs_queue.backfill_dlq.url
}
