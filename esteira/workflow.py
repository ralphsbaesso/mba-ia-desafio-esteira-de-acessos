"""O workflow da esteira: grafo do ADK, nós e a execução usada pela API.

O `pedido_id` é o id da sessão do ADK. Os nós recebem as dependências por
closure (`montar_workflow`), e `Esteira` roda o `Runner` até o pedido
concluir, pausar esperando resposta humana ou falhar.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import asdict
from pathlib import Path
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.agents.context import Context
from google.adk.apps import App
from google.adk.events.event import Event
from google.adk.events.request_input import RequestInput
from google.adk.runners import Runner
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.adk.utils._function_call_names import REQUEST_INPUT_FUNCTION_CALL_NAME
from google.adk.workflow import DEFAULT_ROUTE, BaseNode, JoinNode, RetryConfig, Workflow, node
from google.adk.workflow.utils._workflow_hitl_utils import create_request_input_response
from google.genai import types

from esteira.config import Config
from esteira.diretorio import Diretorio
from esteira.interpretacao import (
    CHAVE_CATALOGO,
    DiretorioDeConsulta,
    Problema,
    acrescentar_pergunta,
    acrescentar_resposta,
    carregar_catalogo,
    criar_agente,
    iniciar_conversa,
    montar_pergunta,
    texto_do_rh,
    transcricao,
    validar,
)
from esteira.persistencia import Banco
from esteira.politica import (
    Acesso,
    agrupar_por_sistema,
    calcular_acessos,
    carregar_politica,
    planejar_revogacao,
)
from esteira.sistemas import RETRY_SISTEMAS, ClienteSistemas, SistemaIndisponivel
from esteira.trilha import PluginDaTrilha

logger = logging.getLogger(__name__)

NOME_APP = "esteira"
USUARIO = "rh"
SESSOES_PADRAO = "var/sessoes.db"
MAXIMO_DE_SAIDAS_VAZIAS = 3
LIMITE_DE_TEXTO = 2000

# Chaves do estado do workflow (ctx.state); tudo serializável em JSON.
CONVERSA = "conversa"
PEDIDO = "pedido"
EMAIL = "email"
GESTOR = "gestor"
ACESSOS_COMUNS = "acessos_comuns"
ACESSOS_SENSIVEIS = "acessos_sensiveis"
PLANO_REVOGACAO = "plano_revogacao"
SAIDAS_VAZIAS = "saidas_vazias"
PENDENCIA_ABERTA = "pendencia_aberta"


class ErroNoWorkflow(Exception):
    """Situação que o fluxo não sabe tratar: o pedido termina em `falhou`."""


class PedidoInexistente(Exception):
    pass


class PendenciaFechada(Exception):
    """Não há pendência aberta com esse id no pedido (a API responde 409)."""


class RespostaInvalida(Exception):
    """O formato da resposta não corresponde ao tipo da pendência (a API responde 422)."""


class PedidoInvalido(Exception):
    """O texto do pedido está vazio ou passa do limite (a API responde 422)."""


def montar_workflow(
    banco: Banco,
    sistemas: ClienteSistemas,
    criar_diretorio: Callable[[str], DiretorioDeConsulta],
    interpretar: LlmAgent | BaseNode,
    politica: dict[str, Any] | None = None,
    retry_sistemas: RetryConfig = RETRY_SISTEMAS,
) -> Workflow:
    """Monta o grafo. `interpretar` é o agente (`criar_agente`) ou, nos testes, um nó de código."""
    politica = politica if politica is not None else carregar_politica()

    # --- Entrada e laço de perguntas ------------------------------------------

    async def carregar_diretorio(ctx: Context, node_input: Any) -> dict:
        # A mensagem inicial chega como conteúdo do ADK, não como texto.
        partes = node_input.parts if isinstance(node_input, types.Content) else []
        texto = "".join(parte.text or "" for parte in partes or []).strip()
        conversa = iniciar_conversa(texto)
        ctx.state[CONVERSA] = conversa
        ctx.state[CHAVE_CATALOGO] = await carregar_catalogo(criar_diretorio(ctx.session.id))
        return {"transcricao": transcricao(conversa)}

    async def validar_pedido(ctx: Context, node_input: Any) -> Event:
        pedido_id = ctx.session.id
        if node_input is None:
            # O ADK não trata a saída vazia do modelo como erro: o agente
            # termina sem saída e o nó seguinte recebe None.
            vazias = ctx.state.get(SAIDAS_VAZIAS, 0) + 1
            ctx.state[SAIDAS_VAZIAS] = vazias
            await banco.registrar(
                pedido_id,
                "pedido_estruturado",
                {"extraido": None, "validado": None, "problemas": [], "saidas_vazias": vazias},
            )
            if vazias >= MAXIMO_DE_SAIDAS_VAZIAS:
                raise ErroNoWorkflow(
                    f"O modelo devolveu saída vazia {vazias} vezes seguidas ao interpretar o pedido."
                )
            return Event(output={"saidas_vazias": vazias}, route="repetir")

        ctx.state[SAIDAS_VAZIAS] = 0
        resultado = await validar(
            node_input,
            ctx.state[CONVERSA],
            criar_diretorio(pedido_id),
            ctx.state[CHAVE_CATALOGO],
        )
        problemas = [asdict(p) for p in resultado.problemas]
        await banco.registrar(
            pedido_id,
            "pedido_estruturado",
            {"extraido": node_input, "validado": resultado.pedido, "problemas": problemas},
        )
        await banco.gravar_pedido_estruturado(pedido_id, resultado.pedido)
        if not resultado.valido:
            return Event(
                output={"pedido": resultado.pedido, "problemas": problemas}, route="incompleto"
            )

        ctx.state[PEDIDO] = resultado.pedido
        ctx.state[EMAIL] = resultado.email
        ctx.state[GESTOR] = resultado.gestor
        return Event(
            output={"pedido": resultado.pedido, "email": resultado.email},
            route=resultado.pedido["tipo"],
        )

    async def repetir_interpretacao(ctx: Context, node_input: Any) -> dict:
        return {"transcricao": transcricao(ctx.state[CONVERSA])}

    async def perguntar_rh(ctx: Context, node_input: Any):
        conversa = ctx.state[CONVERSA]
        problema = Problema(**node_input["problemas"][0])
        mensagem = montar_pergunta(
            problema, node_input["pedido"], ctx.state[CHAVE_CATALOGO], texto_do_rh(conversa)
        )
        pendencia_id = str(uuid.uuid4())
        ctx.state[CONVERSA] = acrescentar_pergunta(conversa, mensagem)
        ctx.state[PENDENCIA_ABERTA] = pendencia_id
        await banco.registrar(
            ctx.session.id, "pergunta_rh", {"pendencia_id": pendencia_id, "mensagem": mensagem}
        )
        yield RequestInput(
            interrupt_id=pendencia_id, message=mensagem, payload={"tipo": "dado_faltante"}
        )

    async def registrar_resposta(ctx: Context, node_input: Any) -> dict:
        texto = str(node_input["texto"]).strip()
        conversa = acrescentar_resposta(ctx.state[CONVERSA], texto)
        ctx.state[CONVERSA] = conversa
        await banco.registrar(
            ctx.session.id,
            "resposta_rh",
            {"pendencia_id": ctx.state.get(PENDENCIA_ABERTA), "texto": texto},
        )
        return {"transcricao": transcricao(conversa)}

    async def rota_desconhecida(ctx: Context, node_input: Any) -> dict:
        raise ErroNoWorkflow(f"O nó validar terminou numa rota não prevista: {node_input!r}")

    # --- Admissão -------------------------------------------------------------

    async def calcular_acessos_no(ctx: Context, node_input: Any) -> dict:
        pedido = ctx.state[PEDIDO]
        # Garantia 1: a lista de acessos sai da política, em código; o modelo não opina.
        comuns, sensiveis = calcular_acessos(politica, pedido["time"], pedido["nivel"])
        acessos = {
            "comuns": [str(a) for a in comuns],
            "sensiveis": [str(a) for a in sensiveis],
        }
        ctx.state[ACESSOS_COMUNS] = acessos["comuns"]
        ctx.state[ACESSOS_SENSIVEIS] = acessos["sensiveis"]
        await banco.registrar(ctx.session.id, "acessos_calculados", acessos)
        return acessos

    def recursos(ctx: Context, chave: str) -> dict[str, list[str]]:
        return agrupar_por_sistema(Acesso.de_texto(a) for a in ctx.state[chave])

    async def provisionar_email(ctx: Context, node_input: Any) -> dict:
        # O ramo existe sempre (o fan-out é fixo), mas só cria a conta se a política a pedir.
        if "email" not in recursos(ctx, ACESSOS_COMUNS):
            return {"sistema": "email", "resultados": {}}
        return await sistemas.criar_email(ctx.session.id, ctx.state[EMAIL])

    async def provisionar_github(ctx: Context, node_input: Any) -> dict:
        times = recursos(ctx, ACESSOS_COMUNS).get("github", [])
        return await sistemas.criar_github(ctx.session.id, ctx.state[EMAIL], times)

    async def provisionar_chat(ctx: Context, node_input: Any) -> dict:
        canais = recursos(ctx, ACESSOS_COMUNS).get("chat", [])
        return await sistemas.criar_chat(ctx.session.id, ctx.state[EMAIL], canais)

    async def provisionar_nuvem(ctx: Context, node_input: Any) -> dict:
        papeis = recursos(ctx, ACESSOS_COMUNS).get("nuvem", [])
        return await sistemas.criar_nuvem(ctx.session.id, ctx.state[EMAIL], papeis)

    async def aprovar_sensiveis(ctx: Context, node_input: Any):
        sensiveis = ctx.state[ACESSOS_SENSIVEIS]
        if not sensiveis:
            yield {"aprovado": False, "motivo": "sem_sensiveis"}
            return
        gestor = ctx.state[GESTOR]
        pessoa = ctx.state[PEDIDO]["pessoa"]
        pendencia_id = str(uuid.uuid4())
        await banco.registrar(
            ctx.session.id,
            "aprovacao_solicitada",
            {"pendencia_id": pendencia_id, "gestor": gestor, "acessos_sensiveis": sensiveis},
        )
        # Garantia 2: pausa do gestor; o workflow só segue com a resposta dele.
        yield RequestInput(
            interrupt_id=pendencia_id,
            message=f"{gestor['nome']}, você aprova os acessos sensíveis de {pessoa}?",
            payload={"tipo": "aprovacao", "gestor": gestor, "acessos_sensiveis": sensiveis},
        )

    async def provisionar_sensiveis(ctx: Context, node_input: Any) -> dict:
        sensiveis = ctx.state[ACESSOS_SENSIVEIS]
        if not sensiveis:
            return {"sistema": "sensiveis", "resultado": "nada_a_fazer"}
        # Garantia 2: sensível só com `aprovado is True`; qualquer outra coisa é recusa.
        aprovado = isinstance(node_input, dict) and node_input.get("aprovado") is True
        pedido_id, email = ctx.session.id, ctx.state[EMAIL]
        if ctx.attempt_count == 1:
            await banco.registrar(
                pedido_id,
                "decisao_gestor",
                {"gestor": ctx.state[GESTOR], "aprovado": aprovado, "acessos": sensiveis},
            )
        if not aprovado:
            return {"sistema": "sensiveis", "aprovado": False, "resultados": []}

        criar = {
            "github": sistemas.criar_github,
            "chat": sistemas.criar_chat,
            "nuvem": sistemas.criar_nuvem,
        }
        # Com return_exceptions, cada sistema termina a própria escrita antes de o
        # nó repetir; sem isso, a repetição começaria com o outro ainda escrevendo.
        resultados = await asyncio.gather(
            *(criar[s](pedido_id, email, r) for s, r in recursos(ctx, ACESSOS_SENSIVEIS).items()),
            return_exceptions=True,
        )
        for resultado in resultados:
            if isinstance(resultado, BaseException):
                raise resultado
        return {"sistema": "sensiveis", "aprovado": True, "resultados": resultados}

    # --- Desligamento ---------------------------------------------------------

    async def planejar_revogacao_no(ctx: Context, node_input: Any) -> dict:
        # Garantia 5: o plano sai da política inteira, não do time e do nível
        # que a pessoa tinha; assim nenhum time ou canal fica de fora.
        plano = agrupar_por_sistema(planejar_revogacao(politica))
        ctx.state[PLANO_REVOGACAO] = plano
        detalhe = {
            "email": ctx.state[EMAIL],
            "times_github": plano.get("github", []),
            "canais": plano.get("chat", []),
        }
        await banco.registrar(ctx.session.id, "revogacao_planejada", detalhe)
        return detalhe

    # Garantia 5: toda remoção usa o e-mail exato que o `validar` trouxe do
    # diretório, e cada cliente confere o estado real antes de remover.
    async def revogar_email(ctx: Context, node_input: Any) -> dict:
        return await sistemas.revogar_email(ctx.session.id, ctx.state[EMAIL])

    async def revogar_github(ctx: Context, node_input: Any) -> dict:
        times = ctx.state[PLANO_REVOGACAO].get("github", [])
        return await sistemas.revogar_github(ctx.session.id, ctx.state[EMAIL], times)

    async def revogar_chat(ctx: Context, node_input: Any) -> dict:
        canais = ctx.state[PLANO_REVOGACAO].get("chat", [])
        return await sistemas.revogar_chat(ctx.session.id, ctx.state[EMAIL], canais)

    async def revogar_nuvem(ctx: Context, node_input: Any) -> dict:
        return await sistemas.revogar_nuvem(ctx.session.id, ctx.state[EMAIL])

    async def concluir(ctx: Context, node_input: Any) -> dict:
        pedido_id = ctx.session.id
        acessos = (await banco.ler_pedido(pedido_id))["acessos"]
        await banco.atualizar_situacao(pedido_id, "concluido", None)
        await banco.registrar(pedido_id, "pedido_concluido", acessos)
        return {"situacao": "concluido"}

    # --- Grafo ----------------------------------------------------------------

    # Garantias 3 e 5: os nós que chamam sistemas repetem com o RetryConfig,
    # então um sistema fora do ar não deixa sobra nem duplica.
    def com_repeticao(funcao: Callable) -> BaseNode:
        return node(funcao, name=funcao.__name__, retry_config=retry_sistemas)

    no_validar = node(validar_pedido, name="validar")
    no_calcular = node(calcular_acessos_no, name="calcular_acessos")
    no_sensiveis = com_repeticao(provisionar_sensiveis)
    juntar_admissao = JoinNode(name="juntar_admissao")
    no_planejar = node(planejar_revogacao_no, name="planejar_revogacao")
    juntar_desligamento = JoinNode(name="juntar_desligamento")
    no_concluir = node(concluir, name="concluir")

    return Workflow(
        name="esteira",
        edges=[
            ("START", carregar_diretorio, interpretar, no_validar),
            (
                no_validar,
                {
                    "incompleto": perguntar_rh,
                    "repetir": repetir_interpretacao,
                    "admissao": no_calcular,
                    "desligamento": no_planejar,
                    DEFAULT_ROUTE: rota_desconhecida,
                },
            ),
            (perguntar_rh, registrar_resposta, interpretar),
            (repetir_interpretacao, interpretar),
            # Garantia 4: um ramo por sistema em paralelo, e o JoinNode espera
            # todos (e a aprovação) antes de concluir.
            (
                no_calcular,
                (
                    com_repeticao(provisionar_email),
                    com_repeticao(provisionar_github),
                    com_repeticao(provisionar_chat),
                    com_repeticao(provisionar_nuvem),
                ),
                juntar_admissao,
            ),
            (no_calcular, aprovar_sensiveis, no_sensiveis, juntar_admissao),
            (juntar_admissao, no_concluir),
            # Sem aprovação do gestor: os quatro ramos revogam em paralelo.
            (
                no_planejar,
                (
                    com_repeticao(revogar_email),
                    com_repeticao(revogar_github),
                    com_repeticao(revogar_chat),
                    com_repeticao(revogar_nuvem),
                ),
                juntar_desligamento,
            ),
            (juntar_desligamento, no_concluir),
        ],
    )


# --- Execução -------------------------------------------------------------------


def _pendencia_do_evento(evento: Event) -> dict | None:
    for chamada in evento.get_function_calls():
        if chamada.name == REQUEST_INPUT_FUNCTION_CALL_NAME:
            argumentos = chamada.args or {}
            return {
                "id": chamada.id,
                "mensagem": argumentos.get("message"),
                **(argumentos.get("payload") or {}),
            }
    return None


def _conferir_resposta(tipo: str, resposta: Any) -> dict:
    if tipo == "dado_faltante":
        texto = resposta.get("texto") if isinstance(resposta, dict) else None
        if not isinstance(texto, str) or not texto.strip():
            raise RespostaInvalida('A resposta a esta pendência é {"texto": "..."}.')
        if len(texto) > LIMITE_DE_TEXTO:
            raise RespostaInvalida(f"A resposta passa de {LIMITE_DE_TEXTO} caracteres.")
        return {"texto": texto}
    elif tipo == "aprovacao":
        aprovado = resposta.get("aprovado") if isinstance(resposta, dict) else None
        if not isinstance(aprovado, bool):
            raise RespostaInvalida(
                'A resposta a esta pendência é {"aprovado": true} ou {"aprovado": false}.'
            )
        return {"aprovado": aprovado}
    else:
        raise ErroNoWorkflow(f"Tipo de pendência desconhecido: {tipo!r}")


def _conferir_texto_do_pedido(texto: Any) -> str:
    if not isinstance(texto, str) or not texto.strip():
        raise PedidoInvalido("O texto do pedido está vazio.")
    if len(texto) > LIMITE_DE_TEXTO:
        raise PedidoInvalido(f"O texto do pedido passa de {LIMITE_DE_TEXTO} caracteres.")
    return texto


def _mensagem_de_sistema(erro: SistemaIndisponivel, tentativas: int | None) -> str:
    # O cliente de sistemas começa a mensagem do erro com o nome do sistema.
    sistema = str(erro).split(":", 1)[0]
    depois = f" depois de {tentativas} tentativas" if tentativas else ""
    return f"O sistema {sistema} não respondeu{depois}."


class Esteira:
    """Abre e retoma pedidos rodando o workflow, e grava o desfecho na tabela `pedidos`."""

    def __init__(self, banco: Banco, workflow: Workflow, sessoes: str | Path = SESSOES_PADRAO):
        Path(sessoes).parent.mkdir(parents=True, exist_ok=True)
        self._banco = banco
        self._sessoes = SqliteSessionService(str(sessoes))
        # Sem ResumabilityConfig: a retomada vem dos eventos da sessão e, com
        # ela ligada, o ADK reemite a saída dos nós concluídos a cada retomada.
        app = App(name=NOME_APP, root_agent=workflow, plugins=[PluginDaTrilha(banco)])
        self._runner = Runner(app=app, session_service=self._sessoes)

    @classmethod
    def da_config(
        cls,
        config: Config,
        banco: Banco,
        sistemas: ClienteSistemas,
        sessoes: str | Path = SESSOES_PADRAO,
    ) -> "Esteira":
        workflow = montar_workflow(
            banco,
            sistemas,
            lambda pedido_id: Diretorio(config.diretorio_url, banco, pedido_id),
            criar_agente(config.modelo),
        )
        return cls(banco, workflow, sessoes)

    async def fechar(self) -> None:
        await self._runner.close()
        await self._sessoes.close()

    async def abrir(self, texto: str) -> dict:
        """Cria o pedido e roda o workflow. Devolve o objeto de resposta da API.

        Levanta `PedidoInvalido` (422) se o texto está vazio ou passa do limite.
        """
        texto = _conferir_texto_do_pedido(texto)
        pedido_id = str(uuid.uuid4())
        await self._sessoes.create_session(
            app_name=NOME_APP, user_id=USUARIO, session_id=pedido_id
        )
        await self._banco.registrar(pedido_id, "pedido_recebido", {"texto": texto})
        await self._assumir(pedido_id, self._banco.criar_pedido(pedido_id))
        mensagem = types.Content(role="user", parts=[types.Part(text=texto)])
        return await self._executar(pedido_id, mensagem)

    async def responder(self, pedido_id: str, pendencia_id: str, resposta: Any) -> dict:
        """Fecha a pendência e retoma o workflow com a resposta.

        Levanta `PedidoInexistente` (404), `PendenciaFechada` (409) ou
        `RespostaInvalida` (422, com a pendência ainda aberta).
        """
        pedido = await self._banco.ler_pedido(pedido_id)
        if pedido is None:
            raise PedidoInexistente(pedido_id)
        pendencia = pedido["pendencia"]
        if pendencia is None or pendencia["id"] != pendencia_id:
            raise PendenciaFechada(pendencia_id)
        resposta = _conferir_resposta(pendencia["tipo"], resposta)
        parte = create_request_input_response(pendencia_id, resposta)
        mensagem = types.Content(role="user", parts=[parte])
        # Só quem fecha a pendência retoma: a mesma resposta repetida recebe 409.
        fechada = await self._assumir(
            pedido_id, self._banco.fechar_pendencia(pedido_id, pendencia_id)
        )
        if fechada is None:
            raise PendenciaFechada(pendencia_id)
        return await self._executar(pedido_id, mensagem)

    async def _assumir(self, pedido_id: str, passo: Coroutine[Any, Any, Any]) -> Any:
        """Roda o passo que deixa o pedido em execução (criar ou fechar a pendência).

        O passo vai até o fim mesmo com a tarefa cancelada; se ele deixou o
        pedido em execução, o cancelamento grava a falha antes de seguir.
        """
        tarefa = asyncio.ensure_future(passo)
        try:
            return await asyncio.shield(tarefa)
        except asyncio.CancelledError:
            if await asyncio.shield(tarefa) is not None:
                await asyncio.shield(self._interromper(pedido_id, None, executou=False))
            raise

    async def _executar(self, pedido_id: str, mensagem: types.Content) -> dict:
        concluiu = False
        pendencia = None
        invocacao_id = None
        try:
            async for evento in self._runner.run_async(
                user_id=USUARIO, session_id=pedido_id, new_message=mensagem
            ):
                invocacao_id = evento.invocation_id or invocacao_id
                pendencia = _pendencia_do_evento(evento) or pendencia
                if evento.node_name == "concluir" and evento.output is not None:
                    concluiu = True
        except asyncio.CancelledError:
            # Cliente que desconecta, timeout ou desligamento: o pedido não pode
            # ficar esperando uma resposta que ninguém vai receber.
            await asyncio.shield(self._interromper(pedido_id, invocacao_id))
            raise
        except Exception as erro:
            # Execução que termina em exceção não passa pelo after_run_callback do plugin.
            await asyncio.shield(self._encerrar_com_falha(pedido_id, erro, invocacao_id))
        else:
            # `concluir` já gravou a situação; sem ele, o desfecho é a pausa.
            if not concluiu and pendencia is not None:
                await asyncio.shield(
                    self._banco.atualizar_situacao(pedido_id, "aguardando_resposta", pendencia)
                )
            elif not concluiu:
                await asyncio.shield(
                    self._falhar(
                        pedido_id,
                        "a execução terminou sem concluir e sem pendência",
                        "O pedido parou sem concluir e sem pergunta aberta.",
                    )
                )
        return await self._banco.ler_pedido(pedido_id)

    async def _interromper(
        self, pedido_id: str, invocacao_id: str | None, executou: bool = True
    ) -> None:
        pedido = await self._banco.ler_pedido(pedido_id)
        # Só o pedido em execução (sem pendência e sem desfecho) vira falha;
        # `concluir` pode ter gravado o desfecho antes de o cancelamento chegar.
        if pedido is None or pedido["situacao"] != "aguardando_resposta" or pedido["pendencia"]:
            return
        if executou:
            await self._banco.registrar(
                pedido_id, "execucao_encerrada", {"invocacao_id": invocacao_id}
            )
        await self._falhar(pedido_id, "execução interrompida", "Execução interrompida.")

    async def _encerrar_com_falha(
        self, pedido_id: str, erro: Exception, invocacao_id: str | None
    ) -> None:
        await self._banco.registrar(pedido_id, "execucao_encerrada", {"invocacao_id": invocacao_id})
        if isinstance(erro, SistemaIndisponivel):
            mensagem = _mensagem_de_sistema(erro, await self._tentativas_da_execucao(pedido_id))
        elif isinstance(erro, ErroNoWorkflow):
            mensagem = f"O pedido não pôde seguir: {erro}"
        else:
            mensagem = f"O pedido falhou por um erro inesperado ({type(erro).__name__})."
        await self._falhar(pedido_id, f"{type(erro).__name__}: {erro}", mensagem)

    async def _tentativas_da_execucao(self, pedido_id: str) -> int | None:
        """Número da última tentativa que falhou na execução corrente, pela trilha."""
        for item in reversed(await self._banco.listar_trilha(pedido_id)):
            if item["etapa"] == "no_falhou":
                return item["detalhe"].get("tentativa")
            if item["etapa"] == "execucao_iniciada":
                return None
        return None

    async def _falhar(self, pedido_id: str, erro: str, mensagem: str) -> None:
        logger.error("Pedido %s falhou: %s", pedido_id, erro)
        await self._banco.atualizar_situacao(pedido_id, "falhou", None)
        await self._banco.registrar(pedido_id, "pedido_falhou", {"erro": erro, "mensagem": mensagem})
