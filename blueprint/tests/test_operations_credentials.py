# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import re
import timeit

import pytest

from attribution_blueprint.operations import credentials

# Synthetic credentials are joined at run time, so the repository's secret scan does not flag this file.
PASSWORD = "Hunter2" + "Zq9"
KEY = "AbCdEf" + "123456" + "GhIjKl" + "789012"

LEAKED_TEXT = [
    # URL user information, with or without a scheme
    pytest.param("GET https://user:" + PASSWORD + "@loki/api failed", id="url-user-information"),
    pytest.param("redis://:" + PASSWORD + "@cache/0", id="url-password-without-a-user"),
    pytest.param("postgres://svc:p/" + PASSWORD + "@db/x", id="url-password-with-a-slash"),
    pytest.param("0-https://svc:" + PASSWORD + "@db/x", id="url-after-a-number"),
    pytest.param("connect admin:" + PASSWORD + "@db.example.com failed", id="user-information-before-a-domain"),
    pytest.param("connect admin:" + PASSWORD + "@10.0.0.5 failed", id="user-information-before-an-ipv4-address"),
    pytest.param("svc:" + PASSWORD + "@localhost", id="user-information-before-localhost"),
    pytest.param("admin:" + PASSWORD + "@db-1:5432", id="user-information-before-a-host-and-port"),
    pytest.param("admin:p:" + PASSWORD + "@db.example.com", id="user-information-with-a-colon"),
    pytest.param("connect 1admin:" + PASSWORD + "@10.0.0.5 failed", id="user-name-from-a-digit"),
    # Authorization headers, and bearer and basic tokens
    pytest.param("Authorization: ApiKey " + KEY, id="authorization-header"),
    pytest.param("Proxy-Authorization=" + KEY, id="proxy-authorization-header"),
    pytest.param("retry with Bearer " + KEY + " failed", id="bearer-token"),
    pytest.param("retry with Basic " + "dXNlcjpwYXNz" + "d29yZA==" + " failed", id="basic-credentials"),
    # Pairs of a secret's name and its value
    pytest.param("config error: DB_PASSWORD=" + PASSWORD + " is rejected", id="password-variable"),
    pytest.param('{"username": "svc", "password": "' + PASSWORD + '"}', id="json-password-key"),
    pytest.param('{\\"password\\":\\"' + PASSWORD + '\\"}', id="escaped-json-password-key"),
    pytest.param("passwd=" + PASSWORD, id="passwd"),
    pytest.param("pwd=" + PASSWORD, id="pwd"),
    pytest.param("passphrase: " + PASSWORD, id="passphrase"),
    pytest.param("client_secret=" + PASSWORD, id="secret"),
    pytest.param("SECRET_KEY=" + PASSWORD, id="secret-key"),
    pytest.param("refresh_token=" + PASSWORD, id="token"),
    pytest.param("x-api-key: " + PASSWORD, id="api-key"),
    pytest.param("aws_access_key=" + PASSWORD, id="access-key"),
    pytest.param("account_key=" + PASSWORD, id="account-key"),
    pytest.param("private_key: " + PASSWORD, id="private-key"),
    pytest.param("credentials=" + PASSWORD, id="credentials"),
    pytest.param("session_id=" + PASSWORD, id="session-id"),
    pytest.param("signature=" + PASSWORD, id="signature"),
    pytest.param("sig=" + PASSWORD, id="sig"),
    pytest.param("user=admin pass=" + PASSWORD, id="pass"),
    pytest.param("auth:'" + PASSWORD + "'", id="auth-before-a-colon-and-a-quote"),
    pytest.param("password%3D" + PASSWORD, id="url-encoded-pair"),
    # Command-line arguments
    pytest.param("mysql --user root --password " + PASSWORD + " failed", id="password-flag"),
    pytest.param("app -token " + PASSWORD + " failed", id="single-dash-token-flag"),
    pytest.param("['mysql', '--password', '" + PASSWORD + "']", id="password-flag-in-a-list"),
    pytest.param("curl -u admin:" + PASSWORD + " https://x.example.com", id="user-flag"),
    pytest.param("fetch --user=admin:" + PASSWORD + " https://x.example.com", id="long-user-flag-with-equals"),
    # Token formats
    pytest.param("ghp_" + "a" * 36, id="github-token"),
    pytest.param("github_pat_" + "a" * 30, id="github-fine-grained-token"),
    pytest.param("glpat-" + "Ab1" * 7, id="gitlab-token"),
    pytest.param("AKIA" + "ABCDEFGHIJKLMNOP", id="aws-access-key-id"),
    pytest.param("AIza" + "b" * 35, id="google-api-key"),
    pytest.param("hf_" + "c" * 30, id="hugging-face-token"),
    pytest.param("npm_" + "d" * 36, id="npm-token"),
    pytest.param("nvapi-" + KEY, id="nvidia-api-key"),
    pytest.param("sk-" + KEY, id="sk-api-key"),
    pytest.param("sk-" + "0123456789abcdef" * 2, id="sk-key-of-32-hexadecimal-digits"),
    pytest.param("sk-or-v1-" + "0123456789abcdef" * 4, id="sk-key-of-64-hexadecimal-digits"),
    pytest.param("xoxb-" + "123456789012" + "-" + "AbCdEfGhIjKl", id="slack-token"),
    pytest.param("https://hooks.slack.com/services/" + "T000/B000/XXXX", id="slack-webhook"),
    pytest.param("eyJhbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjMifQ" + ".c2lnbmF0dXJl", id="json-web-token"),
    # Private keys
    pytest.param("-----BEGIN PGP " + "PRIVATE KEY BLOCK-----", id="private-key-header"),
    pytest.param("LS0tLS1CRUdJTi" + "BSU0EgUFJJVkFURSBLRVktLS0tLQ==", id="base64-pem-block"),
]
ORDINARY_TEXT = [
    pytest.param("", id="empty"),
    pytest.param("example-slurm", id="label"),
    pytest.param("0b4f1c3e9a6d4e0f8c2b5a7d1e3f9a04", id="record-id"),
    pytest.param("2026-11-10T08:00:00.000Z,alice@example.com", id="timestamp-and-email-address"),
    pytest.param("cache bypass=true oauth=enabled", id="words-that-end-in-pass-or-auth"),
    pytest.param(
        "ns/pass:1234 kafka:v1:auth:42 registry.example.com/team/auth:v2", id="pass-or-auth-joined-by-a-colon"
    ),
    pytest.param("max_tokens: 4096 password_length=12", id="names-that-only-start-with-a-secret-word"),
    pytest.param("Basic authentication failed for the token endpoint", id="basic-in-prose"),
    pytest.param("card preauthorization: declined", id="authorization-inside-a-word"),
    pytest.param("retry pass=1 auth=0", id="one-character-values"),
    pytest.param("a basic 3-node cluster", id="basic-before-a-short-word"),
    pytest.param("python -u train.py --password-file /run/secrets/db", id="flags-without-a-secret-value"),
    pytest.param("job eval-u 2026-11-10T08:00:00.000Z finished", id="u-that-ends-a-word"),
    pytest.param("connection to db.example.com:5432 refused", id="host-and-port"),
    pytest.param("sk-research-east-gpu-cluster-a", id="name-that-starts-like-an-sk-key"),
    pytest.param("drivers/nvapi-regression-tests-v2-nightly", id="name-that-starts-like-an-nvidia-api-key"),
    pytest.param("infra/glpat-" + "rotation-job-nightly-runner", id="name-that-starts-like-a-gitlab-token"),
    pytest.param("platform/xoxb-migration-bot-runner", id="name-that-starts-like-a-slack-token"),
    pytest.param("sk-Research-East-Gpu-Cluster-A", id="name-without-a-digit-that-starts-like-an-sk-key"),
    pytest.param("sk-" + "0123456789abcdef" * 3, id="sk-and-48-hexadecimal-digits"),
    pytest.param("task-" + "0123456789abcdef" * 2, id="sk-and-32-hexadecimal-digits-inside-a-word"),
    # A token format inside a longer word, or longer than its format allows
    pytest.param("x" + "ghp_" + "a" * 36, id="github-token-inside-a-word"),
    pytest.param("x" + "github_pat_" + "a" * 30, id="github-fine-grained-token-inside-a-word"),
    pytest.param("x" + "AKIA" + "ABCDEFGHIJKLMNOP", id="aws-access-key-id-inside-a-word"),
    pytest.param("AKIA" + "ABCDEFGHIJKLMNOPQ", id="aws-access-key-id-of-17-characters"),
    pytest.param("x" + "AIza" + "b" * 35, id="google-api-key-inside-a-word"),
    pytest.param("x" + "hf_" + "c" * 30, id="hugging-face-token-inside-a-word"),
    pytest.param("x" + "npm_" + "d" * 36, id="npm-token-inside-a-word"),
    pytest.param("x" + "xoxb-" + "123456789012" + "-" + "AbCdEfGhIjKl", id="slack-token-inside-a-word"),
    pytest.param(
        "x" + "eyJhbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjMifQ" + ".c2lnbmF0dXJl", id="json-web-token-inside-a-word"
    ),
]
# Repeated, each unit gives a pattern many places where a match could start and fail late. A pattern that read the
# rest of the text again from each of them would take about 64 times as long on text 8 times as long; a linear one
# takes about 8 times as long.
ADVERSARIAL_UNITS = [
    "a://",
    ",a:@",
    "--pass",
    "-u=",
    "--u=a",
    "a.a+a1a",
    "a%a",
    "glpat-_glpat-1",
    "nvapi-_nvapi-1",
    "sk-_sk-1",
    "eyJ-eyJ_eyJ1",
]


@pytest.mark.parametrize("text", LEAKED_TEXT)
def test_credential_like_text_is_recognized(text):
    assert credentials.contains_credential(text)


@pytest.mark.parametrize("text", ORDINARY_TEXT)
def test_ordinary_text_is_not_taken_for_a_credential(text):
    assert not credentials.contains_credential(text)


def _seconds_to_scan(pattern: re.Pattern[str], text: str) -> float:
    """Return the fastest of three scans, the one least slowed by other work on the host."""
    return min(timeit.repeat(lambda: pattern.findall(text), number=1, repeat=3))


@pytest.mark.parametrize("unit", ADVERSARIAL_UNITS)
def test_every_pattern_reads_adversarial_text_in_linear_time(unit):
    text = unit * (16_384 // len(unit))
    longer = text * 8

    # Between the linear 8 and the quadratic 64, with room for timing noise.
    slow = [
        pattern.pattern
        for pattern in credentials._CREDENTIAL_PATTERNS
        if _seconds_to_scan(pattern, longer) > 24 * _seconds_to_scan(pattern, text)
    ]

    assert slow == []
