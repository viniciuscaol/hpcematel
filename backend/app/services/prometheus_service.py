"""Consultas de leitura ao Prometheus para o resumo de rede/WAN."""
import asyncio
import math
from typing import Any

import httpx

from app.config import settings


_TIMEOUT = httpx.Timeout(4.0, connect=2.0)
_QUERIES = {
    "latencia": "avg by (wan, target) (cematel_icmp_rtt_ms)",
    "perda": "avg by (wan, target) (cematel_icmp_loss_percent)",
    "disponibilidade": "max by (wan, target) (cematel_icmp_success)",
    "trafego": 'sum by (wan, direction) (rate(cematel_host_bytes_total[5m])) * 8 / 1000000',
}


def _vetor(resultado: dict[str, Any]) -> list[dict[str, Any]]:
    saida = []
    for item in resultado.get("data", {}).get("result", []):
        try:
            valor = float(item["value"][1])
            if not math.isfinite(valor):
                continue
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        saida.append({"labels": item.get("metric", {}), "valor": valor})
    return saida


async def obter_resumo_rede() -> dict[str, Any]:
    """Retorna métricas atuais; falha do Prometheus não afeta o painel principal."""
    base_url = settings.prometheus_url.rstrip("/")
    if not base_url:
        return {"online": False, "erro": "Prometheus não configurado"}

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as cliente:
            respostas = await asyncio.gather(*[
                cliente.get(f"{base_url}/api/v1/query", params={"query": consulta})
                for consulta in _QUERIES.values()
            ])
        dados = {}
        for nome, resposta in zip(_QUERIES, respostas):
            resposta.raise_for_status()
            payload = resposta.json()
            if payload.get("status") != "success":
                raise RuntimeError("Resposta inválida do Prometheus")
            dados[nome] = _vetor(payload)
        return {"online": True, **dados}
    except (httpx.HTTPError, RuntimeError, ValueError):
        return {"online": False, "erro": "Não foi possível consultar as métricas de rede"}
