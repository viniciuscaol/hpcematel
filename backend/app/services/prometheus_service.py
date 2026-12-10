"""Consultas de leitura ao Prometheus para o resumo de rede/WAN."""
import asyncio
import math
import time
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


_RANGE_QUERIES = {
    "latencia": "avg by (wan) (cematel_icmp_rtt_ms)",
    "trafego": 'sum by (wan, direction) (rate(cematel_host_bytes_total[5m])) * 8 / 1000000',
}


def _matriz(resultado: dict[str, Any]) -> list[dict[str, Any]]:
    """Converte o resultado matrix do Prometheus, descartando valores não finitos."""
    saida = []
    for item in resultado.get("data", {}).get("result", []):
        valores = []
        for amostra in item.get("values", []):
            try:
                instante = float(amostra[0])
                valor = float(amostra[1])
                if math.isfinite(instante) and math.isfinite(valor):
                    valores.append([instante, valor])
            except (IndexError, TypeError, ValueError):
                continue
        if valores:
            saida.append({"labels": item.get("metric", {}), "valores": valores})
    return saida


async def obter_historico_rede(minutos: int = 60) -> dict[str, Any]:
    """Consulta até 3 horas de histórico de latência e tráfego, sem alterar a coleta."""
    minutos = max(15, min(int(minutos), 180))
    base_url = settings.prometheus_url.rstrip("/")
    if not base_url:
        return {"online": False, "erro": "Prometheus não configurado"}

    fim = time.time()
    inicio = fim - minutos * 60
    parametros = {"start": inicio, "end": fim, "step": "60s"}

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as cliente:
            respostas = await asyncio.gather(*[
                cliente.get(
                    f"{base_url}/api/v1/query_range",
                    params={**parametros, "query": consulta},
                )
                for consulta in _RANGE_QUERIES.values()
            ])
        dados = {}
        for nome, resposta in zip(_RANGE_QUERIES, respostas):
            resposta.raise_for_status()
            payload = resposta.json()
            if payload.get("status") != "success":
                raise RuntimeError("Resposta inválida do Prometheus")
            dados[nome] = _matriz(payload)
        return {"online": True, **dados, "minutos": minutos}
    except (httpx.HTTPError, RuntimeError, ValueError):
        return {"online": False, "erro": "Não foi possível consultar o histórico de rede"}


async def obter_disponibilidade_wans() -> dict[str, bool] | None:
    """Retorna o estado agregado por operadora; None indica falha na consulta."""
    base_url = settings.prometheus_url.rstrip("/")
    if not base_url:
        return None
    consulta = "max by (wan) (cematel_icmp_success)"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as cliente:
            resposta = await cliente.get(
                f"{base_url}/api/v1/query", params={"query": consulta}
            )
        resposta.raise_for_status()
        payload = resposta.json()
        if payload.get("status") != "success":
            return None
        estados: dict[str, bool] = {}
        for item in payload.get("data", {}).get("result", []):
            wan = item.get("metric", {}).get("wan")
            try:
                valor = float(item["value"][1])
            except (KeyError, IndexError, TypeError, ValueError):
                continue
            if wan and math.isfinite(valor):
                # Uma WAN é considerada disponível se ao menos um destino responder.
                estados[wan] = valor > 0
        return estados
    except (httpx.HTTPError, RuntimeError, ValueError):
        return None
