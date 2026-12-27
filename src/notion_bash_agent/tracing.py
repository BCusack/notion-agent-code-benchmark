"""Send runs to LangSmith: a dataset of the tasks, and one experiment per arm and mode.

It is on when LANGSMITH_API_KEY is set. A LangSmith problem is printed and never
affects a run: the JSON records stay the source for reports.
"""

import os
from collections.abc import Callable
from contextlib import suppress
from typing import Any
from uuid import UUID

from langchain_core.tracers import LangChainTracer
from langsmith import Client
from langsmith.utils import LangSmithConflictError

KEYS = ("NVIDIA_API_KEY", "NOTION_TOKEN", "LANGSMITH_API_KEY")
DATASET = "notion-bash-agent"
QUEUE = "notion-bash-agent: answers to review"


def mask(value: Any) -> Any:
    """Replace any key we know with its name, at any depth."""
    if isinstance(value, dict):
        return {k: mask(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [mask(v) for v in value]
    if isinstance(value, str):
        for key in KEYS:
            if secret := os.environ.get(key):
                value = value.replace(secret, f"[{key}]")
    return value


class Traces:
    def __init__(self, tasks: dict[str, tuple[str, str]], client: Client | None = None) -> None:
        """`tasks` maps each name to its question and expected answer."""
        self.client = client or Client(anonymizer=mask)
        self.projects: dict[str, UUID] = {}
        if not self.client.has_dataset(dataset_name=DATASET):
            with suppress(LangSmithConflictError):
                self.client.create_dataset(DATASET)
        self.dataset = self.client.read_dataset(dataset_name=DATASET)
        self.examples = {
            example.metadata["task"]: example.id
            for example in self.client.list_examples(dataset_id=self.dataset.id)
        }
        if new := [name for name in tasks if name not in self.examples]:
            made = self.client.create_examples(
                dataset_id=self.dataset.id,
                examples=[
                    {
                        "inputs": {"question": tasks[name][0]},
                        "outputs": {"expected": tasks[name][1]},
                        "metadata": {"task": name},
                    }
                    for name in new
                ],
            )
            self.examples |= dict(zip(new, made["example_ids"], strict=True))

    def tracer(self, experiment: str, task: str, metadata: dict[str, str]) -> LangChainTracer:
        if experiment not in self.projects:
            project = self.client.create_project(
                experiment, upsert=True, reference_dataset_id=self.dataset.id, metadata=metadata
            )
            self.projects[experiment] = project.id
        return LangChainTracer(
            project_name=experiment, client=self.client, example_id=self.examples[task]
        )

    def score(self, experiment: str, run_id: UUID, correct: bool | None, finished: bool) -> None:
        """Save the check's verdict, or queue the answer for a person to review."""
        self.client.flush()
        if finished and correct is None:
            self.review(run_id)
        else:  # a failed run counts as not correct
            self.client.create_feedback(
                run_id,
                key="correct",
                score=int(bool(correct)),
                trace_id=run_id,
                session_id=self.projects[experiment],
                extend_trace_retention=False,  # keeping traces longer costs extra
            )

    def review(self, run_id: UUID) -> None:
        queue = next(iter(self.client.list_annotation_queues(name=QUEUE)), None)
        queue = queue or self.client.create_annotation_queue(name=QUEUE)
        self.client.add_runs_to_annotation_queue(queue.id, run_ids=[run_id])


def attempt[T](what: str, action: Callable[[], T]) -> T | None:
    try:
        return action()
    except Exception as error:  # noqa: BLE001 - tracing must never affect a run
        print(f"LangSmith: couldn't {what}: {type(error).__name__}")
        return None
