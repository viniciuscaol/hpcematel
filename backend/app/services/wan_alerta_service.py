"""Detecção de transições de disponibilidade WAN e alertas via fila WAHA."""
from datetime import datetime, timezone

from sqlalchemy import select

from app.config import settings
from app.database.helpdesk_db import HelpdeskSessionLocal
from app.models.chamado import NotificacaoPendente
from app.models.monitoramento import MonitoramentoLinkEstado
from app.services.prometheus_service import obter_disponibilidade_wans
from app.utils.datas import FUSO_BAHIA


AMOSTRAS_PARA_TRANSICAO = 2


def avaliar_transicao(
    estado: str, estado_pendente: str | None, amostras_pendentes: int, disponivel: bool
) -> tuple[str, str | None, int, bool]:
    """Exige duas leituras consecutivas antes de confirmar uma mudança."""
    desejado = "online" if disponivel else "offline"
    if desejado == estado:
        return estado, None, 0, False
    if estado_pendente == desejado:
        amostras_pendentes += 1
    else:
        estado_pendente = desejado
        amostras_pendentes = 1
    if amostras_pendentes >= AMOSTRAS_PARA_TRANSICAO:
        return desejado, None, 0, True
    return estado, estado_pendente, amostras_pendentes, False


def _enfileirar_alerta(db, mensagem: str) -> None:
    destino = settings.waha_grupo_monitoramento_id
    if destino:
        db.add(NotificacaoPendente(
            chat_id=destino, mensagem=mensagem, fora_horario=True
        ))


def _mensagem_transicao(wan: str, novo_estado: str, desde: datetime | None) -> str:
    agora = datetime.now(FUSO_BAHIA)
    horario = agora.strftime("%d/%m/%Y %H:%M:%S")
    if novo_estado == "offline":
        return (
            "🚨 *QUEDA DE LINK*\n"
            f"Operadora: *{wan}*\n"
            f"Status: *INDISPONÍVEL*\n"
            f"Horário: {horario}"
        )
    mensagem = (
        "✅ *LINK RESTABELECIDO*\n"
        f"Operadora: *{wan}*\n"
        f"Status: *NORMALIZADO*\n"
        f"Horário: {horario}"
    )
    if desde:
        duracao = max(0, int((datetime.now(timezone.utc) - desde).total_seconds()))
        minutos, segundos = divmod(duracao, 60)
        horas, minutos = divmod(minutos, 60)
        if horas:
            tempo = f"{horas}h {minutos}min"
        elif minutos:
            tempo = f"{minutos}min {segundos}s"
        else:
            tempo = f"{segundos}s"
        mensagem += f"\nIndisponibilidade: {tempo}"
    return mensagem


async def verificar_links_e_notificar() -> None:
    """Consulta o Prometheus e enfileira somente transições confirmadas."""
    if not settings.waha_grupo_monitoramento_id:
        return
    disponibilidade = await obter_disponibilidade_wans()
    # Falha do Prometheus ou ausência de séries não significa queda de link.
    if not disponibilidade:
        return

    agora = datetime.now(timezone.utc)
    async with HelpdeskSessionLocal() as db:
        for wan, disponivel in disponibilidade.items():
            resultado = await db.execute(
                select(MonitoramentoLinkEstado)
                .where(MonitoramentoLinkEstado.wan == wan)
                .with_for_update()
            )
            registro = resultado.scalar_one_or_none()
            desejado = "online" if disponivel else "offline"

            # Primeira leitura estabelece uma linha de base sem gerar falso alerta.
            if registro is None:
                db.add(MonitoramentoLinkEstado(
                    wan=wan, estado=desejado, atualizado_em=agora
                ))
                continue

            estado_anterior = registro.estado
            novo_estado, pendente, contador, mudou = avaliar_transicao(
                registro.estado, registro.estado_pendente,
                registro.amostras_pendentes, disponivel
            )
            registro.estado_pendente = pendente
            registro.amostras_pendentes = contador
            if not mudou:
                continue

            registro.estado = novo_estado
            registro.atualizado_em = agora
            if novo_estado == "offline":
                registro.indisponivel_desde = agora
            else:
                # Só anuncia o retorno quando esta execução também registrou a queda.
                if registro.indisponivel_desde is not None:
                    _enfileirar_alerta(
                        db,
                        _mensagem_transicao(wan, novo_estado, registro.indisponivel_desde),
                    )
                registro.indisponivel_desde = None
            if estado_anterior == "online" and novo_estado == "offline":
                _enfileirar_alerta(db, _mensagem_transicao(wan, novo_estado, None))
        await db.commit()
