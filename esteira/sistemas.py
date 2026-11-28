"""Clientes dos quatro sistemas da Nimbus: criação e revogação idempotentes.

Cada operação é reentrante: pode ser repetida do início sem criar nada em
dobro. A repetição em si é do nó do workflow (`RETRY_SISTEMAS`); aqui cada
operação só evita a duplicidade antes de escrever e, quando uma escrita
falha, lê o estado do recurso para saber se o efeito ficou aplicado.
"""

import logging
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from google.adk.workflow import RetryConfig

from esteira.persistencia import Banco

logger = logging.getLogger(__name__)

TIMEOUT_S = 10.0
STATUS_TRANSITORIOS = {408, 429}

Classificador = Callable[[httpx.Response], str | None]


class SistemaIndisponivel(Exception):
    """Falha passageira (5xx, 408, 429, timeout, conexão ou corpo inesperado): o nó repete."""


class ErroDeSistema(Exception):
    """Resposta inesperada que repetir não resolve (ex.: 422)."""


RETRY_SISTEMAS = RetryConfig(
    max_attempts=8,
    initial_delay=0.5,
    backoff_factor=2.0,
    max_delay=5.0,
    jitter=0.0,
    exceptions=[SistemaIndisponivel],
)


def _segmento(texto: str) -> str:
    return quote(texto, safe="@")


def _por_status(tabela: dict[int, str]) -> Classificador:
    return lambda resposta: tabela.get(resposta.status_code)


def _lista(corpo: Any, chave: str) -> list:
    valor = corpo[chave]
    if not isinstance(valor, list):
        raise TypeError(f"o campo {chave!r} não é uma lista")
    return valor


def _put_github(resposta: httpx.Response) -> str | None:
    if resposta.status_code != 200:
        return None
    return "ja_existia" if resposta.json().get("ja_era_membro") else "criado"


LEITURA = _por_status({200: "lido"})


