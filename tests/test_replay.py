import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

from replay import read_log, replay, Limits, Sample
from timeline import render

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"
STOPPED = [(0, 0, 0), (100, 0, 0)]


def check(data, **limits):
    text = "time_ms,run,rpm\n" + "".join(f"{t},{cmd},{rpm}\n" for t, cmd, rpm in data)
    return replay(read_log(io.StringIO(text)), Limits(**limits))


def example(name):
    with (EX / (name + ".csv")).open() as f:
        return read_log(f)


class StateTest(unittest.TestCase):
    def test_two_matched_edges_with_chatter(self):
        r = replay(example("cycle"))
        self.assertEqual(r["verdict"], "pass")
        self.assertEqual([(e["first_sample_ms"], e["latency_ms"]) for e in r["events"]],
                         [(500, 400), (1300, 400)])

    def test_exact_thresholds_and_both_deadlines(self):
        r = check(STOPPED + [(200,1,900),(300,1,900),(400,0,100),(500,0,100)],
                  start_ms=100, stop_ms=100)
        self.assertEqual(r["confirmed"], 2)
        self.assertEqual(r["verdict"], "pass")

    def test_irregular_samples_not_counts(self):
        r = check(STOPPED + [(200,1,910),(205,1,950),(299,1,980),(300,1,990)])
        self.assertEqual(r["events"][0]["at_ms"], 300)

    def test_deadband_keeps_confirmed_state(self):
        r = check(STOPPED + [(200,1,950),(300,1,980),(400,1,500),
                             (500,1,500),(600,0,90),(700,0,70)])
        self.assertEqual(r["verdict"], "pass")

    def test_no_pretrigger_credit(self):
        r = check(STOPPED + [(200,0,900),(250,1,940),(300,1,1000),(350,1,980)])
        self.assertEqual(r["events"][0]["latency_ms"], 100)

    def test_timeout_and_recovery_are_both_retained(self):
        r = replay(example("late"))
        self.assertEqual(r["verdict"], "fail")
        self.assertEqual([(e["outcome"],e["at_ms"]) for e in r["events"]],
                         [("timeout",700),("recovered",800),("confirmed",1400)])

    def test_one_ms_late_between_samples(self):
        r = check(STOPPED + [(200,1,0),(201,1,950),(301,1,960)], start_ms=100)
        self.assertEqual(r["events"][0]["at_ms"], 300)
        self.assertEqual(r["verdict"], "fail")

    def test_stop_timeout(self):
        r = check([(0,1,980),(100,1,980),(200,0,600),(300,0,110)], stop_ms=100)
        self.assertEqual((r["events"][0]["kind"],r["verdict"]), ("stop","fail"))

    def test_gap_does_not_create_timeout(self):
        r = replay(example("gap"))
        self.assertEqual(r["gaps_ms"], [[400,800]])
        self.assertEqual(r["verdict"], "review")
        self.assertEqual(r["confirmed"], 1)

    def test_gap_after_deadline_does_not_erase_failure(self):
        r = check(STOPPED + [(200,1,0),(300,1,0),(500,1,0)],start_ms=100)
        self.assertEqual(r["verdict"], "fail")

    def test_origin_missing_after_gap(self):
        r = check(STOPPED + [(201,1,950),(301,1,960)])
        self.assertEqual(r["events"][0]["outcome"], "unknown_origin")
        self.assertEqual(r["verdict"], "review")

    def test_reversed_before_confirmation(self):
        r = check(STOPPED + [(200,1,950),(250,0,20),(350,0,10)])
        self.assertEqual([e["outcome"] for e in r["events"]],["reversed","already_at_target"])
        self.assertEqual(r["verdict"], "review")

    def test_truncated(self):
        r = check(STOPPED + [(200,1,900),(299,1,920)])
        self.assertEqual(r["events"][0]["outcome"],"truncated")
        self.assertEqual(r["verdict"],"review")

    def test_empty_workload_is_not_a_pass(self):
        self.assertEqual(check(STOPPED)["verdict"],"review")

    def test_uncommanded_motion(self):
        r = check(STOPPED + [(200,0,950),(300,0,950)])
        self.assertEqual(r["verdict"],"fail")
        self.assertEqual(r["events"][0]["outcome"],"mismatch")

    def test_dropout_after_start(self):
        r = check(STOPPED + [(200,1,980),(300,1,970),(400,1,20),(500,1,20)])
        self.assertEqual(r["confirmed"],1)
        self.assertEqual(r["verdict"],"fail")

    def test_timestamp_translation(self):
        for name in ("cycle","gap","late"):
            base = example(name)
            t0 = 10**12 - 1500
            shifted = [Sample(p.ms+t0,p.command,p.rpm) for p in base]
            result = replay(shifted)
            self.assertEqual(result["verdict"],replay(base)["verdict"])
            self.assertEqual([e["at_ms"]-t0 for e in result["events"]],
                             [e["at_ms"] for e in replay(base)["events"]])

    def test_deadline_sweep_against_closed_form(self):
        # Stable feedback begins at each possible 10 ms offset and never drops.
        for delay in range(0, 601, 10):
            for budget in (100, 250, 500):
                samples = [(t, int(t>=110), 1000 if t>=110+delay else 0)
                           for t in range(0, 901, 10)]
                result = check(samples, start_ms=budget)
                self.assertEqual(result["verdict"],"pass" if delay+100<=budget else "fail")


