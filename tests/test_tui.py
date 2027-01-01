"""Progress view tests. No network: python3 -m unittest discover tests"""

import fcntl
import json
import os
import pty
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/university-partner-outreach/scripts"
ORCHESTRATOR = ROOT / "skills/university-partner-outreach-campaign/scripts/orchestrate-outreach.sh"
sys.path.insert(0, str(SCRIPTS))

import progress_lib as lib  # noqa: E402
import progress_tui as tui  # noqa: E402

STATUSES = ["running", "running", "queued", "ok", "under-target", "fail-fast",
            "missing-csv", "invalid-csv", "agent-failed"]


class ProgressTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.run_dir = self.tmp / "progress"

    def campaign(self, n=20):
        names = [f"Company {i:02}" for i in range(n)]
        lib.init_campaign(self.run_dir, run_id="r", org="Test Club", target_rows=100, jobs=3,
                          companies=[(c, lib.slugify(c)) for c in names])
        for i, name in enumerate(names):
            lib.patch_company(self.run_dir, lib.slugify(name), status=STATUSES[i % len(STATUSES)],
                              rows=i * 7, harvest_raw=40, pattern="flast", mail_domain="x.example")
        return lib.enrich_for_display(self.run_dir)

    def spawn(self, cmd, env=None, rows=24, cols=100):
        """Start cmd on its own terminal; returns (pid, fd)."""
        pid, fd = pty.fork()
        if pid == 0:
            os.execvpe(cmd[0], cmd, {**os.environ, "TERM": "xterm-256color", **(env or {})})
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        return pid, fd

    def read_until(self, fd, want, seconds=15):
        """Read until want appears, or to the end of output when want is None."""
        data, deadline = b"", time.time() + seconds
        while time.time() < deadline:
            if select.select([fd], [], [], 0.1)[0]:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    chunk = b""
                if not chunk:
                    break
                data += chunk
                if want and want in data:
                    return data.decode(errors="replace")
        if want:
            self.fail(f"never saw {want!r} in {data[-800:]!r}")
        return data.decode(errors="replace")


class Render(ProgressTest):
    def test_fits_every_window_and_keeps_header_and_selection(self):
        view = self.campaign()
        slugs = [c["slug"] for c in tui.sorted_companies(view)]
        for width in (20, 40, 64, 80, 100, 200):
            for height in (8, 12, 24, 60):
                for slug in (None, slugs[0], slugs[9], slugs[-1]):
                    with self.subTest(width=width, height=height, slug=slug):
                        lines = tui.render(view, width=width, height=height, color=True,
                                           selected=slug, interactive=True)
                        self.assertLessEqual(len(lines), height)
                        self.assertLessEqual(max(map(tui._cells, lines)), width)
                        self.assertIn("Outreach", lines[0])
                        self.assertEqual(sum("▸" in s for s in lines), 1)

    def test_every_company_is_shown_or_counted(self):
        view = self.campaign()
        for slug in [c["slug"] for c in tui.sorted_companies(view)]:
            lines = tui.render(view, height=20, selected=slug, interactive=True)
            hidden = sum(int(s.split()[1]) for s in lines if s.startswith(("  ↑", "  ↓")))
            shown = sum(s[4:].startswith("Company ") and s[2] != " " for s in lines)
            self.assertEqual(hidden + shown, 20, "\n".join(lines))

    def test_scripted_output_is_plain_and_complete(self):
        text = "\n".join(tui.render(self.campaign()))
        self.assertNotIn("\x1b", text)
        self.assertIn("Company 19", text)
        self.assertIn("Needs attention", text)

    def test_agent_text_cannot_control_the_terminal(self):
        self.campaign(6)
        lib.patch_company(self.run_dir, "company_05", fail_fast_reason="bad\x1b[2J\nreason\x07")
        text = "\n".join(tui.render(lib.enrich_for_display(self.run_dir)))
        self.assertNotIn("\x1b", text)
        self.assertIn("bad[2J reason", text)

    def test_quiet_worker_is_flagged(self):
        view = self.campaign(1)
        later = time.time() + 14 * 60 + 5
        self.assertIn("No update for 14m", "\n".join(
            tui.render(view, now=later, height=24, interactive=True)))
        self.assertNotIn("No update", "\n".join(tui.render(view, height=24, interactive=True)))

    def test_all_demo_scenarios_render(self):
        for name in lib.DEMO_SCENARIOS:
            view = lib.enrich_for_display(lib.write_demo(self.tmp / name, name))
            for interactive in (True, False):
                self.assertGreater(len(tui.render(view, height=24, interactive=interactive)), 2, name)

    def test_relative_csv_path_is_stored_absolute(self):
        self.campaign(1)
        (self.tmp / "p.csv").write_text("h\na\nb\n")
        subprocess.run([sys.executable, SCRIPTS / "progress.py", "patch", self.run_dir, "--slug",
                        "company_00", "--partial-csv", "p.csv"], cwd=self.tmp, check=True,
                       capture_output=True)
        saved = json.loads((self.run_dir / "companies/company_00.json").read_text())
        self.assertEqual((saved["partial_csv"], saved["rows"]), (str(self.tmp / "p.csv"), 2))


