"""Chat Completions transport for live benchmark runs."""

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from review_sources import canonical


class APIError(RuntimeError):
    """A live request could not produce a model answer."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ChatCompletions:
    def __init__(
        self, base_url, api_key, *, model=None, service_tier=None, reasoning_effort=None
    ):
        url = urlsplit(base_url)
        local = url.hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            not url.hostname
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or (url.scheme != "https" and not (local and url.scheme == "http"))
        ):
            raise ValueError(
                "Provide an HTTPS API base URL such as https://api.openai.com/v1 (HTTP is supported on loopback)."
            )
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.model = model
        self.options = {
            "service_tier": service_tier,
            "reasoning_effort": reasoning_effort,
        }
        self.opener = build_opener(NoRedirect())
        self.calls = []

    def __call__(self, body):
        request_body = dict(body)
        changed_model = self.model is not None and self.model != body["model"]
        if self.model:
            request_body["model"] = self.model
        for name, value in self.options.items():
            if value == "omit" or (value is None and changed_model):
                request_body.pop(name, None)
            elif value is not None:
                request_body[name] = value
        req = Request(
            self.url,
            data=canonical(request_body),
            headers={
                "Authorization": "Bearer " + self.api_key,
                "Content-Type": "application/json",
            },
        )
        try:
            with self.opener.open(req, timeout=600) as response:
                envelope = json.load(response)
        except HTTPError as err:
            try:
                problem = json.loads(err.read(8192)).get("error", {})
                detail = problem.get("message") if isinstance(problem, dict) else None
            except (ValueError, AttributeError):
                detail = None
            detail = str(detail or err.reason).replace(self.api_key, "[redacted]")
            raise APIError(f"Chat Completions HTTP {err.code}: {detail}") from None
        except (URLError, OSError, ValueError) as err:
            raise APIError(f"Chat Completions request failed: {err}") from None
        try:
            choice = envelope["choices"][0]
            content = choice["message"].get("content")
        except (KeyError, IndexError, TypeError, AttributeError):
            raise APIError(
                "Chat Completions returned an invalid response envelope."
            ) from None
        self.calls.append(
            dict(
                requested_model=request_body["model"],
                model=envelope.get("model"),
                id=envelope.get("id"),
                finish_reason=choice.get("finish_reason"),
                service_tier=envelope.get("service_tier"),
                usage=envelope.get("usage"),
            )
        )
        try:
            return json.loads(content) if isinstance(content, str) else None
        except ValueError:
            return None
