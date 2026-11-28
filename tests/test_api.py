"""Contrato da API com o workflow real, o modelo trocado por um nó de código e os sistemas simulados."""

from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from esteira.api import criar_app
from esteira.config import Config
from esteira.persistencia import Banco
from esteira.sistemas import ClienteSistemas
from esteira.workflow import Esteira
from test_interpretacao import admissao
from test_workflow import (
    BEATRIZ,
    CARLA,
    EXTRAIDO_BEATRIZ,
    EXTRAIDO_CARLA,
    RODRIGO,
    SENSIVEIS_BEATRIZ,
    ModeloFalso,
    acessos_no_sistema,
    admin,  # noqa: F401 (fixture)
    escritas,
    estado_de,
    pela_politica,
    registro,
    url_sistemas,  # noqa: F401 (fixture)
    esteira_de_teste,
)

CAMPOS = {"pedido_id", "situacao", "pendencia", "pedido", "acessos"}
INEXISTENTE = "00000000-0000-0000-0000-000000000000"


@asynccontextmanager
async def api(pasta: Path, url: str, modelo: ModeloFalso):
    async with esteira_de_teste(pasta, url, modelo) as (esteira, banco):
        app = criar_app(esteira=esteira, banco=banco)
        transporte = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transporte, base_url="http://esteira") as cliente:
            yield cliente


def sem_time():
    return ModeloFalso(admissao("Rodrigo Salles", None, "analista-de-produto", "pleno"))


async def test_pedido_sem_time_devolve_201_com_pendencia_e_a_resposta_200(admin, url_sistemas, tmp_path):
    modelo = ModeloFalso(
        admissao("Rodrigo Salles", None, "analista-de-produto", "pleno"),
        admissao("Rodrigo Salles", "dados", "analista-de-produto", "pleno"),
    )
    async with api(tmp_path, url_sistemas, modelo) as cliente:
        aberto = await cliente.post("/pedidos", json={"texto": RODRIGO})
        assert aberto.status_code == 201
        corpo = aberto.json()
        assert set(corpo) == CAMPOS
        assert corpo["situacao"] == "aguardando_resposta"
        assert corpo["pendencia"]["tipo"] == "dado_faltante"
        assert corpo["pendencia"]["mensagem"] == "Qual é o time do Rodrigo Salles?"
        assert corpo["acessos"] == {"criados": [], "revogados": []}
        assert escritas(admin) == []

        consultado = await cliente.get(f"/pedidos/{corpo['pedido_id']}")
        assert consultado.status_code == 200
        assert consultado.json() == corpo

        respondido = await cliente.post(
            f"/pedidos/{corpo['pedido_id']}/respostas",
            json={"pendencia_id": corpo["pendencia"]["id"], "resposta": {"texto": "É do time de Dados"}},
        )

    assert respondido.status_code == 200
    final = respondido.json()
    assert set(final) == CAMPOS
    assert final["situacao"] == "concluido"
    assert final["pendencia"] is None
    assert final["pedido"] == admissao("Rodrigo Salles", "dados", "analista-de-produto", "pleno")


async def test_admissao_completa_devolve_201_concluido(admin, url_sistemas, tmp_path):
    async with api(tmp_path, url_sistemas, ModeloFalso(EXTRAIDO_CARLA)) as cliente:
        resposta = await cliente.post("/pedidos", json={"texto": CARLA})
        consultado = await cliente.get(f"/pedidos/{resposta.json()['pedido_id']}")

    comuns, _ = pela_politica("risco", "pleno")
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert set(corpo) == CAMPOS
    assert corpo["situacao"] == "concluido"
    assert corpo["pendencia"] is None
    assert corpo["pedido"] == EXTRAIDO_CARLA
    assert set(corpo["acessos"]["criados"]) == comuns
    assert corpo["acessos"]["revogados"] == []
    assert consultado.json() == corpo


