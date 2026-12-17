#!/usr/bin/env python3
"""Pull live CloudWatch latency, Step Functions counts, Cedar audit stats & estimated INR/flight cost.

Owner: Person 2 (AWS CDK, Step Functions & Observability)
Use on Sunday morning to populate README.md and the 2:50 demo video with measured AWS numbers.

Usage:
    AWS_PROFILE=personal uv run --with boto3 --with "botocore[crt]" python scripts/measure_metrics.py
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import boto3

REGION = os.environ.get("AWS_REGION", "ap-southeast-2")
PROFILE = os.environ.get("AWS_PROFILE", "personal")
STACK_NAME = os.environ.get("STACK_NAME", "ClearTailStack")
USD_TO_INR = 86.0


def main() -> None:
    sess = boto3.Session(profile_name=PROFILE, region_name=REGION)
    cfn = sess.client("cloudformation")
    cw = sess.client("cloudwatch")
    sfn = sess.client("stepfunctions")
    ddb = sess.client("dynamodb")

    outputs = {
        o["OutputKey"]: o["OutputValue"]
        for o in cfn.describe_stacks(StackName=STACK_NAME)["Stacks"][0]["Outputs"]
    }
    table_name = outputs["TableName"]
    sm_arn = outputs["GateHoldStateMachineArn"]

    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=24)

    def sum_metric(ns: str, name: str, dims: list[dict]) -> float:
        res = cw.get_metric_statistics(
            Namespace=ns,
            MetricName=name,
            Dimensions=dims,
            StartTime=start,
            EndTime=end,
            Period=86400,
            Statistics=["Sum"],
        )
        return sum(dp["Sum"] for dp in res.get("Datapoints", []))

    execs = sfn.list_executions(stateMachineArn=sm_arn, maxResults=100).get("executions", [])
    by_status: dict[str, int] = {}
    for e in execs:
        by_status[e["status"]] = by_status.get(e["status"], 0) + 1

    # Count Cedar ALLOW/DENY audit rows directly from DynamoDB GSI1
    audit_resp = ddb.query(
        TableName=table_name,
        IndexName="GSI1",
        KeyConditionExpression="GSI1PK = :pk",
        ExpressionAttributeValues={":pk": {"S": "AUDIT#GLOBAL"}},
        Limit=200,
    )
    audits = audit_resp.get("Items", [])
    allow_n = sum(1 for a in audits if a.get("decision", {}).get("S") == "ALLOW")
    deny_n = sum(1 for a in audits if a.get("decision", {}).get("S") == "DENY")

    # Unit-economics estimate for 1 full GateHold flight lifecycle at ap-southeast-2 list rates:
    # - Step Functions Standard: ~6 state transitions @ $0.000025 = $0.000150
    # - 4 Lambda arm64 invocations (256MB, ~150ms) = $0.000003
    # - DynamoDB on-demand (~6 writes + 6 reads) = $0.000008
    # - Amazon Verified Permissions (2 IsAuthorized calls @ $0.00015) = $0.000300
    # - Amazon Polly Neural (120 chars, cached in S3 after first use) = $0.001920 (first) / $0.000000 (cached)
    usd_first_flight = 0.000150 + 0.000003 + 0.000008 + 0.000300 + 0.001920
    usd_cached_voice = 0.000150 + 0.000003 + 0.000008 + 0.000300

    report = {
        "region": REGION,
        "stack": STACK_NAME,
        "window_hours": 24,
        "live_endpoints": {
            "http_api_url": outputs.get("HttpApiUrl"),
            "policy_store_id": outputs.get("PolicyStoreId"),
            "dashboard": outputs.get("DashboardName"),
        },
        "step_functions_executions": by_status,
        "cedar_audit_ledger": {
            "total": len(audits),
            "allow": allow_n,
            "deny": deny_n,
        },
        "cloudwatch_emf_24h": {
            "gatehold_started": int(sum_metric("ClearTail", "GateHoldStartedCount", [{"Name": "Service", "Value": "ClearTailGateHold"}])),
            "cedar_allow": int(sum_metric("ClearTail", "CedarAllowCount", [{"Name": "Service", "Value": "ClearTailGateHold"}])),
            "cedar_deny": int(sum_metric("ClearTail", "CedarDenyCount", [{"Name": "Service", "Value": "ClearTailGateHold"}])),
        },
        "estimated_unit_cost_per_tracked_flight": {
            "first_voice_synth_usd": round(usd_first_flight, 6),
            "first_voice_synth_inr": round(usd_first_flight * USD_TO_INR, 2),
            "cached_voice_usd": round(usd_cached_voice, 6),
            "cached_voice_inr": round(usd_cached_voice * USD_TO_INR, 2),
        },
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
