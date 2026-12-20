"""One in-memory WebAssembly interpreter per graph computation."""

from __future__ import annotations

import asyncio
import json
from functools import cache

from ..script_sandbox import MAX_WIRE_BYTES, validate_code

OUTPUT_BYTES = 128 * 1024
TIMEOUT_MS = 15_000
MAX_FUEL = 8_000_000_000


class PlanningUnavailable(RuntimeError):
    """Only graph creation needs the bundled Python interpreter."""


@cache
def prepare() -> str:
    """Check the installed runtime once per worker, before requesting a program."""
    try:
        import eryx
    except (ImportError, OSError) as exc:
        raise PlanningUnavailable("流程生成组件未安装完整，请重新安装项目依赖后重试。") from exc
    try:
        # Warm the shared engine only. Each program gets new memory and a private VFS.
        eryx.Session().execute("pass")
    except (eryx.EryxError, OSError, RuntimeError) as exc:
        raise PlanningUnavailable("流程生成组件未能启动，请检查安装环境后重试。") from exc
    return "pyeryx-" + eryx.__version__


async def run_program(code: str, payload: dict) -> dict:
    """No host file, user environment, host function, network or persistent session."""
    import eryx

    validate_code(code)
    packet = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(packet.encode()) > MAX_WIRE_BYTES:
        raise ValueError("sandbox_input_limit")

    cancel = eryx.CancelToken()
    size = 0

    def count_output(data):
        nonlocal size
        size += len(data)
        if size > OUTPUT_BYTES:
            cancel.cancel()

    try:
        guest = await asyncio.to_thread(
            eryx.Session,
            vfs=eryx.VfsStorage(max_bytes=8 * 1024**2),
            vfs_mount_path="/input",
            resource_limits=eryx.ResourceLimits(
                execution_timeout_ms=TIMEOUT_MS,
                max_memory_bytes=256 * 1024**2,
                max_fuel=MAX_FUEL,
                max_callback_invocations=0,
            ),
            on_stdout=count_output,
            on_stderr=count_output,
        )
        # Only a quoted string literal is interpolated, never the generated program.
        # /input is entirely in WASM memory, including any scratch files the guest creates.
        await guest.execute_async(
            "with open('/input/payload.json','w',encoding='utf-8') as f:\n    f.write(" + repr(packet) + ")"
        )
        result = await guest.execute_async(code, cancel=cancel)
    except asyncio.CancelledError:
        cancel.cancel()
        raise
    except eryx.TimeoutError:
        return {"returncode": 124, "timed_out": True}
    except eryx.CancelledError:
        if not cancel.cancelled:
            raise
        return {"returncode": 1, "stderr": "Planning output exceeds 128 KiB."}
    except (eryx.ResourceLimitError, eryx.ExecutionError) as exc:
        return {"returncode": 1, "stderr": str(exc)[-2000:]}
    except (eryx.EryxError, OSError, RuntimeError) as exc:
        raise PlanningUnavailable("流程计算未能启动，请检查项目依赖后重试。") from exc
    if size > OUTPUT_BYTES or len(result.stdout) + len(result.stderr) > OUTPUT_BYTES:
        return {"returncode": 1, "stderr": "Planning output exceeds 128 KiB."}
    return {"returncode": 0, "stdout": result.stdout_text, "seconds": result.duration_ms / 1000}
