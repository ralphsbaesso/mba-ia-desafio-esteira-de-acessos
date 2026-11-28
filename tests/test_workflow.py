"""Workflow completo contra os sistemas simulados, com o modelo e o diretório trocados por dublês."""

import asyncio
import json
import os
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from google.adk.models import BaseLlm, LlmResponse
from google.adk.workflow import RetryConfig, node
from google.genai import types
from pydantic import Field

from esteira.persistencia import Banco
from esteira.politica import calcular_acessos, carregar_politica
from esteira.sistemas import RETRY_SISTEMAS, ClienteSistemas, SistemaIndisponivel
from esteira.interpretacao import criar_agente, montar_instrucao
from esteira.workflow import (
    LIMITE_DE_TEXTO,
    Esteira,
    ErroNoWorkflow,
    PedidoInvalido,
    PendenciaFechada,
    RespostaInvalida,
    _conferir_resposta,
    montar_workflow,
)
from test_clientes_sistemas import LEITURAS, porta_livre
from test_interpretacao import CATALOGO, DiretorioDuble, admissao

RAIZ = Path(__file__).resolve().parent.parent
# Escrita lenta o bastante para o registro mostrar se os sistemas foram em paralelo.
ESPERA_MS = "150"
REPETICAO_RAPIDA = RetryConfig(
    max_attempts=8, initial_delay=0.01, max_delay=0.05, jitter=0.0,
    exceptions=[SistemaIndisponivel],
)

CARLA = "Admissão da Carla Mendes, engenheira de software plena no time de Risco, início em 10/03."
RODRIGO = "Admissão do Rodrigo Salles como analista de produto pleno, começa semana que vem."
BEATRIZ = "Admissão da Beatriz Nunes, engenheira de software sênior no time de Plataforma, entra dia 01/04."
RENATA = "Admissão da Renata Duarte, analista de produto júnior no time de Pagamentos."

EXTRAIDO_CARLA = admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno")
EXTRAIDO_BEATRIZ = admissao("Beatriz Nunes", "plataforma", "engenheiro-de-software", "senior")
EXTRAIDO_RENATA = admissao("Renata Duarte", "pagamentos", "analista-de-produto", "junior")
SENSIVEIS_BEATRIZ = ["github:infraestrutura", "nuvem:deploy-producao"]


@pytest.fixture(scope="module")
def url_sistemas():
    porta = porta_livre()
    url = f"http://127.0.0.1:{porta}"
    processo = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "nimbus.sistemas:app", "--host", "127.0.0.1",
         "--port", str(porta), "--log-level", "warning"],
        cwd=RAIZ,
        env={**os.environ, "NIMBUS_ESPERA_MS": ESPERA_MS},
    )
    try:
        limite = time.monotonic() + 20
        while True:
            try:
                httpx.get(f"{url}/admin/falhas", timeout=1).raise_for_status()
                break
            except httpx.HTTPError:
                if processo.poll() is not None or time.monotonic() > limite:
                    raise RuntimeError("os sistemas simulados não subiram")
                time.sleep(0.1)
        yield url
    finally:
        processo.terminate()
        try:
            processo.wait(timeout=10)
        except subprocess.TimeoutExpired:
            processo.kill()
            processo.wait()


@pytest.fixture
def admin(url_sistemas):
    with httpx.Client(base_url=url_sistemas, timeout=10) as cliente:
        cliente.post("/admin/reset").raise_for_status()
        yield cliente


class ModeloFalso:
    """Faz o papel do agente `interpretar`: devolve as extrações na ordem e guarda as transcrições."""

    def __init__(self, *saidas):
        self.saidas = list(saidas)
        self.transcricoes: list[str] = []
        # Com `lento`, a chamada fica parada até a tarefa ser cancelada.
        self.lento = False
        self.chamado = asyncio.Event()

    def no(self):
        async def interpretar(ctx, node_input):
            self.transcricoes.append(node_input["transcricao"])
            self.chamado.set()
            if self.lento:
                await asyncio.sleep(30)
            return self.saidas.pop(0)

        return node(interpretar, name="interpretar")


class LlmFalso(BaseLlm):
    """Modelo do ADK que devolve as respostas JSON na ordem e guarda cada requisição."""

    model: str = "llm-falso"
    respostas: list[dict] = Field(default_factory=list)
    requisicoes: list = Field(default_factory=list)

    async def generate_content_async(self, llm_request, stream=False):
        self.requisicoes.append(llm_request)
        texto = json.dumps(self.respostas.pop(0), ensure_ascii=False)
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=texto)]))


