"""Backups, logs and data files written by the server's jobs are readable by their owner only, and the database
password is never on a command line (other accounts can see command lines while they run)."""
import glob
import os
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = "/path/to/buynder"


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


class Shell(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def run_copy(self, name, tools):
        """Run a copy of a repo script with its folder moved here and stand-in programs on the PATH."""
        with open(os.path.join(ROOT, name)) as f:
            text = f.read().replace(HOME, self.dir).replace("source venv/bin/activate", ":")
        script = os.path.join(self.dir, name)
        with open(script, "w") as f:
            f.write(text)
        bin_dir = os.path.join(self.dir, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        for tool, body in tools.items():
            with open(os.path.join(bin_dir, tool), "w") as f:
                f.write("#!/bin/sh\n" + body + "\n")
            os.chmod(os.path.join(bin_dir, tool), 0o755)
        subprocess.run(["bash", "-c", f'umask 002; exec bash "{script}"'], check=True, capture_output=True,
                       env={"PATH": bin_dir + ":/usr/bin:/bin", "HOME": self.dir})

    def test_backup_file_is_private_and_the_password_is_not_an_argument(self):
        os.makedirs(os.path.join(self.dir, "backups"))
        with open(os.path.join(self.dir, ".env"), "w") as f:
            f.write("DB_USER=someone\nDB_PASSWORD=made-up-pw\n")
        self.run_copy("backup_db.sh", {"mysqldump": f'echo "$@" > "{self.dir}/argv"; echo "$MYSQL_PWD" > "{self.dir}/pwd"; echo data'})
        made = glob.glob(os.path.join(self.dir, "backups", "*.sql.gz"))
        self.assertEqual(len(made), 1)
        self.assertEqual(mode(made[0]), 0o600)
        with open(os.path.join(self.dir, "argv")) as f:
            self.assertNotIn("made-up-pw", f.read())
        with open(os.path.join(self.dir, "pwd")) as f:
            self.assertEqual(f.read().strip(), "made-up-pw")

    def test_files_made_during_the_nightly_sweep_are_private(self):
        self.run_copy("run_sweep.sh", {"python": f'touch "{self.dir}/made"', "date": "echo 1"})
        self.assertEqual(mode(os.path.join(self.dir, "made")), 0o600)


class Python(unittest.TestCase):
    def test_the_agents_write_private_files(self):
        with tempfile.TemporaryDirectory() as d:
            code = ("import os, sys; os.umask(0o002); sys.path.insert(0, sys.argv[1]); import common; "
                    "open(os.path.join(sys.argv[2], 'f'), 'w').close()")
            subprocess.run([sys.executable, "-c", code, os.path.join(ROOT, "agents"), d], check=True)
            self.assertEqual(mode(os.path.join(d, "f")), 0o600)

    def test_the_other_jobs_set_it_too(self):
        for name in ("sync_market.py", "update_prices.py", "tcgcsv_sync.py", "check_images.py", "load_sealed.py",
                     "ml/service.py", "alerts/discord_bot.py"):
            with open(os.path.join(ROOT, name)) as f:
                self.assertIn("os.umask(0o077)", f.read(), name)


if __name__ == "__main__":
    unittest.main()
