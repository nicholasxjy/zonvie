#!/usr/bin/env python3
"""Run in macOS Aqua with python3 macos/Tests/CLICwdTests.py [--zonvie zonvie]."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / "macos/.derived/Build/Products/Release/zonvie.app/Contents/MacOS/zonvie"
INIT = """
vim.opt.loadplugins = false  -- Directory plugins can change the inherited cwd.
vim.opt.shadafile = 'NONE'
vim.opt.swapfile = false
local startup_cwd = vim.fn.getcwd()
vim.api.nvim_create_autocmd('VimEnter', { once = true, callback = function()
  vim.defer_fn(function()
    local name = vim.api.nvim_buf_get_name(0)
    local report = {
      parent = vim.uv.os_getppid(), ui = #vim.api.nvim_list_uis() > 0,
      startup_cwd = startup_cwd, cwd = vim.fn.getcwd(),
      initial = name == '' and '' or vim.fs.normalize(name), line = vim.fn.getline(1),
    }
    local ok, err = pcall(vim.cmd, 'edit ./marker.txt')
    report.marker = ok and vim.fn.getline(1) or tostring(err)
    local path = assert(vim.env.ZONVIE_CWD_REPORT)
    vim.fn.writefile({vim.json.encode(report)}, path .. '.tmp')
    assert(vim.fn.rename(path .. '.tmp', path) == 0)
    vim.cmd('qa!')
  end, 100)
end })
"""


def run_case(command, caller, env, report):
    app = subprocess.Popen(command, cwd=caller, env={**env, "ZONVIE_CWD_REPORT": str(report)})
    try:
        if app.wait(timeout=15) != 0:
            raise RuntimeError(f"launcher exited {app.returncode}")
    except subprocess.TimeoutExpired:
        app.kill()
        app.wait()
        raise
    for _ in range(300):
        if report.is_file():
            result = json.loads(report.read_text())
            try:
                os.kill(result["parent"], 0)
            except ProcessLookupError:
                result["detached"] = result["parent"] != app.pid
                print(f"  launcher PID={app.pid} {json.dumps(result, sort_keys=True)}", flush=True)
                return result
        time.sleep(0.05)
    raise RuntimeError("timed out waiting for Neovim's report and frontend exit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zonvie", default=str(RELEASE))
    parser.add_argument("--nvim", default="nvim")
    args = parser.parse_args()
    zonvie, nvim = shutil.which(args.zonvie), shutil.which(args.nvim)
    if not zonvie or not nvim:
        parser.error("the Zonvie executable and real nvim must both be available")
    command = [os.path.abspath(zonvie), "--nvim", os.path.abspath(nvim)]
    tmp = ROOT / "tmp"
    tmp.mkdir(exist_ok=True)
    failed = False
    with tempfile.TemporaryDirectory(prefix="cli-cwd-", dir=tmp) as directory:
        root = Path(directory)
        home, caller = root / "home", root / "parent/nested caller"
        caller.mkdir(parents=True)
        env = {"PATH": os.defpath, "TERM": "xterm-256color", "HOME": str(home),
               "CFFIXED_USER_HOME": str(home), "TMPDIR": directory, "XDG_RUNTIME_DIR": directory,
               "XDG_CONFIG_DIRS": directory, "XDG_DATA_DIRS": directory}
        for name in ("CONFIG", "DATA", "STATE", "CACHE"):
            env[f"XDG_{name}_HOME"] = str(root / name.lower())
        config = root / "config/nvim"
        config.mkdir(parents=True)
        (config / "init.lua").write_text(INIT)
        marker, token = caller / "marker.txt", root.name
        marker.write_text(token + "\n")
        archive = home / "Library/Application Support/zonvie/pipeline_cache.metallib"
        archive.parent.mkdir(parents=True)
        dot = {"initial": str(caller), "marker": token}
        cases = [
            ("cold dot", ["."], False, caller, dot),
            ("warm dot", ["."], True, caller, dot),
            ("nofork dot", ["--nofork", "."], False, caller, dot),
            ("bare", [], True, home, {"initial": ""}),
            ("relative file", ["marker.txt"], True, home, {"initial": str(marker), "line": token}),
        ]
        for index, (name, operands, detached, cwd, buffers) in enumerate(cases):
            print(name, flush=True)
            if detached and not archive.exists():
                archive.touch()  # The launcher gates detach on existence.
            result = run_case(command + operands, caller, env, root / f"{index}.json")
            expected = {"ui": True, "detached": detached, "startup_cwd": str(cwd),
                        "cwd": str(cwd), **buffers}
            for key, value in expected.items():
                if result[key] != value:
                    print(f"  FAIL {key}: expected {value!r}, got {result[key]!r}", flush=True)
                    failed = True
    return failed


if __name__ == "__main__":
    raise SystemExit(main())