async def test_aprovacao_recusada_e_resposta_repetida_recebe_409(admin, url_sistemas, tmp_path):
    comuns, _ = pela_politica("plataforma", "senior")
    async with api(tmp_path, url_sistemas, ModeloFalso(EXTRAIDO_BEATRIZ)) as cliente:
        aberto = (await cliente.post("/pedidos", json={"texto": BEATRIZ})).json()
        pendencia = aberto["pendencia"]
        assert aberto["situacao"] == "aguardando_resposta"
        assert pendencia["tipo"] == "aprovacao"
        assert pendencia["gestor"]["nome"] == "Sofia Arantes"
        assert pendencia["acessos_sensiveis"] == SENSIVEIS_BEATRIZ
        caminho = f"/pedidos/{aberto['pedido_id']}/respostas"

        errado = await cliente.post(caminho, json={"pendencia_id": "outra", "resposta": {"aprovado": True}})
        assert errado.status_code == 409
        assert "erro" in errado.json()

        primeira = await cliente.post(caminho, json={"pendencia_id": pendencia["id"], "resposta": {"aprovado": False}})
        chamadas = len(registro(admin))
        segunda = await cliente.post(caminho, json={"pendencia_id": pendencia["id"], "resposta": {"aprovado": False}})

    assert primeira.status_code == 200
    assert primeira.json()["situacao"] == "concluido"
    assert set(primeira.json()["acessos"]["criados"]) == comuns
    assert segunda.status_code == 409
    assert set(segunda.json()) == {"erro"}
    assert len(registro(admin)) == chamadas
    assert acessos_no_sistema(estado_de(admin, "beatriz.nunes@nimbus.dev")) == comuns


async def test_pedido_inexistente_recebe_404(url_sistemas, tmp_path):
    async with api(tmp_path, url_sistemas, ModeloFalso()) as cliente:
        respostas = [
            await cliente.get(f"/pedidos/{INEXISTENTE}"),
            await cliente.get(f"/pedidos/{INEXISTENTE}/trilha"),
            await cliente.post(
                f"/pedidos/{INEXISTENTE}/respostas",
                json={"pendencia_id": "x", "resposta": {"texto": "Dados"}},
            ),
        ]

    for resposta in respostas:
        assert resposta.status_code == 404
        assert resposta.json() == {"erro": "Pedido não encontrado."}


async def test_corpo_invalido_recebe_422_em_portugues(url_sistemas, tmp_path):
    async with api(tmp_path, url_sistemas, sem_time()) as cliente:
        for corpo in ({}, {"texto": ""}, {"texto": "   "}, {"texto": 3}):
            resposta = await cliente.post("/pedidos", json=corpo)
            assert resposta.status_code == 422, corpo
            assert set(resposta.json()) == {"erro"}
        malformado = await cliente.post(
            "/pedidos", content=b"{texto", headers={"content-type": "application/json"}
        )
        assert malformado.status_code == 422
        assert malformado.json() == {"erro": "O corpo da requisição não é um JSON válido."}

        aberto = (await cliente.post("/pedidos", json={"texto": RODRIGO})).json()
        caminho = f"/pedidos/{aberto['pedido_id']}/respostas"
        pendencia_id = aberto["pendencia"]["id"]
        for corpo in (
            {"pendencia_id": pendencia_id},
            {"resposta": {"texto": "Dados"}},
            {"pendencia_id": pendencia_id, "resposta": "Dados"},
            {"pendencia_id": pendencia_id, "resposta": {"aprovado": True}},
            {"pendencia_id": pendencia_id, "resposta": {"texto": ""}},
        ):
            resposta = await cliente.post(caminho, json=corpo)
            assert resposta.status_code == 422, corpo
            assert set(resposta.json()) == {"erro"}

        assert (await cliente.get(f"/pedidos/{aberto['pedido_id']}")).json() == aberto


async def test_rota_e_metodo_desconhecidos_respondem_em_portugues(url_sistemas, tmp_path):
    async with api(tmp_path, url_sistemas, ModeloFalso()) as cliente:
        rota = await cliente.get("/nada")
        metodo = await cliente.delete("/pedidos/x")

    assert rota.status_code == 404
    assert rota.json() == {"erro": "Rota não encontrada."}
    assert metodo.status_code == 405
    assert metodo.json() == {"erro": "Método não permitido nesta rota."}


async def test_trilha_em_ordem(admin, url_sistemas, tmp_path):
    async with api(tmp_path, url_sistemas, ModeloFalso(EXTRAIDO_CARLA)) as cliente:
        pedido_id = (await cliente.post("/pedidos", json={"texto": CARLA})).json()["pedido_id"]
        resposta = await cliente.get(f"/pedidos/{pedido_id}/trilha")

    assert resposta.status_code == 200
    trilha = resposta.json()
    assert all(set(item) == {"horario", "etapa", "detalhe"} for item in trilha)
    assert [item["horario"] for item in trilha] == sorted(item["horario"] for item in trilha)
    assert trilha[0] == {
        "horario": trilha[0]["horario"], "etapa": "pedido_recebido", "detalhe": {"texto": CARLA}
    }
    assert trilha[-3]["etapa"] == "pedido_concluido"
    assert "pedido_estruturado" in [item["etapa"] for item in trilha]
    assert "chamada_sistema" in [item["etapa"] for item in trilha]


