import pytest
from google.adk import Context, Workflow
from google.adk.apps import App
from google.adk.events.request_input import RequestInput
from google.adk.runners import Runner
from google.adk.sessions.in_memory_session_service import InMemorySessionService
from google.adk.workflow import RetryConfig, node
from google.adk.workflow.utils._workflow_hitl_utils import create_request_input_response
from google.genai import types

from esteira.persistencia import Banco
from esteira.trilha import PluginDaTrilha


class SistemaIndisponivel(Exception):
    pass


REPETICAO = RetryConfig(
    max_attempts=3, initial_delay=0.01, jitter=0.0, exceptions=[SistemaIndisponivel]
)


def montar_workflow(falhas_do_provisionar: int) -> Workflow:
    falhas = {"restantes": falhas_do_provisionar}

    async def carregar(ctx: Context, node_input):
        return {"texto": "Admissão da Carla"}

    @node(name="provisionar", retry_config=REPETICAO)
    async def provisionar(ctx: Context, node_input):
        if falhas["restantes"] > 0:
            falhas["restantes"] -= 1
            raise SistemaIndisponivel("chat respondeu 503")
        return {"sistema": "chat", "resultados": ["criado"]}

    async def aprovar(ctx: Context, node_input):
        yield RequestInput(interrupt_id="aprovacao-1", message="Aprova?")

    async def concluir(ctx: Context, node_input):
        return {"aprovado": node_input["aprovado"]}

    return Workflow(
        name="esteira", edges=[("START", carregar, provisionar, aprovar, concluir)]
    )


@pytest.fixture
async def banco(tmp_path):
    banco = await Banco.abrir(tmp_path / "esteira.db")
    yield banco
    await banco.fechar()


async def preparar(banco: Banco, workflow: Workflow) -> Runner:
    sessoes = InMemorySessionService()
    app = App(name="esteira", root_agent=workflow, plugins=[PluginDaTrilha(banco)])
    await sessoes.create_session(app_name="esteira", user_id="rh", session_id="s1")
    await banco.criar_pedido("s1")
    return Runner(app=app, session_service=sessoes)


async def executar(runner: Runner, parte: types.Part) -> None:
    mensagem = types.Content(role="user", parts=[parte])
    async for _ in runner.run_async(user_id="rh", session_id="s1", new_message=mensagem):
        pass


async def test_plugin_grava_execucoes_nos_e_tentativas(banco):
    runner = await preparar(banco, montar_workflow(falhas_do_provisionar=1))

    await executar(runner, types.Part(text="Admissão da Carla"))
    await executar(
        runner, create_request_input_response("aprovacao-1", {"aprovado": True})
    )

    trilha = await banco.listar_trilha("s1")
    resumo = [(item["etapa"], item["detalhe"].get("no")) for item in trilha]
    assert resumo == [
        ("execucao_iniciada", None),
        ("no_concluido", "carregar"),
        ("no_falhou", "provisionar"),
        ("no_concluido", "provisionar"),
        ("execucao_encerrada", None),
        ("execucao_iniciada", None),
        ("no_concluido", "concluir"),
        ("execucao_encerrada", None),
    ]
    falha, sucesso = trilha[2]["detalhe"], trilha[3]["detalhe"]
    assert falha.pop("caminho").endswith("provisionar@1")
    assert sucesso.pop("caminho").endswith("provisionar@1")
    assert falha == {
        "no": "provisionar",
        "tentativa": 1,
        "erro": "SistemaIndisponivel",
        "mensagem": "chat respondeu 503",
    }
    assert sucesso == {"no": "provisionar", "tentativa": 2}
    assert trilha[0]["detalhe"]["invocacao_id"]
    assert trilha[0]["detalhe"] == trilha[4]["detalhe"]


async def test_execucao_que_termina_em_excecao_nao_grava_encerramento(banco):
    runner = await preparar(banco, montar_workflow(falhas_do_provisionar=5))

    with pytest.raises(SistemaIndisponivel):
        await executar(runner, types.Part(text="Admissão da Carla"))

    etapas = [item["etapa"] for item in await banco.listar_trilha("s1")]
    assert etapas == [
        "execucao_iniciada",
        "no_concluido",
        "no_falhou",
        "no_falhou",
        "no_falhou",
    ]


async def test_falha_ao_gravar_a_trilha_nao_derruba_a_execucao(banco):
    runner = await preparar(banco, montar_workflow(falhas_do_provisionar=0))
    await banco.fechar()

    await executar(runner, types.Part(text="Admissão da Carla"))
