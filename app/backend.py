"""Frontend backend adapters: in-process service or remote FastAPI."""

from __future__ import annotations

from typing import Any

import httpx

from .errors import AppError


class BackendError(AppError):
    code = "backend_error"
    status_code = 502
    retryable = True

    @classmethod
    def default_message(cls) -> str:
        return "Backend is temporarily unavailable."


class LocalBackend:
    """Calls FarmService in the same process (single Streamlit deployment)."""

    can_seed = True

    def __init__(self, service: Any):
        self.service = service

    def list_farms(self) -> list[dict]:
        return self.service.list_farms()

    def create_farm(self, **fields: Any) -> dict:
        return self.service.create_farm(**fields)

    def chat(self, farm_id: str, prompt: str, history: list[dict] | None = None) -> dict:
        return self.service.chat(farm_id, prompt, history=history)

    def know(self, farm_id: str) -> dict:
        return self.service.know(farm_id)

    def memories(self, farm_id: str, type: str | None = None, limit: int = 200) -> list[dict]:  # noqa: A002
        return self.service.memories(farm_id, type=type, limit=limit)

    def seed(self, token: str | None = None) -> dict:
        return self.service.seed()


class RemoteBackend:
    """Calls the FastAPI backend over HTTPS."""

    can_seed = True

    def __init__(self, base_url: str, timeout: float = 60.0, transport: Any = None):
        kwargs: dict[str, Any] = {"base_url": base_url.rstrip("/"), "timeout": timeout}
        if transport is not None:
            kwargs["transport"] = transport
        self._client = httpx.Client(**kwargs)

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise BackendError(f"Could not reach the backend: {exc}") from exc
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if response.status_code >= 400:
            message = None
            if isinstance(payload, dict):
                message = payload.get("message")
            raise BackendError(message or f"Backend returned HTTP {response.status_code}.")
        return payload

    def list_farms(self) -> list[dict]:
        return self._request("GET", "/farms")

    def create_farm(self, **fields: Any) -> dict:
        body = {
            "name": fields.get("name"),
            "location": fields.get("location"),
            "crop": fields.get("crop") or fields.get("primary_crop"),
            "soil_type": fields.get("soil_type"),
            "plot_size_acres": fields.get("plot_size_acres"),
        }
        data = self._request("POST", "/farms", json=body)
        return data

    def chat(self, farm_id: str, prompt: str, history: list[dict] | None = None) -> dict:
        body: dict[str, Any] = {"farm_id": farm_id, "prompt": prompt}
        if history:
            body["history"] = history[-10:]
        return self._request("POST", "/chat", json=body)

    def know(self, farm_id: str) -> dict:
        return self._request("GET", f"/farms/{farm_id}/know")

    def memories(self, farm_id: str, type: str | None = None, limit: int = 200) -> list[dict]:  # noqa: A002
        params: dict[str, Any] = {"limit": limit}
        if type:
            params["type"] = type
        return self._request("GET", f"/farms/{farm_id}/memories", params=params)

    def seed(self, token: str | None = None) -> dict:
        if not token:
            raise BackendError("Seed token is required when using a remote backend.")
        return self._request("POST", "/admin/seed", params={"token": token})
