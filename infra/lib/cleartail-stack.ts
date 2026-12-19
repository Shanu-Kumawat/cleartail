import * as path from "path";
import * as cdk from "aws-cdk-lib";
import * as apigwv2 from "aws-cdk-lib/aws-apigatewayv2";
import * as apigwv2Integrations from "aws-cdk-lib/aws-apigatewayv2-integrations";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as cloudwatch from "aws-cdk-lib/aws-cloudwatch";
import * as cwActions from "aws-cdk-lib/aws-cloudwatch-actions";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
import * as events from "aws-cdk-lib/aws-events";
import * as targets from "aws-cdk-lib/aws-events-targets";
import * as iam from "aws-cdk-lib/aws-iam";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as logs from "aws-cdk-lib/aws-logs";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as sns from "aws-cdk-lib/aws-sns";
import * as sfn from "aws-cdk-lib/aws-stepfunctions";
import * as tasks from "aws-cdk-lib/aws-stepfunctions-tasks";
import * as verifiedpermissions from "aws-cdk-lib/aws-verifiedpermissions";
import { Construct } from "constructs";

/**
 * Single-stack AWS CDK definition for ClearTail (ap-southeast-2 · Sydney).
 * Owner: Person 2 (AWS CDK, Step Functions, Verified Permissions & Observability)
 *
 * Project guardrails baked in:
 *  - Python 3.12 on ARM64 (Graviton)
 *  - NO reservedConcurrentExecutions / provisionedConcurrency (new-project limit is 10)
 *  - Private S3 buckets (BLOCK_ALL) + CloudFront OAC + DynamoDB on-demand with TTL
 *  - Managed Amazon Verified Permissions (Cedar Policy Store + 6 fail-closed forbid policies)
 *  - Durable Step Functions Standard GateHold workflow (2 waitForTaskToken gates + Timeout catch)
 */
export class ClearTailStack extends cdk.Stack {
  public readonly table: dynamodb.Table;
  public readonly audioBucket: s3.Bucket;
  public readonly webBucket: s3.Bucket;
  public readonly alertsTopic: sns.Topic;
  public readonly httpApi: apigwv2.HttpApi;
  public readonly gateHoldStateMachine: sfn.StateMachine;
  public readonly policyStore: verifiedpermissions.CfnPolicyStore;
  public readonly distribution?: cloudfront.Distribution;

  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    const repoRoot = path.resolve(__dirname, "..", "..");
    const useCloudFront = this.node.tryGetContext("useCloudFront") === "true";

