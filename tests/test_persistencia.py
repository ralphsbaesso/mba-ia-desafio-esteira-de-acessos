import asyncio
from datetime import datetime

import pytest

from esteira.persistencia import Banco

PENDENCIA = {"id": "p1", "tipo": "dado_faltante", "mensagem": "Qual é o time?"}


@pytest.fixture
async def banco(tmp_path):
    banco = await Banco.abrir(tmp_path / "var" / "esteira.db")
    yield banco
    await banco.fechar()


async def test_abrir_cria_a_pasta_e_usa_wal(tmp_path):
    caminho = tmp_path / "nova" / "pasta" / "esteira.db"

    banco = await Banco.abrir(caminho)
    async with banco._conexao.execute("PRAGMA journal_mode") as cursor:
        (modo,) = await cursor.fetchone()
    await banco.fechar()

    assert caminho.exists()
    assert modo == "wal"


async def test_pedido_novo_no_formato_da_api(banco):
    criado = await banco.criar_pedido("s1")

    assert criado == {
        "pedido_id": "s1",
        "situacao": "aguardando_resposta",
        "pendencia": None,
        "pedido": None,
        "acessos": {"criados": [], "revogados": []},
    }
    assert await banco.ler_pedido("s1") == criado


async def test_pedido_inexistente_e_none(banco):
    assert await banco.ler_pedido("nao-existe") is None
    assert await banco.listar_trilha("nao-existe") == []


async def test_atualiza_situacao_pendencia_e_pedido(banco):
    await banco.criar_pedido("s1")
    estruturado = {
        "tipo": "admissao",
        "pessoa": "Carla Mendes",
        "time": None,
        "cargo": "engenheiro-de-software",
        "nivel": "pleno",
    }

    await banco.gravar_pedido_estruturado("s1", estruturado)
    await banco.atualizar_situacao("s1", "aguardando_resposta", PENDENCIA)
    pausado = await banco.ler_pedido("s1")
    await banco.atualizar_situacao("s1", "concluido", None)
    concluido = await banco.ler_pedido("s1")

    assert pausado["pedido"] == estruturado
    assert pausado["pendencia"] == PENDENCIA
    assert concluido["situacao"] == "concluido"
    assert concluido["pendencia"] is None


async def test_dados_sobrevivem_a_reabertura(tmp_path):
    caminho = tmp_path / "esteira.db"
    banco = await Banco.abrir(caminho)
    await banco.criar_pedido("s1")
    await banco.atualizar_situacao("s1", "aguardando_resposta", PENDENCIA)
    await banco.acrescentar_acesso("s1", "criados", "email:conta")
    await banco.registrar("s1", "pedido_recebido", {"texto": "Admissão da Carla"})
    await banco.fechar()

    reaberto = await Banco.abrir(caminho)
    pedido = await reaberto.ler_pedido("s1")
    trilha = await reaberto.listar_trilha("s1")
    await reaberto.fechar()

    assert pedido["pendencia"] == PENDENCIA
    assert pedido["acessos"] == {"criados": ["email:conta"], "revogados": []}
    assert [item["etapa"] for item in trilha] == ["pedido_recebido"]
    assert trilha[0]["detalhe"] == {"texto": "Admissão da Carla"}


async def test_fechar_a_mesma_pendencia_duas_vezes(banco):
    await banco.criar_pedido("s1")
    await banco.atualizar_situacao("s1", "aguardando_resposta", PENDENCIA)

    primeira = await banco.fechar_pendencia("s1", "p1")
    segunda = await banco.fechar_pendencia("s1", "p1")

    assert primeira == PENDENCIA
    assert segunda is None
    assert (await banco.ler_pedido("s1"))["pendencia"] is None


async def test_fechar_pendencia_concorrente_so_uma_vence(banco):
    await banco.criar_pedido("s1")
    await banco.atualizar_situacao("s1", "aguardando_resposta", PENDENCIA)

    resultados = await asyncio.gather(
        *(banco.fechar_pendencia("s1", "p1") for _ in range(10))
    )

    assert [r for r in resultados if r is not None] == [PENDENCIA]


