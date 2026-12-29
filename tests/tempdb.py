"""A throwaway MySQL server for tests that need real SQL (sorting, paging).
Starts mysqld as the current user on a socket in a temp folder (no network, small memory), and removes it afterwards.
start() returns the connection settings, or None when mysqld isn't installed (tests then skip).
"""
import os
import shutil
import subprocess
import tempfile
import time

import mysql.connector

MYSQLD = "/usr/sbin/mysqld"


class TempDb:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="buynder-testdb-")
        self.sock = os.path.join(self.dir, "s.sock")
        self.proc = None

    def start(self):
        if not os.path.exists(MYSQLD):
            return None
        common = ["--no-defaults", f"--datadir={self.dir}/data", "--innodb-buffer-pool-size=32M", "--performance-schema=OFF"]
        subprocess.run([MYSQLD, common[0], "--initialize-insecure", f"--log-error={self.dir}/init.log"] + common[1:],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.proc = subprocess.Popen([MYSQLD] + common + [f"--socket={self.sock}", "--skip-networking", "--mysqlx=OFF",
                                                          f"--pid-file={self.dir}/p.pid", f"--log-error={self.dir}/run.log"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(120):
            try:
                c = mysql.connector.connect(user="root", unix_socket=self.sock)
                c.cursor().execute("CREATE DATABASE IF NOT EXISTS t CHARACTER SET utf8mb4")
                c.close()
                return {"user": "root", "unix_socket": self.sock, "database": "t"}
            except mysql.connector.Error:
                time.sleep(0.5)
        self.stop()
        raise RuntimeError("temporary mysqld did not start")

    def stop(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)