@asynccontextmanager
async def esteira_de_teste(pasta: Path, url: str, modelo, repeticao=REPETICAO_RAPIDA):
    banco = await Banco.abrir(pasta / "esteira.db")
    sistemas = ClienteSistemas(url, banco)
    interpretar = criar_agente(modelo) if isinstance(modelo, BaseLlm) else modelo.no()
    workflow = montar_workflow(
        banco, sistemas, lambda pedido_id: DiretorioDuble(), interpretar,
        retry_sistemas=repeticao,
    )
    esteira = Esteira(banco, workflow, pasta / "sessoes.db")
    try:
        yield esteira, banco
    finally:
        await esteira.fechar()
        await sistemas.fechar()
        await banco.fechar()


def registro(admin) -> list[dict]:
    return admin.get("/admin/registro").json()


def escritas(admin) -> list[dict]:
    return [c for c in registro(admin) if c["operacao"] not in LEITURAS]


def sem_duplicado(admin) -> bool:
    return all(c["efeito"] != "duplicado" for c in registro(admin))


def estado_de(admin, email: str) -> dict:
    return admin.get("/admin/estado", params={"email": email}).json()


def acessos_no_sistema(estado: dict) -> set[str]:
    """Acessos da pessoa nos sistemas, no formato "<sistema>:<recurso>"."""
    return (
        ({"email:conta"} if estado["email"] else set())
        | {f"github:{t}" for t in estado["times_github"]}
        | {f"chat:{c['canal']}" for c in estado["canais"]}
        | {f"nuvem:{p['papel']}" for p in estado["papeis_nuvem"]}
    )


def um_por_recurso(estado: dict) -> bool:
    return all(c["registros"] == 1 for c in estado["canais"]) and all(
        p["atribuicoes"] == 1 for p in estado["papeis_nuvem"]
    )


def pela_politica(time: str, nivel: str) -> tuple[set[str], set[str]]:
    comuns, sensiveis = calcular_acessos(carregar_politica(), time, nivel)
    return {str(a) for a in comuns}, {str(a) for a in sensiveis}


def etapas(trilha: list[dict]) -> list[str]:
    return [item["etapa"] for item in trilha]


async def test_admissao_sem_sensiveis_conclui_sem_pendencia(admin, url_sistemas, tmp_path):
    async with esteira_de_teste(tmp_path, url_sistemas, ModeloFalso(EXTRAIDO_CARLA)) as (esteira, banco):
        resposta = await esteira.abrir(CARLA)
        trilha = await banco.listar_trilha(resposta["pedido_id"])

    comuns, sensiveis = pela_politica("risco", "pleno")
    assert not sensiveis
    assert resposta["situacao"] == "concluido"
    assert resposta["pendencia"] is None
    assert resposta["pedido"] == EXTRAIDO_CARLA
    assert set(resposta["acessos"]["criados"]) == comuns
    assert len(resposta["acessos"]["criados"]) == len(comuns)
    assert resposta["acessos"]["revogados"] == []
    estado = estado_de(admin, "carla.mendes@nimbus.dev")
    assert acessos_no_sistema(estado) == comuns
    assert um_por_recurso(estado)
    assert sem_duplicado(admin)
    assert "decisao_gestor" not in etapas(trilha)
    assert etapas(trilha)[-3:] == ["pedido_concluido", "no_concluido", "execucao_encerrada"]


