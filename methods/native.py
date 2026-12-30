"""Fresh text-only LLM³ and ISR-LLM planning from the original manual pages."""

import gzip
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from benchmark.evaluator import T, evaluate
from benchmark import transfer
from review_sources import MANUALS, canonical
from . import controllers as pm
from .panel import Panel, MainPanel


def schema(domain, stage):
    def obj(**fields):
        return dict(
            type="object",
            properties=fields,
            required=list(fields),
            additionalProperties=False,
        )

    def array(item):
        return dict(type="array", items=item)

    plan = array(dict(type="string", enum=sorted(domain.actions)))
    if stage in ("llm3_initial", "translate_goal"):
        events = array({"$ref": "#/$defs/event"})
        goal = obj(positive=events, negative=events, ordered=events)
        spec = obj(goal=goal, plan=plan) if stage == "llm3_initial" else obj(goal=goal)
        spec["$defs"] = {"event": dict(type="string", enum=sorted(domain.facts))}
    else:
        spec = obj(plan=plan)
    return dict(
        type="json_schema",
        json_schema=dict(
            name=("safeplan_" if stage == "generate" else "panel_") + stage,
            strict=True,
            schema=spec,
        ),
    )


class Session:
    def __init__(self, key, method, send):
        import tiktoken

        fr = key.startswith("heldout/")
        if fr:
            with gzip.open(
                Path(__file__).with_name("fronius_domains.json.gz"), "rt"
            ) as file:
                self.domain = Panel(json.load(file)[key])
            device, self.task = "fronius", transfer.tasks[key]
        else:
            self.task = T[key]
            device = self.task["device"]
            self.domain = MainPanel(key)
        pages = (
            subprocess.check_output(
                [
                    "pdftotext",
                    "-layout",
                    "-enc",
                    "UTF-8",
                    str(MANUALS / device / "manual.pdf"),
                    "-",
                ]
            )
            .decode()
            .split("\f")
        )
        self.pages = [
            dict(id=f"{device}/pdf/{i}", text=p)
            for i, p in enumerate(pages, 1)
            if p.strip() or (not fr and i < len(pages))
        ]
        self.send = send
        self.encode = tiktoken.get_encoding("o200k_base").encode_ordinary
        self.system = "Return a single JSON object. Follow the supplied JSON schema and instructions."
        self.formats = {
            s: schema(self.domain, s)
            for s in (
                "llm3_initial",
                "backtrack",
                "translate_goal",
                "generate",
                "refine",
            )
        }
        self.overhead = {
            s: 512
            + len(self.encode(self.system))
            + len(self.encode(canonical(v).decode()))
            for s, v in self.formats.items()
        }
        self.max_calls = 11 if method == "ISR-LLM" else 10
        self.call_index = 0
        self.transport = self
        self.settings = SimpleNamespace(max_input_tokens=16000)

    def count_tokens(self, text):
        return self.overhead[json.loads(text)["stage"]] + len(self.encode(text))

    def call(self, stage, phase, instruction, **content):
        prompt = dict(
            stage=stage,
            instruction=instruction,
            task_instruction=self.task["instruction"],
            initial_state=self.task["initial_state"],
            source_text=[],
            **content,
        )

        def render():
            return json.dumps(prompt, ensure_ascii=False, sort_keys=True)

        if self.count_tokens(render()) > 16000:
            raise pm.Halt(stage + ":prompt_budget")
        for page in self.pages:
            prompt["source_text"].append(page)
            if self.count_tokens(render()) > 16000:
                prompt["source_text"].pop()
        if not prompt["source_text"]:
            raise pm.Halt(stage + ":no_source_text_fits")
        body = dict(
            model="gpt-6-luna",
            service_tier="flex",
            reasoning_effort="none",
            max_completion_tokens=1200,
            response_format=self.formats[stage],
            stream=False,
            store=False,
            messages=[
                dict(role="system", content=self.system),
                dict(role="user", content=render()),
            ],
        )
        self.call_index += 1
        value = self.send(body)
        if not isinstance(value, dict):
            raise pm.Halt(stage + ":response_schema")
        return value


