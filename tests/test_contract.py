import json, tempfile, unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import jsonschema
from mcap.reader import make_reader
from mcap.writer import Writer
from pydantic import ValidationError

from refault import contract as c
from refault import foxglove_links as fl

T0 = 1_766_350_000_123_456_789
H = "a" * 64


def write_mcap(path, times):
    with open(path, "wb") as f:
        w = Writer(f); w.start()
        ch = w.register_channel("/cmd_vel", "json", 0)
        for t in times:
            w.add_message(ch, log_time=t, publish_time=t, data=b"{}")
        w.finish()


class MaxGap:
    name = "core/max_gap"

    def check(self, check, output, source):
        limit, prev, bad, worst = check.params["max_gap_ms"], None, [], 0.0
        with open(output, "rb") as f:
            for _, _, m in make_reader(f).iter_messages(topics=[check.topic]):
                if prev is not None:
                    gap = (m.log_time - prev) / 1e6
                    worst = max(worst, gap)
                    if gap > limit:
                        bad.append(c.Finding(message="gap", at_ns=prev, end_ns=m.log_time, topic=check.topic, observed=gap, limit=limit))
                prev = m.log_time
        return c.CheckResult(check_id=check.id, status="failed" if bad else "passed", findings=bad, metrics={"max_gap_ms": worst})


def case(**kw):
    d = dict(id="dock-stall-0142", title="Stops commanding near dock", recording=dict(uri="s3://field/a.mcap", sha256=H),
             inputs=["/scan", "/odom"], outputs=["/cmd_vel"], stack=dict(image="nav:main", command=["ros2", "launch", "nav", "nav.launch.py"]),
             checks=[dict(id="cmd-vel-gap", uses="core/max_gap", topic="/cmd_vel", params={"max_gap_ms": 200})])
    return c.TestCase.model_validate({**d, **kw})


def result(checks, status, origin="core", **kw):
    return c.JobResult(run_id="r1", job_id="j1", attempt=1, test_id="dock-stall-0142", work_sha256=H, producer="refault/0.1.0",
                       started_ns=T0, finished_ns=T0 + 5, status=status, checks=checks, origin=origin, **kw)


class Tests(unittest.TestCase):
    def test_end_to_end_mcap_to_link(self):
        ms = 1_000_000
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "o.mcap"
            write_mcap(p, [T0, T0 + 100 * ms, T0 + 700 * ms, T0 + 800 * ms])
            r = MaxGap().check(case().checks[0], p, p)
        self.assertEqual((r.status, len(r.findings), r.findings[0].at_ns), (c.Status.failed, 1, T0 + 100 * ms))
        url = fl.failure_link(fl.recording_key("r1", "j1", 1), r.findings[0].at_ns)
        q = parse_qs(urlsplit(url).query)
        self.assertEqual(q["ds.recordingKey"], ["refault/r1/j1/1"])
        self.assertTrue(q["time"][0].endswith(".223456789Z"), q["time"])

    def test_json_round_trip_keeps_nanoseconds(self):
        f = c.Finding(message="x", at_ns=T0)
        raw = json.loads(f.model_dump_json())
        self.assertEqual(raw["at_ns"], str(T0))
        self.assertEqual(c.Finding.model_validate(raw).at_ns, T0)
        self.assertNotEqual(int(float(T0)), T0)  # why these are strings

    def test_documents_match_published_schema(self):
        r = result([c.CheckResult(check_id="a", status="passed")], "passed")
        for m in (case(), c.JobSpec(run_id="r", job_id="j", work=c.ReplayWork(case=case())), r):
            jsonschema.Draft202012Validator(type(m).model_json_schema(mode="serialization")).validate(json.loads(m.model_dump_json()))

    def test_committed_schemas_match_models(self):
        folder = Path(__file__).resolve().parent.parent / "schemas"
        for name, model in {"testcase.v1": c.TestCase, "job.v1": c.JobSpec, "result.v1": c.JobResult}.items():
            committed = json.loads((folder / f"{name}.schema.json").read_text(encoding="utf-8"))
            self.assertEqual(committed, model.model_json_schema(mode="serialization"),
                             "run python scripts/generate_schemas.py")

    def test_rejects(self):
        ok = c.CheckResult(check_id="a", status="passed")
        for fn in (
            lambda: case(typo=1),
            lambda: case(outputs=["/scan"]),
            lambda: case(clip=dict(start_ns=5, end_ns=5)),
            lambda: c.CheckResult(check_id="a", status="failed"),
            lambda: result([ok], "failed"),
            lambda: result([c.CheckResult(check_id="a", status="failed", message="no time")], "failed"),
            lambda: result([], "passed"),
            lambda: result([ok], "error"),
            lambda: c.Finding(message="x", at_ns=1.5),
        ):
            with self.assertRaises(ValidationError):
                fn()
        result([ok], "error", error="stack exited 139")

    def test_results_tolerate_new_fields_but_inputs_do_not(self):
        raw = json.loads(result([c.CheckResult(check_id="a", status="passed")], "passed").model_dump_json())
        c.JobResult.model_validate({**raw, "added_later": 1})
        job = json.loads(c.JobSpec(run_id="r", job_id="j", work=c.ReplayWork(case=case())).model_dump_json())
        with self.assertRaises(ValidationError):
            c.JobSpec.model_validate({**job, "added_later": 1})

    def test_viewer_is_replaceable(self):
        a = c.Artifact(kind="output_mcap", uri="s3://x", sha256=H, viewer_refs={"foxglove": "k", "other": "7"})
        self.assertEqual(a.viewer_refs["other"], "7")
        with self.assertRaises(ValidationError):
            c.Link(label="x", url="https://x")  # provider is never assumed

    def test_seams(self):
        self.assertIsInstance(MaxGap(), c.Checker)


if __name__ == "__main__":
    unittest.main()
