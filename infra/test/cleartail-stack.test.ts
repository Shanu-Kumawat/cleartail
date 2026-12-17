import * as cdk from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import { describe, expect, it } from "vitest";
import { ClearTailStack } from "../lib/cleartail-stack";

describe("ClearTailStack security & new-account guardrails", () => {
  const app = new cdk.App();
  const stack = new ClearTailStack(app, "TestClearTailStack", {
    env: { account: "111122223333", region: "ap-southeast-2" },
  });
  const template = Template.fromStack(stack);

  it("uses ARM64 Python 3.12 Lambdas with no reserved concurrency", () => {
    const fns = template.findResources("AWS::Lambda::Function", {
      Properties: { Runtime: "python3.12" },
    });
    expect(Object.keys(fns).length).toBe(4);
    for (const fn of Object.values(fns)) {
      expect(fn.Properties.Architectures).toEqual(["arm64"]);
      expect(fn.Properties.ReservedConcurrentExecutions).toBeUndefined();
    }
  });

  it("enables TTL and on-demand billing on the DynamoDB single table", () => {
    template.hasResourceProperties("AWS::DynamoDB::Table", {
      BillingMode: "PAY_PER_REQUEST",
      TimeToLiveSpecification: { AttributeName: "ttl", Enabled: true },
    });
  });

  it("blocks all public access on the audio S3 bucket", () => {
    template.hasResourceProperties("AWS::S3::Bucket", {
      PublicAccessBlockConfiguration: Match.objectLike({
        BlockPublicAcls: true,
        BlockPublicPolicy: true,
        IgnorePublicAcls: true,
        RestrictPublicBuckets: true,
      }),
    });
  });

  it("provisions a Standard Step Functions GateHold state machine", () => {
    template.hasResourceProperties("AWS::StepFunctions::StateMachine", {
      StateMachineType: "STANDARD",
    });
  });
});
