"""
Envio de notificações para o WhatsApp via WAHA.

Mensagens entram na fila dentro da transação do chamador. Somente o
processador da fila acessa o WAHA, entre 8h e 19h (horário de Bahia).
Falhas permanecem no banco e são tentadas novamente com intervalo crescente.
"""
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.chamado import NotificacaoPendente
from app.utils.datas import FUSO_BAHIA

logger = logging.getLogger(__name__)

HORA_INICIO_PERMITIDA = 8
HORA_FIM_PERMITIDA = 19
TAMANHO_LOTE = 20


def _dentro_do_horario() -> bool:
    agora = datetime.now(FUSO_BAHIA)
    return HORA_INICIO_PERMITIDA <= agora.hour < HORA_FIM_PERMITIDA


def _rotulo_cidade(cidade: str | None) -> str | None:
    if not cidade:
        return None
    if "salvador" in cidade.lower():
        return "Telemedicina"
    return cidade.split("/")[0].strip().title()


async def _enviar(db: AsyncSession, mensagem: str, chat_id: str | None = None) -> bool:
    """Enfileira sem commit: o chamador confirma junto com a alteração de negócio."""
    chat_id = chat_id or settings.waha_grupo_id
    if not chat_id:
        logger.warning("Notificação não enfileirada: destino WhatsApp não configurado.")
        return False

    if not _dentro_do_horario():
        agora = datetime.now(FUSO_BAHIA)
        mensagem = (
            f"{mensagem}\n\n_(ocorrido às {agora.strftime('%d/%m %H:%M')}, "
            f"fora do horário de notificações)_"
        )
    db.add(NotificacaoPendente(chat_id=chat_id, mensagem=mensagem))
    await db.flush()
    return True


def _resumir_erro(erro: Exception) -> str:
    # Não persiste corpo de resposta, mensagem, URL ou credenciais no erro.
    if isinstance(erro, httpx.HTTPStatusError):
        return f"HTTP {erro.response.status_code}"
    if isinstance(erro, httpx.TimeoutException):
        return "Timeout no WAHA"
    if isinstance(erro, httpx.RequestError):
        return "Falha de conexão com WAHA"
    return type(erro).__name__[:120]


async def processar_fila_notificacoes(db: AsyncSession) -> None:
    """Usa sessão própria e confirma cada item; SKIP LOCKED evita envio concorrente."""
    if not settings.waha_api_key:
        return
    iniciou_no_horario_comercial = _dentro_do_horario()

    base_url = settings.waha_api_url.rstrip("/")
    url = f"{base_url}/api/sendText"
    async with httpx.AsyncClient(timeout=10.0) as client:
        for _ in range(TAMANHO_LOTE):
            dentro_horario = _dentro_do_horario()
            if iniciou_no_horario_comercial and not dentro_horario:
                break
            consulta = select(NotificacaoPendente).where(
                NotificacaoPendente.proxima_tentativa_em <= datetime.now(timezone.utc)
            )
            # Alertas de monitoramento são críticos e podem sair 24h; chamados
            # continuam respeitando a janela comercial configurada acima.
            if not dentro_horario:
                consulta = consulta.where(NotificacaoPendente.fora_horario.is_(True))
            result = await db.execute(
                consulta.order_by(NotificacaoPendente.criado_em, NotificacaoPendente.id)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
                .limit(1)
            )
            pendente = result.scalar_one_or_none()
            if pendente is None:
                await db.commit()
                break
            # Se a janela comercial fechar durante o lote, só continua para
            # itens explicitamente marcados como alertas críticos 24h.
            if not dentro_horario and not getattr(pendente, "fora_horario", False):
                await db.commit()
                break
            pendente.tentativas += 1
            pendente.ultima_tentativa_em = datetime.now(timezone.utc)
            try:
                chat_id = pendente.chat_id
                if chat_id.startswith("phone:"):
                    numero = chat_id.removeprefix("phone:")
                    consulta = await client.get(
                        f"{base_url}/api/contacts/check-exists",
                        headers={"X-Api-Key": settings.waha_api_key},
                        params={"phone": numero, "session": settings.waha_sessao},
                    )
                    consulta.raise_for_status()
                    contato = consulta.json()
                    chat_id_resolvido = contato.get("chatId")
                    if contato.get("numberExists") is not True or not isinstance(chat_id_resolvido, str) or not chat_id_resolvido.strip():
                        logger.warning("Contato WhatsApp não encontrado para notificação %s; item descartado.", pendente.id)
                        await db.delete(pendente)
                        await db.commit()
                        continue
                    chat_id = chat_id_resolvido

                resposta = await client.post(
                    url,
                    headers={"X-Api-Key": settings.waha_api_key},
                    json={"session": settings.waha_sessao, "chatId": chat_id, "text": pendente.mensagem},
                )
                resposta.raise_for_status()
            except Exception as erro:
                pendente.ultimo_erro = _resumir_erro(erro)
                minutos = min(2 ** min(pendente.tentativas - 1, 5), 30)
                pendente.proxima_tentativa_em = datetime.now(timezone.utc) + timedelta(minutes=minutos)
                logger.warning("Notificação %s falhou na tentativa %s: %s", pendente.id, pendente.tentativas, pendente.ultimo_erro)
            else:
                await db.delete(pendente)
            # Um envio bem-sucedido não depende de processar o restante do lote.
            # Se este commit falhar após o WAHA aceitar, o reenvio pode duplicar.
            await db.commit()


