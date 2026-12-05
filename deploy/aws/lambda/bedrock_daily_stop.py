"""The daily hard stop on Amazon Bedrock spending, run as an AWS Lambda function.

``deploy/aws/bedrock_daily_stop.tf`` packages it and runs it every few
minutes when the ``bedrock_daily_stop`` setting is on. Each run:

1. adds up the day's (UTC) use of every Bedrock model config.json lists, from
   the ``AWS/Bedrock`` CloudWatch metrics in each region Evidence Lab calls it
   in, and prices it at the model's config.json price;
2. if that total is past the smaller cap, reads the Bedrock call log in those
   regions for what each caller used today (until then no caller can be past
   its cap, so the log isn't read);
3. attaches the deployment's block policy to the IAM role or user of each
   caller past its own cap, and emails the alert addresses about each one it
   blocks.

Each caller has its own cap for the day: Evidence Lab's own role (the site
and its pipeline runs, all users together) one, every other role or user
(a person's sign-in, a script, a key) a smaller one. Callers under their cap
are never blocked, whatever the day's total. Nobody else is named.

It never removes a block. A person does, as "A daily hard stop" in
docs/admin/cloud-deployment.md describes. A failure raises, so the run shows as a Lambda error
and its error alarm emails the alert addresses.

Its settings are environment variables, set by Terraform:

- ``EVIDENCE_LAB_ROLE``: the name of Evidence Lab's own role.
- ``EVIDENCE_LAB_LIMIT_USD``: that role's cap per UTC day, in US dollars.
- ``OTHER_CALLER_LIMIT_USD``: every other caller's cap per UTC day.
- ``PRICES``: a JSON list of ``{"region", "model_id", "metric",
  "usd_per_million"}``, one per metric to count, for example a model's
  ``InputTokenCount`` at its price per million input tokens.
- ``CALL_LOG_GROUP``: the call log's log group, the same name in each region.
- ``ACCOUNT_ID``: the account, whose roles and users can be blocked.
- ``BLOCK_POLICY_ARN``: the managed policy that denies Bedrock model calls.
- ``TOPIC_ARN``: the SNS topic that emails the alert addresses.
- ``DEPLOYMENT``: the deployment's name, for the email.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

NAMESPACE = "AWS/Bedrock"
# The metrics are summed in 5-minute periods from 00:00 UTC to now.
PERIOD_SECONDS = 300
# GetMetricData takes at most 500 queries in one call.
MAX_QUERIES_PER_CALL = 500
# A call-log query that hasn't finished in this long fails the run.
QUERY_TIMEOUT_SECONDS = 40
QUERY_POLL_SECONDS = 1
# The most rows one GetQueryResults answer holds.
QUERY_ROW_LIMIT = 10000

# Each caller's use of each model today.
CALLERS_QUERY = (
    "stats count(*) as calls, sum(input.inputTokenCount) as input_tokens, "
    "sum(output.outputTokenCount) as output_tokens by identity.arn, modelId"
)

ClientFactory = Callable[[str, Optional[str]], Any]


@dataclass(frozen=True)
class Price:
    """One metric to count, and what a million of it costs."""

    region: str
    model_id: str
    metric: str
    usd_per_million: float


@dataclass(frozen=True)
class Principal:
    """An IAM role or user, which the block can be attached to."""

    kind: str  # "role" or "user"
    name: str

    def __str__(self) -> str:
        return f"IAM {self.kind} {self.name}"


@dataclass(frozen=True)
class Settings:
    evidence_lab_role: str
    evidence_lab_limit_usd: float
    other_limit_usd: float
    prices: List[Price]
    call_log_group: str
    account_id: str
    block_policy_arn: str
    topic_arn: str
    deployment: str

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        """Read the settings; a missing or malformed one raises."""
        return cls(
            evidence_lab_role=env["EVIDENCE_LAB_ROLE"],
            evidence_lab_limit_usd=float(env["EVIDENCE_LAB_LIMIT_USD"]),
            other_limit_usd=float(env["OTHER_CALLER_LIMIT_USD"]),
            prices=[Price(**p) for p in json.loads(env["PRICES"])],
            call_log_group=env["CALL_LOG_GROUP"],
            account_id=env["ACCOUNT_ID"],
            block_policy_arn=env["BLOCK_POLICY_ARN"],
            topic_arn=env["TOPIC_ARN"],
            deployment=env["DEPLOYMENT"],
        )

    @property
    def regions(self) -> List[str]:
        return sorted({p.region for p in self.prices})

    @property
    def smallest_limit_usd(self) -> float:
        return min(self.evidence_lab_limit_usd, self.other_limit_usd)

    def limit_for(self, principal: Optional[Principal]) -> float:
        """The day's cap for a caller: Evidence Lab's role, or anyone else."""
        if principal == Principal("role", self.evidence_lab_role):
            return self.evidence_lab_limit_usd
        return self.other_limit_usd

    def price(self, region: str, model_id: str, metric: str) -> float:
        """US dollars per million of ``metric``; 0 for a model not priced."""
        for p in self.prices:
            if (p.region, p.model_id, p.metric) == (region, model_id, metric):
                return p.usd_per_million
        return 0.0


def start_of_day(now: datetime) -> datetime:
    """00:00 UTC of ``now``'s day."""
    return now.astimezone(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )


