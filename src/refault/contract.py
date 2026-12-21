"""Contract v1 between the open source core and anything built on it.

Data models generate the JSON Schemas in schemas/; the protocols are the only
Python seams. Timestamps are integer nanoseconds since
the Unix epoch, taken from MCAP log_time, and are never floats. In JSON they
are strings, because they do not fit in a double.
"""
from __future__ import annotations

import re
from enum import Enum
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, PlainSerializer, WithJsonSchema, model_validator

NS = "^(0|[1-9][0-9]{0,19})$"


def _ns(v: Any) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, str)):
        raise ValueError("timestamp must be an integer or a string of digits")
    if isinstance(v, str) and not re.fullmatch(NS, v):
        raise ValueError("timestamp must be a string of digits")
    if not 0 <= int(v) < 2**64:
        raise ValueError("timestamp is out of the uint64 range")
    return int(v)


TimeNs = Annotated[
    int,
    BeforeValidator(_ns),
    PlainSerializer(str, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": NS}),
]
Sha256 = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Slug = Annotated[str, Field(pattern="^[a-z0-9][a-z0-9._-]{0,127}$")]


class Model(BaseModel):
    """Input documents. Unknown fields are refused, so a typo or a newer job fails loudly."""
    model_config = ConfigDict(extra="forbid", frozen=True)


class Output(BaseModel):
    """Result documents. Unknown fields are ignored, so v1 can gain optional fields."""
    model_config = ConfigDict(extra="ignore", frozen=True)


# ---------- 1. Test case: written by people, stored in the robot's repo ----------
class Recording(Model):
    uri: str = Field(description="file path, https:// or s3:// location of an MCAP file")
    sha256: Sha256


class Clip(Model):
    start_ns: TimeNs
    end_ns: TimeNs

    @model_validator(mode="after")
    def _ordered(self):
        if self.end_ns <= self.start_ns:
            raise ValueError("clip end_ns must be after start_ns")
        return self


class Stack(Model):
    image: str = Field(description="container image, overridable per run with the candidate build")
    command: list[str]
    env: dict[str, str] = {}


class Check(Model):
    id: Slug
    uses: str = Field(description="checker name, for example core/max_gap or acme/lane_error")
    topic: str | None = None
    params: dict[str, Any] = {}


class TestCase(Model):
    __test__ = False
    schema_version: Literal["testcase/v1"] = "testcase/v1"
    id: Slug
    title: str
    recording: Recording
    clip: Clip | None = None
    inputs: list[str] = Field(min_length=1, description="topics replayed into the stack")
    outputs: list[str] = Field(min_length=1, description="topics recorded from the stack")
    stack: Stack
    checks: list[Check] = Field(min_length=1)
    timeout_s: int = Field(default=600, gt=0)
    viewers: dict[str, dict[str, Any]] = Field(
        default={}, description="settings per viewer plugin, for example foxglove: {layout_id: ...}")
    labels: dict[str, str] = Field(default={}, description="free-form; the core never interprets them")

    @model_validator(mode="after")
    def _consistent(self):
        ids = [c.id for c in self.checks]
        if len(ids) != len(set(ids)):
            raise ValueError("check ids must be unique within a test case")
        both = set(self.inputs) & set(self.outputs)
        if both:
            raise ValueError(f"topics cannot be both replayed and recorded: {sorted(both)}")
        return self


# ---------- 2. Job: one attempt at one test ----------
class ReplayWork(Model):
    """Handled by the core."""
    kind: Literal["replay"] = "replay"
    case: TestCase
    candidate_image: str | None = Field(default=None, description="replaces case.stack.image")

    @property
    def test_id(self) -> str:
        return self.case.id


class ContainerWork(Model):
    """Any other test tool. The caller runs the container and reads its JUnit file.

    The container writes to the directory named by REFAULT_OUT.
    """
    kind: Literal["container"] = "container"
    test_id: Slug
    image: str
    command: list[str]
    env: dict[str, str] = {}
    junit_path: str = Field(default="junit.xml", description="relative to REFAULT_OUT")
    timeout_s: int = Field(default=600, gt=0)
    labels: dict[str, str] = {}


class JobSpec(Model):
    schema_version: Literal["job/v1"] = "job/v1"
    run_id: str
    job_id: str
    attempt: int = Field(default=1, ge=1)
    work: Annotated[ReplayWork | ContainerWork, Field(discriminator="kind")]
    revision: str | None = Field(default=None, description="git commit under test")


# ---------- 3. Result: written by the core, read by everyone ----------
class Status(str, Enum):
    passed = "passed"
    failed = "failed"    # the robot code did the wrong thing
    error = "error"      # the test could not be judged: crash, timeout, bad file


class Finding(Output):
    """One moment worth looking at. This is what a Foxglove link points to."""
    message: str
    at_ns: TimeNs
    end_ns: TimeNs | None = None
    topic: str | None = None
    observed: float | None = None
    limit: float | None = None

    @model_validator(mode="after")
    def _ordered(self):
        if self.end_ns is not None and self.end_ns < self.at_ns:
            raise ValueError("finding end_ns is before at_ns")
        return self


class CheckResult(Output):
    check_id: str = Field(min_length=1)
    status: Status
    message: str | None = None
    findings: list[Finding] = []
    metrics: dict[str, float] = {}

    @model_validator(mode="after")
    def _explained(self):
        if self.status is Status.failed and not (self.findings or self.message):
            raise ValueError("a failed check must have a finding or a message")
        return self


class Artifact(Output):
    kind: str = Field(description="output_mcap, log, junit, or a downstream kind")
    uri: str
    sha256: Sha256
    viewer_refs: dict[str, str] = Field(
        default={}, description="where each viewer holds this file, for example foxglove: <recording key>")


class Link(Output):
    provider: str = Field(description="viewer plugin that made the link, for example foxglove")
    label: str
    url: str
    check_id: str | None = None
    at_ns: TimeNs | None = None


class JobResult(Output):
    schema_version: Literal["result/v1"] = "result/v1"
    run_id: str
    job_id: str
    attempt: int = Field(ge=1)
    test_id: Slug
    work_sha256: Sha256 = Field(description="hash of the canonical JSON of the job's work")
    origin: Literal["core", "junit"] = Field(description="junit results carry no timestamps")
    producer: str = Field(description="tool and version, for example refault/0.1.0")
    image_digest: str | None = None
    revision: str | None = None
    started_ns: TimeNs
    finished_ns: TimeNs
    status: Status
    error: str | None = None
    checks: list[CheckResult]
    artifacts: list[Artifact] = []
    links: list[Link] = []

    @model_validator(mode="after")
    def _rolled_up(self):
        if self.finished_ns < self.started_ns:
            raise ValueError("finished_ns is before started_ns")
        if self.origin == "core" and any(c.status is Status.failed and not c.findings for c in self.checks):
            raise ValueError("the core must give every failed check a timestamped finding")
        got = {c.status for c in self.checks}
        if self.error or Status.error in got:
            want = Status.error
        elif Status.failed in got:
            want = Status.failed
        else:
            want = Status.passed
        if self.status is not want:
            raise ValueError(f"status is {self.status.value}, checks say {want.value}")
        if want is Status.error and not self.error:
            raise ValueError("an error result must say what went wrong")
        if not self.checks and not self.error:
            raise ValueError("a result with no checks must be an error")
        return self


# ---------- 4. Python seams: what a downstream package may implement ----------
@runtime_checkable
class Checker(Protocol):
    """Judges one check. Must be a pure function of the files it is given."""
    name: str

    def check(self, check: Check, output: Path, source: Path) -> CheckResult: ...


@runtime_checkable
class ArtifactStore(Protocol):
    def fetch(self, uri: str, dest: Path) -> Path: ...
    def put(self, src: Path, key: str) -> str: ...


@runtime_checkable
class Publisher(Protocol):
    """Makes a result viewable somewhere and returns it with links added.

    Must not change any status. A publishing failure is a warning, not a test failure.
    """

    def publish(self, case: TestCase, result: JobResult, workdir: Path) -> JobResult: ...


# Seams are found through standard Python entry points in these groups.
ENTRY_POINT_GROUPS = {
    "refault.checkers": Checker,
    "refault.stores": ArtifactStore,
    "refault.publishers": Publisher,
}
EXIT_CODES = {Status.passed: 0, Status.failed: 1, Status.error: 2}
