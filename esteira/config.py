"""Configuração da esteira, lida das variáveis de ambiente e do `.env`."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

MODELO_PADRAO = "gemini-2.5-flash"
SISTEMAS_URL_PADRAO = "http://localhost:8100"
DIRETORIO_URL_PADRAO = "http://localhost:8765/mcp"
BANCO_PADRAO = "var/esteira.db"


class ErroDeConfiguracao(Exception):
    pass


@dataclass(frozen=True)
class Config:
    google_api_key: str = field(repr=False)
    modelo: str
    sistemas_url: str
    diretorio_url: str
    banco: Path


def carregar_config(arquivo_env: str | Path = ".env") -> Config:
    # Variáveis já definidas no ambiente têm precedência sobre o arquivo.
    load_dotenv(arquivo_env)

    chave = os.environ.get("GOOGLE_API_KEY", "").strip()
    if not chave:
        raise ErroDeConfiguracao(
            "GOOGLE_API_KEY não definida. Copie o .env.example para .env "
            "e preencha a chave do Google AI Studio."
        )

    return Config(
        google_api_key=chave,
        modelo=os.environ.get("ESTEIRA_MODELO") or MODELO_PADRAO,
        sistemas_url=os.environ.get("NIMBUS_SISTEMAS_URL") or SISTEMAS_URL_PADRAO,
        diretorio_url=os.environ.get("NIMBUS_DIRETORIO_URL") or DIRETORIO_URL_PADRAO,
        banco=Path(os.environ.get("ESTEIRA_BANCO") or BANCO_PADRAO),
    )
