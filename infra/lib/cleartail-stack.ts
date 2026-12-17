import * as path from "path";
import * as cdk from "aws-cdk-lib";
import * as apigwv2 from "aws-cdk-lib/aws-apigatewayv2";
import * as apigwv2Integrations from "aws-cdk-lib/aws-apigatewayv2-integrations";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
import * as events from "aws-cdk-lib/aws-events";
import * as targets from "aws-cdk-lib/aws-events-targets";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as sns from "aws-cdk-lib/aws-sns";
import * as sfn from "aws-cdk-lib/aws-stepfunctions";
import * as tasks from "aws-cdk-lib/aws-stepfunctions-tasks";
import { Construct } from "constructs";

/**
 * Single-stack AWS CDK definition for ClearTail (ap-southeast-2 · Sydney).
 * Owner: Person 2 (AWS CDK, Step Functions & Observability)
 *
 * New-account guardrails baked in:
 *  - Python 3.12 on ARM64 (Graviton)
 *  - NO reservedConcurrentExecutions / provisionedConcurrency (new-account limit is 10)
 *  - Private S3 buckets (BLOCK_ALL) + DynamoDB on-demand with TTL
 */
export class ClearTailStack extends cdk.Stack {
  public readonly table: dynamodb.Table;
  public readonly audioBucket: s3.Bucket;
  public readonly alertsTopic: sns.Topic;
  public readonly httpApi: apigwv2.HttpApi;
  public readonly gateHoldStateMachine: sfn.StateMachine;

  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    const repoRoot = path.resolve(__dirname, "..", "..");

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

    // 2. Private S3 Bucket for cached Polly Kajal MP3s & replay archives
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

    // 3. SNS Topic for traveler & family pickup alerts
    this.alertsTopic = new sns.Topic(this, "ClearTailAlertsTopic", {
      displayName: "ClearTail Fog Cascade Alerts",
    });

    const commonEnv = {
      TABLE_NAME: this.table.tableName,
      AUDIO_BUCKET: this.audioBucket.bucketName,
      ALERTS_TOPIC_ARN: this.alertsTopic.topicArn,
    };

    const mkLambda = (constructId: string, folder: string, timeoutSec = 30) =>
      new lambda.Function(this, constructId, {
        runtime: lambda.Runtime.PYTHON_3_12,
        architecture: lambda.Architecture.ARM_64,
        handler: "handler.handler",
        code: lambda.Code.fromAsset(path.join(repoRoot, "lambdas", folder)),
        memorySize: 256,
        timeout: cdk.Duration.seconds(timeoutSec),
        tracing: lambda.Tracing.ACTIVE,
        environment: commonEnv,
      });

    const metarIngestFn = mkLambda("MetarIngestFn", "metar_ingest", 45);
    const cascadeApiFn = mkLambda("CascadeApiFn", "cascade_api", 30);
    const workflowApiFn = mkLambda("WorkflowApiFn", "workflow_api", 30);
    const pollyVoiceFn = mkLambda("PollyVoiceFn", "polly_voice", 30);

    // 4. Step Functions Standard: GateHold Two-Gate State Machine (scaffold)
    // TODO (Person 2): Expand Gate 1 (WaitForWheelUp) & Gate 2 (WaitForTravelerDecision)
    // with LambdaInvoke WAIT_FOR_TASK_TOKEN + States.Timeout catch + Cedar verification step.
    const holdAtHome = new sfn.Pass(this, "HoldAtHome", {
      comment: "Initial hold state — notifies traveler to wait at home before leaving for airport",
    });

    const notifyFallback = new tasks.SnsPublish(this, "PublishHoldAlert", {
      topic: this.alertsTopic,
      message: sfn.TaskInput.fromJsonPathAt("$"),
      subject: "ClearTail GateHold Update",
    });

    this.gateHoldStateMachine = new sfn.StateMachine(this, "GateHoldStateMachine", {
      stateMachineType: sfn.StateMachineType.STANDARD,
      definitionBody: sfn.DefinitionBody.fromChainable(holdAtHome.next(notifyFallback)),
      tracingEnabled: true,
    });

    workflowApiFn.addEnvironment("STATE_MACHINE_ARN", this.gateHoldStateMachine.stateMachineArn);

    // Least-privilege grants
    this.table.grantReadWriteData(metarIngestFn);
    this.table.grantReadWriteData(cascadeApiFn);
    this.table.grantReadWriteData(workflowApiFn);
    this.table.grantReadWriteData(pollyVoiceFn);
    this.audioBucket.grantReadWrite(pollyVoiceFn);
    this.alertsTopic.grantPublish(pollyVoiceFn);
    this.gateHoldStateMachine.grantStartExecution(workflowApiFn);
    this.gateHoldStateMachine.grantTaskResponse(metarIngestFn);
    this.gateHoldStateMachine.grantTaskResponse(workflowApiFn);

    // 5. EventBridge 15-minute METAR ingest schedule
    new events.Rule(this, "MetarIngestSchedule", {
      schedule: events.Schedule.rate(cdk.Duration.minutes(15)),
      targets: [new targets.LambdaFunction(metarIngestFn, { retryAttempts: 0 })],
    });

    // 6. API Gateway HTTP API (zero-login public demo routes)
    this.httpApi = new apigwv2.HttpApi(this, "ClearTailHttpApi", {
      apiName: "cleartail-http-api",
      corsPreflight: {
        allowHeaders: ["content-type", "authorization"],
        allowMethods: [apigwv2.CorsHttpMethod.GET, apigwv2.CorsHttpMethod.POST, apigwv2.CorsHttpMethod.OPTIONS],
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
      path: "/v1/gatehold/{holdId}/decision",
      methods: [apigwv2.HttpMethod.POST],
      integration: workflowInt,
    });
    this.httpApi.addRoutes({ path: "/v1/voice", methods: [apigwv2.HttpMethod.POST], integration: voiceInt });

    // Outputs for teammates
    new cdk.CfnOutput(this, "HttpApiUrl", { value: this.httpApi.apiEndpoint });
    new cdk.CfnOutput(this, "TableName", { value: this.table.tableName });
    new cdk.CfnOutput(this, "AudioBucketName", { value: this.audioBucket.bucketName });
    new cdk.CfnOutput(this, "GateHoldStateMachineArn", {
      value: this.gateHoldStateMachine.stateMachineArn,
    });
  }
}
