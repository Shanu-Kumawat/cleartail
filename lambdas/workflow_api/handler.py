"""GateHold Step Functions controller & waitForTaskToken callback Lambda.

Owner: Person 2 (AWS CDK, Step Functions & Observability)
Routes:
  - POST /v1/gatehold                -> Start Step Functions GateHold execution
  - POST /v1/gatehold/{id}/decision  -> Call SendTaskSuccess on Gate 2 human token
TODO (Person 2): Wire boto3 Step Functions + DynamoDB watch state + EMF metrics.
"""

import json
import os


def handler(event: dict, context: object) -> dict:
    path = event.get("rawPath", "/v1/gatehold")
    return {
        "statusCode": 200,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(
            {
                "service": "cleartail-workflow-api",
                "path": path,
                "state_machine_arn": os.environ.get("STATE_MACHINE_ARN", ""),
                "status": "stub_ok",
            }
        ),
    }