async def test_fechar_pendencia_errada_nao_muda_nada(banco):
    await banco.criar_pedido("s1")
    await banco.atualizar_situacao("s1", "aguardando_resposta", PENDENCIA)

    assert await banco.fechar_pendencia("s1", "outra") is None
    assert await banco.fechar_pendencia("nao-existe", "p1") is None
    assert (await banco.ler_pedido("s1"))["pendencia"] == PENDENCIA


async def test_acrescentar_acesso_nao_repete(banco):
    await banco.criar_pedido("s1")

    await banco.acrescentar_acesso("s1", "criados", "github:risco")
    await banco.acrescentar_acesso("s1", "criados", "github:risco")
    await banco.acrescentar_acesso("s1", "revogados", "github:risco")

    acessos = (await banco.ler_pedido("s1"))["acessos"]
    assert acessos == {"criados": ["github:risco"], "revogados": ["github:risco"]}


async def test_acrescimos_concorrentes_nao_perdem_itens(banco):
    await banco.criar_pedido("s1")
    criados = [f"chat:canal-{n}" for n in range(30)]
    revogados = [f"nuvem:papel-{n}" for n in range(30)]

    await asyncio.gather(
        *(banco.acrescentar_acesso("s1", "criados", a) for a in criados),
        *(banco.acrescentar_acesso("s1", "revogados", a) for a in revogados),
        *(banco.registrar("s1", "chamada_sistema", {"n": n}) for n in range(30)),
    )

    acessos = (await banco.ler_pedido("s1"))["acessos"]
    assert sorted(acessos["criados"]) == sorted(criados)
    assert sorted(acessos["revogados"]) == sorted(revogados)
    assert len(await banco.listar_trilha("s1")) == 30


async def test_duas_conexoes_no_mesmo_arquivo_nao_falham(tmp_path):
    caminho = tmp_path / "esteira.db"
    um = await Banco.abrir(caminho)
    outro = await Banco.abrir(caminho)
    await um.criar_pedido("s1")

    await asyncio.gather(
        *(um.registrar("s1", "chamada_sistema", {"n": n}) for n in range(20)),
        *(outro.registrar("s1", "chamada_sistema", {"n": n}) for n in range(20)),
    )

    assert len(await um.listar_trilha("s1")) == 40
    await um.fechar()
    await outro.fechar()


async def test_trilha_em_ordem_com_horario_utc_em_milissegundos(banco):
    await banco.criar_pedido("s1")
    await banco.criar_pedido("s2")
    etapas = ["pedido_recebido", "pedido_estruturado", "pergunta_rh", "resposta_rh"]

    for etapa in etapas:
        await banco.registrar("s1", etapa, {"etapa": etapa})
        await banco.registrar("s2", "outra_etapa")

    trilha = await banco.listar_trilha("s1")

    assert [item["etapa"] for item in trilha] == etapas
    assert [item["detalhe"] for item in trilha] == [{"etapa": e} for e in etapas]
    for item in trilha:
        assert set(item) == {"horario", "etapa", "detalhe"}
        assert item["horario"].endswith("+00:00")
        assert len(item["horario"].split(".")[1]) == len("123+00:00")
        datetime.fromisoformat(item["horario"])
    horarios = [item["horario"] for item in trilha]
    assert horarios == sorted(horarios)


async def test_detalhe_nao_serializavel_vira_texto(banco):
    await banco.criar_pedido("s1")

    await banco.registrar("s1", "chamada_sistema", {"erro": ValueError("503"), "vazio": None})
    await banco.registrar("s1", "execucao_encerrada")

    trilha = await banco.listar_trilha("s1")
    assert trilha[0]["detalhe"] == {"erro": "503", "vazio": None}
    assert trilha[1]["detalhe"] == {}
