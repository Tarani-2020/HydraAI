import ollama
import json
from pathlib import Path
from . import tools

class Role:
    ASSISTANT = "assistant"
    USER = "user"
    TOOL = "tool"

class OllamaClient:
    FINALIZE_AFTER_THINKING_PROMPT = (
        "You have already completed your reasoning. "
        "Now do not output more thinking. "
        "Produce exactly one of the following:\n"
        "1. the final user-facing answer\n"
        "2. a native tool call if a tool is still needed\n"
        "Do not stay in thinking-only mode."
    )

    def __init__(self):
        self.client = ollama.AsyncClient()
        self._stop = False
        self.toolManager = tools.ToolManager()
        self._register_tools()
        self.refreshTools()

    def _register_tools(self):
        tools_dir = Path(__file__).resolve().parent.parent / "tools"
        if not tools_dir.exists():
            return

        for path in sorted(tools_dir.glob("*.py")):
            try:
                self.toolManager.register_file(path)
            except Exception:
                continue
    
    def refreshTools(self):
        self.tools = self.toolManager.list_loaded()

    def stop(self):
        self._stop = True

    async def is_reachable(self) -> bool:
        try:
            client = self.client
            await client.list()
            return True
        except Exception:
            return False

    async def list_models(self) -> list[str]:
        client = self.client
        response = await client.list()
        return [model.model for model in response.models if model.model]

    async def chat_stream(self, model: str, messages: list[dict], system: str | None = None, think=None):
        self.refreshTools()
        client = self.client
        tool_functions = self.toolManager.get_tool_callables()
        max_tool_rounds = 8
        tool_rounds = 0
        if think is None:
            think = self._thinking_mode_for_model(model)
        thinking_recovery_attempts = 0

        while True:
            request_messages = list(messages)
            if system:
                request_messages.insert(0, {"role": "system", "content": system})
            if thinking_recovery_attempts > 0:
                request_messages.append(
                    {
                        "role": "user",
                        "content": self.FINALIZE_AFTER_THINKING_PROMPT,
                    }
                )

            assistant_content = ""
            assistant_thinking = ""
            tool_calls = []
            response = await client.chat(
                model=model,
                messages=request_messages,
                tools=tool_functions or None,
                think=think,
                stream=True,
            )

            async for chunk in response:
                if self._stop:
                    self._stop = False
                    return

                if chunk.message.content:
                    assistant_content += chunk.message.content
                    yield {"type": "token", "content": chunk.message.content}

                if getattr(chunk.message, "thinking", None):
                    assistant_thinking += chunk.message.thinking
                    yield {"type": "thinking", "content": chunk.message.thinking}

                if chunk.message.tool_calls:
                    tool_calls.extend(chunk.message.tool_calls)

            if think and assistant_thinking and not assistant_content and not tool_calls and thinking_recovery_attempts == 0:
                thinking_recovery_attempts = 1
                think = False
                yield {"type": "status", "content": "Thinking-only output received, retrying without thinking..."}
                continue
            if assistant_thinking and not assistant_content and not tool_calls and thinking_recovery_attempts == 1:
                thinking_recovery_attempts = 2
                yield {
                    "type": "status",
                    "content": "Reasoning received, asking model to finalize with an answer or tool call...",
                }
                continue
            if assistant_thinking and not assistant_content and not tool_calls and thinking_recovery_attempts >= 2:
                yield {
                    "type": "status",
                    "content": "Still only thinking, trying one final non-streaming completion...",
                }
                fallback = await client.chat(
                    model=model,
                    messages=request_messages,
                    tools=tool_functions or None,
                    think=False,
                    stream=False,
                )
                fallback_message = fallback.message
                fallback_content = fallback_message.content or ""
                fallback_tool_calls = list(fallback_message.tool_calls or [])

                if fallback_content:
                    yield {"type": "token", "content": fallback_content}
                    assistant_content = fallback_content

                if fallback_tool_calls:
                    tool_calls = fallback_tool_calls

                if not fallback_content and not fallback_tool_calls:
                    if assistant_thinking:
                        assistant_message = {"role": Role.ASSISTANT, "content": ""}
                        assistant_message["thinking"] = assistant_thinking
                        messages.append(assistant_message)
                    return

            if assistant_content or assistant_thinking or tool_calls:
                assistant_message = {"role": Role.ASSISTANT, "content": assistant_content}
                if assistant_thinking:
                    assistant_message["thinking"] = assistant_thinking
                if tool_calls:
                    assistant_message["tool_calls"] = [
                        self._serialize_tool_call(tool_call) for tool_call in tool_calls
                    ]
                messages.append(assistant_message)

            if not tool_calls:
                return

            tool_rounds += 1
            if tool_rounds >= max_tool_rounds:
                warning = "Tool error: Reached the maximum number of tool rounds for one response."
                yield {"type": "tool_result", "name": "system", "result": warning}
                messages.append(
                    {
                        "role": Role.TOOL,
                        "tool_name": "system",
                        "content": warning,
                    }
                )
                return

            for tool_call in tool_calls:
                tool_name = tool_call.function.name
                arguments = self._normalize_tool_arguments(tool_call.function.arguments)
                yield {"type": "tool_call", "name": tool_name, "arguments": arguments}
                try:
                    result = self.toolManager.run_tool(tool_name, arguments)
                except Exception as exc:
                    result = f"Tool error: {exc}"

                yield {"type": "tool_result", "name": tool_name, "result": str(result)}
                messages.append(
                    {
                        "role": Role.TOOL,
                        "tool_name": tool_name,
                        "content": str(result),
                    }
                )

    async def generate(self, model: str, prompt: str) -> str:
        client = self.client
        response = await client.generate(model=model, prompt=prompt)
        return (response.response or "").strip()

    def _normalize_tool_arguments(self, arguments) -> dict:
        if arguments is None:
            return {}
        if isinstance(arguments, dict):
            return arguments
        if isinstance(arguments, str):
            try:
                parsed = json.loads(arguments)
            except json.JSONDecodeError:
                return {}
            return parsed if isinstance(parsed, dict) else {}
        try:
            return dict(arguments)
        except Exception:
            return {}

    def _serialize_tool_call(self, tool_call) -> dict:
        arguments = self._normalize_tool_arguments(tool_call.function.arguments)
        serialized = {
            "function": {
                "name": tool_call.function.name,
                "arguments": arguments,
            }
        }
        tool_call_id = getattr(tool_call, "id", None)
        if tool_call_id is not None:
            serialized["id"] = tool_call_id
        return serialized

    def _thinking_mode_for_model(self, model: str):
        model_name = model.lower()
        if "gpt-oss" in model_name:
            return "medium"
        if any(name in model_name for name in ("qwen3", "deepseek-r1", "deepseek-v3.1")):
            return True
        return False