def _link(chamado_id: int) -> str:
    return f"{settings.app_base_url}/chamados/{chamado_id}"


async def notificar_novo_chamado(
    db: AsyncSession, chamado_id: int, cliente_nome: str, titulo: str, numero_chamado: str,
    prioridade_nome: str, categoria_nome: str, responsavel_nome: str,
) -> None:
    mensagem = (
        f"📋 *{cliente_nome}*\n{titulo}\n\n"
        f"Nº: {numero_chamado}\nCategoria: {categoria_nome}\nPrioridade: {prioridade_nome}\n"
        f"Responsável: {responsavel_nome}\n\n🔗 {_link(chamado_id)}"
    )
    await _enviar(db, mensagem)


async def notificar_mudanca_status(
    db: AsyncSession, chamado_id: int, cliente_nome: str, titulo: str, numero_chamado: str, status_nome: str,
) -> None:
    emoji = "✅" if status_nome.lower() == "resolvido" else "🔒"
    mensagem = (
        f"{emoji} *{cliente_nome}*\n{titulo}\n\nNº: {numero_chamado}\nStatus: {status_nome}\n\n🔗 {_link(chamado_id)}"
    )
    await _enviar(db, mensagem)


async def notificar_cliente_chamado(
    db: AsyncSession, *, telefone: str | None, evento: str, chamado_id: int,
    cliente_nome: str, numero_chamado: str, categoria_nome: str, descricao: str | None,
) -> bool:
    """Enfileira a mesma mensagem para cada contato válido informado em nome_contato."""
    if not isinstance(telefone, str) or not telefone.strip():
        return False

    contatos_validos = []
    for contato in telefone.split(","):
        numero = re.sub(r"\s+", "", contato)
        if re.fullmatch(r"55\d{2}9\d{8}", numero) and numero not in contatos_validos:
            contatos_validos.append(numero)
    if not contatos_validos:
        return False

    categoria = categoria_nome.strip() if categoria_nome else ""
    descricao = descricao.strip() if descricao else ""
    linhas = [f"🏥 *Unidade:* {cliente_nome}", f"📋 *Chamado:* #{numero_chamado}"]
    if categoria:
        linhas.append(f"📂 *Categoria:* {categoria}")
    if descricao:
        linhas.append(f"📝 *Descrição:* {descricao}")

    if evento == "aberto":
        titulo = "📋 *NOVO CHAMADO ABERTO*"
        encerramento = "Nossa equipe já foi notificada e dará andamento ao atendimento."
    elif evento == "resolvido":
        titulo = "✅ *CHAMADO RESOLVIDO*"
        encerramento = "A solicitação foi concluída pela nossa equipe."
    elif evento == "cancelado":
        titulo = "🔒 *CHAMADO CANCELADO*"
        encerramento = "Em caso de dúvidas, entre em contato com nossa equipe."
    else:
        return False

    mensagem = "Olá!\n\n" + titulo + "\n\n" + "\n".join(linhas) + f"\n\n{encerramento}"
    resultados = []
    for numero in contatos_validos:
        # Resolve o JID no WAHA no momento do envio, sem presumir o sufixo.
        resultados.append(await _enviar(db, mensagem, chat_id=f"phone:{numero}"))
    return any(resultados)


