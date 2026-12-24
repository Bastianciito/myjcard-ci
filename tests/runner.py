import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from tests.support import ROOT

RUNNER_TOOLS = ROOT / "tests" / "fixtures" / "runner-bin"
SHARED_FILES = ("images", "policy")
EXPRESSION = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")

Outputs = dict[str, str]


@dataclass
class Runner:
    repository: Path
    work: Path
    inputs: dict[str, str]
    artifacts: Path = field(init=False)
    job_outputs: dict[str, Outputs] = field(default_factory=dict)
    succeeded: bool = False

    def __post_init__(self) -> None:
        self.artifacts = self.work / "artifacts"
        self.artifacts.mkdir(parents=True)

    def run(self, workflow: Path) -> bool:
        for name, job in yaml.safe_load(workflow.read_text())["jobs"].items():
            machine = Machine(self, self.work / name)
            if not all(machine.step(step) for step in job["steps"]):
                return False
            self.job_outputs[name] = {
                key: machine.evaluate(value) for key, value in job.get("outputs", {}).items()
            }
        return True


class Machine:
    def __init__(self, runner: Runner, root: Path) -> None:
        self.runner = runner
        self.workspace = root / "workspace"
        self.temp = root / "temp"
        self.gates = root / "gates"
        for directory in (self.workspace, self.temp):
            directory.mkdir(parents=True)
        self.path = os.environ["PATH"]
        self.environment: dict[str, str] = {}
        self.step_outputs: dict[str, Outputs] = {}

    def step(self, step: dict[str, Any]) -> bool:
        if "run" in step:
            return self._script(step)
        inputs = {key: self.evaluate(value) for key, value in step.get("with", {}).items()}
        action = step["uses"].split("@")[0]
        if action == "actions/checkout":
            shutil.copytree(self.runner.repository, self.workspace, dirs_exist_ok=True)
        elif action == "$/setup":
            for name in SHARED_FILES:
                if (ROOT / name).exists():
                    shutil.copytree(ROOT / name, self.gates / name)
            self.path = f"{RUNNER_TOOLS}:{self.path}"
            self.environment["MYJCARD_CI"] = str(self.gates)
        elif action == "actions/upload-artifact":
            source, target = Path(inputs["path"]), self.runner.artifacts / inputs["name"]
            if source.is_dir():
                shutil.copytree(source, target)
            else:
                target.mkdir()
                shutil.copy(source, target)
        elif action == "actions/download-artifact":
            shutil.copytree(self.runner.artifacts / inputs["name"], inputs["path"])
        else:
            raise NotImplementedError(action)
        return True

    def evaluate(self, value: object) -> str:
        return EXPRESSION.sub(lambda match: self._first_value(match[1]), str(value))

    def _first_value(self, expression: str) -> str:
        values = (self._lookup(name.strip()) for name in expression.split("||"))
        return next((value for value in values if value), "")

    def _lookup(self, name: str) -> str:
        context, _, rest = name.partition(".")
        if context in {"needs", "steps"}:
            owner, _, key = rest.split(".")
            owners = self.runner.job_outputs if context == "needs" else self.step_outputs
            return owners[owner].get(key, "")
        contexts = {
            "github": {"repository": "example/image", "sha": "0" * 40, "run_attempt": "1"},
            "inputs": self.runner.inputs,
            "runner": {"temp": str(self.temp)},
        }
        return contexts[context][rest]

    def _script(self, step: dict[str, Any]) -> bool:
        files = {name: self.temp / name for name in ("GITHUB_PATH", "GITHUB_ENV", "GITHUB_OUTPUT")}
        for file in files.values():
            file.write_text("")
        environment = {
            "HOME": str(self.temp),
            "PATH": self.path,
            "RUNNER_TEMP": str(self.temp),
            **self.environment,
            **{key: self.evaluate(value) for key, value in step.get("env", {}).items()},
            **{name: str(file) for name, file in files.items()},
        }
        completed = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
            cwd=self.workspace / step.get("working-directory", "."),
            env=environment,
            check=False,
            capture_output=True,
        )
        for directory in files["GITHUB_PATH"].read_text().splitlines():
            self.path = f"{directory}:{self.path}"
        self.environment |= read_pairs(files["GITHUB_ENV"])
        if "id" in step:
            self.step_outputs[step["id"]] = read_pairs(files["GITHUB_OUTPUT"])
        return completed.returncode == 0


def read_pairs(file: Path) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in file.read_text().splitlines())
    return dict(pair for pair in pairs if len(pair) == 2)