# --- Counting the day's spending ----------------------------------------------


def _metric_query(index: int, price: Price) -> Dict[str, Any]:
    return {
        "Id": f"m{index}",
        "MetricStat": {
            "Metric": {
                "Namespace": NAMESPACE,
                "MetricName": price.metric,
                "Dimensions": [{"Name": "ModelId", "Value": price.model_id}],
            },
            "Period": PERIOD_SECONDS,
            "Stat": "Sum",
        },
        "ReturnData": True,
    }


def metric_totals(
    cloudwatch: Any, prices: Sequence[Price], start: datetime, end: datetime
) -> List[float]:
    """Each price's metric summed from ``start`` to ``end``, in order."""
    totals = [0.0] * len(prices)
    paginator = cloudwatch.get_paginator("get_metric_data")
    for first in range(0, len(prices), MAX_QUERIES_PER_CALL):
        chunk = range(first, min(first + MAX_QUERIES_PER_CALL, len(prices)))
        queries = [_metric_query(i, prices[i]) for i in chunk]
        pages = paginator.paginate(
            MetricDataQueries=queries, StartTime=start, EndTime=end
        )
        for page in pages:
            for result in page["MetricDataResults"]:
                if result.get("StatusCode") == "InternalError":
                    raise RuntimeError(
                        f"CloudWatch could not read {result['Id']}: "
                        f"{result.get('Messages')}"
                    )
                totals[int(result["Id"][1:])] += sum(result["Values"])
    return totals


def spend_today(
    prices: Sequence[Price], now: datetime, client_for: ClientFactory
) -> Tuple[float, List[Dict[str, Any]]]:
    """The day's spend in US dollars, and what each metric added to it."""
    start = start_of_day(now)
    if now <= start:
        return 0.0, []
    items: List[Dict[str, Any]] = []
    for region in sorted({p.region for p in prices}):
        here = [p for p in prices if p.region == region]
        totals = metric_totals(client_for("cloudwatch", region), here, start, now)
        for price, amount in zip(here, totals):
            items.append(
                {
                    "region": region,
                    "model_id": price.model_id,
                    "metric": price.metric,
                    "amount": amount,
                    "usd": amount * price.usd_per_million / 1_000_000,
                }
            )
    return sum(i["usd"] for i in items), items


# --- What each caller used today ------------------------------------------------


def principal_for(arn: str, account_id: str) -> Optional[Principal]:
    """The IAM role or user behind a caller's ARN, if the block can reach it.

    A role's sessions (``arn:aws:sts::<account>:assumed-role/<role>/<session>``)
    are blocked through the role, and a user (``arn:aws:iam::<account>:user/
    <path>/<name>``) directly. The account's root user, federated users and
    callers from other accounts can't be blocked with an IAM policy here.
    """
    parts = arn.split(":", 5)
    if len(parts) != 6 or parts[4] != account_id:
        return None
    service, resource = parts[2], parts[5]
    if service == "sts" and resource.startswith("assumed-role/"):
        return Principal("role", resource.split("/")[1])
    if service == "iam" and resource.startswith("user/"):
        return Principal("user", resource.rsplit("/", 1)[1])
    return None


