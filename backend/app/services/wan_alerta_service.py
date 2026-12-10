"""Detecção de transições WAN com janela anti-oscilação e alertas WAHA."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.config import settings
from app.database.helpdesk_db import HelpdeskSessionLocal
from app.models.chamado import NotificacaoPendente
from app.models.monitoramento import MonitoramentoLinkEstado
from app.services.prometheus_service import obter_disponibilidade_wans
from app.utils.datas import FUSO_BAHIA


TEMPO_MINIMO_QUEDA = timedelta(minutes=1)


def avaliar_transicao(
    estado: str,
    estado_pendente: str | None,
    pendente_desde: datetime | None,
    disponivel: bool,
    agora: datetime,
) -> tuple[str, str | None, datetime | None, bool]:
    """Só confirma queda após 1 minuto contínuo sem resposta; retorno é imediato."""
    desejado = "online" if disponivel else "offline"

    if desejado == estado:
        return estado, None, None, False

    if desejado == "online":
        return "online", None, None, True

    if estado_pendente != "offline" or pendente_desde is None:
        return estado, "offline", agora, False

    if agora - pendente_desde >= TEMPO_MINIMO_QUEDA:
        return "offline", None, None, True

    return estado, "offline", pendente_desde, False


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
            f"Sem resposta desde: {desde.astimezone(FUSO_BAHIA).strftime('%d/%m/%Y %H:%M:%S') if desde else horario}\n"
            f"Alerta confirmado: {horario}"
        )
    mensagem = (
        "✅ *LINK RESTABELECIDO*\n"
        f"Operadora: *{wan}*\n"
        f"Status: *NORMALIZADO*\n"
        f"Horário: {horario}"
    )
    if desde:
        inicio = desde if desde.tzinfo else desde.replace(tzinfo=timezone.utc)
        duracao = max(0, int((datetime.now(timezone.utc) - inicio).total_seconds()))
        minutos, segundos = divmod(duracao, 60)
        horas, minutos = divmod(minutos, 60)
        tempo = f"{horas}h {minutos}min" if horas else (f"{minutos}min {segundos}s" if minutos else f"{segundos}s")
        mensagem += f"\nIndisponibilidade: {tempo}"
    return mensagem


async def verificar_links_e_notificar() -> None:
    """Consulta Prometheus e notifica apenas transições confirmadas."""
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

            # Primeira leitura estabelece linha de base sem alerta retroativo.
            if registro is None:
                db.add(MonitoramentoLinkEstado(
                    wan=wan, estado=desejado, atualizado_em=agora
                ))
                continue

            estado_anterior = registro.estado
            pendente_anterior = registro.estado_pendente
            desde_anterior = registro.indisponivel_desde
            novo_estado, pendente, pendente_desde, mudou = avaliar_transicao(
                registro.estado,
                registro.estado_pendente,
                registro.estado_pendente_desde,
                disponivel,
                agora,
            )
            registro.estado_pendente = pendente
            registro.estado_pendente_desde = pendente_desde

            if mudou:
                registro.estado = novo_estado
                registro.atualizado_em = agora
                if novo_estado == "offline":
                    # A duração inclui o minuto de confirmação.
                    registro.indisponivel_desde = (
                        registro.estado_pendente_desde or agora
                    )
                    # O instante inicial fica preservado antes de limpar o pendente.
                    if pendente_anterior == "offline" and registro.estado_pendente_desde:
                        registro.indisponivel_desde = registro.estado_pendente_desde
                    elif desde_anterior:
                        registro.indisponivel_desde = desde_anterior
                    _enfileirar_alerta(
                        db, _mensagem_transicao(wan, "offline", registro.indisponivel_desde)
                    )
                else:
                    if registro.indisponivel_desde is not None:
                        _enfileirar_alerta(
                            db, _mensagem_transicao(wan, "online", registro.indisponivel_desde)
                        )
                    registro.indisponivel_desde = None
            elif novo_estado == "online" and estado_anterior == "online":
                # Queda inferior a 1 minuto foi cancelada: não notifica.
                registro.indisponivel_desde = None

        await db.commit()
