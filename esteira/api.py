"""API HTTP da esteira de acessos, no contrato do enunciado."""

import logging
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from esteira.config import Config, ErroDeConfiguracao, carregar_config
from esteira.persistencia import Banco
from esteira.sistemas import ClienteSistemas
from esteira.workflow import (
    Esteira,
    PedidoInexistente,
    PedidoInvalido,
    PendenciaFechada,
    RespostaInvalida,
)

HOST = "127.0.0.1"
PORTA = 8000

logger = logging.getLogger(__name__)


class NovoPedido(BaseModel):
    texto: str


class RespostaAPendencia(BaseModel):
    pendencia_id: str
    resposta: dict[str, Any]


def _erro(status: int, mensagem: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"erro": mensagem})


def _mensagem_de_validacao(erro: RequestValidationError) -> str:
    detalhe = erro.errors()[0] if erro.errors() else {}
    tipo = detalhe.get("type")
    campo = ".".join(str(parte) for parte in detalhe.get("loc", ())[1:])
    if tipo == "json_invalid":
        return "O corpo da requisição não é um JSON válido."
    if tipo == "missing":
        return f"Falta o campo {campo}." if campo else "Falta o corpo da requisição."
    if campo:
        return f"O campo {campo} está em formato inválido."
    return "O corpo da requisição está em formato inválido."


MENSAGENS_HTTP = {
    400: "O corpo da requisição não é um JSON válido.",
    404: "Rota não encontrada.",
    405: "Método não permitido nesta rota.",
}


def criar_app(
    config: Config | None = None,
    esteira: Esteira | None = None,
    banco: Banco | None = None,
) -> FastAPI:
    """Cria a app. Com `esteira` e `banco` dados (testes), quem os criou é quem os fecha."""

    @asynccontextmanager
    async def ciclo_de_vida(app: FastAPI):
        if esteira is not None and banco is not None:
            yield
            return

        configuracao = config or carregar_config()
        # A pilha fecha na ordem inversa da abertura (esteira, sistemas, banco),
        # também quando a subida falha no meio.
        async with AsyncExitStack() as pilha:
            banco_proprio = await Banco.abrir(configuracao.banco)
            pilha.push_async_callback(banco_proprio.fechar)
            sistemas = ClienteSistemas(configuracao.sistemas_url, banco_proprio)
            pilha.push_async_callback(sistemas.fechar)
            esteira_propria = Esteira.da_config(configuracao, banco_proprio, sistemas)
            pilha.push_async_callback(esteira_propria.fechar)
            app.state.esteira, app.state.banco = esteira_propria, banco_proprio
            yield

    app = FastAPI(
        title="Esteira de acessos da Nimbus",
        description="Recebe pedidos de admissão e de desligamento em texto livre.",
        lifespan=ciclo_de_vida,
    )
    app.state.esteira, app.state.banco = esteira, banco

    @app.exception_handler(RequestValidationError)
    async def validacao(request: Request, erro: RequestValidationError) -> JSONResponse:
        return _erro(422, _mensagem_de_validacao(erro))

    @app.exception_handler(StarletteHTTPException)
    async def http(request: Request, erro: StarletteHTTPException) -> JSONResponse:
        mensagem = MENSAGENS_HTTP.get(erro.status_code, "A requisição não pôde ser atendida.")
        resposta = _erro(erro.status_code, mensagem)
        resposta.headers.update(erro.headers or {})
        return resposta

    @app.exception_handler(PedidoInexistente)
    async def inexistente(request: Request, erro: PedidoInexistente) -> JSONResponse:
        return _erro(404, "Pedido não encontrado.")

    @app.exception_handler(PendenciaFechada)
    async def fechada(request: Request, erro: PendenciaFechada) -> JSONResponse:
        return _erro(409, "Não existe pendência aberta com esse id neste pedido.")

    @app.exception_handler(PedidoInvalido)
    @app.exception_handler(RespostaInvalida)
    async def invalido(request: Request, erro: Exception) -> JSONResponse:
        return _erro(422, str(erro))

    @app.exception_handler(Exception)
    async def inesperado(request: Request, erro: Exception) -> JSONResponse:
        logger.exception("Erro inesperado em %s %s", request.method, request.url.path)
        return _erro(500, "Erro interno da esteira.")

    async def ler_pedido(request: Request, pedido_id: str) -> dict:
        pedido = await request.app.state.banco.ler_pedido(pedido_id)
        if pedido is None:
            raise PedidoInexistente(pedido_id)
        return pedido

    @app.post("/pedidos", status_code=201)
    async def abrir_pedido(corpo: NovoPedido, request: Request) -> dict:
        return await request.app.state.esteira.abrir(corpo.texto)

    @app.post("/pedidos/{pedido_id}/respostas")
    async def responder(pedido_id: str, corpo: RespostaAPendencia, request: Request) -> dict:
        return await request.app.state.esteira.responder(
            pedido_id, corpo.pendencia_id, corpo.resposta
        )

    @app.get("/pedidos/{pedido_id}")
    async def consultar(pedido_id: str, request: Request) -> dict:
        return await ler_pedido(request, pedido_id)

    @app.get("/pedidos/{pedido_id}/trilha")
    async def trilha(pedido_id: str, request: Request) -> list[dict]:
        # A tabela trilha não referencia pedidos: a existência vem da tabela pedidos.
        await ler_pedido(request, pedido_id)
        return await request.app.state.banco.listar_trilha(pedido_id)

    return app


def configurar_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def main() -> None:
    configurar_logging()
    try:
        config = carregar_config()
    except ErroDeConfiguracao as erro:
        raise SystemExit(f"Erro de configuração: {erro}") from None

    logger.info(
        "Esteira de acessos em http://localhost:%s (modelo %s, sistemas em %s, diretório em %s)",
        PORTA,
        config.modelo,
        config.sistemas_url,
        config.diretorio_url,
    )
    uvicorn.run(criar_app(config), host=HOST, port=PORTA)


if __name__ == "__main__":
    main()