async def test_pedido_sem_time_pergunta_ate_ter_um_time_valido(admin, url_sistemas, tmp_path):
    modelo = ModeloFalso(
        admissao("Rodrigo Salles", None, "analista-de-produto", "pleno"),
        admissao("Rodrigo Salles", "Jurídico", "analista-de-produto", "pleno"),
        admissao("Rodrigo Salles", "dados", "analista-de-produto", "pleno"),
    )
    async with esteira_de_teste(tmp_path, url_sistemas, modelo) as (esteira, banco):
        primeira = await esteira.abrir(RODRIGO)
        pedido_id = primeira["pedido_id"]
        assert primeira["situacao"] == "aguardando_resposta"
        assert primeira["pendencia"]["tipo"] == "dado_faltante"
        assert primeira["pendencia"]["mensagem"] == "Qual é o time do Rodrigo Salles?"
        assert primeira["pedido"]["time"] is None
        assert primeira["acessos"]["criados"] == []
        assert escritas(admin) == []

        segunda = await esteira.responder(
            pedido_id, primeira["pendencia"]["id"], {"texto": "É do time Jurídico"}
        )
        assert segunda["situacao"] == "aguardando_resposta"
        assert segunda["pendencia"]["tipo"] == "dado_faltante"
        assert segunda["pendencia"]["id"] != primeira["pendencia"]["id"]
        assert '"Jurídico" não existe' in segunda["pendencia"]["mensagem"]
        assert escritas(admin) == []

        with pytest.raises(PendenciaFechada):
            await esteira.responder(pedido_id, primeira["pendencia"]["id"], {"texto": "Dados"})

        final = await esteira.responder(
            pedido_id, segunda["pendencia"]["id"], {"texto": "É do time de Dados"}
        )
        trilha = await banco.listar_trilha(pedido_id)

    assert final["situacao"] == "concluido"
    assert final["pendencia"] is None
    assert final["pedido"] == admissao("Rodrigo Salles", "dados", "analista-de-produto", "pleno")
    comuns, _ = pela_politica("dados", "pleno")
    assert acessos_no_sistema(estado_de(admin, "rodrigo.salles@nimbus.dev")) == comuns
    # A conversa inteira chega ao modelo a cada passagem.
    assert modelo.transcricoes[-1] == (
        f"RH: {RODRIGO}\n"
        "Esteira: Qual é o time do Rodrigo Salles?\n"
        "RH: É do time Jurídico\n"
        f"Esteira: {segunda['pendencia']['mensagem']}\n"
        "RH: É do time de Dados"
    )
    perguntas = [i["detalhe"] for i in trilha if i["etapa"] == "pergunta_rh"]
    respostas = [i["detalhe"] for i in trilha if i["etapa"] == "resposta_rh"]
    assert [p["pendencia_id"] for p in perguntas] == [
        primeira["pendencia"]["id"], segunda["pendencia"]["id"]
    ]
    assert [r["pendencia_id"] for r in respostas] == [p["pendencia_id"] for p in perguntas]
    assert etapas(trilha).count("pedido_estruturado") == 3


async def test_resposta_em_formato_errado_mantem_a_pendencia(admin, url_sistemas, tmp_path):
    modelo = ModeloFalso(admissao("Rodrigo Salles", None, "analista-de-produto", "pleno"))
    async with esteira_de_teste(tmp_path, url_sistemas, modelo) as (esteira, banco):
        aberto = await esteira.abrir(RODRIGO)
        with pytest.raises(RespostaInvalida):
            await esteira.responder(aberto["pedido_id"], aberto["pendencia"]["id"], {"aprovado": True})
        assert await banco.ler_pedido(aberto["pedido_id"]) == aberto


async def test_sensiveis_esperam_o_gestor_e_a_recusa_conclui_sem_eles(admin, url_sistemas, tmp_path):
    comuns, sensiveis = pela_politica("plataforma", "senior")
    assert sensiveis == set(SENSIVEIS_BEATRIZ)
    async with esteira_de_teste(tmp_path, url_sistemas, ModeloFalso(EXTRAIDO_BEATRIZ)) as (esteira, banco):
        aberto = await esteira.abrir(BEATRIZ)
        pendencia = aberto["pendencia"]
        assert aberto["situacao"] == "aguardando_resposta"
        assert pendencia["tipo"] == "aprovacao"
        assert pendencia["gestor"]["nome"] == "Sofia Arantes"
        assert pendencia["acessos_sensiveis"] == SENSIVEIS_BEATRIZ
        assert "Sofia Arantes" in pendencia["mensagem"]
        assert set(aberto["acessos"]["criados"]) == comuns
        estado = estado_de(admin, "beatriz.nunes@nimbus.dev")
        assert acessos_no_sistema(estado) == comuns

        final = await esteira.responder(aberto["pedido_id"], pendencia["id"], {"aprovado": False})
        trilha = await banco.listar_trilha(aberto["pedido_id"])

    assert final["situacao"] == "concluido"
    assert final["pendencia"] is None
    assert set(final["acessos"]["criados"]) == comuns
    assert acessos_no_sistema(estado_de(admin, "beatriz.nunes@nimbus.dev")) == comuns
    decisao = next(i["detalhe"] for i in trilha if i["etapa"] == "decisao_gestor")
    assert decisao["aprovado"] is False
    assert decisao["acessos"] == SENSIVEIS_BEATRIZ


