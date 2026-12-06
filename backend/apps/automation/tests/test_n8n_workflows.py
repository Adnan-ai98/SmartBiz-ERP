"""The exported n8n workflows stay importable, credential-free and in step with
the event catalogue and the signing scheme."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from apps.automation.catalogue import EVENT_TYPES

WORKFLOWS = Path(__file__).resolve().parents[4] / "automation" / "n8n-workflows"
FILES = sorted(WORKFLOWS.glob("*.json"))


def test_six_workflows_are_exported() -> None:
    assert len(FILES) == 6


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_workflow_is_valid_and_has_no_secrets(path: Path) -> None:
    text = path.read_text()
    wf = json.loads(text)
    names = {n["name"] for n in wf["nodes"]}
    assert len(names) == len(wf["nodes"]), "node names must be unique"
    for src, conn in wf["connections"].items():
        assert src in names
        for branch in conn["main"]:
            for target in branch:
                assert target["node"] in names
    # No exported credentials or literal keys; secrets come from the environment.
    assert all("credentials" not in n for n in wf["nodes"])
    assert not re.search(r"sbz_live_|sbzsig_|whsec_", text)
    assert wf["active"] is False


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_workflow_verifies_known_events_and_reports_back(path: Path) -> None:
    wf = json.loads(path.read_text())
    nodes = {n["name"]: n for n in wf["nodes"]}
    verify = nodes["Verify SmartBiz signature"]["parameters"]["jsCode"]
    events = json.loads(re.search(r"const EXPECTED = (\[.*?\]);", verify).group(1))  # type: ignore[union-attr]
    assert events and all(e in EVENT_TYPES for e in events)
    assert "timingSafeEqual" in verify and "${ts}.${raw}" in verify
    callback = nodes["Report back to SmartBiz"]["parameters"]
    assert callback["url"].endswith("/integrations/n8n/callbacks/")
    headers = {h["name"] for h in callback["headerParameters"]["parameters"]}
    assert {"Authorization", "Idempotency-Key", "X-SmartBiz-Signature"} <= headers
    assert nodes["SmartBiz event"]["parameters"]["options"]["rawBody"] is True
