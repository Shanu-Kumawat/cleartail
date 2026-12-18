# ClearTail Polly Voice — Person 3

`handler.py` is the `POST /v1/voice` Lambda for bilingual ClearTail voice
alerts. It is self-contained (no imports from `lambdas/cascade_api`) and has no
hard AWS SDK imports at module load time, so it can be unit-tested offline.

## Behaviour

1. Validate `{text, lang, flight?, notify_family?, family_alert_consent?,
   local_hour_ist?, projected_delay_min?, hold_id?}`. `lang` is `hi-IN` or
   `en-IN` (default `en-IN`); `flight` defaults to `VOICE-ALERT`.
2. Compute `sha256 = SHA-256("<lang>\n<text>")`.
3. Cache lookup: `PK=VOICE#<sha256>`, `SK=LANG#<lang>` in DynamoDB, verified
   against a live `HEAD` on S3. On a valid hit, return a short-lived presigned
   URL without calling Polly.
4. On a miss, synthesize with Amazon Polly `Engine="neural"`,
   `VoiceId="Kajal"`, `OutputFormat="mp3"`, `LanguageCode=<hi-IN|en-IN>`, store
   the MP3 privately in `AUDIO_BUCKET` at `alerts/<lang>/<sha256>.mp3`, write a
   30-day DynamoDB cache row (`s3_key`, `voice_id`, `text_preview`, TTL), and
   return a presigned URL.
5. If Polly, S3, or presigning fails, return `audio_url: null` with
   `fallback_browser_tts: true` and a `voice_error` code. It never claims audio
   was delivered when it was not.
6. If `notify_family` is true, evaluate Cedar action `notify_pickup_contact`
   with consent, IST hour, and projected delay, audit the ALLOW/DENY row, and
   publish to `ALERTS_TOPIC_ARN` only when the decision is ALLOW **and** the
   audit write succeeded. If auditing an ALLOW fails, the decision is
   downgraded to `AUDIT_WRITE_FAILED` and SNS is not called.

Response fields: `audio_url`, `voice_id: "Kajal"`, `lang`, `cache_hit`,
`sha256`, `text`, `fallback_browser_tts`, `flight`, `family_alert`.
No response contains `status: "stub_ok"`.

## Consent / quiet-hours defaults

The current web client sends `{text, lang, flight, notify_family}` and no
consent-hour fields. The handler defaults `family_alert_consent` to
`notify_family`, `local_hour_ist` to the current IST hour, and
`projected_delay_min` to `0`, then lets Cedar decide (so quiet-hours alerts are
still blocked). Callers can send explicit `family_alert_consent`,
`local_hour_ist`, and `projected_delay_min` for precise policy evaluation.

## Environment variables

`POLICY_STORE_ID`, `TABLE_NAME`, `AUDIO_BUCKET`, `ALERTS_TOPIC_ARN`,
`AWS_REGION` (default `ap-southeast-2`), `CEDAR_POLICY_ID_MAP` (JSON raw AVP
policy ID -> logical ID), optional `AUDIT_TTL_DAYS` (30),
`VOICE_CACHE_TTL_DAYS` (30), `VOICE_URL_EXPIRES_SECONDS` (3600).

## Live deployment status

- `PollyVoiceFn` has `verifiedpermissions:IsAuthorized` on the live policy
  store, and `CEDAR_POLICY_ID_MAP` is injected into its environment.
- A consented family alert (`notify_pickup_contact`) was verified live: Cedar
  ALLOW with `permit-consented-notify`, audit row written, SNS message sent.
- If Cedar denies, errors, or auditing an ALLOW fails, the handler still fails
  closed and does not publish SNS.

## Tests

Tests live in `lambdas/polly_voice/tests/test_polly_voice.py` and use fake
DynamoDB/S3/Polly/SNS/AVP clients. They load `handler.py` under a unique module
name to avoid colliding with `cascade_api/handler.py`.

```powershell
python -m pytest lambdas/polly_voice/tests
```