def run_query(
    logs: Any,
    log_group: str,
    start: datetime,
    end: datetime,
    sleep: Callable[[float], None],
) -> List[Dict[str, str]]:
    """Run ``CALLERS_QUERY`` on the call log; its rows as field -> value."""
    query_id = logs.start_query(
        logGroupName=log_group,
        startTime=int(start.timestamp()),
        endTime=int(end.timestamp()),
        queryString=CALLERS_QUERY,
        limit=QUERY_ROW_LIMIT,
    )["queryId"]
    waited = 0.0
    while True:
        answer = logs.get_query_results(queryId=query_id)
        status = answer["status"]
        if status == "Complete":
            return [{f["field"]: f["value"] for f in row} for row in answer["results"]]
        if status not in ("Scheduled", "Running") or waited >= QUERY_TIMEOUT_SECONDS:
            raise RuntimeError(f"The call log query in {log_group} ended as {status}.")
        sleep(QUERY_POLL_SECONDS)
        waited += QUERY_POLL_SECONDS


def _row_usd(settings: Settings, region: str, row: Mapping[str, str]) -> float:
    model = row.get("modelId", "")
    amounts = {
        "InputTokenCount": float(row.get("input_tokens") or 0),
        "OutputTokenCount": float(row.get("output_tokens") or 0),
        "Invocations": float(row.get("calls") or 0),
    }
    return sum(
        amount * settings.price(region, model, metric) / 1_000_000
        for metric, amount in amounts.items()
    )


def usd_by_caller(
    settings: Settings,
    now: datetime,
    client_for: ClientFactory,
    sleep: Callable[[float], None],
) -> Dict[str, float]:
    """What each caller (by its ARN as logged) used today, in US dollars."""
    start = start_of_day(now)
    usd: Dict[str, float] = {}
    for region in settings.regions:
        rows = run_query(
            client_for("logs", region), settings.call_log_group, start, now, sleep
        )
        for row in rows:
            arn = row.get("identity.arn", "")
            usd[arn] = usd.get(arn, 0.0) + _row_usd(settings, region, row)
    return usd


@dataclass
class OverLimit:
    """The callers past their caps today."""

    principals: Dict[Principal, float]  # role or user -> US dollars today
    unblockable: Dict[str, float]  # caller ARN -> US dollars today


def over_limit(settings: Settings, usd: Mapping[str, float]) -> OverLimit:
    """Group callers by role or user and keep those past their own cap."""
    by_principal: Dict[Principal, float] = {}
    unblockable: Dict[str, float] = {}
    for arn, amount in usd.items():
        principal = principal_for(arn, settings.account_id)
        if principal is None:
            unblockable[arn] = unblockable.get(arn, 0.0) + amount
        else:
            by_principal[principal] = by_principal.get(principal, 0.0) + amount
    return OverLimit(
        principals={p: v for p, v in by_principal.items() if v > settings.limit_for(p)},
        unblockable={
            a: v for a, v in unblockable.items() if v > settings.other_limit_usd
        },
    )


# --- Blocking ------------------------------------------------------------------


def _attached(iam: Any, principal: Principal, policy_arn: str) -> bool:
    if principal.kind == "role":
        pages = iam.get_paginator("list_attached_role_policies").paginate(
            RoleName=principal.name
        )
    else:
        pages = iam.get_paginator("list_attached_user_policies").paginate(
            UserName=principal.name
        )
    return any(
        p["PolicyArn"] == policy_arn for page in pages for p in page["AttachedPolicies"]
    )


def _attach(iam: Any, principal: Principal, policy_arn: str) -> None:
    if principal.kind == "role":
        iam.attach_role_policy(RoleName=principal.name, PolicyArn=policy_arn)
    else:
        iam.attach_user_policy(UserName=principal.name, PolicyArn=policy_arn)


