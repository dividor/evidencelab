"""Tests for the daily hard stop on Amazon Bedrock spending.

The function is deployed to AWS Lambda on its own, from
deploy/aws/lambda/bedrock_daily_stop.py, which is not a package, so it is
loaded from that file here. AWS is never called: every client is a fake.
"""

import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

pytestmark = pytest.mark.unit

_PATH = (
    Path(__file__).resolve().parents[2]
    / "deploy"
    / "aws"
    / "lambda"
    / "bedrock_daily_stop.py"
)
_SPEC = importlib.util.spec_from_file_location("bedrock_daily_stop", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
stop = importlib.util.module_from_spec(_SPEC)
# Registered first, as importlib's recipe does, so its dataclasses resolve.
sys.modules[_SPEC.name] = stop
_SPEC.loader.exec_module(stop)

ACCOUNT = "123456789012"
POLICY = f"arn:aws:iam::{ACCOUNT}:policy/evidencelab-bedrock-stopped"
TOPIC = f"arn:aws:sns:us-east-2:{ACCOUNT}:evidencelab-alerts"
LOG_GROUP = "/aws/bedrock/evidencelab/model-invocations"
NOW = datetime(2026, 11, 27, 15, 30, tzinfo=timezone.utc)
APP_ROLE = "evidencelab-ecs-task"
APP = f"arn:aws:sts::{ACCOUNT}:assumed-role/{APP_ROLE}/a1b2c3"
SCRIPT_USER = f"arn:aws:iam::{ACCOUNT}:user/batch/report-builder"
SSO = f"arn:aws:sts::{ACCOUNT}:assumed-role/AWSReservedSSO_Admin_ab12/someone"
ROOT = f"arn:aws:iam::{ACCOUNT}:root"
NOVA = "us.amazon.nova-2-lite-v1:0"
RERANK = "amazon.rerank-v1:0"
# In these tests Nova 2 Lite output costs $4 per million tokens.
MILLION = 1_000_000


def _env(**overrides):
    env = {
        "EVIDENCE_LAB_ROLE": APP_ROLE,
        "EVIDENCE_LAB_LIMIT_USD": "100",
        "OTHER_CALLER_LIMIT_USD": "20",
        "PRICES": json.dumps(
            [
                {
                    "region": "us-east-2",
                    "model_id": NOVA,
                    "metric": "InputTokenCount",
                    "usd_per_million": 0.5,
                },
                {
                    "region": "us-east-2",
                    "model_id": NOVA,
                    "metric": "OutputTokenCount",
                    "usd_per_million": 4.0,
                },
                {
                    "region": "us-west-2",
                    "model_id": RERANK,
                    "metric": "Invocations",
                    "usd_per_million": 1000,
                },
            ]
        ),
        "CALL_LOG_GROUP": LOG_GROUP,
        "ACCOUNT_ID": ACCOUNT,
        "BLOCK_POLICY_ARN": POLICY,
        "TOPIC_ARN": TOPIC,
        "DEPLOYMENT": "evidencelab",
    }
    env.update(overrides)
    return env


def _row(arn, model=NOVA, calls=1, input_tokens=0, output_tokens=0):
    return [
        {"field": "identity.arn", "value": arn},
        {"field": "modelId", "value": model},
        {"field": "calls", "value": str(calls)},
        {"field": "input_tokens", "value": str(input_tokens)},
        {"field": "output_tokens", "value": str(output_tokens)},
    ]


def _usd_row(arn, usd):
    """A call-log row worth ``usd`` of Nova 2 Lite output tokens."""
    return _row(arn, output_tokens=round(usd / 4.0 * MILLION))


class _Pages:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def paginate(self, **kwargs):
        self.calls.append(kwargs)
        return iter(self.pages(kwargs))


class FakeCloudWatch:
    """Answers GetMetricData with fixed sums per (metric, model ID)."""

    def __init__(self, sums, status="Complete"):
        self.sums = sums
        self.status = status
        self.paginator = _Pages(self._pages)

    def _pages(self, kwargs):
        results = []
        for q in kwargs["MetricDataQueries"]:
            metric = q["MetricStat"]["Metric"]
            key = (metric["MetricName"], metric["Dimensions"][0]["Value"])
            results.append(
                {
                    "Id": q["Id"],
                    "Values": self.sums.get(key, []),
                    "StatusCode": self.status,
                }
            )
        # Split each answer over two pages, as NextToken paging can.
        half = len(results) // 2
        return [
            {"MetricDataResults": results[:half]},
            {"MetricDataResults": results[half:]},
        ]

    def get_paginator(self, name):
        assert name == "get_metric_data"
        return self.paginator


class FakeLogs:
    """A Logs Insights query that runs for ``running`` polls, then ends."""

    def __init__(self, rows, running=1, final="Complete"):
        self.rows = rows
        self.running = running
        self.final = final
        self.started = []

    def start_query(self, **kwargs):
        self.started.append(kwargs)
        return {"queryId": "q1"}

    def get_query_results(self, queryId):
        assert queryId == "q1"
        if self.running > 0:
            self.running -= 1
            return {"status": "Running", "results": []}
        return {"status": self.final, "results": self.rows}


class FakeIam:
    def __init__(self, attached=None, refuse=()):
        self.attached = {k: list(v) for k, v in (attached or {}).items()}
        self.refuse = set(refuse)
        self.attach_calls = []

    def get_paginator(self, name):
        kind = {
            "list_attached_role_policies": "role",
            "list_attached_user_policies": "user",
        }[name]
        key = "RoleName" if kind == "role" else "UserName"
        return _Pages(
            lambda kw: [
                {
                    "AttachedPolicies": [
                        {"PolicyArn": a} for a in self.attached.get((kind, kw[key]), [])
                    ]
                }
            ]
        )

    def _attach(self, kind, name, arn):
        if name in self.refuse:
            raise ClientError({"Error": {"Code": "UnmodifiableEntity"}}, "Attach")
        self.attach_calls.append((kind, name, arn))
        self.attached.setdefault((kind, name), []).append(arn)

    def attach_role_policy(self, RoleName, PolicyArn):
        self._attach("role", RoleName, PolicyArn)

    def attach_user_policy(self, UserName, PolicyArn):
        self._attach("user", UserName, PolicyArn)


class FakeSns:
    def __init__(self):
        self.published = []

    def publish(self, **kwargs):
        self.published.append(kwargs)


class Clients:
    def __init__(self, metrics=None, logs=None, iam=None):
        metrics = metrics or {}
        logs = logs or {}
        self.cloudwatch = {
            r: FakeCloudWatch(metrics.get(r, {})) for r in ("us-east-2", "us-west-2")
        }
        self.logs = {r: logs.get(r, FakeLogs([])) for r in ("us-east-2", "us-west-2")}
        self.iam = iam or FakeIam()
        self.sns = FakeSns()
        self.asked = []

    def __call__(self, service, region):
        self.asked.append((service, region))
        if service == "cloudwatch":
            return self.cloudwatch[region]
        if service == "logs":
            return self.logs[region]
        if service == "iam":
            return self.iam
        if service == "sns":
            return self.sns
        raise AssertionError(service)


def _no_sleep(seconds):
    pass


def _spend(usd):
    """CloudWatch metrics worth ``usd`` of Nova 2 Lite output today."""
    return {"us-east-2": {("OutputTokenCount", NOVA): [usd / 4.0 * MILLION]}}


def _settings():
    return stop.Settings.from_env(_env())


class TestSettings:
    def test_settings_when_read_then_every_value_is_kept(self):
        settings = _settings()

        assert settings.evidence_lab_limit_usd == 100 and settings.other_limit_usd == 20
        assert settings.smallest_limit_usd == 20
        assert settings.regions == ["us-east-2", "us-west-2"]
        assert settings.price("us-west-2", RERANK, "Invocations") == 1000
        assert settings.price("us-east-2", "unknown-model", "InputTokenCount") == 0.0

    def test_limit_for_when_asked_then_evidence_labs_role_has_its_own_cap(self):
        settings = _settings()

        assert settings.limit_for(stop.Principal("role", APP_ROLE)) == 100
        assert settings.limit_for(stop.Principal("role", "some-other-role")) == 20
        assert settings.limit_for(stop.Principal("user", APP_ROLE)) == 20
        assert settings.limit_for(None) == 20

    def test_settings_when_one_is_missing_then_it_raises(self):
        env = _env()
        del env["OTHER_CALLER_LIMIT_USD"]

        with pytest.raises(KeyError):
            stop.Settings.from_env(env)


class TestSpendToday:
    def test_spend_when_counted_then_each_metric_is_priced_in_its_region(self):
        clients = Clients(
            metrics={
                "us-east-2": {
                    ("InputTokenCount", NOVA): [MILLION, MILLION],
                    ("OutputTokenCount", NOVA): [500_000],
                },
                "us-west-2": {("Invocations", RERANK): [2_000]},
            }
        )

        spend, _ = stop.spend_today(_settings().prices, NOW, clients)

        # 2M input at $0.50, 0.5M output at $4, 2,000 rerank calls at $1/1,000.
        assert spend == pytest.approx(1.0 + 2.0 + 2.0)

    def test_spend_when_counted_then_it_reads_from_midnight_utc_in_5_minute_sums(self):
        clients = Clients()

        stop.spend_today(_settings().prices, NOW, clients)

        call = clients.cloudwatch["us-east-2"].paginator.calls[0]
        assert (
            call["StartTime"] == datetime(2026, 11, 27, tzinfo=timezone.utc)
            and call["EndTime"] == NOW
        )
        stat = call["MetricDataQueries"][0]["MetricStat"]
        assert stat["Period"] == 300 and stat["Stat"] == "Sum"
        assert stat["Metric"]["Dimensions"] == [{"Name": "ModelId", "Value": NOVA}]

    def test_spend_when_it_is_exactly_midnight_then_it_is_zero(self):
        clients = Clients()
        midnight = datetime(2026, 11, 27, tzinfo=timezone.utc)

        assert stop.spend_today(_settings().prices, midnight, clients) == (0.0, [])
        assert clients.asked == []

    def test_metric_totals_when_over_500_metrics_then_it_asks_in_chunks(self):
        prices = [
            stop.Price("us-east-2", f"model-{i}", "InputTokenCount", 1.0)
            for i in range(501)
        ]
        cloudwatch = FakeCloudWatch({("InputTokenCount", "model-500"): [7]})

        totals = stop.metric_totals(cloudwatch, prices, NOW, NOW)

        assert [len(c["MetricDataQueries"]) for c in cloudwatch.paginator.calls] == [
            500,
            1,
        ]
        assert totals[500] == 7 and sum(totals) == 7

    def test_metric_totals_when_cloudwatch_fails_then_it_raises(self):
        prices = [stop.Price("us-east-2", "m", "InputTokenCount", 1.0)]

        with pytest.raises(RuntimeError, match="CloudWatch could not read"):
            stop.metric_totals(
                FakeCloudWatch({}, status="InternalError"), prices, NOW, NOW
            )


class TestEachCaller:
    @pytest.mark.parametrize(
        "arn, expected",
        [
            (APP, stop.Principal("role", APP_ROLE)),
            (SCRIPT_USER, stop.Principal("user", "report-builder")),
            (SSO, stop.Principal("role", "AWSReservedSSO_Admin_ab12")),
            (ROOT, None),
            (f"arn:aws:sts::{ACCOUNT}:federated-user/someone", None),
            ("arn:aws:sts::999999999999:assumed-role/other/session", None),
            ("", None),
        ],
    )
    def test_principal_for_when_given_a_caller_then_it_finds_its_role_or_user(
        self, arn, expected
    ):
        assert stop.principal_for(arn, ACCOUNT) == expected

    def test_run_query_when_it_finishes_then_rows_come_back_by_field(self):
        logs = FakeLogs([_row(APP, calls=3)], running=2)
        start = datetime(2026, 11, 27, tzinfo=timezone.utc)

        rows = stop.run_query(logs, LOG_GROUP, start, NOW, _no_sleep)

        assert rows == [
            {
                "identity.arn": APP,
                "modelId": NOVA,
                "calls": "3",
                "input_tokens": "0",
                "output_tokens": "0",
            }
        ]
        (started,) = logs.started
        assert started["logGroupName"] == LOG_GROUP
        assert started["startTime"] == int(start.timestamp()) and started[
            "endTime"
        ] == int(NOW.timestamp())
        assert "by identity.arn, modelId" in started["queryString"]

    def test_run_query_when_it_fails_then_it_raises(self):
        with pytest.raises(RuntimeError, match="ended as Failed"):
            stop.run_query(FakeLogs([], final="Failed"), LOG_GROUP, NOW, NOW, _no_sleep)

    def test_run_query_when_it_never_finishes_then_it_raises(self):
        with pytest.raises(RuntimeError, match="ended as Running"):
            stop.run_query(FakeLogs([], running=10_000), LOG_GROUP, NOW, NOW, _no_sleep)

    def test_usd_by_caller_when_read_then_each_caller_is_priced_across_regions(self):
        clients = Clients(
            logs={
                "us-east-2": FakeLogs(
                    [_row(APP, input_tokens=MILLION, output_tokens=MILLION)]
                ),
                "us-west-2": FakeLogs([_row(APP, model=RERANK, calls=500)]),
            }
        )

        usd = stop.usd_by_caller(_settings(), NOW, clients, _no_sleep)

        # $0.50 + $4 for Nova 2 Lite, $0.50 for 500 rerank calls.
        assert usd == {APP: pytest.approx(0.5 + 4.0 + 0.5)}

    def test_over_limit_when_grouped_then_only_callers_past_their_own_cap_are_kept(
        self,
    ):
        usd = {
            APP: 80.0,
            SCRIPT_USER: 30.0,
            SSO: 15.0,
            ROOT: 21.0,
            f"arn:aws:sts::{ACCOUNT}:federated-user/x": 5.0,
        }

        over = stop.over_limit(_settings(), usd)

        # The site's $80 is under its $100 cap; the $15 sign-in is under $20.
        assert over.principals == {stop.Principal("user", "report-builder"): 30.0}
        assert over.unblockable == {ROOT: 21.0}

    def test_over_limit_when_one_role_has_two_sessions_then_they_add_up(self):
        other_session = SSO.replace("someone", "someone-else")

        over = stop.over_limit(_settings(), {SSO: 15.0, other_session: 15.0})

        assert over.principals == {
            stop.Principal("role", "AWSReservedSSO_Admin_ab12"): 30.0
        }


class TestRun:
    def test_run_when_the_day_is_under_the_smaller_cap_then_the_log_is_not_read(self):
        clients = Clients(metrics=_spend(19.0))

        result = stop.run(_settings(), NOW, clients, _no_sleep)

        assert result["blocked"] == []
        assert [s for s, _ in clients.asked] == ["cloudwatch", "cloudwatch"]

    def test_run_when_another_caller_passes_20_then_only_it_is_blocked(self):
        clients = Clients(
            metrics=_spend(110.0),
            logs={
                "us-east-2": FakeLogs(
                    [_usd_row(APP, 80.0), _usd_row(SCRIPT_USER, 30.0)]
                )
            },
        )

        result = stop.run(_settings(), NOW, clients, _no_sleep)

        # The site's role spent $80 of its $100 and keeps working.
        assert result["blocked"] == ["IAM user report-builder"]
        assert clients.iam.attach_calls == [("user", "report-builder", POLICY)]
        (email,) = clients.sns.published
        assert email["TopicArn"] == TOPIC
        assert (
            email["Subject"]
            == "Evidence Lab evidencelab: Amazon Bedrock callers blocked"
        )
        assert "- IAM user report-builder: $30.00 today, cap $20.00" in email["Message"]
        assert (
            f"aws iam detach-user-policy --user-name report-builder --policy-arn {POLICY}"
            in email["Message"]
        )
        assert APP_ROLE + ":" not in email["Message"]
        assert ("sns", "us-east-2") in clients.asked

    def test_run_when_the_site_passes_100_then_its_role_is_blocked(self):
        clients = Clients(
            metrics=_spend(120.0), logs={"us-east-2": FakeLogs([_usd_row(APP, 120.0)])}
        )

        result = stop.run(_settings(), NOW, clients, _no_sleep)

        assert result["blocked"] == [f"IAM role {APP_ROLE}"]
        assert (
            f"- IAM role {APP_ROLE}: $120.00 today, cap $100.00"
            in clients.sns.published[0]["Message"]
        )

    def test_run_when_the_caller_is_already_blocked_then_no_second_email(self):
        iam = FakeIam(attached={("user", "report-builder"): [POLICY]})
        clients = Clients(
            metrics=_spend(30.0),
            logs={"us-east-2": FakeLogs([_usd_row(SCRIPT_USER, 30.0)])},
            iam=iam,
        )

        result = stop.run(_settings(), NOW, clients, _no_sleep)

        assert (
            result["blocked"] == []
            and iam.attach_calls == []
            and clients.sns.published == []
        )

    def test_run_when_some_past_their_cap_cannot_be_blocked_then_others_are_and_it_raises(
        self,
    ):
        clients = Clients(
            metrics=_spend(90.0),
            logs={
                "us-east-2": FakeLogs(
                    [
                        _usd_row(ROOT, 30.0),
                        _usd_row(SSO, 30.0),
                        _usd_row(SCRIPT_USER, 30.0),
                    ]
                )
            },
            iam=FakeIam(refuse={"AWSReservedSSO_Admin_ab12"}),
        )

        with pytest.raises(RuntimeError, match="could not be blocked"):
            stop.run(_settings(), NOW, clients, _no_sleep)

        assert clients.iam.attach_calls == [("user", "report-builder", POLICY)]
        (email,) = clients.sns.published
        assert "could NOT be blocked" in email["Message"]
        assert f"{ROOT}: can't be blocked" in email["Message"]
        assert (
            "IAM role AWSReservedSSO_Admin_ab12: UnmodifiableEntity" in email["Message"]
        )

    def test_run_when_only_unblockable_callers_are_past_their_cap_then_it_raises_without_email(
        self,
    ):
        clients = Clients(
            metrics=_spend(30.0), logs={"us-east-2": FakeLogs([_usd_row(ROOT, 30.0)])}
        )

        with pytest.raises(RuntimeError, match="could not be blocked"):
            stop.run(_settings(), NOW, clients, _no_sleep)

        # A run every minute must not email every minute; the error alarm does it once.
        assert clients.sns.published == []


def test_handler_when_called_then_it_reads_the_environment(monkeypatch):
    seen = {}

    def fake_run(settings, now, client_for):
        seen["settings"] = settings
        seen["now"] = now
        return {"spend_usd": 0.0, "blocked": [], "failed": []}

    monkeypatch.setattr(stop, "run", fake_run)
    for key, value in _env().items():
        monkeypatch.setenv(key, value)

    assert stop.handler({}, None)["blocked"] == []
    assert seen["settings"].evidence_lab_role == APP_ROLE
    assert seen["now"].tzinfo is timezone.utc