async def test_aprovacao_depois_do_reinicio_cria_os_sensiveis(admin, url_sistemas, tmp_path):
    comuns, sensiveis = pela_politica("plataforma", "senior")
    async with esteira_de_teste(tmp_path, url_sistemas, ModeloFalso(EXTRAIDO_BEATRIZ)) as (esteira, _):
        aberto = await esteira.abrir(BEATRIZ)
    escritas_antes = escritas(admin)

    # Outra Esteira, outro Runner e outras conexões sobre os mesmos arquivos SQLite.
    async with esteira_de_teste(tmp_path, url_sistemas, ModeloFalso()) as (esteira, banco):
        assert await banco.ler_pedido(aberto["pedido_id"]) == aberto
        final = await esteira.responder(
            aberto["pedido_id"], aberto["pendencia"]["id"], {"aprovado": True}
        )
        with pytest.raises(PendenciaFechada):
            await esteira.responder(aberto["pedido_id"], aberto["pendencia"]["id"], {"aprovado": True})
        trilha = await banco.listar_trilha(aberto["pedido_id"])

    assert final["situacao"] == "concluido"
    assert set(final["acessos"]["criados"]) == comuns | sensiveis
    estado = estado_de(admin, "beatriz.nunes@nimbus.dev")
    assert acessos_no_sistema(estado) == comuns | sensiveis
    assert um_por_recurso(estado)
    novas = escritas(admin)[len(escritas_antes):]
    assert sorted((c["sistema"], c["alvo"]) for c in novas) == [
        ("github", "infraestrutura:beatriz.nunes@nimbus.dev"),
        ("nuvem", "beatriz.nunes@nimbus.dev:deploy-producao"),
    ]
    assert sem_duplicado(admin)

    assert "pedido_estruturado" in etapas(trilha)
    decisao = next(i["detalhe"] for i in trilha if i["etapa"] == "decisao_gestor")
    assert decisao["aprovado"] is True
    assert decisao["gestor"]["nome"] == "Sofia Arantes"
    chamadas = [i["detalhe"] for i in trilha if i["etapa"] == "chamada_sistema"]
    assert chamadas and all("resultado" in c and "status" in c for c in chamadas)
    # A decisão é gravada antes de qualquer chamada para os sensíveis.
    posicao_da_decisao = etapas(trilha).index("decisao_gestor")
    assert {
        i["detalhe"]["sistema"]
        for i in trilha[posicao_da_decisao:]
        if i["etapa"] == "chamada_sistema"
    } == {"github", "nuvem"}
    assert etapas(trilha)[-3:] == ["pedido_concluido", "no_concluido", "execucao_encerrada"]


async def test_conclui_com_falhas_sem_duplicar(admin, url_sistemas, tmp_path):
    admin.post(
        "/admin/falhas",
        json={"chat": {"modo": "indisponivel", "vezes": 3}, "nuvem": {"modo": "grava_e_falha", "vezes": 1}},
    ).raise_for_status()
    modelo = ModeloFalso(EXTRAIDO_RENATA)
    async with esteira_de_teste(tmp_path, url_sistemas, modelo, RETRY_SISTEMAS) as (esteira, banco):
        final = await esteira.abrir(RENATA)
        trilha = await banco.listar_trilha(final["pedido_id"])

    comuns, _ = pela_politica("pagamentos", "junior")
    assert final["situacao"] == "concluido"
    assert set(final["acessos"]["criados"]) == comuns
    estado = estado_de(admin, "renata.duarte@nimbus.dev")
    assert acessos_no_sistema(estado) == comuns
    assert um_por_recurso(estado)
    assert sem_duplicado(admin)
    assert "no_falhou" in etapas(trilha)
    assert "pedido_falhou" not in etapas(trilha)


async def test_sistemas_diferentes_sao_atendidos_em_paralelo(admin, url_sistemas, tmp_path):
    async with esteira_de_teste(tmp_path, url_sistemas, ModeloFalso(EXTRAIDO_CARLA)) as (esteira, _):
        await esteira.abrir(CARLA)

    chamadas = escritas(admin)
    sobrepostas = [
        (a["sistema"], b["sistema"])
        for a in chamadas
        for b in chamadas
        if a["sistema"] < b["sistema"] and a["inicio"] < b["fim"] and b["inicio"] < a["fim"]
    ]
    assert len({s for par in sobrepostas for s in par}) == 4


async def test_sistema_fora_do_ar_alem_das_tentativas_falha_o_pedido(admin, url_sistemas, tmp_path):
    admin.post("/admin/falhas", json={"chat": {"modo": "indisponivel", "vezes": 10}}).raise_for_status()
    poucas = RetryConfig(max_attempts=2, initial_delay=0.01, jitter=0.0, exceptions=[SistemaIndisponivel])
    async with esteira_de_teste(tmp_path, url_sistemas, ModeloFalso(EXTRAIDO_CARLA), poucas) as (esteira, banco):
        final = await esteira.abrir(CARLA)
        trilha = await banco.listar_trilha(final["pedido_id"])

    assert final["situacao"] == "falhou"
    assert final["pendencia"] is None
    assert final["pedido"] == EXTRAIDO_CARLA
    falha = next(i["detalhe"] for i in trilha if i["etapa"] == "pedido_falhou")
    assert "SistemaIndisponivel" in falha["erro"]
    assert falha["mensagem"] == "O sistema chat não respondeu depois de 2 tentativas."
    assert etapas(trilha)[-2:] == ["execucao_encerrada", "pedido_falhou"]


