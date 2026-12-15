"""Run the deploy job of a release.yml in the rehearsal VM, as GitHub runs it on the VPS.

python3 -m rehearsal.release_steps <release.yml> --list
python3 -m rehearsal.release_steps <release.yml> --run [--only <regex>]

`--run` checks `$ENV_FILE` with envcheck first, and refuses to start a step otherwise.
Each step runs with `bash -e`, the job's and the step's environment, and its `if:`
read as GitHub reads it; a SIGTERM or SIGINT cancels the job as the cancel button
does. Only two things change, and anything else is refused rather than guessed: the
image becomes the one built in the VM (`$IMAGE`), and the AWS keys give way to the
VM's network and env file. The steps that need Docker Hub are not rehearsed. It runs
on the VM's own Python, 3.9.
"""

from __future__ import annotations

import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time

import yaml

from . import envcheck

IMAGE = "${{ env.REGISTRY }}:${{ env.VERSION }}"
AWS = "-e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_REGION"
REHEARSAL = '--network "$NETWORK" --env-file "$ENV_FILE"'
SECRET_NAMES = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_REGION")
NEEDS_DOCKER_HUB = ("Login to Docker Hub", "Pull the version")
STATUS_FUNCTIONS = ("success()", "failure()", "always()", "cancelled()")
VERBS = {"success": "ok", "failure": "fail", "cancelled": "cancel"}
TOKEN = re.compile(
    r"\s*(\(|\)|&&|\|\||==|!=|!|'[^']*'|[a-z]+\(\)|steps\.[\w-]+\.(?:outcome|conclusion))"
)
RUNNING: dict[str, object] = {"process": None, "cancelled": False}


class Refused(Exception):
    """A release.yml or an env file the rehearsal will not run: it says why."""


def main(argv: list[str]) -> int:
    """List or run the deploy job of the release.yml named first."""
    path, mode = argv[1], argv[2]
    with open(path, encoding="utf-8") as handle:
        workflow = yaml.safe_load(handle)
    try:
        if mode == "--list":
            for step in deploy_steps(workflow):
                print(step.get("name", ""))
            return 0

        only = argv[argv.index("--only") + 1] if "--only" in argv else ""
        signal.signal(signal.SIGTERM, cancel)
        signal.signal(signal.SIGINT, cancel)
        env_file = os.environ.get("ENV_FILE", "")
        return run_job(workflow, env_file, os.environ.get("CONF", ""), only)
    except Refused as refusal:
        print(f"fail release steps: {refusal}", flush=True)
        return 1


def deploy_steps(workflow: dict) -> list[dict]:
    """The steps of the deploy job, in order."""
    return list(workflow["jobs"]["deploy"]["steps"])


def cancel(signum: int, frame: object) -> None:
    """Cancel the job: stop the step that runs, as the runner does on a cancel."""
    RUNNING["cancelled"] = True
    process = RUNNING["process"]
    if isinstance(process, subprocess.Popen) and process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)


def run_job(workflow: dict, env_file: str, conf_file: str, only: str = "") -> int:
    """Check the env file, then run every step whose condition holds; 1 when a step
    failed or the job was cancelled."""
    guard(env_file, conf_file)
    job_env = workflow["jobs"]["deploy"].get("env") or {}
    outcomes: dict[str, str] = {}
    failed = cancelled = False
    for step in deploy_steps(workflow):
        name = step.get("name", "")
        reason = skipped(step, only) or (
            ""
            if holds(step.get("if", "success()"), outcomes, failed, cancelled)
            else "its condition does not hold"
        )
        if reason:
            record(outcomes, step, "skipped")
            say(f"skip step {name}: {reason}")
            continue

        started = time.monotonic()
        status = run_step(step, job_env)
        seconds = round(time.monotonic() - started)
        outcome = "cancelled" if status is None else "failure" if status else "success"
        record(outcomes, step, outcome)
        failed = failed or outcome == "failure"
        cancelled = cancelled or outcome == "cancelled"
        ended = "cancelled" if status is None else f"exit {status}"
        say(f"{VERBS[outcome]} step {name}, {ended}, {seconds} s")
    return 1 if failed or cancelled else 0


def guard(env_file: str, conf_file: str) -> None:
    """Refuse to start a step unless envcheck passes the env file every step uses."""
    if not env_file or not os.path.exists(env_file):
        raise Refused(f"no env file to check ({env_file or 'ENV_FILE is not set'})")

    pairs = envcheck.read_pairs(env_file)[0]
    mode = [] if "DISCORD_BOT_TOKEN" in pairs else ["--no-secrets"]
    if envcheck.main(["envcheck", env_file, conf_file, *mode]) != 0:
        raise Refused(f"envcheck refused {env_file}")


def skipped(step: dict, only: str) -> str:
    """Why the rehearsal leaves a step out, or nothing when it runs it."""
    if not rehearsed(step):
        return "not rehearsed"

    if only and not re.search(only, step.get("name", "")):
        return "not selected"

    return ""


def rehearsed(step: dict) -> bool:
    """Whether the rehearsal runs a step: it has a script and needs no Docker Hub."""
    return "run" in step and step.get("name") not in NEEDS_DOCKER_HUB


