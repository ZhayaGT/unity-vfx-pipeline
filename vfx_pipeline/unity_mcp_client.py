"""Unity 6.3 MCP adapter targeting `ai-game-developer` (script-execute / screenshot-isolated).

Instead of calling granular `rql-query` / `rql-mutate` 30+ times on Shuriken modules,
each pipeline phase sends 1 atomic `script-execute` payload to the C# `VFXAgentBridge`
classes inside the Unity project.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Protocol

from .schemas import CompactVFXAST


class UnityVFXBridge(Protocol):
    """Protocol implemented by live MCP transports or unit-test mocks."""

    def inspect_compact(self, prefab_path: str) -> CompactVFXAST:
        ...

    def compile_or_patch(
        self, mode: str, target_path: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        ...

    def render_preview(
        self, prefab_path: str, timestamps: Optional[list[float]] = None
    ) -> Dict[str, Any]:
        ...


@dataclass
class MCPToolCallPayload:
    tool_name: str
    arguments: Dict[str, Any]


McpInvoker = Callable[[str, Dict[str, Any]], Dict[str, Any]]


class AiGameDeveloperUnityBridge:
    """Translates high-level VFX bridge ops into single `script-execute` MCP calls."""

    def __init__(
        self,
        invoker: McpInvoker,
        snippet_include_dir: str = "VFXAgentBridge",
    ) -> None:
        self._invoke = invoker
        self.snippet_include_dir = snippet_include_dir

    def build_inspect_call(self, prefab_path: str) -> MCPToolCallPayload:
        return MCPToolCallPayload(
            tool_name="script-execute",
            arguments={
                "className": "VFXAgentBridge.VFXMcpEntrypoint",
                "methodName": "InspectCompact",
                "include": [self.snippet_include_dir],
                "parameters": json.dumps({"prefabPath": prefab_path}),
                "timeout": 30,
            },
        )

    def build_compile_or_patch_call(
        self, mode: str, target_path: str, payload: Dict[str, Any]
    ) -> MCPToolCallPayload:
        return MCPToolCallPayload(
            tool_name="script-execute",
            arguments={
                "className": "VFXAgentBridge.VFXMcpEntrypoint",
                "methodName": "CompileOrPatch",
                "include": [self.snippet_include_dir],
                "parameters": json.dumps(
                    {
                        "mode": mode,
                        "targetPath": target_path,
                        "payloadJson": json.dumps(payload, separators=(",", ":")),
                    }
                ),
                "timeout": 60,
            },
        )

    def build_render_preview_call(
        self, prefab_path: str, timestamps: Optional[list[float]] = None
    ) -> MCPToolCallPayload:
        ts = timestamps or [0.1, 0.35, 0.7]
        return MCPToolCallPayload(
            tool_name="script-execute",
            arguments={
                "className": "VFXAgentBridge.VFXMcpEntrypoint",
                "methodName": "RenderPreviewStrip",
                "include": [self.snippet_include_dir],
                "parameters": json.dumps(
                    {
                        "prefabPath": prefab_path,
                        "timestampsCsv": ",".join(str(t) for t in ts),
                    }
                ),
                "timeout": 45,
            },
        )

    def inspect_compact(self, prefab_path: str) -> CompactVFXAST:
        call = self.build_inspect_call(prefab_path)
        raw = self._invoke(call.tool_name, call.arguments)
        parsed = json.loads(raw["result"]) if isinstance(raw.get("result"), str) else raw
        return CompactVFXAST.model_validate(parsed)

    def compile_or_patch(
        self, mode: str, target_path: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        call = self.build_compile_or_patch_call(mode, target_path, payload)
        raw = self._invoke(call.tool_name, call.arguments)
        if isinstance(raw.get("result"), str):
            return json.loads(raw["result"])
        return raw

    def render_preview(
        self, prefab_path: str, timestamps: Optional[list[float]] = None
    ) -> Dict[str, Any]:
        call = self.build_render_preview_call(prefab_path, timestamps)
        raw = self._invoke(call.tool_name, call.arguments)
        if isinstance(raw.get("result"), str):
            return json.loads(raw["result"])
        return raw