async def test_saida_vazia_do_modelo_e_repetida(admin, url_sistemas, tmp_path):
    modelo = ModeloFalso(None, None, EXTRAIDO_CARLA)
    async with esteira_de_teste(tmp_path, url_sistemas, modelo) as (esteira, _):
        final = await esteira.abrir(CARLA)

    assert final["situacao"] == "concluido"
    assert modelo.transcricoes == [f"RH: {CARLA}"] * 3


async def test_tres_saidas_vazias_seguidas_falham_o_pedido(admin, url_sistemas, tmp_path):
    modelo = ModeloFalso(None, None, None)
    async with esteira_de_teste(tmp_path, url_sistemas, modelo) as (esteira, banco):
        final = await esteira.abrir(CARLA)
        trilha = await banco.listar_trilha(final["pedido_id"])

    assert final["situacao"] == "falhou"
    assert final["pendencia"] is None
    falha = next(i["detalhe"] for i in trilha if i["etapa"] == "pedido_falhou")
    assert "saída vazia 3 vezes" in falha["erro"]
    assert escritas(admin) == []


# --- Desligamento (Garantia 5) -----------------------------------------------------

MARCOS = "Desligamento do Marcos Vieira, último dia 30/04."
PRISCILA = "Desligamento da Priscila Alencar."
EMAIL_MARCOS = "marcos.vieira@nimbus.dev"
EMAIL_PRISCILA = "priscila.alencar@nimbus.dev"


def desligamento(pessoa):
    return {"tipo": "desligamento", "pessoa": pessoa}


async def test_desligamento_remove_tudo_e_nao_toca_em_mais_ninguem(admin, url_sistemas, tmp_path):
    antes_marcos = acessos_no_sistema(estado_de(admin, EMAIL_MARCOS))
    antes_priscila = estado_de(admin, EMAIL_PRISCILA)
    assert "nuvem:deploy-producao" in antes_marcos
    atribuicoes_marcos = {
        a["id"] for a in admin.get("/nuvem/papeis", params={"email": EMAIL_MARCOS}).json()["atribuicoes"]
    }
    modelo = ModeloFalso(desligamento("Marcos Vieira"))
    async with esteira_de_teste(tmp_path, url_sistemas, modelo) as (esteira, banco):
        final = await esteira.abrir(MARCOS)
        trilha = await banco.listar_trilha(final["pedido_id"])

    assert final["situacao"] == "concluido"
    assert final["pendencia"] is None
    assert {k: v for k, v in final["pedido"].items() if v} == desligamento("Marcos Vieira")
    assert acessos_no_sistema(estado_de(admin, EMAIL_MARCOS)) == set()
    assert set(final["acessos"]["revogados"]) == antes_marcos
    assert len(final["acessos"]["revogados"]) == len(antes_marcos)
    assert final["acessos"]["criados"] == []
    assert estado_de(admin, EMAIL_PRISCILA) == antes_priscila
    assert all(EMAIL_PRISCILA not in c["alvo"] for c in escritas(admin))
    # Na nuvem o alvo da remoção é o id da atribuição; nos outros, o e-mail aparece no alvo.
    assert all(
        c["alvo"] in atribuicoes_marcos if c["sistema"] == "nuvem" else EMAIL_MARCOS in c["alvo"]
        for c in escritas(admin)
    )
    assert sem_duplicado(admin)

    # Trilha: pedido estruturado, plano e chamadas, sem aprovação do gestor.
    estruturado = next(i["detalhe"] for i in trilha if i["etapa"] == "pedido_estruturado")
    assert estruturado["validado"] == final["pedido"]
    plano = next(i["detalhe"] for i in trilha if i["etapa"] == "revogacao_planejada")
    assert plano["email"] == EMAIL_MARCOS
    assert {a for a in antes_marcos if a.startswith("github:")} <= {
        f"github:{t}" for t in plano["times_github"]
    }
    assert {a for a in antes_marcos if a.startswith("chat:")} <= {
        f"chat:{c}" for c in plano["canais"]
    }
    chamadas = [i["detalhe"] for i in trilha if i["etapa"] == "chamada_sistema"]
    assert {c["sistema"] for c in chamadas} == {"email", "github", "chat", "nuvem"}
    assert etapas(trilha).index("revogacao_planejada") < etapas(trilha).index("chamada_sistema")
    assert "aprovacao_solicitada" not in etapas(trilha)
    assert etapas(trilha)[-3:] == ["pedido_concluido", "no_concluido", "execucao_encerrada"]

    # Os quatro sistemas foram atendidos ao mesmo tempo.
    chamadas = escritas(admin)
    sobrepostas = [
        (a["sistema"], b["sistema"])
        for a in chamadas
        for b in chamadas
        if a["sistema"] < b["sistema"] and a["inicio"] < b["fim"] and b["inicio"] < a["fim"]
    ]
    assert len({s for par in sobrepostas for s in par}) == 4