def say(line: str) -> None:
    """Print one line of the job's progress at once, between the steps' own output."""
    print(line, flush=True)


def record(outcomes: dict[str, str], step: dict, outcome: str) -> None:
    """Keep a step's outcome under its id, as `steps.<id>.outcome` reads it."""
    if step.get("id"):
        outcomes[step["id"]] = outcome


def run_step(step: dict, job_env: dict) -> int | None:
    """Run one step's script with `bash -e`, as the runner runs a step with no shell;
    None when the job was cancelled while it ran."""
    say(f"step {step.get('name', '')}")
    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as handle:
        handle.write(script(step, job_env))
    was_cancelled = RUNNING["cancelled"]
    try:
        process = subprocess.Popen(["bash", "-e", handle.name], start_new_session=True)
        RUNNING["process"] = process
        status = process.wait()
    finally:
        RUNNING["process"] = None
        os.unlink(handle.name)
    return None if RUNNING["cancelled"] and not was_cancelled else status


def script(step: dict, job_env: dict) -> str:
    """A step's script with its environment exported and the rehearsal's two changes."""
    environment = {**job_env, **(step.get("env") or {})}
    exports = "".join(
        f"export {key}={shlex.quote(str(value))}\n"
        for key, value in environment.items()
        if key not in SECRET_NAMES
    )
    return f"# {step.get('name', '')}\n{exports}{rewritten(step['run'])}"


def rewritten(run: str) -> str:
    """A step's script with the VM's image and env file; refused when anything of
    GitHub's is left."""
    text = run.replace(IMAGE, '"$IMAGE"').replace(AWS, REHEARSAL)
    left = [word for word in ("${{", "secrets.", *SECRET_NAMES) if word in text]
    if left:
        raise Refused(f"the step still names {', '.join(left)} after the rewrite")

    return text


def holds(
    condition: str, outcomes: dict[str, str], failed: bool, cancelled: bool = False
) -> bool:
    """Whether a step's `if:` holds, read as GitHub reads the expressions release.yml
    uses: the status functions, the steps' outcomes, `==`, `!=`, `!`, `&&` and `||`."""
    text = condition.strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2]
    tokens = tokens_of(text)
    if not any(token in STATUS_FUNCTIONS for token in tokens):
        tokens = ["success()", "&&", "(", *tokens, ")"]
    reader = Reader(tokens, outcomes, failed, cancelled)
    value = reader.either()
    if reader.position != len(tokens) or not isinstance(value, bool):
        raise Refused(f"cannot read the condition {condition!r}")

    return value


def tokens_of(text: str) -> list[str]:
    """The tokens of an expression, refusing any character the reader does not know."""
    found, position = [], 0
    while position < len(text.rstrip()):
        match = TOKEN.match(text, position)
        if not match:
            raise Refused(f"cannot read {text[position:].strip()!r} in {text!r}")
        found.append(match.group(1))
        position = match.end()
    return found


class Reader:
    """Reads the tokens of a condition by precedence: `||`, then `&&`, then `!`."""

    def __init__(
        self, tokens: list[str], outcomes: dict[str, str], failed: bool, cancelled: bool
    ):
        self.tokens = tokens
        self.position = 0
        self.outcomes = outcomes
        self.failed = failed
        self.cancelled = cancelled

    def either(self) -> object:
        """One or more conditions joined by `||`."""
        value = self.both()
        while self.peek() == "||":
            self.position += 1
            right = self.both()
            value = bool(value) or bool(right)
        return value

    def both(self) -> object:
        """One or more conditions joined by `&&`."""
        value = self.negated()
        while self.peek() == "&&":
            self.position += 1
            right = self.negated()
            value = bool(value) and bool(right)
        return value

    def negated(self) -> object:
        """A condition, or its negation."""
        if self.peek() == "!":
            self.position += 1
            return not self.negated()

        return self.compared()

    def compared(self) -> object:
        """A value, or two values compared with `==` or `!=`."""
        value = self.value()
        if self.peek() in ("==", "!="):
            operator = self.take()
            other = self.value()
            return (value == other) == (operator == "==")

        return value

    def value(self) -> object:
        """A group, a status function, a step's outcome or a quoted text."""
        token = self.take()
        if token == "(":
            value = self.either()
            if self.take() != ")":
                raise Refused("a group is not closed")
            return value

        if token in STATUS_FUNCTIONS:
            return {
                "success()": not self.failed and not self.cancelled,
                "failure()": self.failed,
                "always()": True,
                "cancelled()": self.cancelled,
            }[token]

        if token.startswith("steps."):
            return self.outcomes.get(token.split(".")[1], "")

        if token.startswith("'"):
            return token[1:-1]

        raise Refused(f"cannot read {token!r} where a value goes")

    def peek(self) -> str:
        """The next token, or nothing at the end."""
        return self.tokens[self.position] if self.position < len(self.tokens) else ""

    def take(self) -> str:
        """The next token, moving past it."""
        token = self.peek()
        if not token:
            raise Refused("the condition ends too early")
        self.position += 1
        return token


if __name__ == "__main__":
    sys.exit(main(sys.argv))
