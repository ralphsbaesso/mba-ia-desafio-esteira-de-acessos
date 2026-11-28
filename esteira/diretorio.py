"""Cliente MCP do diretório da Nimbus: a única fonte de times, cargos, níveis e colaboradores.

Cada chamada abre a própria sessão MCP e a fecha ao terminar. São poucas
consultas por pedido, e assim não há conexão longa para cair e reconectar.
"""

import asyncio
import json
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from esteira.persistencia import Banco

TEMPO_LIMITE_SEGUNDOS = 15.0


class DiretorioIndisponivel(Exception):
    pass


def _resumir(resultado: dict[str, Any]) -> dict[str, Any]:
    """Resumo para a trilha: listas de itens viram a lista dos ids, objetos viram o nome."""
    resumo: dict[str, Any] = {}
    for chave, valor in resultado.items():
        if isinstance(valor, list):
            resumo[chave] = [item.get("id", item) if isinstance(item, dict) else item for item in valor]
        elif isinstance(valor, dict):
            resumo[chave] = valor.get("nome", valor.get("id"))
        else:
            resumo[chave] = valor
    return resumo


class Diretorio:
    def __init__(
        self,
        url: str,
        banco: Banco | None = None,
        pedido_id: str | None = None,
        tempo_limite: float = TEMPO_LIMITE_SEGUNDOS,
    ):
        self._url = url
        self._banco = banco
        self._pedido_id = pedido_id
        self._tempo_limite = tempo_limite

    async def listar_times(self) -> dict[str, Any]:
        return await self._chamar("listar_times", {})

    async def consultar_time(self, nome_ou_id: str) -> dict[str, Any]:
        return await self._chamar("consultar_time", {"nome_ou_id": nome_ou_id})

    async def listar_cargos(self) -> dict[str, Any]:
        return await self._chamar("listar_cargos", {})

    async def consultar_colaborador(self, nome_ou_email: str) -> dict[str, Any]:
        return await self._chamar("consultar_colaborador", {"nome_ou_email": nome_ou_email})

    async def _chamar(self, ferramenta: str, argumentos: dict[str, Any]) -> dict[str, Any]:
        try:
            resultado = await asyncio.wait_for(
                self._chamar_ferramenta(ferramenta, argumentos), self._tempo_limite
            )
        except Exception as erro:
            # O transporte do MCP roda em grupo de tarefas: a falha de conexão
            # chega como ExceptionGroup, ou como espera sem fim sem o tempo limite.
            causa = erro
            while isinstance(causa, BaseExceptionGroup):
                causa = causa.exceptions[0]
            mensagem = f"Diretório indisponível em {self._url} ({ferramenta}): {causa!r}"
            await self._registrar(ferramenta, argumentos, {"erro": mensagem})
            raise DiretorioIndisponivel(mensagem) from erro
        await self._registrar(ferramenta, argumentos, {"resultado": _resumir(resultado)})
        return resultado

    async def _chamar_ferramenta(
        self, ferramenta: str, argumentos: dict[str, Any]
    ) -> dict[str, Any]:
        async with streamable_http_client(self._url) as (leitura, escrita, _):
            async with ClientSession(leitura, escrita) as sessao:
                await sessao.initialize()
                resposta = await sessao.call_tool(ferramenta, argumentos)
        texto = "".join(getattr(parte, "text", "") for parte in resposta.content)
        if resposta.isError:
            raise RuntimeError(f"a ferramenta respondeu erro: {texto}")
        if resposta.structuredContent is not None:
            return resposta.structuredContent
        return json.loads(texto)

    async def _registrar(
        self, ferramenta: str, argumentos: dict[str, Any], detalhe: dict[str, Any]
    ) -> None:
        if self._banco is None or self._pedido_id is None:
            return
        await self._banco.registrar(
            self._pedido_id,
            "consulta_diretorio",
            {"ferramenta": ferramenta, "argumentos": argumentos, **detalhe},
        )
