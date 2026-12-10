from unittest.mock import AsyncMock

import pytest

from app.services import notificacao_service as notificacoes


@pytest.mark.parametrize("evento,titulo", [
    ("aberto", "NOVO CHAMADO ABERTO"),
    ("resolvido", "CHAMADO RESOLVIDO"),
    ("cancelado", "CHAMADO CANCELADO"),
])
async def test_notifica_cliente_com_telefone_valido_e_dados_do_chamado(monkeypatch, evento, titulo):
    enviar = AsyncMock(return_value=True)
    monkeypatch.setattr(notificacoes, "_enviar", enviar)

    resultado = await notificacoes.notificar_cliente_chamado(
        None,
        telefone="5571999999999",
        evento=evento,
        chamado_id=123,
        cliente_nome="Clínica Exemplo",
        numero_chamado="1012260001",
        categoria_nome="Problemas de Conectividade",
        descricao="Unidade sem acesso à internet.",
    )

    assert resultado is True
    enviar.assert_awaited_once()
    mensagem = enviar.await_args.args[1]
    assert enviar.await_args.kwargs["chat_id"] == "phone:5571999999999"
    assert titulo in mensagem
    assert "Clínica Exemplo" in mensagem
    assert "1012260001" in mensagem
    assert "Problemas de Conectividade" in mensagem
    assert "Unidade sem acesso à internet." in mensagem


@pytest.mark.parametrize("telefone", [
    None,
    "",
    "557199999999",       # incompleto
    "55719999999999",     # longo
    "+5571999999999",     # prefixo extra
    "55 71 99999-9999",   # contém pontuação, não deve ser corrigido
    "5571888888888",      # não começa com 9
    "4471999999999",      # país diferente
])
async def test_ignora_telefone_fora_do_padrao_sem_tentar_corrigir(monkeypatch, telefone):
    enviar = AsyncMock()
    monkeypatch.setattr(notificacoes, "_enviar", enviar)

    resultado = await notificacoes.notificar_cliente_chamado(
        None,
        telefone=telefone,
        evento="aberto",
        chamado_id=123,
        cliente_nome="Clínica Exemplo",
        numero_chamado="1012260001",
        categoria_nome="Conectividade",
        descricao=None,
    )

    assert resultado is False
    enviar.assert_not_awaited()


@pytest.mark.parametrize("descricao", [None, "", "   "])
async def test_omite_descricao_vazia(monkeypatch, descricao):
    enviar = AsyncMock(return_value=True)
    monkeypatch.setattr(notificacoes, "_enviar", enviar)

    await notificacoes.notificar_cliente_chamado(
        None,
        telefone="5571999999999",
        evento="aberto",
        chamado_id=123,
        cliente_nome="Clínica Exemplo",
        numero_chamado="1012260001",
        categoria_nome="Conectividade",
        descricao=descricao,
    )

    mensagem = enviar.await_args.args[1]
    assert "Categoria:" in mensagem
    assert "Descrição:" not in mensagem
    assert "None" not in mensagem


async def test_omite_descricao_e_categoria_vazias(monkeypatch):
    enviar = AsyncMock(return_value=True)
    monkeypatch.setattr(notificacoes, "_enviar", enviar)

    await notificacoes.notificar_cliente_chamado(
        None,
        telefone="5571999999999",
        evento="aberto",
        chamado_id=123,
        cliente_nome="Clínica Exemplo",
        numero_chamado="1012260001",
        categoria_nome=" ",
        descricao=" ",
    )

    mensagem = enviar.await_args.args[1]
    assert "Categoria:" not in mensagem
    assert "Descrição:" not in mensagem



async def test_aceita_espacos_e_envia_para_dois_contatos_validos(monkeypatch):
    enviar = AsyncMock(return_value=True)
    monkeypatch.setattr(notificacoes, "_enviar", enviar)

    resultado = await notificacoes.notificar_cliente_chamado(
        None,
        telefone=" 5571 99233 0850 , 55 71 98888 7777 ",
        evento="aberto",
        chamado_id=123,
        cliente_nome="Clínica Exemplo",
        numero_chamado="1012260001",
        categoria_nome="Conectividade",
        descricao=None,
    )

    assert resultado is True
    assert [chamada.kwargs["chat_id"] for chamada in enviar.await_args_list] == [
        "phone:5571992330850",
        "phone:5571988887777",
    ]
    assert enviar.await_args_list[0].args[1] == enviar.await_args_list[1].args[1]


async def test_envia_somente_para_contatos_validos(monkeypatch):
    enviar = AsyncMock(return_value=True)
    monkeypatch.setattr(notificacoes, "_enviar", enviar)

    resultado = await notificacoes.notificar_cliente_chamado(
        None,
        telefone="5571992330850, 7133334444, 55 71 98888-7777",
        evento="aberto",
        chamado_id=123,
        cliente_nome="Clínica Exemplo",
        numero_chamado="1012260001",
        categoria_nome="Conectividade",
        descricao=None,
    )

    assert resultado is True
    enviar.assert_awaited_once()
    assert enviar.await_args.kwargs["chat_id"] == "phone:5571992330850"


async def test_nao_duplica_numero_repetido(monkeypatch):
    enviar = AsyncMock(return_value=True)
    monkeypatch.setattr(notificacoes, "_enviar", enviar)

    resultado = await notificacoes.notificar_cliente_chamado(
        None,
        telefone="5571992330850, 5571 99233 0850",
        evento="aberto",
        chamado_id=123,
        cliente_nome="Clínica Exemplo",
        numero_chamado="1012260001",
        categoria_nome="Conectividade",
        descricao=None,
    )

    assert resultado is True
    enviar.assert_awaited_once()


async def test_evento_desconhecido_nao_enfileira(monkeypatch):
    enviar = AsyncMock()
    monkeypatch.setattr(notificacoes, "_enviar", enviar)

    resultado = await notificacoes.notificar_cliente_chamado(
        None,
        telefone="5571999999999",
        evento="reaberto",
        chamado_id=123,
        cliente_nome="Clínica Exemplo",
        numero_chamado="1012260001",
        categoria_nome="Conectividade",
        descricao=None,
    )

    assert resultado is False
    enviar.assert_not_awaited()
