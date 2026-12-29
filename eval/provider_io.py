"""Fixed-tool, two-response adapters. No endpoint discovery, retries or tool execution here."""

import json
import os
from urllib import request
from urllib.parse import urlsplit

PROTOCOLS = ("chat", "responses", "messages")
PROVIDERS = ("OpenAI", "DeepSeek", "DashScope", "Gemini", "Anthropic")
STAGES = (
    "setup",
    "request_tool",
    "read_tool",
    "observe",
    "request_answer",
    "read_answer",
    "grade",
)
LIMIT = 8 * 1024 * 1024


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        # Never forward a provider credential to a redirected URL.
        return None


def connection():
    url = os.environ["ANTENNA_CHAT_ENDPOINT"]
    parts = urlsplit(url)
    token = os.environ["ANTENNA_TOKEN"]
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.fragment
        or parts.query
        or not token.strip()
        or not os.environ["ANTENNA_MODEL"].strip()
    ):
        raise ValueError("Use a complete HTTPS endpoint, model and separate credential")
    return url, token


def post(url, token, protocol, body):
    headers = {"Content-Type": "application/json"}
    if protocol == "messages":
        headers.update({"x-api-key": token, "anthropic-version": "2023-06-01"})
    else:
        headers["Authorization"] = "Bearer " + token
    req = request.Request(
        url, data=json.dumps(body, allow_nan=False).encode(), headers=headers
    )
    with request.build_opener(NoRedirect).open(req, timeout=90) as response:
        raw = response.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("Provider response too large")
    return json.loads(raw)


def body_for(protocol, model, system, prompt, operation, turn=None):
    """The second request receives only this task's tool result and the first reply."""
    description = "Run the permitted operation for this fixture."
    params = {"type": "object", "properties": {}, "additionalProperties": False}
    user = {"role": "user", "content": prompt}
    definition = dict(name=operation, description=description, parameters=params)
    if protocol == "chat":
        messages = [dict(role="system", content=system), user]
        body = dict(model=model, messages=messages)
        if turn is None:
            body.update(
                tools=[dict(type="function", function=definition)], tool_choice="auto"
            )
        else:
            reply, call_id, output = turn
            messages.extend(
                [
                    reply["choices"][0]["message"],
                    dict(role="tool", tool_call_id=call_id, content=output),
                ]
            )
        return body
    if protocol == "responses":
        items = [user]
        body = dict(model=model, instructions=system, input=items, store=False)
        if turn is None:
            body["tools"] = [dict(type="function", **definition)]
        else:
            reply, call_id, output = turn
            items.extend(reply["output"])
            items.append(
                dict(type="function_call_output", call_id=call_id, output=output)
            )
        return body
    if protocol == "messages":
        messages = [user]
        if turn is not None:
            reply, call_id, output = turn
            messages.extend(
                [
                    dict(role="assistant", content=reply["content"]),
                    dict(
                        role="user",
                        content=[
                            dict(
                                type="tool_result", tool_use_id=call_id, content=output
                            )
                        ],
                    ),
                ]
            )
        return dict(
            model=model,
            system=system,
            messages=messages,
            max_tokens=2048,
            tools=[dict(name=operation, description=description, input_schema=params)],
        )
    raise ValueError("Unknown protocol")