    // 1. DynamoDB Single-Table (METAR snapshots, Tail chains, GateHold watches, Cedar audit, Polly cache)
    this.table = new dynamodb.Table(this, "ClearTailTable", {
      partitionKey: { name: "PK", type: dynamodb.AttributeType.STRING },
      sortKey: { name: "SK", type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      timeToLiveAttribute: "ttl",
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    this.table.addGlobalSecondaryIndex({
      indexName: "GSI1",
      partitionKey: { name: "GSI1PK", type: dynamodb.AttributeType.STRING },
      sortKey: { name: "GSI1SK", type: dynamodb.AttributeType.STRING },
    });

    // 2. Private S3 Buckets: (a) Cached Polly Kajal MP3s, (b) Static Web SPA behind CloudFront OAC
    this.audioBucket = new s3.Bucket(this, "ClearTailAudioBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
      lifecycleRules: [
        {
          id: "expire-cached-audio-30d",
          expiration: cdk.Duration.days(30),
        },
      ],
    });

    this.webBucket = new s3.Bucket(this, "ClearTailWebBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    });

    // 3. SNS Topic for traveler & family pickup alerts + silent-schedule operational alarm
    this.alertsTopic = new sns.Topic(this, "ClearTailAlertsTopic", {
      displayName: "ClearTail Fog Cascade Alerts",
    });

    // 4. Amazon Verified Permissions — Managed AWS Cedar Policy Store + 10 Hardened Policies (4 narrow permits + 6 forbids)
    this.policyStore = new verifiedpermissions.CfnPolicyStore(this, "ClearTailCedarStore", {
      description: "ClearTail fail-closed Cedar policies guarding flight switches & family pickup alerts",
      validationSettings: { mode: "OFF" },
    });

    const cedarStatements: Array<{ constructId: string; logicalId: string; desc: string; statement: string }> = [
      {
        constructId: "PermitViewFlightFacts",
        logicalId: "permit-view-flight-facts",
        desc: "Read-only flight-fact retrieval. No side effects.",
        statement: `permit (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"view_flight_facts",
  resource is ClearTail::FlightOption
);`,
      },
      {
        constructId: "PermitCleanRebook",
        logicalId: "permit-clean-rebook",
        desc: "Recommendation only when all safety facts are present, in range, and fog-isolated.",
        statement: `permit (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"recommend_switch",
  resource is ClearTail::FlightOption
) when {
  resource has upstream_min_rvr_m &&
  resource has touches_lvp_hub &&
  resource has fare_delta_inr &&
  context has max_budget_inr &&
  context has metar_age_min &&
  resource.upstream_min_rvr_m >= 0 &&
  resource.upstream_min_rvr_m >= 550 &&
  resource.touches_lvp_hub == false &&
  resource.fare_delta_inr >= 0 &&
  context.max_budget_inr >= 0 &&
  resource.fare_delta_inr <= context.max_budget_inr &&
  context.metar_age_min >= 0 &&
  context.metar_age_min <= 90
};`,
      },
      {
        constructId: "PermitConsentedNotify",
        logicalId: "permit-consented-notify",
        desc: "Family/pickup notification only with explicit consent and outside protected quiet hours.",
        statement: `permit (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"notify_pickup_contact",
  resource is ClearTail::FlightOption
) when {
  context has family_alert_consent &&
  context has local_hour_ist &&
  context has projected_delay_min &&
  context.family_alert_consent == true &&
  context.local_hour_ist >= 0 &&
  context.local_hour_ist <= 23 &&
  context.projected_delay_min >= 0 &&
  (context.local_hour_ist >= 7 || context.projected_delay_min > 120)
};`,
      },
      {
        constructId: "PermitVerifiedFinalize",
        logicalId: "permit-verified-finalize",
        desc: "Finalization reserved for GateHold workflow after server-verified human confirmation.",
        statement: `permit (
  principal == ClearTail::Workflow::"gatehold",
  action == ClearTail::Action::"finalize_rebook",
  resource is ClearTail::FlightOption
) when {
  context has human_confirmation_verified &&
  context.human_confirmation_verified == true
};`,
      },
      {
        constructId: "ForbidFogTaintedRebook",
        logicalId: "forbid-fog-tainted-rebook",
        desc: "Policy 1: Never recommend an alternative flight whose incoming aircraft touches an LVP fog hub",
        statement: `forbid (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"recommend_switch",
  resource is ClearTail::FlightOption
) when {
  resource has upstream_min_rvr_m &&
  resource has touches_lvp_hub &&
  (resource.upstream_min_rvr_m < 550 || resource.touches_lvp_hub == true)
};`,
      },
      {
        constructId: "ForbidOverBudgetSwitch",
        logicalId: "forbid-over-budget-switch",
        desc: "Policy 2: Respect traveler fare delta ceiling",
        statement: `forbid (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"recommend_switch",
  resource is ClearTail::FlightOption
) when {
  resource has fare_delta_inr &&
  context has max_budget_inr &&
  resource.fare_delta_inr > context.max_budget_inr
};`,
      },
      {
        constructId: "RequireHumanConfirmRebook",
        logicalId: "require-human-confirm-rebook",
        desc: "Policy 3: Agent must never finalize/cancel/rebook; only GateHold with server-verified confirmation",
        statement: `forbid (
  principal,
  action == ClearTail::Action::"finalize_rebook",
  resource is ClearTail::FlightOption
) when {
  principal == ClearTail::Agent::"cleartail-copilot" ||
  !(context has human_confirmation_verified &&
    context.human_confirmation_verified == true)
};`,
      },
      {
        constructId: "ForbidUnconsentedFamilyAlert",
        logicalId: "forbid-unconsented-family-alert",
        desc: "Policy 4: Never alert family pickup contacts without explicit traveler opt-in",
        statement: `forbid (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"notify_pickup_contact",
  resource is ClearTail::FlightOption
) when {
  !(context has family_alert_consent &&
    context.family_alert_consent == true)
};`,
      },
      {
        constructId: "ForbidQuietHoursAlert",
        logicalId: "forbid-quiet-hours-alert",
        desc: "Policy 5: Respect family quiet hours before 07:00 IST unless projected delay exceeds 120 min",
        statement: `forbid (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"notify_pickup_contact",
  resource is ClearTail::FlightOption
) when {
  context has local_hour_ist &&
  context has projected_delay_min &&
  context.local_hour_ist < 7 &&
  context.projected_delay_min <= 120
};`,
      },
      {
        constructId: "ForbidStaleMetarAdvice",
        logicalId: "forbid-stale-metar-advice",
        desc: "Policy 6: Refuse automated switch advice if upstream METAR age exceeds 90 minutes",
        statement: `forbid (
  principal == ClearTail::Agent::"cleartail-copilot",
  action == ClearTail::Action::"recommend_switch",
  resource is ClearTail::FlightOption
) when {
  context has metar_age_min &&
  context.metar_age_min > 90
};`,
      },
    ];

    const policyMapPairs: string[] = [];
    for (const pol of cedarStatements) {
      // V2 logical ID forces clean CloudFormation replacement when policy scope changes
      // (AVP rejects in-place edits that change `resource` -> `resource is ClearTail::FlightOption`).
      const cfnPolicy = new verifiedpermissions.CfnPolicy(this, `CedarV2${pol.constructId}`, {
        policyStoreId: this.policyStore.attrPolicyStoreId,
        definition: {
          static: {
            description: pol.desc,
            statement: pol.statement,
          },
        },
      });
      policyMapPairs.push(
        cdk.Fn.join("", ['"', cfnPolicy.attrPolicyId, '":"', pol.logicalId, '"'])
      );
    }
    const cedarPolicyIdMapJson = cdk.Fn.join("", ["{", cdk.Fn.join(",", policyMapPairs), "}"]);

    // 5. Shared ARM64 Python 3.12 Lambda Layer (cleartail_engine + contracts/fixtures + httpx)
    const sharedLayerDir = path.join(repoRoot, "infra", ".build", "shared-layer");
    const sharedLayer = new lambda.LayerVersion(this, "ClearTailSharedLayer", {
      code: lambda.Code.fromAsset(sharedLayerDir),
      compatibleRuntimes: [lambda.Runtime.PYTHON_3_12],
      compatibleArchitectures: [lambda.Architecture.ARM_64],
      description: "Shared cleartail_engine package, replay fixtures, and ARM64 Python dependencies",
    });

    // 6. Python 3.12 ARM64 Lambdas (NO reserved concurrency — project concurrency quota is 10)
    const commonEnv = {
      TABLE_NAME: this.table.tableName,
      AUDIO_BUCKET: this.audioBucket.bucketName,
      ALERTS_TOPIC_ARN: this.alertsTopic.topicArn,
      POLICY_STORE_ID: this.policyStore.attrPolicyStoreId,
      CEDAR_POLICY_ID_MAP: cedarPolicyIdMapJson,
      BEDROCK_MANTLE_ENDPOINT: `https://bedrock-mantle.${this.region}.api.aws/v1/chat/completions`,
      // google.gemma-3-27b-it is non-reasoning (never burns max_tokens=350 on reasoning traces)
      // and passed strict fact-verification in both English & Hindi on ap-southeast-2.
      BEDROCK_MANTLE_MODEL: "google.gemma-3-27b-it",
    };

    const mkLambda = (constructId: string, folder: string, timeoutSec = 30, memorySize = 256) => {
      const logGroup = new logs.LogGroup(this, `${constructId}Logs`, {
        retention: logs.RetentionDays.TWO_WEEKS,
        removalPolicy: cdk.RemovalPolicy.DESTROY,
      });
      return new lambda.Function(this, constructId, {
        runtime: lambda.Runtime.PYTHON_3_12,
        architecture: lambda.Architecture.ARM_64,
        handler: "handler.handler",
        code: lambda.Code.fromAsset(path.join(repoRoot, "lambdas", folder), {
          exclude: ["tests/**", "scripts/**", "README.md", "**/__pycache__/**", "*.pyc"],
        }),
        layers: [sharedLayer],
        memorySize,
        timeout: cdk.Duration.seconds(timeoutSec),
        tracing: lambda.Tracing.ACTIVE,
        logGroup,
        environment: commonEnv,
      });
    };

    const metarIngestFn = mkLambda("MetarIngestFn", "metar_ingest", 120, 512);
    const cascadeApiFn = mkLambda("CascadeApiFn", "cascade_api", 30);
    const workflowApiFn = mkLambda("WorkflowApiFn", "workflow_api", 30);
    const pollyVoiceFn = mkLambda("PollyVoiceFn", "polly_voice", 30);

    // 6. Step Functions Standard: GateHold Two-Gate Durable State Machine
    //    Gate 1: WaitForWheelUp (waitForTaskToken released by LIVE DATA or demo replay)
    //    Choice: projected_delay_min > delay_threshold_min?
    //      NO  -> GreenLightToLeave
    //      YES -> Gate 2: WaitForTravelerDecision (waitForTaskToken released by HUMAN, Catch States.Timeout)
    //               -> CedarVerifyAndNotify
    const greenLightTask = new tasks.LambdaInvoke(this, "GreenLightToLeave", {
      lambdaFunction: workflowApiFn,
      payload: sfn.TaskInput.fromObject({
        sfn_action: "green_light",
        hold_id: sfn.JsonPath.stringAt("$.hold_id"),
        flight: sfn.JsonPath.stringAt("$.flight"),
        gate1_result: sfn.JsonPath.objectAt("$.gate1_result"),
      }),
      resultPath: "$.final_result",
    });

    const timeoutReminderTask = new tasks.LambdaInvoke(this, "SafeTimeoutReminder", {
      lambdaFunction: workflowApiFn,
      payload: sfn.TaskInput.fromObject({
        sfn_action: "timeout_reminder",
        hold_id: sfn.JsonPath.stringAt("$.hold_id"),
        flight: sfn.JsonPath.stringAt("$.flight"),
      }),
      resultPath: "$.final_result",
    });

    const cedarVerifyAndNotifyTask = new tasks.LambdaInvoke(this, "CedarVerifyAndNotify", {
      lambdaFunction: workflowApiFn,
      payload: sfn.TaskInput.fromObject({
        sfn_action: "cedar_verify_and_notify",
        hold_id: sfn.JsonPath.stringAt("$.hold_id"),
        flight: sfn.JsonPath.stringAt("$.flight"),
        projected_delay_min: sfn.JsonPath.numberAt("$.gate1_result.projected_delay_min"),
        traveler_decision: sfn.JsonPath.objectAt("$.gate2_result"),
      }),
      resultPath: "$.final_result",
    });

    const waitForTravelerDecision = new tasks.LambdaInvoke(this, "WaitForTravelerDecision", {
      lambdaFunction: workflowApiFn,
      integrationPattern: sfn.IntegrationPattern.WAIT_FOR_TASK_TOKEN,
      payload: sfn.TaskInput.fromObject({
        sfn_action: "register_gate2",
        hold_id: sfn.JsonPath.stringAt("$.hold_id"),
        flight: sfn.JsonPath.stringAt("$.flight"),
        projected_delay_min: sfn.JsonPath.numberAt("$.gate1_result.projected_delay_min"),
        task_token: sfn.JsonPath.taskToken,
      }),
      taskTimeout: sfn.Timeout.at("$.gate2_timeout_seconds"),
      resultPath: "$.gate2_result",
    });

    waitForTravelerDecision.addCatch(timeoutReminderTask, {
      errors: ["States.Timeout"],
      resultPath: "$.timeout_error",
    });
    waitForTravelerDecision.next(cedarVerifyAndNotifyTask);

    const evaluateDelayThreshold = new sfn.Choice(this, "DelayExceedsThreshold")
      .when(
        sfn.Condition.numberGreaterThanJsonPath(
          "$.gate1_result.projected_delay_min",
          "$.delay_threshold_min"
        ),
        waitForTravelerDecision
      )
      .otherwise(greenLightTask);

    const waitForWheelUp = new tasks.LambdaInvoke(this, "WaitForWheelUp", {
      lambdaFunction: workflowApiFn,
      integrationPattern: sfn.IntegrationPattern.WAIT_FOR_TASK_TOKEN,
      payload: sfn.TaskInput.fromObject({
        sfn_action: "register_gate1",
        hold_id: sfn.JsonPath.stringAt("$.hold_id"),
        flight: sfn.JsonPath.stringAt("$.flight"),
        upstream_airport: sfn.JsonPath.stringAt("$.upstream_airport"),
        task_token: sfn.JsonPath.taskToken,
      }),
      taskTimeout: sfn.Timeout.at("$.gate1_timeout_seconds"),
      resultPath: "$.gate1_result",
    });

    waitForWheelUp.addCatch(timeoutReminderTask, {
      errors: ["States.Timeout"],
      resultPath: "$.timeout_error",
    });
    waitForWheelUp.next(evaluateDelayThreshold);

    const sfnLogGroup = new logs.LogGroup(this, "GateHoldLogGroup", {
      retention: logs.RetentionDays.TWO_WEEKS,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    const stateMachineName = "ClearTail-GateHold";
    const stateMachineArnStatic = `arn:aws:states:${this.region}:${this.account}:stateMachine:${stateMachineName}`;

    this.gateHoldStateMachine = new sfn.StateMachine(this, "GateHoldStateMachine", {
      stateMachineName,
      stateMachineType: sfn.StateMachineType.STANDARD,
      definitionBody: sfn.DefinitionBody.fromChainable(waitForWheelUp),
      tracingEnabled: true,
      logs: {
        destination: sfnLogGroup,
        level: sfn.LogLevel.ERROR,
      },
    });

    // Deterministic ARN breaks CFN cycle between WorkflowApiFn and GateHoldStateMachine
    workflowApiFn.addEnvironment("STATE_MACHINE_ARN", stateMachineArnStatic);

    // 7. Least-Privilege IAM Grants
    this.table.grantReadWriteData(metarIngestFn);
    this.table.grantReadWriteData(cascadeApiFn);
    this.table.grantReadWriteData(workflowApiFn);
    this.table.grantReadWriteData(pollyVoiceFn);
    this.audioBucket.grantReadWrite(pollyVoiceFn);
    this.alertsTopic.grantPublish(pollyVoiceFn);
    this.alertsTopic.grantPublish(workflowApiFn);

    workflowApiFn.addToRolePolicy(
      new iam.PolicyStatement({
        actions: ["states:StartExecution", "states:SendTaskSuccess", "states:SendTaskFailure"],
        resources: [stateMachineArnStatic],
      })
    );
    metarIngestFn.addToRolePolicy(
      new iam.PolicyStatement({
        actions: ["states:SendTaskSuccess", "states:SendTaskFailure"],
        resources: [stateMachineArnStatic],
      })
    );

    const avpPolicy = new iam.PolicyStatement({
      actions: ["verifiedpermissions:IsAuthorized"],
      resources: [this.policyStore.attrArn],
    });
    workflowApiFn.addToRolePolicy(avpPolicy);
    cascadeApiFn.addToRolePolicy(avpPolicy);
    pollyVoiceFn.addToRolePolicy(avpPolicy);

    // Bedrock Mantle & Polly permissions for Person 3's Lambdas
    cascadeApiFn.addToRolePolicy(
      new iam.PolicyStatement({
        actions: ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream", "bedrock-mantle:*"],
        resources: ["*"],
      })
    );
    pollyVoiceFn.addToRolePolicy(
      new iam.PolicyStatement({
        actions: ["polly:SynthesizeSpeech"],
        resources: ["*"],
      })
    );

    // 8. EventBridge 15-minute METAR ingest schedule
    new events.Rule(this, "MetarIngestSchedule", {
      schedule: events.Schedule.rate(cdk.Duration.minutes(15)),
      targets: [new targets.LambdaFunction(metarIngestFn, { retryAttempts: 0 })],
    });

    // 9. API Gateway HTTP API (zero-login public demo routes)
    this.httpApi = new apigwv2.HttpApi(this, "ClearTailHttpApi", {
      apiName: "cleartail-http-api",
      corsPreflight: {
        allowHeaders: ["content-type", "authorization"],
        allowMethods: [
          apigwv2.CorsHttpMethod.GET,
          apigwv2.CorsHttpMethod.POST,
          apigwv2.CorsHttpMethod.OPTIONS,
        ],
        allowOrigins: ["*"],
      },
    });

    const cascadeInt = new apigwv2Integrations.HttpLambdaIntegration("CascadeInt", cascadeApiFn);
    const workflowInt = new apigwv2Integrations.HttpLambdaIntegration("WorkflowInt", workflowApiFn);
    const voiceInt = new apigwv2Integrations.HttpLambdaIntegration("VoiceInt", pollyVoiceFn);

    this.httpApi.addRoutes({ path: "/v1/health", methods: [apigwv2.HttpMethod.GET], integration: cascadeInt });
    this.httpApi.addRoutes({ path: "/v1/airports", methods: [apigwv2.HttpMethod.GET], integration: cascadeInt });
    this.httpApi.addRoutes({ path: "/v1/cascade", methods: [apigwv2.HttpMethod.GET], integration: cascadeInt });
    this.httpApi.addRoutes({ path: "/v1/copilot", methods: [apigwv2.HttpMethod.POST], integration: cascadeInt });
    this.httpApi.addRoutes({ path: "/v1/audit", methods: [apigwv2.HttpMethod.GET], integration: cascadeInt });
    this.httpApi.addRoutes({ path: "/v1/gatehold", methods: [apigwv2.HttpMethod.POST], integration: workflowInt });
    this.httpApi.addRoutes({
      path: "/v1/gatehold/{holdId}",
      methods: [apigwv2.HttpMethod.GET],
      integration: workflowInt,
    });
    this.httpApi.addRoutes({
      path: "/v1/gatehold/{holdId}/recovery",
      methods: [apigwv2.HttpMethod.POST],
      integration: workflowInt,
    });
    this.httpApi.addRoutes({
      path: "/v1/gatehold/{holdId}/decision",
      methods: [apigwv2.HttpMethod.POST],
      integration: workflowInt,
    });
    this.httpApi.addRoutes({ path: "/v1/voice", methods: [apigwv2.HttpMethod.POST], integration: voiceInt });

    // 10. CloudFront Distribution (OAC -> Private S3 Web Bucket + /v1/* -> API Gateway, zero CORS)
    if (useCloudFront) {
      const apiDomain = cdk.Fn.select(2, cdk.Fn.split("/", this.httpApi.apiEndpoint));
      this.distribution = new cloudfront.Distribution(this, "ClearTailDistribution", {
        comment: "ClearTail Zero-Login SPA + /v1/* API Gateway",
        defaultRootObject: "index.html",
        defaultBehavior: {
          origin: origins.S3BucketOrigin.withOriginAccessControl(this.webBucket),
          viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
          cachePolicy: cloudfront.CachePolicy.CACHING_OPTIMIZED,
        },
        additionalBehaviors: {
          "/v1/*": {
            origin: new origins.HttpOrigin(apiDomain, {
              protocolPolicy: cloudfront.OriginProtocolPolicy.HTTPS_ONLY,
            }),
            viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
            allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
            cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
            originRequestPolicy: cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
          },
        },
        errorResponses: [
          { httpStatus: 403, responseHttpStatus: 200, responsePagePath: "/index.html" },
          { httpStatus: 404, responseHttpStatus: 200, responsePagePath: "/index.html" },
        ],
      });

      new cdk.CfnOutput(this, "CloudFrontUrl", {
        value: `https://${this.distribution.distributionDomainName}`,
      });
    }

    // 11. CloudWatch Observability Dashboard & Silent-Schedule Alarm
    const silentIngestAlarm = new cloudwatch.Alarm(this, "MetarIngestSilentAlarm", {
      alarmDescription: "Fires if metar-ingest stops executing for 45 minutes (3 missed 15-min runs)",
      metric: metarIngestFn.metricInvocations({ period: cdk.Duration.minutes(45), statistic: "Sum" }),
      threshold: 1,
      evaluationPeriods: 1,
      comparisonOperator: cloudwatch.ComparisonOperator.LESS_THAN_THRESHOLD,
      treatMissingData: cloudwatch.TreatMissingData.BREACHING,
    });
    silentIngestAlarm.addAlarmAction(new cwActions.SnsAction(this.alertsTopic));

    const dashboard = new cloudwatch.Dashboard(this, "ClearTailDashboard", {
      dashboardName: "ClearTail-Operations",
    });

    dashboard.addWidgets(
      new cloudwatch.GraphWidget({
        title: "Lambda Latency (p50 / p95 ms)",
        width: 12,
        left: [
          workflowApiFn.metricDuration({ statistic: "p50", label: "workflow-api p50" }),
          workflowApiFn.metricDuration({ statistic: "p95", label: "workflow-api p95" }),
          cascadeApiFn.metricDuration({ statistic: "p50", label: "cascade-api p50" }),
          cascadeApiFn.metricDuration({ statistic: "p95", label: "cascade-api p95" }),
        ],
      }),
      new cloudwatch.GraphWidget({
        title: "AWS Cedar Policy Decisions (EMF)",
        width: 12,
        left: [
          new cloudwatch.Metric({
            namespace: "ClearTail",
            metricName: "CedarAllowCount",
            dimensionsMap: { Service: "ClearTailGateHold" },
            statistic: "Sum",
            label: "Cedar ALLOW",
          }),
          new cloudwatch.Metric({
            namespace: "ClearTail",
            metricName: "CedarDenyCount",
            dimensionsMap: { Service: "ClearTailGateHold" },
            statistic: "Sum",
            label: "Cedar DENY",
          }),
        ],
      }),
      new cloudwatch.GraphWidget({
        title: "Step Functions GateHold Executions",
        width: 12,
        left: [
          this.gateHoldStateMachine.metricStarted({ label: "Started" }),
          this.gateHoldStateMachine.metricSucceeded({ label: "Succeeded" }),
          this.gateHoldStateMachine.metricFailed({ label: "Failed" }),
        ],
      }),
      new cloudwatch.GraphWidget({
        title: "METAR Ingest Invocations & Errors",
        width: 12,
        left: [
          metarIngestFn.metricInvocations({ label: "Invocations" }),
          metarIngestFn.metricErrors({ label: "Errors" }),
        ],
      })
    );

    // Outputs for teammates
    new cdk.CfnOutput(this, "HttpApiUrl", { value: this.httpApi.apiEndpoint });
    new cdk.CfnOutput(this, "TableName", { value: this.table.tableName });
    new cdk.CfnOutput(this, "AudioBucketName", { value: this.audioBucket.bucketName });
    new cdk.CfnOutput(this, "WebBucketName", { value: this.webBucket.bucketName });
    new cdk.CfnOutput(this, "PolicyStoreId", { value: this.policyStore.attrPolicyStoreId });
    new cdk.CfnOutput(this, "GateHoldStateMachineArn", {
      value: this.gateHoldStateMachine.stateMachineArn,
    });
    new cdk.CfnOutput(this, "DashboardName", { value: dashboard.dashboardName });
  }
}