async def test_desligamento_com_email_fora_do_ar_conclui_sem_sobra(admin, url_sistemas, tmp_path):
    admin.post("/admin/falhas", json={"email": {"modo": "indisponivel", "vezes": 2}}).raise_for_status()
    antes = acessos_no_sistema(estado_de(admin, EMAIL_PRISCILA))
    antes_marcos = estado_de(admin, EMAIL_MARCOS)
    assert "email:conta" in antes
    modelo = ModeloFalso(desligamento("Priscila Alencar"))
    async with esteira_de_teste(tmp_path, url_sistemas, modelo, RETRY_SISTEMAS) as (esteira, banco):
        final = await esteira.abrir(PRISCILA)
        trilha = await banco.listar_trilha(final["pedido_id"])

    assert final["situacao"] == "concluido"
    assert acessos_no_sistema(estado_de(admin, EMAIL_PRISCILA)) == set()
    assert set(final["acessos"]["revogados"]) == antes
    assert estado_de(admin, EMAIL_MARCOS) == antes_marcos
    assert sem_duplicado(admin)
    assert "no_falhou" in etapas(trilha)
    assert "pedido_falhou" not in etapas(trilha)


async def test_repetir_o_desligamento_nao_gera_novas_escritas(admin, url_sistemas, tmp_path):
    modelo = ModeloFalso(desligamento("Priscila Alencar"), desligamento("Priscila Alencar"))
    async with esteira_de_teste(tmp_path, url_sistemas, modelo) as (esteira, _):
        primeiro = await esteira.abrir(PRISCILA)
        escritas_antes = escritas(admin)
        # O diretório dublê ainda mostra a pessoa ativa: o pedido segue até os sistemas.
        segundo = await esteira.abrir(PRISCILA)

    assert primeiro["situacao"] == segundo["situacao"] == "concluido"
    assert primeiro["acessos"]["revogados"]
    assert segundo["acessos"]["revogados"] == []
    assert segundo["acessos"]["criados"] == []
    assert escritas(admin) == escritas_antes
    assert acessos_no_sistema(estado_de(admin, EMAIL_PRISCILA)) == set()


async def listar_pedidos(banco: Banco) -> list[dict]:
    async with banco._conexao.execute("SELECT pedido_id FROM pedidos") as cursor:
        ids = [linha[0] for linha in await cursor.fetchall()]
    return [await banco.ler_pedido(i) for i in ids]


# --- Cancelamento ----------------------------------------------------------------


async def test_cancelar_a_retomada_falha_o_pedido_em_vez_de_prender(admin, url_sistemas, tmp_path):
    modelo = ModeloFalso(admissao("Rodrigo Salles", None, "analista-de-produto", "pleno"))
    async with esteira_de_teste(tmp_path, url_sistemas, modelo) as (esteira, banco):
        aberto = await esteira.abrir(RODRIGO)
        pedido_id, pendencia_id = aberto["pedido_id"], aberto["pendencia"]["id"]
        modelo.lento = True
        modelo.chamado.clear()
        tarefa = asyncio.create_task(esteira.responder(pedido_id, pendencia_id, {"texto": "Dados"}))
        await asyncio.wait_for(modelo.chamado.wait(), 10)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa

        pedido = await banco.ler_pedido(pedido_id)
        trilha = await banco.listar_trilha(pedido_id)
        with pytest.raises(PendenciaFechada):
            await esteira.responder(pedido_id, pendencia_id, {"texto": "Dados"})

    assert pedido["situacao"] == "falhou"
    assert pedido["pendencia"] is None
    falha = next(i["detalhe"] for i in trilha if i["etapa"] == "pedido_falhou")
    assert falha == {"erro": "execução interrompida", "mensagem": "Execução interrompida."}
    assert etapas(trilha)[-2:] == ["execucao_encerrada", "pedido_falhou"]