class Live(ProgressTest):
    def test_keys_updates_and_finish(self):
        self.campaign(4)
        pid, fd = self.spawn([sys.executable, str(SCRIPTS / "progress.py"), "watch",
                              str(self.run_dir), "--exit-status"])
        self.read_until(fd, b"Outreach")
        os.write(fd, b"\x1b[B\x1b[B")
        self.read_until(fd, b"Starts when")  # third row is the queued company
        for slug in ("company_00", "company_01", "company_02"):
            lib.patch_company(self.run_dir, slug, status="ok")
        text = self.read_until(fd, None)
        self.assertIn("\x1b[?1049l", text)  # screen restored
        self.assertIn("finished in", text)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 0)

    def test_ctrl_c_closes_the_view_but_not_the_agents(self):
        agent = self.tmp / "agent.sh"
        agent.write_text(
            "#!/bin/bash\ntrap 'echo killed > signal.txt; exit 1' INT\n"
            "for i in $(seq 15); do sleep 0.2; done\n"
            "printf 'First Name,Last Name,Title,Company Name,Email\\n"
            "Jane,Doe,Director,Acme,jane@a.example\\n' > out/acme.csv\n")
        # python stands in for agent CLIs that install their own Ctrl+C handler
        wrapper = self.tmp / "agent.py"
        wrapper.write_text(
            "import signal, subprocess, sys\n"
            "def stop(*a):\n    open('signal.txt', 'w').write('killed'); sys.exit(1)\n"
            "signal.signal(signal.SIGINT, stop)\n"
            "p = subprocess.Popen(['bash', 'agent.sh'])\np.wait()\n")
        env = {k: "" for k in os.environ if k.startswith("OUTREACH_")}
        env.update(OUTREACH_WORKSPACE=str(self.tmp), OUTREACH_RUNNER="custom",
                   OUTREACH_RUN_CMD=f"{sys.executable} agent.py {{prompt_file}}",
                   OUTREACH_JOBS="1", OUTREACH_EXTERNAL_TUI="never")
        env.pop("OUTREACH_NO_TUI", None)
        pid, fd = self.spawn(["bash", str(ORCHESTRATOR), "--org", "t", "--org-id", "t",
                              "--rows", "1", "--output-dir", "out", "Acme"], env=env)
        self.read_until(fd, b"close this view")
        os.write(fd, b"\x03")
        text = self.read_until(fd, None, seconds=30)
        self.assertIn("Waiting for the remaining agents", text)
        self.assertIn("all companies ok.", text)
        self.assertFalse((self.tmp / "signal.txt").exists())
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 0)


if __name__ == "__main__":
    unittest.main()
