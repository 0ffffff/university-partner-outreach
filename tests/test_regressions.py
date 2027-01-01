"""Regression tests. No network, no real agents: python3 -m unittest discover tests"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/university-partner-outreach/scripts"
CAMPAIGN = ROOT / "skills/university-partner-outreach-campaign/scripts"
sys.path.insert(0, str(SCRIPTS))

from filter_candidates import geo_verdict  # noqa: E402
from harvest_company_site import parse_people_from_text  # noqa: E402
from harvest_serp_batch import parse_people  # noqa: E402

HEADER = "First Name,Last Name,Title,Company Name,Email\n"


class TempDirTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("OUTREACH_")}
        self.env["OUTREACH_NO_TUI"] = "1"

    def run_cmd(self, *cmd, **kw):
        kw.setdefault("env", self.env)
        return subprocess.run(
            [str(c) for c in cmd], capture_output=True, text=True,
            stdin=subprocess.DEVNULL, **kw,
        )


class NameParsing(unittest.TestCase):
    def serp(self, title, snippet=""):
        found = parse_people("Acme", "acme.example", {"title": title, "snippet": snippet}, "q")
        return [(p["first_name"], p["last_name"], p["title"]) for p in found]

    def test_result_titles(self):
        cases = {
            "Jane Doe - Director, Partnerships - Acme | LinkedIn": ("Jane", "Doe", "Director, Partnerships"),
            "Mary McDonald - University Recruiter - Acme | LinkedIn": ("Mary", "McDonald", "University Recruiter"),
            "José Ortuño - Campus Recruiting Manager - Acme": ("José", "Ortuño", "Campus Recruiting Manager"),
            "Alex van Ryn - Partner Manager - Acme": ("Alex", "van Ryn", "Partner Manager"),
            "Sean O'Brien, MBA - Head of Alliances - Acme": ("Sean", "O'Brien", "Head of Alliances"),
        }
        for title, want in cases.items():
            with self.subTest(title):
                self.assertEqual(self.serp(title), [want])

    def test_non_people(self):
        for title in (
            "Acme Names New Vice President - Business Wire",
            "University Recruiting - Manager - Acme",
            "Jane Doe - Acme | LinkedIn",
        ):
            with self.subTest(title):
                self.assertEqual(self.serp(title), [])

    def test_snippet_and_location(self):
        self.assertEqual(
            self.serp("Acme news", "We spoke to Jane Doe, Director of Partnerships at Acme."),
            [("Jane", "Doe", "Director of Partnerships at Acme")],
        )
        row = parse_people("Acme", "a.example", {
            "title": "Jane Doe - Director - Acme",
            "snippet": "Experience: Acme · Location: Berlin, Germany · 500+ connections",
        }, "q")[0]
        self.assertEqual(row["location"], "Berlin, Germany")

    def test_site_text(self):
        def names(text):
            return [(p["first_name"], p["last_name"])
                    for p in parse_people_from_text(text, "u", "Acme", "acme.example")]
        self.assertEqual(names("Robert Smith Jr, Director of Partnerships"), [("Robert", "Smith")])
        self.assertEqual(names("Anna de Vries, Director of Partnerships"), [("Anna", "de Vries")])
        self.assertEqual(names("Contact Sales, Director of Partnerships"), [])
        self.assertEqual(
            names("Our Team Jane Doe Chief Executive Officer Learn more Bob Lee VP, Sales Learn more"),
            [("Jane", "Doe"), ("Bob", "Lee")],
        )


class Geography(unittest.TestCase):
    def test_verdicts(self):
        for location, want in {
            "Berlin, Germany": "non_us", "London": "non_us", "Austin, TX": "us",
            "Albuquerque, New Mexico": "us", "Paris, Texas": "us", "": "unknown",
            "Berlin, DE": "unknown", "Dublin, CA": "unknown",
        }.items():
            with self.subTest(location):
                self.assertEqual(geo_verdict("Partner Manager", location, ""), want)
        self.assertEqual(geo_verdict("Partner Manager, EMEA", "", ""), "non_us")


class ApplyEmails(TempDirTest):
    def apply(self, people, *extra, pattern="flast"):
        src = self.tmp / "in.csv"
        src.write_text("First Name,Last Name,Title,Company Name\n"
                       + "".join(f"{f},{l},Director,X\n" for f, l in people))
        out = self.tmp / "out.csv"
        r = self.run_cmd(sys.executable, SCRIPTS / "apply_emails.py", "--in", src,
                         "--domain", "x.example", "--pattern", pattern, "-o", out, *extra)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [line.rsplit(",", 1)[1] for line in out.read_text().splitlines()[1:]]

    def test_second_pass_merges(self):
        self.apply([("Ada", "Alpha"), ("Bob", "Beta")])
        self.assertEqual(self.apply([("Cy", "Gamma")]),
                         ["aalpha@x.example", "bbeta@x.example", "cgamma@x.example"])

    def test_new_pattern_updates_and_replace_resets(self):
        self.apply([("Ada", "Alpha"), ("Bob", "Beta")])
        self.assertEqual(self.apply([("Ada", "Alpha")], pattern="first.last"),
                         ["bbeta@x.example", "ada.alpha@x.example"])
        self.assertEqual(self.apply([("Cy", "Gamma")], "--replace"), ["cgamma@x.example"])


class Registry(TempDirTest):
    def setUp(self):
        super().setUp()
        self.env["OUTREACH_REGISTRY_PATH"] = str(self.tmp / "reg.json")
        self.env["OUTREACH_ENTITIES_PATH"] = str(self.tmp / "ent.json")
        self.base = [sys.executable, str(CAMPAIGN / "company_registry.py")]

    def record(self, company, status):
        return [*self.base, "record", "--org", "o", "--org-id", "o",
                "--company", company, "--run-id", "r", "--status", status]

    def test_broken_runs_are_offered_again(self):
        statuses = ["agent_failed", "missing_csv", "invalid_csv",
                    "successful", "under_target", "email_fail_fast"]
        for s in statuses:
            self.assertEqual(self.run_cmd(*self.record(s, s)).returncode, 0)
        r = self.run_cmd(*self.base, "filter", "--org", "o", "--org-id", "o", *statuses)
        self.assertEqual(r.stdout.split(), statuses[:3])

    def test_parallel_records_all_survive(self):
        procs = [subprocess.Popen(self.record(f"Co{i}", "successful"), env=self.env)
                 for i in range(12)]
        self.assertEqual([p.wait() for p in procs], [0] * 12)
        data = json.loads((self.tmp / "reg.json").read_text())
        self.assertEqual(len(data["entries"]), 12)


class Orchestrator(TempDirTest):
    """Uses stub CLIs on PATH and a workspace outside the repo."""

    def setUp(self):
        super().setUp()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.env["PATH"] = f"{self.bin}:/usr/bin:/bin"
        self.env["OUTREACH_WORKSPACE"] = str(self.tmp)
        (self.bin / "python3").symlink_to(sys.executable)

    def stub(self, name, body):
        p = self.bin / name
        p.write_text("#!/bin/bash\n" + body)
        p.chmod(0o755)

    def orchestrate(self, *args, script=CAMPAIGN / "orchestrate-outreach.sh", **kw):
        return self.run_cmd("bash", script, "--org", "test", "--org-id", "t",
                            "--output-dir", "out", *args, **kw)

    def run_rows(self, rows, target):
        (self.tmp / "rows.csv").write_text(HEADER + rows)
        self.env["OUTREACH_RUNNER"] = "custom"
        self.env["OUTREACH_RUN_CMD"] = (
            "cp rows.csv out/acme.csv; touch out/partials/acme.partial.csv; : {prompt_file}")
        r = self.orchestrate("--rows", target, "Acme")
        status = (self.tmp / "out/logs/acme.result").read_text().strip().split("|")[-1]
        return r, status

    def test_junk_rows_are_invalid(self):
        r, status = self.run_rows("x,x,,,nope\n" * 3, 3)
        self.assertEqual((r.returncode, status), (1, "invalid-csv"), r.stdout + r.stderr)
        self.assertIn("empty Title", (self.tmp / "out/logs/acme.validation.txt").read_text())
        self.assertTrue((self.tmp / "out/partials/acme.partial.csv").exists())
        registry = (self.tmp / "outreach-registry/researched-companies.json").read_text()
        self.assertIn('"last_status": "invalid_csv"', registry)

    def test_good_rows_pass_and_partial_is_removed(self):
        r, status = self.run_rows("Jane,Doe,Director,Acme,jane@a.example\n", 1)
        self.assertEqual((r.returncode, status), (0, "ok"), r.stdout + r.stderr)
        self.assertFalse((self.tmp / "out/partials/acme.partial.csv").exists())

    def command(self, **env):
        self.env.update(env)
        r = self.orchestrate("--dry-run", "Acme")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.split("command:\n")[1].split("\n")[0].strip()

    def test_grok_build_behind_agent_name(self):
        self.stub("agent", 'echo "grok 2.0.25 [unified]"')
        cmd = self.command()
        self.assertTrue(cmd.startswith("agent --always-approve --cwd"), cmd)
        self.assertNotIn("--model", cmd)

    def test_cursor_agent(self):
        self.stub("agent", "echo 2026.01.01-abc")
        self.assertIn("agent -p --force --trust --workspace", self.command())

    def test_claude_flags(self):
        cmd = self.command(OUTREACH_RUNNER="claude-code")
        self.assertNotIn("--cwd", cmd)
        self.assertNotIn("--model", cmd)
        self.assertIn(f"'Edit(/{self.tmp}/out/**)'", cmd)
        self.assertIn("--model 'opus'", self.command(OUTREACH_MODEL="opus"))

    def test_workspace_location(self):
        del self.env["OUTREACH_WORKSPACE"]
        self.env["OUTREACH_RUNNER"] = "claude-code"
        # Copies, so the dry runs write nothing into the real repo.
        repo, home = self.tmp / "repo", self.tmp / "home/.claude/skills"
        for name in ("skills", "scripts", ".claude"):
            shutil.copytree(ROOT / name, repo / name, symlinks=True)
        shutil.copytree(ROOT / "skills", home)
        rel = "university-partner-outreach-campaign/scripts/orchestrate-outreach.sh"
        cwd = self.tmp / "elsewhere"
        cwd.mkdir()
        for script, want in ((repo / ".claude/skills" / rel, repo), (home / rel, cwd)):
            r = self.orchestrate("--dry-run", "Acme", script=script, cwd=cwd)
            self.assertIn(f"workspace:  {want}\n", r.stdout, r.stderr)


if __name__ == "__main__":
    unittest.main()