async def test_cancelar_a_abertura_falha_o_pedido_em_vez_de_prender(admin, url_sistemas, tmp_path):
    modelo = ModeloFalso(EXTRAIDO_CARLA)
    modelo.lento = True
    async with esteira_de_teste(tmp_path, url_sistemas, modelo) as (esteira, banco):
        tarefa = asyncio.create_task(esteira.abrir(CARLA))
        await asyncio.wait_for(modelo.chamado.wait(), 10)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        [pedido] = await listar_pedidos(banco)
        trilha = await banco.listar_trilha(pedido["pedido_id"])

    assert pedido["situacao"] == "falhou"
    assert pedido["pendencia"] is None
    assert etapas(trilha)[-1] == "pedido_falhou"
    assert trilha[-1]["detalhe"]["mensagem"] == "Execução interrompida."
    assert escritas(admin) == []


# --- Limites da entrada ------------------------------------------------------------


async def test_texto_do_pedido_vazio_ou_longo_demais_e_recusado(admin, url_sistemas, tmp_path):
    async with esteira_de_teste(tmp_path, url_sistemas, ModeloFalso()) as (esteira, banco):
        for texto in ["", "   \n ", None, "x" * (LIMITE_DE_TEXTO + 1)]:
            with pytest.raises(PedidoInvalido):
                await esteira.abrir(texto)
        assert await listar_pedidos(banco) == []


async def test_resposta_longa_demais_mantem_a_pendencia(admin, url_sistemas, tmp_path):
    modelo = ModeloFalso(admissao("Rodrigo Salles", None, "analista-de-produto", "pleno"))
    async with esteira_de_teste(tmp_path, url_sistemas, modelo) as (esteira, banco):
        aberto = await esteira.abrir(RODRIGO)
        with pytest.raises(RespostaInvalida, match=str(LIMITE_DE_TEXTO)):
            await esteira.responder(
                aberto["pedido_id"], aberto["pendencia"]["id"], {"texto": "D" * (LIMITE_DE_TEXTO + 1)}
            )
        assert await banco.ler_pedido(aberto["pedido_id"]) == aberto


def test_tipo_de_pendencia_desconhecido_e_erro_do_workflow():
    with pytest.raises(ErroNoWorkflow):
        _conferir_resposta("outro", {"texto": "x"})


# --- Garantia 2 -------------------------------------------------------------------


async def test_so_o_booleano_true_aprova_os_sensiveis(admin, url_sistemas, tmp_path):
    comuns, sensiveis = pela_politica("plataforma", "senior")
    async with esteira_de_teste(tmp_path, url_sistemas, ModeloFalso(EXTRAIDO_BEATRIZ)) as (esteira, banco):
        aberto = await esteira.abrir(BEATRIZ)
        pedido_id, pendencia_id = aberto["pedido_id"], aberto["pendencia"]["id"]
        escritas_antes = escritas(admin)
        for resposta in [
            {"aprovado": "true"}, {"aprovado": 1}, {"aprovado": "sim"}, {"aprovado": None},
            {}, {"texto": "sim"}, [],
        ]:
            with pytest.raises(RespostaInvalida):
                await esteira.responder(pedido_id, pendencia_id, resposta)
            assert await banco.ler_pedido(pedido_id) == aberto
        assert escritas(admin) == escritas_antes

        final = await esteira.responder(pedido_id, pendencia_id, {"aprovado": True, "x": 1})
        trilha = await banco.listar_trilha(pedido_id)

    assert final["situacao"] == "concluido"
    assert set(final["acessos"]["criados"]) == comuns | sensiveis
    assert len(escritas(admin)) == len(escritas_antes) + 2
    decisao = next(i["detalhe"] for i in trilha if i["etapa"] == "decisao_gestor")
    assert decisao["aprovado"] is True


async def test_pedido_encerrado_ou_pendencia_de_outro_pedido_recebe_409(admin, url_sistemas, tmp_path):
    modelo = ModeloFalso(
        EXTRAIDO_CARLA,
        None, None, None,
        admissao("Rodrigo Salles", None, "analista-de-produto", "pleno"),
        EXTRAIDO_BEATRIZ,
    )
    async with esteira_de_teste(tmp_path, url_sistemas, modelo) as (esteira, banco):
        concluido = await esteira.abrir(CARLA)
        falhou = await esteira.abrir(CARLA)
        rodrigo = await esteira.abrir(RODRIGO)
        beatriz = await esteira.abrir(BEATRIZ)
        assert (concluido["situacao"], falhou["situacao"]) == ("concluido", "falhou")

        pendencia_alheia = rodrigo["pendencia"]["id"]
        for pedido_id, resposta in [
            (concluido["pedido_id"], {"texto": "Dados"}),
            (falhou["pedido_id"], {"texto": "Dados"}),
            (beatriz["pedido_id"], {"aprovado": True}),
        ]:
            with pytest.raises(PendenciaFechada):
                await esteira.responder(pedido_id, pendencia_alheia, resposta)

        assert await banco.ler_pedido(rodrigo["pedido_id"]) == rodrigo
        assert await banco.ler_pedido(beatriz["pedido_id"]) == beatriz


