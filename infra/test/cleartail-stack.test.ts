import * as cdk from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import { describe, expect, it } from "vitest";
import { ClearTailStack } from "../lib/cleartail-stack";

describe("ClearTailStack security, Step Functions, Cedar & new-project guardrails", () => {
  const app = new cdk.App();
  const stack = new ClearTailStack(app, "TestClearTailStack", {
    env: { account: "111122223333", region: "ap-southeast-2" },
  });
  const template = Template.fromStack(stack);

  it("uses ARM64 Python 3.12 Lambdas with shared engine layer and no reserved concurrency", () => {
    template.resourceCountIs("AWS::Lambda::LayerVersion", 1);
    const fns = template.findResources("AWS::Lambda::Function", {
      Properties: { Runtime: "python3.12" },
    });
    expect(Object.keys(fns).length).toBe(4);
    for (const fn of Object.values(fns)) {
      expect(fn.Properties.Architectures).toEqual(["arm64"]);
      expect(fn.Properties.ReservedConcurrentExecutions).toBeUndefined();
      expect(fn.Properties.Layers).toHaveLength(1);
    }
  });

  it("enables TTL and on-demand billing on the DynamoDB single table", () => {
    template.hasResourceProperties("AWS::DynamoDB::Table", {
      BillingMode: "PAY_PER_REQUEST",
      TimeToLiveSpecification: { AttributeName: "ttl", Enabled: true },
    });
  });

  it("blocks all public access on every S3 bucket", () => {
    const buckets = template.findResources("AWS::S3::Bucket");
    expect(Object.keys(buckets).length).toBe(2);
    for (const b of Object.values(buckets)) {
      expect(b.Properties.PublicAccessBlockConfiguration).toMatchObject({
        BlockPublicAcls: true,
        BlockPublicPolicy: true,
        IgnorePublicAcls: true,
        RestrictPublicBuckets: true,
      });
    }
  });

  it("provisions a Standard Step Functions GateHold machine with two waitForTaskToken gates", () => {
    template.hasResourceProperties("AWS::StepFunctions::StateMachine", {
      StateMachineType: "STANDARD",
    });
    const machines = Object.values(template.findResources("AWS::StepFunctions::StateMachine"));
    const defStr = JSON.stringify(machines[0].Properties.DefinitionString);
    expect(defStr).toContain("waitForTaskToken");
    expect(defStr).toContain("WaitForWheelUp");
    expect(defStr).toContain("WaitForTravelerDecision");
    expect(defStr).toContain("CedarVerifyAndNotify");
    expect(defStr).toContain("SafeTimeoutReminder");
  });

  it("provisions Amazon Verified Permissions Policy Store with 10 Cedar policies (4 permits + 6 forbids) and policy map", () => {
    template.resourceCountIs("AWS::VerifiedPermissions::PolicyStore", 1);
    template.resourceCountIs("AWS::VerifiedPermissions::Policy", 10);

    const fns = template.findResources("AWS::Lambda::Function", {
      Properties: { Runtime: "python3.12" },
    });
    for (const fn of Object.values(fns)) {
      expect(fn.Properties.Environment.Variables.CEDAR_POLICY_ID_MAP).toBeDefined();
    }

    // Verify workflow, cascade, and polly_voice all have verifiedpermissions:IsAuthorized
    const policies = Object.values(template.findResources("AWS::IAM::Policy"));
    const avpGrants = policies.filter((p) =>
      JSON.stringify(p.Properties.PolicyDocument).includes("verifiedpermissions:IsAuthorized")
    );
    expect(avpGrants.length).toBe(3);
  });

  it("provisions CloudWatch Dashboard, silent-ingest Alarm, and optional CloudFront OAC", () => {
    template.resourceCountIs("AWS::CloudWatch::Dashboard", 1);
    template.hasResourceProperties("AWS::CloudWatch::Alarm", {
      TreatMissingData: "breaching",
    });

    const cfApp = new cdk.App({ context: { useCloudFront: "true" } });
    const cfStack = new ClearTailStack(cfApp, "TestCloudFrontStack", {
      env: { account: "111122223333", region: "ap-southeast-2" },
    });
    Template.fromStack(cfStack).resourceCountIs("AWS::CloudFront::Distribution", 1);
  });
});
