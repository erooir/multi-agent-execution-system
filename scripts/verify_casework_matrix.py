"""Read-only check of published scenarios and their versions on an isolated local deployment."""

import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx


def verify(url, output):
    parsed = urlsplit(url)
    if parsed.hostname != "127.0.0.1" or parsed.port in {None, 8000} or parsed.scheme != "http":
        raise ValueError("仅允许独立本机验收实例")
    private = (Path(__file__).resolve().parents[1] / ".local").resolve()
    output = output.resolve()
    if not output.is_relative_to(private) or output.exists():
        raise ValueError("使用 .local 内的新验收输出文件")
    output.parent.mkdir(parents=True, exist_ok=True)
    expected = {f"{group}{n:02d}" for group in "BGT" for n in range(1, 11)}
    with httpx.Client(base_url=url, trust_env=False, timeout=30) as client:
        client.post(
            "/api/auth/login",
            json={
                "username": os.getenv("HANGZHI_SMOKE_USERNAME", "admin"),
                "password": os.environ["HANGZHI_SMOKE_PASSWORD"],
            },
        ).raise_for_status()
        try:
            profiles = client.get("/api/v2/casework/catalog").raise_for_status().json()
            state = {
                kind: client.get("/api/v2/" + kind).raise_for_status().json()
                for kind in ("agents", "workflows")
            }
            agents = {
                a["id"]: a
                for a in state["agents"]
                if a.get("edition_executor") and a["status"] == "published"
            }
            flows = {
                w["id"]: w
                for w in state["workflows"]
                if w.get("edition_executor") and w["status"] == "published"
            }
            cases = {}
            for profile in profiles:
                workflow = flows.get(profile["workflow_id"], {})
                nodes = workflow.get("nodes", [])
                valid = (
                    profile["published"]
                    and profile["tools_current"]
                    and [n["id"] for n in nodes] == ["prepare", "analyze", "review"]
                    and all(
                        n.get("agent_version") == agents.get(n["agent_id"], {}).get("current_version", -1)
                        for n in nodes
                    )
                    and agents[nodes[1]["agent_id"]].get("edition_case_id") == profile["id"]
                )
                cases[profile["id"]] = {
                    "valid": bool(valid),
                    "version": workflow.get("current_version"),
                    "source_count": len(profile["case_request"]["input_refs"]),
                }
            ok = (
                len(profiles) == len(flows) == 30
                and set(cases) == expected
                and len(agents) == 32
                and all(row["valid"] for row in cases.values())
            )
            report = {
                "valid": ok,
                "scope": "catalogue_only",
                "scenario_agents": len(agents),
                "workflows": len(flows),
                "cases": cases,
            }
            with output.open("x", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
            return ok
        finally:
            client.post("/api/auth/logout")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="检查系统场景目录、岗位与流程版本，不创建任务或调用模型。")
    parser.add_argument("--url", default="http://127.0.0.1:8100")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(0 if verify(args.url, args.output) else 2)