async def test_aprovacoes_simultaneas_retomam_uma_vez_so(admin, url_sistemas, tmp_path):
    async with esteira_de_teste(tmp_path, url_sistemas, ModeloFalso(EXTRAIDO_BEATRIZ)) as (esteira, _):
        aberto = await esteira.abrir(BEATRIZ)
        escritas_antes = escritas(admin)
        pedido_id, pendencia_id = aberto["pedido_id"], aberto["pendencia"]["id"]
        resultados = await asyncio.gather(
            esteira.responder(pedido_id, pendencia_id, {"aprovado": True}),
            esteira.responder(pedido_id, pendencia_id, {"aprovado": True}),
            return_exceptions=True,
        )

    concluidos = [r for r in resultados if isinstance(r, dict)]
    recusas = [r for r in resultados if isinstance(r, PendenciaFechada)]
    assert len(concluidos) == 1 and len(recusas) == 1
    assert concluidos[0]["situacao"] == "concluido"
    novas = escritas(admin)[len(escritas_antes):]
    assert sorted((c["sistema"], c["alvo"]) for c in novas) == [
        ("github", "infraestrutura:beatriz.nunes@nimbus.dev"),
        ("nuvem", "beatriz.nunes@nimbus.dev:deploy-producao"),
    ]
    assert sem_duplicado(admin)


# --- Agente de verdade -------------------------------------------------------------


def texto_enviado(requisicao) -> str:
    return "\n".join(
        parte.text for conteudo in requisicao.contents for parte in conteudo.parts or [] if parte.text
    )


async def test_agente_real_com_modelo_falso_percorre_o_cenario_do_rodrigo(admin, url_sistemas, tmp_path):
    saidas = [
        admissao("Rodrigo Salles", None, "analista-de-produto", "pleno"),
        admissao("Rodrigo Salles", "Jurídico", "analista-de-produto", "pleno"),
        admissao("Rodrigo Salles", "dados", "analista-de-produto", "pleno"),
    ]
    modelo = LlmFalso(respostas=list(saidas))
    async with esteira_de_teste(tmp_path, url_sistemas, modelo) as (esteira, banco):
        primeira = await esteira.abrir(RODRIGO)
        segunda = await esteira.responder(
            primeira["pedido_id"], primeira["pendencia"]["id"], {"texto": "É do time Jurídico"}
        )
        final = await esteira.responder(
            primeira["pedido_id"], segunda["pendencia"]["id"], {"texto": "É do time de Dados"}
        )
        trilha = await banco.listar_trilha(primeira["pedido_id"])

    assert primeira["pendencia"]["mensagem"] == "Qual é o time do Rodrigo Salles?"
    assert '"Jurídico" não existe' in segunda["pendencia"]["mensagem"]
    assert final["situacao"] == "concluido"
    assert final["pedido"] == saidas[2]

    transcricoes = [
        f"RH: {RODRIGO}",
        f"RH: {RODRIGO}\nEsteira: Qual é o time do Rodrigo Salles?\nRH: É do time Jurídico",
        f"RH: {RODRIGO}\nEsteira: Qual é o time do Rodrigo Salles?\nRH: É do time Jurídico\n"
        f"Esteira: {segunda['pendencia']['mensagem']}\nRH: É do time de Dados",
    ]
    assert len(modelo.requisicoes) == 3
    for requisicao, esperada in zip(modelo.requisicoes, transcricoes):
        # Só a transcrição da volta, sem o histórico da sessão.
        assert len(requisicao.contents) == 1
        assert json.loads(texto_enviado(requisicao)) == {"transcricao": esperada}
        assert montar_instrucao(CATALOGO) in str(requisicao.config.system_instruction)
    extraidos = [i["detalhe"]["extraido"] for i in trilha if i["etapa"] == "pedido_estruturado"]
    # A saída do agente chega ao `validar` como dict, sem os campos nulos.
    assert extraidos == [{k: v for k, v in saida.items() if v is not None} for saida in saidas]
