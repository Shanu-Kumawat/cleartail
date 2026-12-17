from __future__ import annotations

from settings import DEFAULT_AUDIT_TTL_DAYS, DEFAULT_REGION, Settings


def test_settings_from_env_reads_injected_values() -> None:
    settings = Settings.from_env(
        {
            "AWS_REGION": "ap-southeast-2",
            "POLICY_STORE_ID": " 6beD46UmbsFmANxW5Tmi4o ",
            "TABLE_NAME": "ClearTailTable",
            "AUDIO_BUCKET": "cleartail-audio",
            "ALERTS_TOPIC_ARN": "arn:aws:sns:ap-southeast-2:123:alerts",
            "BEDROCK_MANTLE_ENDPOINT": "https://example.invalid/v1/chat/completions",
            "BEDROCK_MANTLE_MODEL": "openai.gpt-oss-120b",
            "CEDAR_POLICY_ID_MAP": '{"raw-clean": "permit-clean-rebook"}',
            "AUDIT_TTL_DAYS": "45",
        }
    )

    assert settings.policy_store_id == "6beD46UmbsFmANxW5Tmi4o"
    assert settings.region == "ap-southeast-2"
    assert settings.table_name == "ClearTailTable"
    assert settings.audio_bucket == "cleartail-audio"
    assert settings.alerts_topic_arn == "arn:aws:sns:ap-southeast-2:123:alerts"
    assert settings.bedrock_mantle_endpoint == "https://example.invalid/v1/chat/completions"
    assert settings.bedrock_mantle_model == "openai.gpt-oss-120b"
    assert dict(settings.policy_id_map) == {"raw-clean": "permit-clean-rebook"}
    assert settings.audit_ttl_days == 45


def test_settings_from_env_uses_safe_defaults() -> None:
    settings = Settings.from_env({})

    assert settings.policy_store_id == ""
    assert settings.region == DEFAULT_REGION
    assert settings.audit_ttl_days == DEFAULT_AUDIT_TTL_DAYS
    assert dict(settings.policy_id_map) == {}


def test_settings_ignores_malformed_policy_map_and_ttl() -> None:
    settings = Settings.from_env(
        {
            "CEDAR_POLICY_ID_MAP": "not-json",
            "AUDIT_TTL_DAYS": "0",
        }
    )
    assert dict(settings.policy_id_map) == {}
    assert settings.audit_ttl_days == DEFAULT_AUDIT_TTL_DAYS

    settings = Settings.from_env(
        {
            "CEDAR_POLICY_ID_MAP": '["not", "an", "object"]',
            "AUDIT_TTL_DAYS": "not-a-number",
        }
    )
    assert dict(settings.policy_id_map) == {}
    assert settings.audit_ttl_days == DEFAULT_AUDIT_TTL_DAYS


def test_settings_policy_map_filters_non_string_or_empty_entries() -> None:
    settings = Settings.from_env(
        {
            "CEDAR_POLICY_ID_MAP": (
                '{"raw-1": "permit-clean-rebook", '
                '"": "ignored", '
                '"raw-2": "", '
                '"raw-3": 123, '
                '"raw-4": " forbid-over-budget-switch "}'
            )
        }
    )
    assert dict(settings.policy_id_map) == {
        "raw-1": "permit-clean-rebook",
        "raw-4": "forbid-over-budget-switch",
    }
