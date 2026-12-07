data "archive_file" "code" {
  type        = "zip"
  source_dir  = "${path.module}/../src"
  output_path = "${path.module}/build/gkg.zip"
  excludes    = ["**/__pycache__/**", "**/*.pyc"]
}

resource "aws_cloudwatch_log_group" "ingest" {
  name              = "/aws/lambda/${var.project}-ingest-gkg"
  retention_in_days = 30
}

resource "aws_lambda_function" "ingest" {
  function_name    = "${var.project}-ingest-gkg"
  role             = aws_iam_role.ingest.arn
  runtime          = "python3.14"
  handler          = "gkg.handler.handler"
  filename         = data.archive_file.code.output_path
  source_code_hash = data.archive_file.code.output_base64sha256
  timeout          = 300
  # Dinaikkan dari 512 karena Runtime.OutOfMemory saat backfill (2026-12-07).
  memory_size = 1024

  environment {
    variables = {
      BUCKET         = aws_s3_bucket.data.bucket
      FEEDS          = var.feeds
      LOOKBACK_SLOTS = tostring(var.lookback_slots)
      LAG_MINUTES    = tostring(var.lag_minutes)
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.ingest,
    aws_iam_role_policy_attachment.ingest_logs,
  ]
}