class InputTest(unittest.TestCase):
    def test_invalid_cell(self):
        for invalid in ["-5","inf","NaN","1e1000","","=2+2","0,1"]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                check(STOPPED+[(200,1,invalid)])

    def test_time_and_command_validation(self):
        for row in [(100,1,50),(99,1,50),(101,2,0),("1.5",0,0),(-1,1,0)]:
            with self.assertRaises(ValueError):
                check(STOPPED+[row])

    def test_bad_header_short_and_large_files(self):
        with self.assertRaises(ValueError):
            read_log(io.StringIO("ms,code,velocity\n"))
        with self.assertRaises(ValueError):
            check(STOPPED[:1])
        with self.assertRaises(ValueError):
            check([(i,0,0) for i in range(20001)])

    def test_unusable_settings(self):
        for bad in [dict(dwell_ms=0),dict(max_gap_ms=0),dict(stop_ms=99),
                    dict(on_rpm=100),dict(off_rpm=-1),dict(start_ms=10.5)]:
            with self.assertRaises(ValueError):
                Limits(**bad)


class IntegrationTest(unittest.TestCase):
    def test_artifacts_match_cli_and_are_valid(self):
        with tempfile.TemporaryDirectory() as temp:
            for name,code in [("cycle",0),("late",1),("gap",3)]:
                output = Path(temp)/(name+".svg")
                proc = subprocess.run([sys.executable, ROOT/"replay.py", EX/(name+".csv"),
                                       "--svg", output], capture_output=True,text=True)
                self.assertEqual(proc.returncode,code,proc.stderr)
                self.assertEqual(json.loads(proc.stdout),json.loads((EX/(name+".json")).read_text()))
                self.assertEqual(output.read_text(),(EX/(name+".svg")).read_text())
                self.assertTrue(ET.parse(output).getroot().tag.endswith("svg"))

    def test_plot_gap_has_no_interpolated_line(self):
        rows = example("gap")
        chart = ET.fromstring(render(rows, replay(rows)))
        lines = [line for line in chart if line.tag.endswith("line")
                 and line.get("stroke-width")=="2.6"]
        self.assertEqual(len(lines), len(rows)-2)

    def test_invalid_cli_and_output_collision(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp)/"input.csv"
            file.write_text("invalid header")
            for args in [[file], [EX/"cycle.csv","--svg",file],
                         [EX/"cycle.csv","--max-gap-ms","0"]]:
                proc = subprocess.run([sys.executable, ROOT/"replay.py", *args],capture_output=True)
                self.assertEqual(proc.returncode,2)
                self.assertFalse(proc.stdout)
            self.assertEqual(file.read_text(),"invalid header")
