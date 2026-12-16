"""Python 3.10+ joint test client. Run next to v1_examples.py. No third-party dependencies."""

import argparse
import getpass
import http.cookiejar
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

if __package__:
    from .v1_examples import ALTERNATES, EXAMPLES, TEXT
else:
    from v1_examples import ALTERNATES, EXAMPLES, TEXT


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def communicate(base):
    jar = http.cookiejar.CookieJar()
    client = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPCookieProcessor(jar))

    def call(path, data=None):
        request = urllib.request.Request(
            base.rstrip("/") + path,
            data=None if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with client.open(request, timeout=40) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            try:
                detail = json.load(exc).get("detail")
                if isinstance(detail, list):
                    detail = [(e.get("loc"), e.get("type")) for e in detail]
            except (ValueError, AttributeError):
                detail = "请检查反向代理与服务地址"
            raise SystemExit(f"{path} HTTP {exc.code} {detail}") from None
        except (OSError, ValueError) as exc:
            raise SystemExit(
                f"{path} 连接或 JSON 响应异常 {type(exc).__name__}。如已提交，请用原 key 重试。"
            ) from None

    return call


def exercise(call, args):
    if args.register_sample:
        status, data = call(
            "/api/v2/data-assets",
            {
                "project_id": args.project,
                "source_id": args.source,
                "source_version": "1",
                "name": "南园开放记录",
                "provenance": "合成联调资料",
                "modality": "text",
                "media_type": "text/plain",
                "classification": "public",
                "content": TEXT,
            },
        )
        if status != 201 or data.get("source_id") != args.source:
            raise SystemExit("未确认资料登记")
        print("已登记一份合成公开资料", data["source_id"])
        return
    if args.run_id:
        rid = args.run_id
    else:
        path = OPERATIONS[args.example]
        params = (ALTERNATES if args.example.endswith("-2") else EXAMPLES)[path][0]
        key = args.key or uuid.uuid4().hex
        print("idempotency_key", key, flush=True)
        body = {
            "project_id": args.project,
            "public_egress_authorized": True,
            "source_ids": [args.source],
            "idempotency_key": key,
            **params,
        }
        status, data = call("/v1/" + path, body)
        if status != 202 or not data.get("run_id"):
            raise SystemExit("提交响应与约定不符")
        rid = data["run_id"]
        print("run_id", rid, flush=True)
        if call("/v1/" + path, body)[1].get("run_id") != rid:
            raise SystemExit("同键重试未返回原任务")
    url = "/v1/runs/" + urllib.parse.quote(rid, safe="")
    until = time.monotonic() + args.timeout
    last = None
    while time.monotonic() < until:
        _, progress = call(url + "?detail=true")
        state = progress["status"]
        step = (state, progress["step"])
        if step != last:
            print(state, progress["step"] or "", flush=True)
            last = step
        if state == "succeeded":
            status, result = call(url + "/result")
            if status != 200 or not progress["citations"]:
                raise SystemExit("未取得结果或可核验出处")
            if not args.run_id:
                expected = (ALTERNATES if args.example.endswith("-2") else EXAMPLES)[path][1]
                if set(result) != set(expected):
                    raise SystemExit("返回字段与约定不符")
            print(
                json.dumps(
                    {
                        **{
                            key: progress[key]
                            for key in ("run_id", "operation", "parent_run_id", "result_type")
                            if key in progress
                        },
                        "result": result,
                        "citations": progress["citations"],
                        "missing": progress["missing"],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return
        if state in {"partial", "failed", "cancelled"}:
            raise SystemExit(f"{state} {progress['reason_code']} {progress['missing']}")
        time.sleep(3)
    raise SystemExit(f"客户端等待超时，后台可能仍在执行。请用 --run-id {rid} 继续查询。")


OPERATIONS = dict(zip(("E1", "E2", "E3", "R1", "R2", "R3", "R4", "G1", "G2"), EXAMPLES, strict=True))
OPERATIONS.update({"G1-2": "geo/overview", "G2-2": "geo/change"})


def main():
    parser = argparse.ArgumentParser(description="航智下游合成资料联调。提交任务可能产生模型费用。")
    parser.add_argument("--base", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--project")
    parser.add_argument("--source", default="demo-library")
    parser.add_argument("--example", choices=OPERATIONS, default="R3")
    parser.add_argument("--key")
    parser.add_argument("--timeout", type=int, default=300)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--authorize-public", action="store_true", help="允许本次公开资料交给已配置模型并提交任务"
    )
    mode.add_argument("--register-sample", action="store_true", help="仅登记一份公开合成资料，需项目写权限")
    mode.add_argument("--run-id", help="只查已有任务，不重复提交")
    args = parser.parse_args()
    if not args.run_id and not args.project:
        parser.error("请填写 --project")
    url = urllib.parse.urlsplit(args.base)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.query or url.fragment:
        parser.error("请填写不带账号、查询串和片段的站点 URL")
    call = communicate(args.base)
    call("/api/auth/login", {"username": args.user, "password": getpass.getpass("平台密码（输入不回显） ")})
    try:
        exercise(call, args)
    finally:
        call("/api/auth/logout", {})


if __name__ == "__main__":
    main()
