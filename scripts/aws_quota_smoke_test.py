#!/usr/bin/env python3
"""Day-1 AWS Project Quota & Service Smoke Test (ap-southeast-2).

Owner: Person 2 (AWS CDK, Step Functions & Observability)
Run before writing Bedrock/Polly/CloudFront integration code so new-project
holds are caught in 10 seconds instead of Saturday night.

Usage:
    AWS_PROFILE=personal uv run --with boto3 python scripts/aws_quota_smoke_test.py
"""

import os
import sys
import boto3
from botocore.exceptions import ClientError

REGION = os.environ.get("AWS_REGION", "ap-southeast-2")
NOVA_PROFILE_ID = os.environ.get("BEDROCK_MODEL_ID", "apac.amazon.nova-lite-v1:0")


def check(name: str, fn) -> None:
    try:
        detail = fn()
        print(f"[PASS] {name}: {detail}")
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "Unknown")
        msg = exc.response.get("Error", {}).get("Message", str(exc))
        print(f"[WARN] {name}: {code} — {msg[:140]}")
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] {name}: {exc}")


def main() -> int:
    print(f"Running ClearTail Day-1 AWS smoke test in region={REGION}...\n")

    check("STS Caller Identity", lambda: boto3.client("sts", region_name=REGION).get_caller_identity()["Arn"])
    check("DynamoDB ListTables", lambda: f"{len(boto3.client('dynamodb', region_name=REGION).list_tables()['TableNames'])} tables")
    check("Step Functions ListStateMachines", lambda: f"{len(boto3.client('stepfunctions', region_name=REGION).list_state_machines()['stateMachines'])} machines")

    def test_polly() -> str:
        polly = boto3.client("polly", region_name=REGION)
        resp = polly.synthesize_speech(
            Text="ClearTail test alert.",
            OutputFormat="mp3",
            VoiceId="Kajal",
            Engine="neural",
            LanguageCode="en-IN",
        )
        size = len(resp["AudioStream"].read())
        return f"Kajal neural MP3 synthesized ({size} bytes)"

    check("Amazon Polly (Kajal Neural)", test_polly)

    def test_bedrock() -> str:
        br = boto3.client("bedrock-runtime", region_name=REGION)
        resp = br.converse(
            modelId=NOVA_PROFILE_ID,
            messages=[{"role": "user", "content": [{"text": "Reply with one word: READY"}]}],
            inferenceConfig={"maxTokens": 10, "temperature": 0.0},
        )
        text = resp["output"]["message"]["content"][0]["text"].strip()
        return f"{NOVA_PROFILE_ID} replied '{text}'"

    check("Amazon Bedrock (Nova Lite Inference Profile)", test_bedrock)
    check(
        "Amazon CloudFront",
        lambda: f"{boto3.client('cloudfront').list_distributions()['DistributionList']['Quantity']} distributions",
    )

    print("\nTip: If Bedrock returns Throttling/AccessDenied on a fresh account, keep the labeled deterministic template fallback enabled.")
    print("Tip: If CloudFront returns SubscriptionRequired, deploy web/ via Amplify or API Gateway HTTP API.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