class ClienteSistemas:
    def __init__(self, base_url: str, banco: Banco, http: httpx.AsyncClient | None = None):
        self._base_url = base_url.rstrip("/")
        self._banco = banco
        self._http = http or httpx.AsyncClient(timeout=TIMEOUT_S)
        self._http_proprio = http is None

    async def fechar(self) -> None:
        if self._http_proprio:
            await self._http.aclose()

    # Chamada HTTP com trilha e log

    async def _chamar(
        self,
        pedido_id: str,
        sistema: str,
        metodo: str,
        caminho: str,
        classificar: Classificador,
        ler_corpo: Callable[[Any], Any] | None = None,
        **kwargs: Any,
    ) -> tuple[str, Any]:
        """Faz uma chamada e grava na trilha. Levanta erro se a resposta não é a esperada.

        Devolve o resultado da classificação e, com `ler_corpo`, o que ele extrai
        do JSON da resposta.
        """
        detalhe: dict[str, Any] = {"sistema": sistema, "metodo": metodo, "caminho": caminho}
        try:
            resposta = await self._http.request(metodo, self._base_url + caminho, **kwargs)
        except (httpx.TransportError, httpx.DecodingError) as erro:
            mensagem = type(erro).__name__ + (f": {erro}" if str(erro) else "")
            await self._falhou(pedido_id, detalhe, mensagem)
            raise SistemaIndisponivel(f"{sistema}: {mensagem}") from erro

        detalhe["status"] = resposta.status_code
        try:
            resultado = classificar(resposta)
            dados = ler_corpo(resposta.json()) if resultado and ler_corpo else None
        except (ValueError, KeyError, TypeError, AttributeError) as erro:
            mensagem = f"corpo inesperado: {type(erro).__name__}: {erro}"
            await self._falhou(pedido_id, detalhe, mensagem)
            raise SistemaIndisponivel(f"{sistema}: {metodo} {caminho}: {mensagem}") from erro

        if resultado is None:
            mensagem = f"status {resposta.status_code}"
            await self._falhou(pedido_id, detalhe, mensagem)
            if resposta.status_code >= 500 or resposta.status_code in STATUS_TRANSITORIOS:
                raise SistemaIndisponivel(f"{sistema}: {metodo} {caminho} respondeu {mensagem}")
            raise ErroDeSistema(
                f"{sistema}: {metodo} {caminho} respondeu {mensagem}: {resposta.text}"
            )

        await self._banco.registrar(
            pedido_id, "chamada_sistema", {**detalhe, "resultado": resultado}
        )
        return resultado, dados

    async def _falhou(self, pedido_id: str, detalhe: dict, mensagem: str) -> None:
        await self._banco.registrar(
            pedido_id, "chamada_sistema", {**detalhe, "resultado": "falhou", "erro": mensagem}
        )
        logger.warning(
            "Pedido %s: chamada ao sistema %s falhou: %s %s: %s",
            pedido_id,
            detalhe["sistema"],
            detalhe["metodo"],
            detalhe["caminho"],
            mensagem,
        )

    async def _garantir(
        self,
        pedido_id: str,
        sistema: str,
        recurso: str,
        efeito: str,
        presente: Callable[[], Awaitable[bool]],
        metodo: str,
        caminho: str,
        classificar: Classificador,
        *,
        ler_antes: bool = True,
        **kwargs: Any,
    ) -> str:
        """Leva o recurso ao `efeito` ("criado" ou "removido") e grava no pedido.

        Com `ler_antes`, não escreve se o efeito já está aplicado. Se a escrita
        falha com o sistema indisponível, lê o recurso para saber se o efeito
        ficou aplicado.
        """
        criando = efeito == "criado"

        async def aplicado() -> bool:
            return await presente() == criando

        if ler_antes and await aplicado():
            resultado = "ja_existia" if criando else "nao_encontrado"
        else:
            try:
                resultado, _ = await self._chamar(
                    pedido_id, sistema, metodo, caminho, classificar, **kwargs
                )
            except SistemaIndisponivel:
                if not await aplicado():
                    raise
                resultado = efeito

        if resultado in ("criado", "ja_existia"):
            await self._banco.acrescentar_acesso(pedido_id, "criados", f"{sistema}:{recurso}")
        elif resultado == "removido":
            await self._banco.acrescentar_acesso(pedido_id, "revogados", f"{sistema}:{recurso}")
        return resultado

    # Leituras

    async def _tem_conta(self, pedido_id: str, email: str) -> bool:
        _, contas = await self._chamar(
            pedido_id, "email", "GET", "/email/contas", LEITURA, lambda c: _lista(c, "contas")
        )
        return email in contas

    async def _no_time(self, pedido_id: str, time: str, email: str) -> bool:
        caminho = f"/github/times/{_segmento(time)}/membros"
        _, membros = await self._chamar(
            pedido_id, "github", "GET", caminho, LEITURA, lambda c: _lista(c, "membros")
        )
        return email in membros

    async def _no_canal(self, pedido_id: str, canal: str, email: str) -> bool:
        caminho = f"/chat/canais/{_segmento(canal)}/membros"

        def ler_corpo(corpo: Any) -> bool:
            return any(r["email"] == email for r in _lista(corpo, "registros"))

        _, presente = await self._chamar(pedido_id, "chat", "GET", caminho, LEITURA, ler_corpo)
        return presente

    async def _atribuicoes_nuvem(self, pedido_id: str, email: str) -> list[tuple[str, str]]:
        """Devolve (id, papel) de cada atribuição da pessoa."""
        caminho = f"/nuvem/papeis?{urlencode({'email': email})}"

        def ler_corpo(corpo: Any) -> list[tuple[str, str]]:
            return [
                (str(a["id"]), str(a["papel"]))
                for a in _lista(corpo, "atribuicoes")
                if a["email"] == email
            ]

        _, atribuicoes = await self._chamar(pedido_id, "nuvem", "GET", caminho, LEITURA, ler_corpo)
        return atribuicoes

    async def _tem_papel(self, pedido_id: str, email: str, papel: str) -> bool:
        return any(p == papel for _, p in await self._atribuicoes_nuvem(pedido_id, email))

    async def _tem_atribuicao(self, pedido_id: str, email: str, id_atribuicao: str) -> bool:
        return any(i == id_atribuicao for i, _ in await self._atribuicoes_nuvem(pedido_id, email))

    # Criação

    async def criar_email(self, pedido_id: str, email: str) -> dict:
        resultado = await self._garantir(
            pedido_id, "email", "conta", "criado",
            partial(self._tem_conta, pedido_id, email),
            "POST", "/email/contas", _por_status({201: "criado", 409: "ja_existia"}),
            ler_antes=False, json={"email": email},
        )
        return {"sistema": "email", "resultados": {"conta": resultado}}

    async def criar_github(self, pedido_id: str, email: str, times: list[str]) -> dict:
        resultados: dict[str, str] = {}
        for time in times:
            resultados[time] = await self._garantir(
                pedido_id, "github", time, "criado",
                partial(self._no_time, pedido_id, time, email),
                "PUT", f"/github/times/{_segmento(time)}/membros/{_segmento(email)}", _put_github,
                ler_antes=False,
            )
        return {"sistema": "github", "resultados": resultados}

    async def criar_chat(self, pedido_id: str, email: str, canais: list[str]) -> dict:
        resultados: dict[str, str] = {}
        for canal in canais:
            # A leitura evita o POST para quem já está no canal; a chave cobre
            # a janela entre a leitura e a escrita.
            resultados[canal] = await self._garantir(
                pedido_id, "chat", canal, "criado",
                partial(self._no_canal, pedido_id, canal, email),
                "POST", f"/chat/canais/{_segmento(canal)}/membros",
                _por_status({201: "criado", 200: "ja_existia"}),
                json={"email": email},
                headers={"Idempotency-Key": f"{pedido_id}:{canal}:{email}"},
            )
        return {"sistema": "chat", "resultados": resultados}

    async def criar_nuvem(self, pedido_id: str, email: str, papeis: list[str]) -> dict:
        resultados: dict[str, str] = {}
        for papel in papeis:
            # A nuvem não tem chave de idempotência: só a leitura antes de
            # cada POST impede uma segunda atribuição do mesmo papel.
            resultados[papel] = await self._garantir(
                pedido_id, "nuvem", papel, "criado",
                partial(self._tem_papel, pedido_id, email, papel),
                "POST", "/nuvem/papeis", _por_status({201: "criado"}),
                json={"email": email, "papel": papel},
            )
        return {"sistema": "nuvem", "resultados": resultados}

    # Revogação

    async def revogar_email(self, pedido_id: str, email: str) -> dict:
        resultado = await self._garantir(
            pedido_id, "email", "conta", "removido",
            partial(self._tem_conta, pedido_id, email),
            "DELETE", f"/email/contas/{_segmento(email)}",
            _por_status({204: "removido", 404: "nao_encontrado"}),
        )
        return {"sistema": "email", "resultados": {"conta": resultado}}

    async def revogar_github(self, pedido_id: str, email: str, times_do_plano: list[str]) -> dict:
        resultados: dict[str, str] = {}
        for time in times_do_plano:
            resultados[time] = await self._garantir(
                pedido_id, "github", time, "removido",
                partial(self._no_time, pedido_id, time, email),
                "DELETE", f"/github/times/{_segmento(time)}/membros/{_segmento(email)}",
                _por_status({204: "removido"}),
            )
        return {"sistema": "github", "resultados": resultados}

    async def revogar_chat(self, pedido_id: str, email: str, canais_do_plano: list[str]) -> dict:
        resultados: dict[str, str] = {}
        for canal in canais_do_plano:
            resultados[canal] = await self._garantir(
                pedido_id, "chat", canal, "removido",
                partial(self._no_canal, pedido_id, canal, email),
                "DELETE", f"/chat/canais/{_segmento(canal)}/membros/{_segmento(email)}",
                _por_status({204: "removido"}),
            )
        return {"sistema": "chat", "resultados": resultados}

    async def revogar_nuvem(self, pedido_id: str, email: str) -> dict:
        resultados: dict[str, str] = {}
        for id_atribuicao, papel in await self._atribuicoes_nuvem(pedido_id, email):
            resultado = await self._garantir(
                pedido_id, "nuvem", papel, "removido",
                partial(self._tem_atribuicao, pedido_id, email, id_atribuicao),
                "DELETE", f"/nuvem/papeis/{_segmento(id_atribuicao)}",
                _por_status({204: "removido", 404: "nao_encontrado"}),
                ler_antes=False,
            )
            # Se a pessoa tinha o mesmo papel duas vezes, um "removido" não
            # pode ser apagado por um "nao_encontrado" da outra atribuição.
            if resultados.get(papel) != "removido":
                resultados[papel] = resultado
        return {"sistema": "nuvem", "resultados": resultados}