async def notificar_alerta_sla(
    db: AsyncSession, chamado_id: int, cliente_nome: str, titulo: str, numero_chamado: str,
    sla_status: str, responsavel_nome: str | None,
) -> bool:
    if sla_status == "estourado":
        emoji, rotulo = "🔴", "SLA ESTOURADO"
    else:
        emoji, rotulo = "🟡", "SLA próximo do limite"
    mensagem = (
        f"{emoji} *{rotulo}*\n{cliente_nome} — {titulo}\n\n"
        f"Nº: {numero_chamado}\nResponsável: {responsavel_nome or 'Não atribuído'}\n\n🔗 {_link(chamado_id)}"
    )
    return await _enviar(db, mensagem)


async def notificar_atribuicao_individual(
    db: AsyncSession, whatsapp_numero: str, responsavel_nome: str,
    chamado_id: int, cliente_nome: str, titulo: str, numero_chamado: str,
) -> None:
    mensagem = (
        f"👤 Olá, {responsavel_nome}!\nVocê foi atribuído a um chamado.\n\n"
        f"*{cliente_nome}*\n{titulo}\n\nNº: {numero_chamado}\n\n🔗 {_link(chamado_id)}"
    )
    await _enviar(db, mensagem, chat_id=f"{whatsapp_numero}@c.us")


async def notificar_atualizacao_rastreio(
    db: AsyncSession, chamado_id: int, cliente_nome: str, titulo: str, numero_chamado: str,
    tipo: str, codigo_rastreio: str, descricao_evento: str,
    cidade_remetente: str | None = None, cidade_destinatario: str | None = None,
) -> None:
    rotulo_tipo = "Envio" if tipo == "envio" else "Reverso (devolução)"

    remetente_label = _rotulo_cidade(cidade_remetente)
    destinatario_label = _rotulo_cidade(cidade_destinatario)
    linha_rota = ""
    if remetente_label or destinatario_label:
        linha_rota = f"Remetente: {remetente_label or '-'}\nDestinatário: {destinatario_label or '-'}\n"

    mensagem = (
        f"📦 *Atualização de rastreio* ({rotulo_tipo})\n{cliente_nome} — {titulo}\n\n"
        f"Nº chamado: {numero_chamado}\nCódigo: {codigo_rastreio}\n{linha_rota}"
        f"Status: {descricao_evento}\n\n🔗 {_link(chamado_id)}"
    )
    await _enviar(db, mensagem)

    # Versão resumida também para o grupo de gerência
    if settings.waha_grupo_diretoria_id:
        mensagem_diretoria = (
            f"📦 {cliente_nome}\n"
            f"Solicitação: {titulo}\n"
            f"Rastreio ({rotulo_tipo}): {descricao_evento}"
        )
        await _enviar(db, mensagem_diretoria, chat_id=settings.waha_grupo_diretoria_id)

async def notificar_diretoria(
    db: AsyncSession, cliente_nome: str, titulo: str, status_nome: str,
) -> None:
    if not settings.waha_grupo_diretoria_id:
        return

    if status_nome.lower() == "resolvido":
        emoji = "✅"
    elif status_nome.lower() == "cancelado":
        emoji = "🔒"
    else:
        emoji = "📋"

    mensagem = (
        f"{emoji} {cliente_nome}\n"
        f"Solicitação: {titulo}\n"
        f"Status: {status_nome}"
    )
    await _enviar(db, mensagem, chat_id=settings.waha_grupo_diretoria_id)
