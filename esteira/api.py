"""API HTTP da esteira de acessos."""

import logging

import uvicorn
from fastapi import FastAPI

from esteira.config import ErroDeConfiguracao, carregar_config

HOST = "127.0.0.1"
PORTA = 8000

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Esteira de acessos da Nimbus",
    description="Recebe pedidos de admissão e de desligamento em texto livre.",
)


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
    uvicorn.run(app, host=HOST, port=PORTA)


if __name__ == "__main__":
    main()