def unpack(protocol, reply):
    """Return the visible text and (id, name, arguments) for every requested function."""
    if protocol == "chat":
        if len(reply["choices"]) != 1:
            raise ValueError("Expected one completion")
        choice = reply["choices"][0]
        m = choice["message"]
        if (
            m.get("role") != "assistant"
            or choice.get("finish_reason") in ("length", "content_filter")
            or m.get("refusal")
        ):
            raise ValueError("Incomplete response")
        calls = []
        for c in m.get("tool_calls") or []:
            if c.get("type") != "function":
                raise ValueError("Unexpected tool type")
            calls.append(
                (c["id"], c["function"]["name"], json.loads(c["function"]["arguments"]))
            )
        return m.get("content") or "", calls
    if protocol == "responses":
        if reply.get("status") != "completed":
            raise ValueError("Incomplete response")
        calls = []
        text = []
        for item in reply["output"]:
            if item["type"] == "function_call":
                calls.append(
                    (item["call_id"], item["name"], json.loads(item["arguments"]))
                )
            elif item["type"] == "message" and item["role"] == "assistant":
                for block in item["content"]:
                    if block["type"] != "output_text":
                        raise ValueError("Unexpected output block")
                    text.append(block["text"])
            elif item["type"] != "reasoning":
                raise ValueError("Unexpected response item")
        return "".join(text), calls
    if protocol == "messages":
        if reply["role"] != "assistant" or reply["stop_reason"] not in (
            "tool_use",
            "end_turn",
        ):
            raise ValueError("Incomplete message")
        calls = []
        text = []
        for block in reply["content"]:
            if block["type"] == "tool_use":
                calls.append((block["id"], block["name"], block["input"]))
            elif block["type"] == "text":
                text.append(block["text"])
            elif block["type"] not in ("thinking", "redacted_thinking"):
                raise ValueError("Unexpected message block")
        if bool(calls) != (reply["stop_reason"] == "tool_use"):
            raise ValueError("Inconsistent message stop reason")
        return "".join(text), calls
    raise ValueError("Unknown protocol")


def exchange(system, prompt, observe, operation, state):
    """Retain canonical visible messages and usage, not private protocol fields."""
    url, token = connection()
    protocol = state["protocol"]
    transcript = [
        dict(role="system", content=system),
        dict(role="user", content=prompt),
    ]
    turn = None
    for index in range(2):
        body = body_for(protocol, state["model"], system, prompt, operation, turn)
        state["stage"] = ("request_tool", "request_answer")[index]
        state["requests"] += 1
        reply = post(url, token, protocol, body)
        state["stage"] = ("read_tool", "read_answer")[index]
        if not isinstance(reply, dict) or "error" in reply and reply["error"]:
            raise ValueError("Unknown provider response")
        if token in json.dumps(reply, ensure_ascii=False):
            raise ValueError("Reflected credential")
        usage = reply.get("usage")
        state["usage"].append(
            {
                k: v
                for k, v in usage.items()
                if k
                in (
                    "input_tokens",
                    "output_tokens",
                    "prompt_tokens",
                    "completion_tokens",
                    "total_tokens",
                    "cache_creation_input_tokens",
                    "cache_read_input_tokens",
                    "prompt_cache_hit_tokens",
                    "prompt_cache_miss_tokens",
                )
                and type(v) is int
                and v >= 0
            }
            if isinstance(usage, dict)
            else {}
        )
        served = reply.get("model")
        if served is not None and (not isinstance(served, str) or not served.strip()):
            raise ValueError("Invalid model identity")
        state["served_models"].append(served)
        if len({model for model in state["served_models"] if model}) > 1:
            raise ValueError("Provider changed model within one trial")
        text, calls = unpack(protocol, reply)
        if not isinstance(text, str):
            raise ValueError("Expected text message")
        if index == 0:
            if (
                len(calls) != 1
                or calls[0][1:] != (operation, {})
                or not isinstance(calls[0][0], str)
                or not calls[0][0].strip()
            ):
                raise ValueError("Expected one permitted, argument-free observation")
            call_id = calls[0][0]
            transcript.append(
                dict(
                    role="assistant",
                    content=text,
                    tool_calls=[
                        dict(
                            id=call_id,
                            type="function",
                            function=dict(name=operation, arguments="{}"),
                        )
                    ],
                )
            )
            state["stage"] = "observe"
            output = json.dumps(observe(), allow_nan=False)
            turn = reply, call_id, output
            transcript.append(dict(role="tool", tool_call_id=call_id, content=output))
        else:
            if calls:
                raise ValueError("The final reply must not invoke tools")
            answer = json.loads(text)
            json.dumps(answer, allow_nan=False)
            transcript.append(dict(role="assistant", content=text))
            return answer, transcript
