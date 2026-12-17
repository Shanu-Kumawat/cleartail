#!/usr/bin/env node
import * as cdk from "aws-cdk-lib";
import { ClearTailStack } from "../lib/cleartail-stack";

const app = new cdk.App();

new ClearTailStack(app, "ClearTailStack", {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: process.env.CDK_DEFAULT_REGION ?? "ap-south-1",
  },
  description: "ClearTail — Winter Hacks 2026 serverless fog-cascade & GateHold stack (ap-south-1)",
});
