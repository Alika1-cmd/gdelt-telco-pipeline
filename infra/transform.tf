resource "aws_iam_role" "transform" {
  name               = "${var.project}-transform"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "transform_logs" {
  role       = aws_iam_role.transform.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "transform_s3" {
  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.data.arn}/raw/*"]
  }
  statement {
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.data.arn}/curated/*"]
  }
  statement {
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.data.arn]
  }
}

resource "aws_iam_role_policy" "transform_s3" {
  name   = "s3-raw-and-curated"
  role   = aws_iam_role.transform.id
  policy = data.aws_iam_policy_document.transform_s3.json
}

resource "aws_cloudwatch_log_group" "transform" {
  name              = "/aws/lambda/${var.project}-transform"
  retention_in_days = 30
}

resource "aws_lambda_function" "transform" {
  function_name    = "${var.project}-transform"
  role             = aws_iam_role.transform.arn
  runtime          = "python3.14"
  handler          = "gkg.handler_transform.handler"
  filename         = data.archive_file.code.output_path
  source_code_hash = data.archive_file.code.output_base64sha256
  layers           = [var.pandas_layer_arn]
  timeout          = 300
  memory_size      = 512

  environment {
    variables = {
      BUCKET = aws_s3_bucket.data.bucket
      FEEDS  = var.feeds
    }
  }

  depends_on = [
    aws_cloudwatch_log_group.transform,
    aws_iam_role_policy_attachment.transform_logs,
  ]
}

data "aws_iam_policy_document" "scheduler_invoke_transform" {
  statement {
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.transform.arn]
  }
}

resource "aws_iam_role_policy" "scheduler_invoke_transform" {
  name   = "invoke-transform"
  role   = aws_iam_role.scheduler.id
  policy = data.aws_iam_policy_document.scheduler_invoke_transform.json
}

resource "aws_scheduler_schedule" "transform" {
  name                         = "${var.project}-transform"
  schedule_expression          = var.transform_schedule
  schedule_expression_timezone = "UTC"
  state                        = var.schedule_enabled ? "ENABLED" : "DISABLED"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.transform.arn
    role_arn = aws_iam_role.scheduler.arn
    input    = jsonencode({})
  }
}

output "transform_function_name" {
  value = aws_lambda_function.transform.function_name
}
