#!/usr/bin/env python3
"""OpsPilot Week 2 — create the five spec alarms (spec section 3).

Alarms: CPU, disk, memory, error rate, p95 latency. The error-rate
and p95-latency alarms need CloudWatch Logs metric filters over the
Docker log stream first (the JSON logs carry `level` and
`latency_ms`), so this script creates those filters, then the alarms.

Prerequisites (on the EC2 host, not this machine):
  - AWS credentials with cloudwatch:PutMetricAlarm and
    logs:PutMetricFilter (an instance role is the normal way)
  - AWS_REGION set, e.g. ap-south-1
  - the CloudWatch agent running with cloudwatch-agent-config.json,
    and Docker logs flowing to /aws/ec2/opspilot (see README)
  - boto3 installed: pip install boto3

Usage:
  python3 monitoring/create_alarms.py --dry-run   # print what would be created
  python3 monitoring/create_alarms.py --region ap-south-1 --instance-id i-0123456789abcdef0
  python3 monitoring/create_alarms.py --sns-arn arn:aws:sns:...  # alarm notifications

The script logs every alarm it creates with its creation time. The
fault scripts log injection times to faults/runs/<F>.log; injection
time vs alarm time is the Week 5 "time to detect".
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

LOG_GROUP = "/aws/ec2/opspilot"
NAMESPACE = "OpsPilot"

# Metric filters over the JSON Docker logs. The log lines are JSON
# objects with `level` and `latency_ms` fields (spec section 1).
METRIC_FILTERS = [
    {
        "filter_name": "opspilot-error-count",
        "filter_pattern": '{ $.level = "ERROR" }',
        "metric_name": "ErrorCount",
        "metric_namespace": NAMESPACE,
        "metric_value": "1",
        "default_value": 0,
    },
    {
        "filter_name": "opspilot-request-count",
        "filter_pattern": '{ $.event = "*_request_completed" }',
        "metric_name": "RequestCount",
        "metric_namespace": NAMESPACE,
        "metric_value": "1",
        "default_value": 0,
    },
]

# latency_ms is a value, not a count: the p95 alarm reads it through
# a metric filter whose metric value is the field itself. CloudWatch
# metric filters support that via "metricValue": "$.latency_ms".
LATENCY_FILTER = {
    "filter_name": "opspilot-latency-ms",
    "filter_pattern": '{ $.latency_ms = * }',
    "metric_name": "LatencyMs",
    "metric_namespace": NAMESPACE,
    "metric_value": "$.latency_ms",
}


def build_alarms(region: str, sns_arn: str | None,
                 instance_id: str | None) -> list[dict]:
    actions = [sns_arn] if sns_arn else []
    base = {"ActionsEnabled": True, "AlarmActions": actions,
            "OKActions": actions, "TreatMissingData": "notBreaching"}
    # The EC2/agent metrics are per-instance: pass --instance-id on the
    # host so the CPU/disk/memory alarms watch this instance only.
    dims = ([{"Name": "InstanceId", "Value": instance_id}]
            if instance_id else [])
    return [
        {**base, "AlarmName": "opspilot-cpu-high",
         "AlarmDescription": "EC2 CPU > 80% for 2x 60s (fault F2)",
         "Namespace": "AWS/EC2", "MetricName": "CPUUtilization",
         "Dimensions": dims,
         "Statistic": "Average", "Period": 60, "EvaluationPeriods": 2,
         "Threshold": 80.0, "ComparisonOperator": "GreaterThanThreshold"},
        {**base, "AlarmName": "opspilot-disk-low",
         "AlarmDescription": "Root disk used > 85% (fault F1)",
         "Namespace": NAMESPACE, "MetricName": "disk_used_percent",
         "Dimensions": dims,
         "Statistic": "Average", "Period": 60, "EvaluationPeriods": 1,
         "Threshold": 85.0, "ComparisonOperator": "GreaterThanThreshold"},
        {**base, "AlarmName": "opspilot-memory-high",
         "AlarmDescription": "Memory used > 85% for 2x 60s (fault F3)",
         "Namespace": NAMESPACE, "MetricName": "mem_used_percent",
         "Dimensions": dims,
         "Statistic": "Average", "Period": 60, "EvaluationPeriods": 2,
         "Threshold": 85.0, "ComparisonOperator": "GreaterThanThreshold"},
        {**base, "AlarmName": "opspilot-error-rate-high",
         "AlarmDescription": "ERROR log lines > 10/min (faults F1, F4, F5, F7)",
         "Namespace": NAMESPACE, "MetricName": "ErrorCount",
         "Statistic": "Sum", "Period": 60, "EvaluationPeriods": 1,
         "Threshold": 10.0, "ComparisonOperator": "GreaterThanThreshold"},
        {**base, "AlarmName": "opspilot-p95-latency-high",
         "AlarmDescription": "p95 request latency > 2000 ms for 2x 60s (faults F2, F8)",
         "Namespace": NAMESPACE, "MetricName": "LatencyMs",
         "ExtendedStatistic": "p95", "Period": 60, "EvaluationPeriods": 2,
         "Threshold": 2000.0, "ComparisonOperator": "GreaterThanThreshold"},
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--sns-arn", default=None)
    parser.add_argument("--instance-id", default=None,
                        help="EC2 instance id, e.g. i-0123456789abcdef0")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", ""))
    args = parser.parse_args()

    alarms = build_alarms(args.region, args.sns_arn, args.instance_id)
    plan = {"log_group": LOG_GROUP,
            "metric_filters": [f["filter_name"] for f in METRIC_FILTERS]
            + [LATENCY_FILTER["filter_name"]],
            "alarms": [a["AlarmName"] for a in alarms]}

    if args.dry_run:
        print(json.dumps(plan, indent=2))
        print("dry-run: nothing created (needs AWS credentials + region to run for real)")
        return 0

    if not args.region:
        print("AWS_REGION is not set — pass --region or set AWS_REGION",
              file=sys.stderr)
        return 2
    if not args.instance_id:
        print("pass --instance-id (this EC2 instance) so the CPU/disk/memory "
              "alarms watch this host, not an aggregate", file=sys.stderr)
        return 2
    try:
        import boto3
    except ImportError:
        print("boto3 is not installed — pip install boto3", file=sys.stderr)
        return 2

    logs = boto3.client("logs", region_name=args.region)
    cw = boto3.client("cloudwatch", region_name=args.region)
    for f in METRIC_FILTERS + [LATENCY_FILTER]:
        logs.put_metric_filter(
            logGroupName=LOG_GROUP, filterName=f["filter_name"],
            filterPattern=f["filter_pattern"],
            metricTransformations=[{
                "metricName": f["metric_name"],
                "metricNamespace": f["metric_namespace"],
                "metricValue": f["metric_value"],
                "defaultValue": f.get("default_value", 0)}])
        print(f"metric filter up: {f['filter_name']}")
    for alarm in alarms:
        payload = dict(alarm)
        # Statistic vs ExtendedStatistic are mutually exclusive in the API.
        if "ExtendedStatistic" in payload:
            payload.pop("Statistic", None)
        cw.put_metric_alarm(**payload)
        print(f"alarm up: {alarm['AlarmName']} at "
              f"{datetime.now(timezone.utc).isoformat()}")
    print("done — 3 metric filters, 5 alarms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
