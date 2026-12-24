#!/usr/bin/env python3
"""JobHookService.py's decisions, one tool call at a time, then the hook command itself.
Run by path: python3 services/jobs/__tests__/JobHookService.test.py"""

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the top of server/
from utils.jobs.__tests__.JobCheckUtility import _Check, selftest  # noqa: E402


def _hook_cases() -> list:
    """The hook's decisions, each as its row below says."""
    def bash(c, cwd="/home/sunday"):
        return {"tool_name": "Bash", "tool_input": {"command": c}, "cwd": cwd}

    return [
        # (call, thread, allowed, a word the reason must hold)
        (bash("~/voice-assistant/services/facts/FactService.py voice"), "t0", True, ""),
        (bash("curl -s https://taylorurl.com | head"), "t0", True, ""),
        (bash('~/voice-assistant/services/relays/RelayService.py ask desk "what emails do I have"'), "t0", True, ""),
        (bash('~/voice-assistant/services/relays/RelayService.py send desk "hold the emails"'), "t0", True, ""),
        (bash("~/voice-assistant/services/pictures/LivePictureService.py weather"), "t0", True, ""),
        (bash("git status && git log --oneline -5"), "t0", True, ""),
        (bash("git diff HEAD~1 -- server/"), "t0", True, ""),
        (bash("gh pr list --state open"), "t0", True, ""),
        (bash("grep -n 'git push' ~/voice-assistant/constants/prompts/system_prompt.txt"), "t0", True, ""),
        (bash("echo 'run git commit later' > /tmp/note.txt"), "t0", True, ""),
        (bash("cat > /tmp/draft.md <<'EOF'\ngit push origin main\nrm -rf ~/x\nEOF"), "t0", True, ""),
        (bash("ls ~/Development 2>/dev/null; true"), "t0", True, ""),
        (bash("python3 -c 'print(1)' 2>&1"), "t0", True, ""),
        (bash("rm -f /tmp/old.txt && mv /tmp/a /tmp/b"), "t0", True, ""),
        (bash("sed -i 's/a/b/' /tmp/x.txt"), "t0", True, ""),
        (bash("ssh trenton-mac 'cd ~/Development/x && git log -3'"), "t0", True, ""),
        (bash("ssh trenton-mac ls ~/Development"), "t0", True, ""),
        (bash('~/voice-assistant/services/jobs/JobService.py start --where mac --folder ~/Development/x "fix the menu"'), "t0", True, ""),
        ({"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}}, "t0", True, ""),
        ({"tool_name": "Edit", "tool_input": {"file_path": "/home/sunday/x.py"}}, "t0", False, "editing a file"),
        ({"tool_name": "Write", "tool_input": {"file_path": "/tmp/x"}}, "t0", False, "JobService.py start"),
        ({"tool_name": "MultiEdit", "tool_input": {}}, "", False, "editing a file"),
        ({"tool_name": "NotebookEdit", "tool_input": {}}, "t0", False, "editing a file"),
        (bash("cd ~/Development/x && git commit -am 'fix'"), "t0", False, "git commit"),
        (bash("git push origin develop"), "t0", False, "git push"),
        (bash("git -C ~/x merge feature"), "t0", False, "git merge"),
        (bash("git rebase main"), "t0", False, "git rebase"),
        (bash("git checkout -b fix/menu"), "t0", False, "a new git branch"),
        (bash("gh pr create --fill"), "t0", False, "gh pr create"),
        (bash("gh pr merge 12 --squash"), "t0", False, "gh pr merge"),
        (bash("npm install left-pad"), "t0", False, "npm install"),
        (bash("pip install requests"), "t0", False, "pip install"),
        (bash("python3 -m pip install requests"), "t0", False, "pip install"),
        (bash("./deploy/deploy-server.sh"), "t0", False, "deploy"),
        (bash("bash deploy/deploy-cube.sh cube1"), "t0", False, "deploy"),
        (bash("vercel --prod"), "t0", False, "deploy"),
        (bash("sudo systemctl restart voice-assistant"), "t0", False, "restarting a service"),
        (bash('~/voice-assistant/services/relays/RelayService.py new ~/Development/x "fix the menu"'), "t0", False, "--where mac"),
        (bash('cd ~ && python3 RelayService.py new ~/x "y"'), "t0", False, "--where mac"),
        (bash("sed -i 's/a/b/' ~/voice-assistant/constants/prompts/system_prompt.txt"), "t0", False, "an in-place edit"),
        (bash("echo hi > notes.txt"), "t0", False, "writing a file"),
        (bash("echo hi >> ~/.bashrc"), "t0", False, "writing a file"),
        (bash("cat > ~/draft.md <<'EOF'\nhello\nEOF"), "t0", False, "writing a file"),
        (bash("echo x | tee ~/x.txt"), "t0", False, "writing a file"),
        (bash("rm -rf ~/Development/old"), "t0", False, "deleting files"),
        (bash("mv ~/a.txt /tmp/a.txt"), "t0", False, "moving files"),
        (bash("ssh trenton-mac 'cd ~/Development/x && git push'"), "t0", False, "git push over ssh"),
        (bash("ssh -o ConnectTimeout=5 trenton-mac \"rm ~/Desktop/old.pdf\""), "t0", False, "deleting files over ssh"),
        (bash("ssh trenton-mac 'bash -lc \"npm install\"'"), "t0", False, "npm install over ssh"),
        (bash('ssh trenton-mac "~/voice-assistant/services/relays/RelayService.py new ~/x y"'), "t0", False, "over ssh"),
        # the turn budget
        (bash("~/voice-assistant/services/facts/FactService.py voice"), "t1", False, "past its 12-second budget"),
        ({"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}}, "t1", False, "budget"),
        (bash('~/voice-assistant/services/jobs/JobService.py start --folder ~/x "fix the menu"'), "t1", True, ""),
        (bash('cd ~ && python3 ~/voice-assistant/services/jobs/JobService.py list'), "t1", True, ""),
        (bash('JobService.py list && FactService.py voice'), "t1", False, "budget"),
        (bash("~/voice-assistant/services/facts/FactService.py voice"), "t2", True, ""),         # a stale turn: no budget
        (bash("~/voice-assistant/services/facts/FactService.py voice"), "", True, ""),           # no thread: no budget
        (bash("git push"), "job-j3", True, ""),                             # a job session
    ]


def _check_hook(check: _Check):
    """The hook: a table of decisions, then the command itself."""
    tmp, expect, expect_true = check.tmp, check.expect, check.expect_true
    data = tmp / "hookdata"
    (data / "turns").mkdir(parents=True)
    now = 1_000_000.0
    (data / "turns" / "t0.json").write_text(json.dumps({"at": now - 3, "qid": "q1", "heard": "what's up"}))
    (data / "turns" / "t1.json").write_text(json.dumps({"at": now - 20, "qid": "q2", "heard": "fix the menu"}))
    (data / "turns" / "t2.json").write_text(json.dumps({"at": now - 4000, "qid": "q3"}))
    for call, thread, want, word in _hook_cases():
        allowed, reason = check.jobs.hook_decision(call, thread, data, now, 12)
        label = (call.get("tool_input", {}).get("command") or call["tool_name"]).replace("\n", " ")[:58]
        ok = allowed == want and (not word or word in reason)
        expect_true(f"hook {'allows' if want else 'denies'} [{thread or '-'}] {label}", ok,
                    f"allowed={allowed} reason={reason!r}")
    proc = subprocess.run([sys.executable, str(check.jobs.JOBS_FILE), "hook"], capture_output=True, text=True,
                          input=json.dumps({"tool_name": "Write", "tool_input": {"file_path": "/x"}}),
                          env={**os.environ, "SUNDAY_THREAD": ""})
    out = json.loads(proc.stdout or "{}").get("hookSpecificOutput", {})
    expect("hook prints a PreToolUse deny and exits 0",
           (proc.returncode, out.get("hookEventName"), out.get("permissionDecision")), (0, "PreToolUse", "deny"))
    proc = subprocess.run([sys.executable, str(check.jobs.JOBS_FILE), "hook"], capture_output=True, text=True, input="not json")
    expect("hook fails open on garbage", (proc.returncode, proc.stdout), (0, ""))


async def _run_checks(check: _Check) -> None:
    _check_hook(check)


if __name__ == "__main__":
    import logging
    from services.jobs import JobService as jobs
    logging.basicConfig(level=logging.WARNING)
    sys.exit(selftest(jobs, _run_checks))