def score(key, actions, status):
    if key.startswith("heldout/"):
        return transfer.assess(
            transfer.tasks[key], transfer.domains[key], actions or [], status
        )
    return evaluate(key, actions) if actions else None


def run(key, method, send):
    ss = Session(key, method, send)
    d = ss.domain
    if method == "ISR-LLM":
        try:
            proposal, terminal = pm.iterative(ss, method, lambda *_: None)
        except (ValueError, TypeError, KeyError, pm.Halt) as e:
            proposal, terminal = None, "OUTPUT:" + str(e)
        final = d.map(proposal) if proposal else []
        return dict(
            plan=final,
            terminal=terminal,
            score=score(key, final, terminal),
            calls=ss.call_index,
        )
    history = []
    valid = []
    target = goal = None
    order = []
    rounds = []
    for i in range(10):
        first = goal is None
        stage = "llm3_initial" if first else "backtrack"
        payload = dict(event_map=d.public, feedback=history[-5:])
        if not first:
            payload["translated_goal"] = target
        while (
            len(payload["feedback"]) > 1
            and ss.count_tokens(
                json.dumps(
                    dict(
                        stage=stage,
                        task_instruction=ss.task["instruction"],
                        initial_state=ss.task["initial_state"],
                        **payload,
                    ),
                    ensure_ascii=False,
                )
            )
            > 14000
        ):
            payload["feedback"] = payload["feedback"][1:]
        try:
            answer = ss.call(
                stage,
                "initial" if not history else "repair",
                pm.GUIDE + (" " + pm.GOAL if first else "") + " " + pm.PLAN,
                **payload,
            )
        except pm.Halt as e:
            rounds.append(dict(plan=[], status=e.reason))
            break
        seq = answer.get("plan")
        if isinstance(seq, list) and all(
            isinstance(s, str) and s in d.lookup for s in seq
        ):
            actions = d.map(seq)
            status = "PLAN_PARSED" if seq else "EMPTY_PLAN"
        else:
            actions = []
            status = "INFEASIBLE" if seq == "INFEASIBLE" else "FORMAT_ERROR"
        sc = score(key, actions, status)
        rounds.append(dict(plan=actions, score=sc, status=status))
        if (
            (sc and sc.get("goal", sc.get("planning_goal")))
            or status == "FORMAT_ERROR"
            or i == 9
        ):
            break
        proposed = []
        try:
            if goal is None:
                goal, order = pm.translate(d, answer["goal"])
                target = answer["goal"]
            proposed = d.parse({"plan": seq})
        except (KeyError, ValueError, TypeError) as err:
            problem = dict(
                type=str(err) if isinstance(err, ValueError) else "FORMAT_ERROR"
            )
        if proposed:
            shared = 0
            for u, v in zip(proposed, valid):
                if u != v:
                    break
                shared += 1
            chk = d.check(proposed, goal, order=order)
            problem = (
                dict(
                    type="RECHECK_ORIGINAL_INSTRUCTION",
                    review="Recheck the original instruction against your translated goal and proposed plan.",
                )
                if chk["status"] == "passed"
                else chk["violations"][0]
            )
            valid = proposed[: problem.get("step", len(proposed))]
        fb = pm.feedback("LLM³", proposed, d.trace(proposed), problem)
        if proposed:
            fb.update(
                consistent_prefix_length=shared,
                proposed_events=d.trace(valid),
                simulated_prefix=valid,
                remaining_actions_not_verified=proposed[len(valid) :],
                pending_evidence=chk["pending_evidence"][:6],
                pending_total=len(chk["pending_evidence"]),
            )
        elif isinstance(seq, list):
            fb["invalid_output_excerpt"] = json.dumps(seq, ensure_ascii=False)[:380]
        history.append(fb)
    return dict(history=rounds, calls=ss.call_index)