async def test_pendencia_de_aprovacao_sobrevive_ao_reinicio(admin, url_sistemas, tmp_path):
    comuns, sensiveis = pela_politica("plataforma", "senior")
    async with api(tmp_path, url_sistemas, ModeloFalso(EXTRAIDO_BEATRIZ)) as cliente:
        aberto = (await cliente.post("/pedidos", json={"texto": BEATRIZ})).json()
        trilha_antes = (await cliente.get(f"/pedidos/{aberto['pedido_id']}/trilha")).json()

    # Outra app sobre os mesmos arquivos (banco da esteira e sessões do ADK).
    async with api(tmp_path, url_sistemas, ModeloFalso()) as cliente:
        consultado = await cliente.get(f"/pedidos/{aberto['pedido_id']}")
        assert consultado.status_code == 200
        assert consultado.json() == aberto
        trilha = (await cliente.get(f"/pedidos/{aberto['pedido_id']}/trilha")).json()
        assert trilha[: len(trilha_antes)] == trilha_antes

        corpo = {"pendencia_id": aberto["pendencia"]["id"], "resposta": {"aprovado": True}}
        caminho = f"/pedidos/{aberto['pedido_id']}/respostas"
        final = await cliente.post(caminho, json=corpo)
        chamadas = len(registro(admin))
        repetida = await cliente.post(caminho, json=corpo)

    assert final.status_code == 200
    assert final.json()["situacao"] == "concluido"
    assert set(final.json()["acessos"]["criados"]) == comuns | sensiveis
    assert acessos_no_sistema(estado_de(admin, "beatriz.nunes@nimbus.dev")) == comuns | sensiveis
    assert repetida.status_code == 409
    assert len(registro(admin)) == chamadas


def config_de_teste(tmp_path) -> Config:
    return Config(
        google_api_key="chave-de-teste",
        modelo="gemini-3.8-flash",
        sistemas_url="http://127.0.0.1:9",
        diretorio_url="http://127.0.0.1:9/mcp",
        banco=tmp_path / "var" / "esteira.db",
    )


@pytest.fixture
async def cliente_simples(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    app = criar_app(config_de_teste(tmp_path))
    async with app.router.lifespan_context(app):
        transporte = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transporte, base_url="http://esteira") as cliente:
            yield cliente


async def test_ciclo_de_vida_abre_e_fecha_as_dependencias(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    app = criar_app(config_de_teste(tmp_path))
    async with app.router.lifespan_context(app):
        transporte = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transporte, base_url="http://esteira") as cliente:
            assert (await cliente.get(f"/pedidos/{INEXISTENTE}")).status_code == 404
        assert (tmp_path / "var" / "esteira.db").exists()


async def test_ciclo_de_vida_fecha_tudo_na_ordem_inversa(tmp_path, monkeypatch):
    fechados = []
    for classe in (Esteira, ClienteSistemas, Banco):
        original = classe.fechar

        async def fechar(self, original=original, nome=classe.__name__):
            fechados.append(nome)
            await original(self)

        monkeypatch.setattr(classe, "fechar", fechar)
    monkeypatch.chdir(tmp_path)
    app = criar_app(config_de_teste(tmp_path))

    async with app.router.lifespan_context(app):
        pass

    assert fechados == ["Esteira", "ClienteSistemas", "Banco"]


async def test_falha_na_subida_fecha_o_que_ja_abriu(tmp_path, monkeypatch):
    fechados = []
    original = Banco.fechar

    async def fechar(self):
        fechados.append("Banco")
        await original(self)

    def falhar(*args, **kwargs):
        raise RuntimeError("falha ao montar a esteira")

    monkeypatch.setattr(Banco, "fechar", fechar)
    monkeypatch.setattr(Esteira, "da_config", falhar)
    monkeypatch.chdir(tmp_path)
    app = criar_app(config_de_teste(tmp_path))

    with pytest.raises(RuntimeError):
        async with app.router.lifespan_context(app):
            pass

    assert fechados == ["Banco"]


async def test_erro_http_sem_mensagem_propria_responde_em_portugues(cliente_simples):
    resposta = await cliente_simples.request("POST", "/pedidos", content=b"[" * 100000,
                                             headers={"content-type": "application/json"})

    assert resposta.status_code in (400, 422)
    assert "erro" in resposta.json()
    assert "error" not in resposta.json()["erro"].lower()
