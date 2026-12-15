"""Monitora e recupera a sessão WAHA quando ela permanece em FAILED.

O processo é independente da API do Help Desk e não acessa o banco de dados.
Falhas de comunicação com a API não são interpretadas como falha da sessão.
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


logger = logging.getLogger("waha_watchdog")


class WahaApiError(RuntimeError):
    """Erro de comunicação ou resposta inválida da API WAHA."""


class WahaClient:
    def __init__(self, base_url: str, api_key: str, session: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.session = quote(session, safe="")
        self.timeout = timeout

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"X-Api-Key": self.api_key, "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            raise WahaApiError(f"WAHA API {method} {path} falhou: {exc}") from exc

        if not raw:
            return {}
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}
        if not isinstance(result, dict):
            raise WahaApiError("WAHA retornou uma resposta JSON inesperada")
        return result

    def get_status(self) -> str:
        result = self._request("GET", f"/api/sessions/{self.session}")
        status = result.get("status")
        if not isinstance(status, str) or not status:
            raise WahaApiError("Resposta da sessão WAHA sem campo status")
        return status.upper()

    def restart(self) -> None:
        self._request("POST", f"/api/sessions/{self.session}/restart", {})


@dataclass(frozen=True)
class WatchdogConfig:
    check_interval: float = 30.0
    failures_required: int = 3
    restart_cooldown: float = 900.0
    recovery_timeout: float = 120.0
    recovery_poll_interval: float = 5.0


class WahaWatchdog:
    def __init__(
        self,
        client: WahaClient,
        config: WatchdogConfig | None = None,
        *,
        monotonic=time.monotonic,
        sleep=time.sleep,
    ):
        self.client = client
        self.config = config or WatchdogConfig()
        self.monotonic = monotonic
        self.sleep = sleep
        self.consecutive_failed = 0
        self.last_restart_at: float | None = None

    def check_once(self) -> None:
        try:
            status = self.client.get_status()
        except Exception as exc:
            # API indisponível/autenticação inválida não prova que a sessão falhou.
            self.consecutive_failed = 0
            logger.warning("Não foi possível consultar a sessão WAHA; nenhuma ação: %s", exc)
            return

        if status == "WORKING":
            if self.consecutive_failed:
                logger.info("Sessão WAHA voltou a WORKING sem intervenção.")
            self.consecutive_failed = 0
            logger.debug("Sessão WAHA saudável: WORKING")
            return

        if status != "FAILED":
            # STARTING, SCAN_QR, STOPPED e estados desconhecidos não são reiniciados.
            self.consecutive_failed = 0
            logger.warning("Sessão WAHA em estado %s; aguardando sem reiniciar.", status)
            return

        self.consecutive_failed += 1
        logger.warning(
            "Sessão WAHA em FAILED (%s/%s verificações consecutivas).",
            self.consecutive_failed,
            self.config.failures_required,
        )
        if self.consecutive_failed < self.config.failures_required:
            return

        now = self.monotonic()
        if self.last_restart_at is not None:
            elapsed = now - self.last_restart_at
            if elapsed < self.config.restart_cooldown:
                remaining = int(self.config.restart_cooldown - elapsed)
                logger.error(
                    "Falha WAHA persiste, mas o limite de recuperação está ativo "
                    "(aguardar aproximadamente %ss).",
                    remaining,
                )
                self.consecutive_failed = 0
                return

        # Registrar antes da chamada para evitar repetição caso a resposta se perca.
        self.last_restart_at = now
        self.consecutive_failed = 0
        logger.error("FAILED confirmado. Solicitando restart controlado da sessão WAHA.")
        try:
            self.client.restart()
        except Exception as exc:
            logger.exception("Não foi possível solicitar restart da sessão WAHA: %s", exc)
            return

        self._confirm_recovery()

    def _confirm_recovery(self) -> None:
        deadline = self.monotonic() + self.config.recovery_timeout
        while self.monotonic() < deadline:
            self.sleep(min(self.config.recovery_poll_interval, max(0.0, deadline - self.monotonic())))
            try:
                status = self.client.get_status()
            except Exception as exc:
                logger.warning("Aguardando recuperação WAHA; consulta falhou: %s", exc)
                continue

            if status == "WORKING":
                logger.info("Recuperação automática concluída: sessão WAHA em WORKING.")
                self.consecutive_failed = 0
                return

            logger.info("Aguardando WAHA voltar a WORKING; estado atual: %s", status)

        logger.error(
            "WAHA não voltou a WORKING em %.0f segundos. "
            "Nenhum novo restart será solicitado antes do cooldown.",
            self.config.recovery_timeout,
        )

    def run_forever(self) -> None:
        logger.info(
            "WAHA Watchdog iniciado: sessão monitorada a cada %.0fs; "
            "%s falhas para recuperação; cooldown de %.0fs.",
            self.config.check_interval,
            self.config.failures_required,
            self.config.restart_cooldown,
        )
        while True:
            self.check_once()
            self.sleep(self.config.check_interval)


def _positive_float(name: str, default: float) -> float:
    value = float(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} deve ser maior que zero")
    return value


def _positive_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} deve ser maior que zero")
    return value


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    api_key = os.getenv("WAHA_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("WAHA_API_KEY não foi configurada")

    client = WahaClient(
        base_url=os.getenv("WAHA_API_URL", "http://waha:3000"),
        api_key=api_key,
        session=os.getenv("WAHA_SESSION", "default"),
        timeout=_positive_float("WAHA_REQUEST_TIMEOUT_SECONDS", 10.0),
    )
    config = WatchdogConfig(
        check_interval=_positive_float("WAHA_WATCHDOG_INTERVAL_SECONDS", 30.0),
        failures_required=_positive_int("WAHA_WATCHDOG_FAILURES_REQUIRED", 3),
        restart_cooldown=_positive_float("WAHA_WATCHDOG_RESTART_COOLDOWN_SECONDS", 900.0),
        recovery_timeout=_positive_float("WAHA_WATCHDOG_RECOVERY_TIMEOUT_SECONDS", 120.0),
        recovery_poll_interval=_positive_float("WAHA_WATCHDOG_RECOVERY_POLL_SECONDS", 5.0),
    )
    WahaWatchdog(client, config).run_forever()


if __name__ == "__main__":
    main()
