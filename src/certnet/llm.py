"""Open-weight LLM proposer via a local Ollama server (no external calls)."""
from __future__ import annotations

import json
import time
import urllib.request
from typing import Any, Dict, List, Optional

SYSTEM = """You are the planning component of a TSN network recovery system.
A link failed. A certified fallback configuration is installed; some flows were
shed (dropped) to keep every remaining flow within its deadline.
Your job: propose actions that re-admit as many shed flows as possible,
higher priority first. Every proposal is checked by a sound network-calculus
certifier; unsafe proposals are rejected and nothing is applied.

Reply with ONLY a JSON object of the form
{"reasoning": "<one or two sentences>",
 "actions": [{"type": "admit", "flow": "<name>", "path": ["h..", "s..", ..., "h.."]},
             {"type": "reroute", "flow": "<name>", "path": [...]},
             {"type": "shed", "flow": "<name>"}]}
Rules: paths must start and end at the flow's own hosts, use only existing
links, and must not use the failed link. "admit" is only for shed flows;
"reroute" and "shed" only for currently admitted flows. Propose a complete set
of actions each time (it replaces your previous proposal)."""


class OllamaProposer:
    def __init__(self, model: str = "qwen2.5:7b-instruct", host: str = "http://127.0.0.1:11434",
                 temperature: float = 0.2, seed: int = 0, timeout: float = 300.0):
        self.model, self.host, self.temperature, self.seed, self.timeout = model, host, temperature, seed, timeout
        self.calls: List[Dict[str, Any]] = []

    def _chat(self, messages) -> str:
        body = json.dumps({"model": self.model, "messages": messages, "stream": False, "format": "json",
                           "options": {"temperature": self.temperature, "seed": self.seed, "num_ctx": 8192}}).encode()
        req = urllib.request.Request(self.host + "/api/chat", data=body, headers={"Content-Type": "application/json"})
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            out = json.loads(r.read())
        self.calls.append({"latency_s": time.perf_counter() - t0,
                           "prompt_tokens": out.get("prompt_eval_count"), "output_tokens": out.get("eval_count")})
        return out["message"]["content"]

    def propose(self, incident: Dict[str, Any], history: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        msgs = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": "Incident:\n" + json.dumps(incident, indent=1)}]
        for h in history:
            msgs.append({"role": "assistant", "content": json.dumps(h["proposal"])})
            msgs.append({"role": "user", "content": "Certifier verdict:\n" + json.dumps(h["feedback"]) +
                         "\nRevise your proposal."})
        txt = self._chat(msgs)
        try:
            prop = json.loads(txt)
        except json.JSONDecodeError:
            return {"actions": [], "_raw": txt}
        if not isinstance(prop, dict):
            return {"actions": [], "_raw": txt}
        return prop


SYSTEM_MENU = """You are the planning component of a TSN network recovery system.
A link failed. A certified fallback configuration is installed; some flows were
shed (dropped) so that every remaining flow meets its deadline.
Goal: maximise the total priority of admitted flows. You may (a) admit a shed
flow on one of its listed paths, (b) move an admitted flow to another of its
listed paths to make room, (c) drop an admitted flow of lower priority to make
room for a higher-priority one. Every proposal is checked by a sound
network-calculus certifier; unsafe proposals are rejected and nothing is applied.

Reply with ONLY a JSON object:
{"reasoning": "<one or two sentences>", "assign": {"<flow>": "<path id>" or "drop", ...}}
Use only flow names and path ids from the incident. Each proposal is applied to
the fallback state, so restate every change you want each time."""


class OllamaMenuProposer(OllamaProposer):
    def propose(self, incident, history):
        msgs = [{"role": "system", "content": SYSTEM_MENU},
                {"role": "user", "content": "Incident:\n" + json.dumps(incident)}]
        for h in history:
            msgs.append({"role": "assistant", "content": json.dumps(h["proposal"])})
            msgs.append({"role": "user", "content": "Certifier verdict:\n" + json.dumps(h["feedback"]) +
                         "\nPropose again (you may improve on an accepted proposal)."})
        txt = self._chat(msgs)
        try:
            prop = json.loads(txt)
        except json.JSONDecodeError:
            return {"assign": {}, "_raw": txt}
        return prop if isinstance(prop, dict) else {"assign": {}, "_raw": txt}