def block(
    iam: Any, over: OverLimit, policy_arn: str
) -> Tuple[List[Principal], List[str]]:
    """Attach the block to each role or user past its cap that lacks it.

    Returns the principals blocked now, and an error for each caller past its
    cap that could not be blocked. Every caller is tried, even after one fails.
    """
    blocked: List[Principal] = []
    failed = [
        f"{arn}: can't be blocked with an IAM policy in this account (the root "
        "user, a federated user or another account)"
        for arn in sorted(over.unblockable)
    ]
    for principal in sorted(over.principals, key=str):
        try:
            if not _attached(iam, principal, policy_arn):
                _attach(iam, principal, policy_arn)
                blocked.append(principal)
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code", "error")
            failed.append(f"{principal}: {code}")
    return blocked, failed


# --- Telling someone -----------------------------------------------------------


def _remove_command(principal: Principal, policy_arn: str) -> str:
    kind = principal.kind
    return (
        f"aws iam detach-{kind}-policy --{kind}-name {principal.name} "
        f"--policy-arn {policy_arn}"
    )


def message(
    settings: Settings,
    spend: float,
    blocked: Sequence[Principal],
    failed: Sequence[str],
    over: OverLimit,
) -> Tuple[str, str]:
    """The email's subject and text."""
    subject = f"Evidence Lab {settings.deployment}: Amazon Bedrock callers blocked"
    lines = [
        f"Amazon Bedrock spending today (UTC) is ${spend:,.2f}. These callers "
        "passed their own daily cap and can no longer call Bedrock models:",
    ]
    lines += [
        f"- {p}: ${over.principals[p]:,.2f} today, cap "
        f"${settings.limit_for(p):,.2f}"
        for p in blocked
    ]
    lines.append("")
    if failed:
        lines.append(
            "These are past their cap but could NOT be blocked; stop them by hand:"
        )
        lines += [f"- {f}" for f in failed]
        lines.append("")
    lines += [
        f"The caps: Evidence Lab's own role ({settings.evidence_lab_role}) "
        f"${settings.evidence_lab_limit_usd:,.2f} a day, any other role or "
        f"user ${settings.other_limit_usd:,.2f} a day. The call log, log group "
        f"{settings.call_log_group}, shows every caller.",
        "",
        "To remove a block, first raise that caller's cap or wait for 00:00 UTC, "
        "or it is blocked again at the next check. Then run this in AWS "
        "CloudShell in this account:",
    ]
    lines += [_remove_command(p, settings.block_policy_arn) for p in blocked]
    return subject, "\n".join(lines)


# --- One run --------------------------------------------------------------------


def _boto_client(service: str, region: Optional[str]) -> Any:
    return boto3.client(service, region_name=region)


def run(
    settings: Settings,
    now: datetime,
    client_for: ClientFactory,
    sleep: Callable[[float], None] = time.sleep,
) -> Dict[str, Any]:
    """One check: count, and block each caller past its own cap."""
    spend, items = spend_today(settings.prices, now, client_for)
    logger.info(json.dumps({"spend_usd": round(spend, 4), "items": items}))
    if spend <= settings.smallest_limit_usd:
        return {"spend_usd": spend, "blocked": [], "failed": []}

    usd = usd_by_caller(settings, now, client_for, sleep)
    logger.info(json.dumps({"usd_by_caller": usd}))
    over = over_limit(settings, usd)
    blocked, failed = block(client_for("iam", None), over, settings.block_policy_arn)
    # Email when someone is newly blocked. A caller that can't be blocked
    # fails every run instead, which the error alarm emails about once.
    if blocked:
        subject, text = message(settings, spend, blocked, failed, over)
        client_for("sns", settings.topic_arn.split(":")[3]).publish(
            TopicArn=settings.topic_arn, Subject=subject, Message=text
        )
    if failed:
        raise RuntimeError(
            "Past their cap but could not be blocked: " + "; ".join(failed)
        )
    return {"spend_usd": spend, "blocked": [str(p) for p in blocked], "failed": failed}


def handler(event: Any, context: Any) -> Dict[str, Any]:
    """Lambda entry point."""
    settings = Settings.from_env(os.environ)
    return run(settings, datetime.now(timezone.utc), _boto_client)
