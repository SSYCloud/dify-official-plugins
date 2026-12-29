import re
from decimal import Decimal

import requests
from dify_plugin.errors.model import InvokeAuthorizationError, InvokeError

DEFAULT_URL = "https://router.shengsuanyun.com/api/v1"
REQUEST_ID = re.compile(r"[a-zA-Z0-9_-]{1,64}")
PENDING = {"SUBMITTING", "PENDING", "SUBMITTED", "QUEUED", "IN_PROGRESS"}


def base_url(credentials: dict) -> str:
    url = (credentials.get("base_url") or "").strip().rstrip("/") or DEFAULT_URL
    return url if url.endswith("/v1") else f"{url}/v1"


def request_task(
    credentials: dict, *, body: dict | None = None, request_id: str | None = None
) -> tuple[str, dict | None]:
    """Submit once or check once. A pending task returns its ID and no result."""
    key = (credentials.get("api_key") or "").strip()
    if not key:
        raise InvokeAuthorizationError("A ShengSuanYun API key is required.")
    url = f"{base_url(credentials)}/tasks/generations"
    headers = {"Authorization": f"Bearer {key}", "X-Title": "Dify"}
    try:
        if body is not None:
            response = requests.post(
                url, headers=headers, json=body, timeout=(10, 30), allow_redirects=False
            )
        else:
            if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
                raise InvokeError("Invalid ShengSuanYun request ID.")
            response = requests.get(
                f"{url}/{request_id}", headers=headers, timeout=(5, 15), allow_redirects=False
            )
        with response:
            status = response.status_code
            if request_id and (status == 429 or status >= 500):
                return request_id, None
            if status != 200:
                raise InvokeError(
                    f"ShengSuanYun task failed (HTTP {status}). Check key, quota and parameters."
                )
            result = response.json(parse_float=Decimal)
    except requests.exceptions.JSONDecodeError:
        raise InvokeError("Invalid ShengSuanYun task response.") from None
    except requests.RequestException:
        if request_id:
            return request_id, None
        raise InvokeError(
            "Submission unconfirmed. Check your ShengSuanYun tasks before retrying."
        ) from None

    match result:
        case {"code": "success", "data": {"request_id": str(job), "status": str(state)} as task}:
            if not REQUEST_ID.fullmatch(job) or (request_id and job != request_id):
                raise InvokeError("Invalid ShengSuanYun request ID.")
        case _:
            raise InvokeError("Invalid ShengSuanYun task response.")
    if state in PENDING:
        return job, None
    if state != "COMPLETED":
        reason = state if state in {"FAILED", "CANCELLED", "TIMEOUT"} else "unknown status"
        raise InvokeError(f"ShengSuanYun task {job} ended with {reason}.")
    if not isinstance(task.get("data"), dict):
        raise InvokeError("Missing ShengSuanYun task output.")
    return job, task
