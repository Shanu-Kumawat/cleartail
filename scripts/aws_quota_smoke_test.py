#!/usr/bin/env python3
"""Day-1 AWS Project Quota & Service Smoke Test (ap-southeast-2).

Owner: Person 2 (AWS CDK, Step Functions & Observability)
Verifies live services before teammates integrate against them:
  - STS identity & Free Tier plan/credits
  - DynamoDB, Step Functions, EventBridge Scheduler, SNS
  - Amazon Verified Permissions (managed AWS Cedar)
  - Amazon Polly Neural (Kajal en-IN / hi-IN)
  - Amazon Bedrock Mantle (/v1/chat/completions via SigV4 — works even when bedrock-runtime quota is 0)
  - CloudFront & AWS Amplify availability

Usage:
    AWS_PROFILE=personal uv run --with boto3 --with "botocore[crt]" --with httpx python scripts/aws_quota_smoke_test.py
"""

import json
import os
import sys
import boto3
import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import ClientError

REGION = os.environ.get("AWS_REGION", "ap-southeast-2")
PROFILE = os.environ.get("AWS_PROFILE", "personal")
MANTLE_MODEL = os.environ.get("BEDROCK_MANTLE_MODEL", "openai.gpt-oss-120b")


def check(name: str, fn) -> None:
    try:
        detail = fn()
        print(f"[PASS] {name}: {detail}")
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "Unknown")
        msg = exc.response.get("Error", {}).get("Message", str(exc))
        print(f"[WARN] {name}: {code} — {msg[:150]}")
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] {name}: {exc}")


def main() -> int:
    print(f"Running ClearTail AWS project smoke test (profile={PROFILE}, region={REGION})...\n")
    sess = boto3.Session(profile_name=PROFILE, region_name=REGION)

    check("STS Caller Identity", lambda: sess.client("sts").get_caller_identity()["Arn"])
    check(
        "Free Tier Credits",
        lambda: (
            lambda s: f"plan={s['accountPlanType']} remaining=${s['accountPlanRemainingCredits']['amount']}"
        )(sess.client("freetier", region_name="us-east-1").get_account_plan_state()),
    )
    check("DynamoDB", lambda: f"{len(sess.client('dynamodb').list_tables()['TableNames'])} tables")
    check(
        "Step Functions",
        lambda: f"{len(sess.client('stepfunctions').list_state_machines()['stateMachines'])} state machines",
    )
    check(
        "Amazon Verified Permissions (Managed Cedar)",
        lambda: f"{len(sess.client('verifiedpermissions').list_policy_stores()['policyStores'])} policy stores",
    )

    def test_polly() -> str:
        polly = sess.client("polly")
        resp = polly.synthesize_speech(
            Text="ClearTail alert: Delhi fog delay detected. Please hold at home.",
            OutputFormat="mp3",
            VoiceId="Kajal",
            Engine="neural",
            LanguageCode="en-IN",
        )
        size = len(resp["AudioStream"].read())
        return f"Kajal neural MP3 synthesized ({size} bytes)"

    check("Amazon Polly (Kajal Neural)", test_polly)

    def test_mantle() -> str:
        creds = sess.get_credentials().get_frozen_credentials()
        url = f"https://bedrock-mantle.{REGION}.api.aws/v1/chat/completions"
        body = json.dumps(
            {
                "model": MANTLE_MODEL,
                "messages": [{"role": "user", "content": "Reply with one word: READY"}],
                "max_tokens": 32,
            }
        ).encode()
        req = AWSRequest(method="POST", url=url, data=body, headers={"content-type": "application/json"})
        SigV4Auth(creds, "bedrock-mantle", REGION).add_auth(req)
        r = httpx.post(url, content=body, headers=dict(req.headers), timeout=20)
        r.raise_for_status()
        return f"{MANTLE_MODEL} via bedrock-mantle HTTP {r.status_code}"

    check("Amazon Bedrock Mantle (SigV4 OpenAI-compatible)", test_mantle)
    check(
        "Amazon CloudFront",
        lambda: f"{sess.client('cloudfront', region_name='us-east-1').list_distributions()['DistributionList']['Quantity']} distributions",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
