"""For the tests of the profile and the interview: a model that answers at once."""

import json
from collections.abc import Callable, Sequence

from job_match_agent.llm.chat import (
    AssistantMessage,
    ChatResult,
    JsonObject,
    Message,
    ToolSpec,
)

# What is left of the CV of the sample person after the first step.
VISIBLE = """\
2022 – 2026 Softwareentwicklerin, Muster Web GmbH, Hamburg
Vue 3, Rust, TypeScript, PostgreSQL, Git
B.Sc. Medieninformatik
Deutsch: Muttersprache, Englisch: C2"""

JOB = {
    "kind": "work",
    "title": "Softwareentwicklerin",
    "place": "Muster Web GmbH",
    "time": "2022 – 2026",
    "lines": ["Vue 3, Rust, TypeScript"],
}
STUDIES = {
    "kind": "education",
    "title": "B.Sc. Medieninformatik",
    "place": "",
    "time": "",
    "lines": [],
}


class FakeReader:
    """Change an answer to get another one. The rules in a request say which it gets."""

    def __init__(self) -> None:
        self.profile: dict[str, object] = {
            "search_terms": ["Webentwickler"],
            "city": "Hamburg",  # of the employer
            "skills": ["Vue 3", "Rust", "Docker"],
            "roles": [
                {"title": "Softwareentwicklerin", "start_year": 2022, "end_year": 2026}
            ],
            "education": [],
            "languages": [{"language": "Englisch", "level": "C2"}],
        }
        self.career: dict[str, object] = {"stations": [JOB, STUDIES]}
        self.questions: dict[str, object] = {"stations": []}
        self.sentences: dict[str, object] = {"facts": []}
        self.asked: list[str] = []  # all that each request has told the model
        # What happens while the model is writing.
        self.meanwhile: Callable[[], None] = lambda: None

    async def chat(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] = (),
        response_format: JsonObject | None = None,
    ) -> ChatResult:
        asked = "\n".join(message.content for message in messages)
        self.asked.append(asked)
        self.meanwhile()
        answer = self.profile
        if "write down the career" in asked:
            answer = self.career
        elif "like a good interviewer" in asked:
            answer = self.questions
        elif "a person's answers into facts" in asked:
            answer = self.sentences
        return ChatResult(
            message=AssistantMessage(content=json.dumps(answer)),
            done_reason="stop",
            prompt_tokens=0,
            cached_prompt_tokens=0,
            output_tokens=0,
            duration_s=0.0,
        )
