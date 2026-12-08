# Telco News Pipeline on AWS

A pipeline that reads GDELT news files every hour, keeps only the articles about the Telkom group (Telkom, Telkomsel, IndiHome), and stores them as daily Parquet tables. It is a self-initiated project, built on AWS and deployed with Terraform.

*Ringkasan:* Pipeline ini membaca file berita GDELT setiap jam, menyimpan hanya artikel tentang grup Telkom (Telkom, Telkomsel, IndiHome), lalu mengubahnya menjadi tabel Parquet harian di AWS. Proyek mandiri untuk belajar data engineering.

## Why I built it

GDELT publishes a new batch of news metadata every 15 minutes, in two feeds (English and machine-translated). That is 96 files per feed per day, and almost none of it is about an Indonesian telecom company. On 2026-12-04, 526 of 229,130 article URLs had an `.id` domain (0.23%). That figure is a lower bound, because many Indonesian outlets use `.com`.

So the problem is small and specific: collect the few relevant articles without gaps, and find out quickly when something breaks.

## How it works

```mermaid
flowchart LR
  G[GDELT GKG files<br/>every 15 min] --> I[Lambda ingest]
  E1[EventBridge<br/>hourly] --> I
  Q[SQS backfill queue<br/>+ DLQ] --> I
  I --> R[(S3 raw JSONL)]
  E2[EventBridge<br/>daily 04:00 UTC] --> T[Lambda transform]
  R --> T
  T --> P[(S3 Parquet)]
  I -.errors.-> C[CloudWatch alarms]
  T -.errors.-> C
  Q -.DLQ not empty.-> C
  C --> S[SNS email]
```

- **Ingest.** A Lambda function runs every hour at minute 33 (UTC). It reads the newest 15-minute files of both feeds, keeps the matching rows, and writes JSONL to S3. A slot that is already marked `ok` under the current filter version is skipped, so running it twice is harmless.
- **Transform.** Once a day at 04:00 UTC, a second Lambda builds the previous day's Parquet file, drops duplicates, and records coverage per feed (`ok`, `missing`, `error`, `absent`).
- **Backfill.** A script puts blocks of time slots on an SQS queue, and the ingest Lambda consumes them with at most 5 running at once. A message that fails 5 times goes to a dead-letter queue.
- **Alerts.** CloudWatch alarms on ingest errors, transform errors, and a non-empty dead-letter queue send an email through SNS.

## What the data looks like

As of 2026-12-08, over 29 days (2026-11-08 to 2026-12-06):

- 248 articles about the Telkom group.
- About 11 per weekday (225 in 20 days) and about 3 per weekend day (23 in 9 days).
- All 5,568 raw files processed (29 days × 96 slots × 2 feeds), none missing.

The volume is small, which matches the finding above. The pipeline's job is to make sure nothing in that small set is lost.

## What broke, and how I found out

During the 30-day backfill, an email from the `gdelt-telco-ingest-errors` alarm arrived. The Lambda logs showed `Runtime.OutOfMemory` at the 512 MB limit, five times in total.

I measured memory locally and found the cause. The old reader held three full copies of every file in memory: the raw bytes, the decoded string, and the list of lines. A single emoji in a file makes Python store the whole decoded string at 4 bytes per character. On the worst local file, peak memory was 259 MB with the old reader.

I fixed it in two steps. First I raised the Lambda memory to 1024 MB so the retried messages could finish. Then I replaced the reader with one that streams the file line by line, which peaked at 0.2 MB on the same file. The failed messages went back to the queue and succeeded on retry. The backfill ended with 118 of 118 messages processed and an empty dead-letter queue. One hourly run after the fix peaked at 127 MB.

The fix also changed how lines are split. The old code used `splitlines()`, which also splits on `\r` and U+2028, so a stray character inside a title could silently break a row in two. The code now splits on `\n` only, and a test covers it.

## Design choices

- **Safe to rerun.** Each slot stores a status and a filter version. Changing the filter means raising the version, and only then are old slots reprocessed.
- **Coverage is recorded, not assumed.** The daily transform says how many files it read per feed, so a quiet day can be told apart from a day with missing data.
- **Logic is separate from AWS.** The fetcher and the storage are passed in, so the tests run without any AWS account.
- **Everything is in Terraform.** Functions, schedules, queues, alarms, and IAM are all declared in `infra/`.

## Repository layout

```
src/gkg/      parser, ingest, transform
scripts/      local runners, backfill enqueue, filter comparison
infra/        Terraform (Lambda, schedules, SQS, alarms)
tests/        78 tests, no AWS needed
```

## Run it

```bash
pip install -r requirements.txt
python -m pytest -q

cp infra/terraform.tfvars.example infra/terraform.tfvars   # set alert_email
terraform -chdir=infra init
terraform -chdir=infra plan
terraform -chdir=infra apply
```

It deploys to `ap-southeast-2`. To replay a period, run the script without `--send` to see the plan, then add `--send`:

```bash
python scripts/enqueue_backfill.py --start 2026-11-08 --end 2026-12-07 --queue-url <queue-url>
```

## Limits

- The volume is tiny and GDELT covers Indonesian news thinly, so this is not a media monitoring tool.
- Matching is by company name, so it can miss articles that refer to the company in other ways, and can pick up unrelated companies with the same name.
- Terraform state is local, there is one environment, and there is no CI yet.
- Not built yet: a query layer with Athena and a Power BI dashboard.
