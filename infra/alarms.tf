# M5: notifikasi email lewat SNS dan alarm CloudWatch.

variable "alert_email" {
  description = "Alamat email penerima notifikasi alarm. Isi lewat infra/terraform.tfvars."
  type        = string
}

resource "aws_sns_topic" "alerts" {
  name = "${var.project}-alerts"
}

# Langganan email baru aktif setelah tautan konfirmasi di email diklik.
resource "aws_sns_topic_subscription" "alerts_email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

locals {
  monitored_functions = {
    ingest    = aws_lambda_function.ingest.function_name
    transform = aws_lambda_function.transform.function_name
  }
}

resource "aws_cloudwatch_metric_alarm" "lambda_errors" {
  for_each = local.monitored_functions

  alarm_name          = "${var.project}-${each.key}-errors"
  alarm_description   = "Lambda ${each.value} gagal minimal sekali dalam 5 menit."
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = each.value }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_metric_alarm" "backfill_dlq" {
  alarm_name          = "${var.project}-backfill-dlq-not-empty"
  alarm_description   = "Ada pesan backfill yang gagal berulang kali dan masuk DLQ."
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = aws_sqs_queue.backfill_dlq.name }
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
}

output "alerts_topic_arn" {
  value = aws_sns_topic.alerts.arn
}
