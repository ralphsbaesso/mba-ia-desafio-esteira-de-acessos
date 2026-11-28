"""Plugin do ADK que grava na trilha as execuções e os nós do workflow.

Os itens de negócio (pedido estruturado, chamadas aos sistemas, perguntas e
decisões) são gravados pelos próprios nós e clientes com `Banco.registrar`.
O `pedido_id` é sempre o id da sessão do ADK.
"""

import logging
from typing import Any

from google.adk.agents.invocation_context import InvocationContext
from google.adk.events.event import Event
from google.adk.plugins.base_plugin import BasePlugin

from esteira.persistencia import Banco

logger = logging.getLogger(__name__)


class PluginDaTrilha(BasePlugin):
    def __init__(self, banco: Banco, name: str = "trilha"):
        super().__init__(name=name)
        self._banco = banco
        # Falhas por caminho do nó na execução corrente, para numerar as
        # tentativas. O ADK também não guarda essa contagem entre retomadas.
        self._falhas: dict[str, int] = {}

    async def _gravar(self, pedido_id: str, etapa: str, detalhe: dict[str, Any]) -> None:
        # Uma exceção no plugin aborta a execução do ADK. Os itens gravados
        # aqui só descrevem o andamento, então a falha vai para o log e o
        # pedido segue. Os itens de negócio são gravados pelos nós, sem isso.
        try:
            await self._banco.registrar(pedido_id, etapa, detalhe)
        except Exception:
            logger.exception("Falha ao gravar %s na trilha do pedido %s", etapa, pedido_id)

    async def before_run_callback(
        self, *, invocation_context: InvocationContext
    ) -> None:
        # O avaliador abre um pedido por vez: a contagem é da execução corrente.
        self._falhas.clear()
        await self._gravar(
            invocation_context.session.id,
            "execucao_iniciada",
            {"invocacao_id": invocation_context.invocation_id},
        )

    async def after_run_callback(
        self, *, invocation_context: InvocationContext
    ) -> None:
        await self._gravar(
            invocation_context.session.id,
            "execucao_encerrada",
            {"invocacao_id": invocation_context.invocation_id},
        )

    async def on_event_callback(
        self, *, invocation_context: InvocationContext, event: Event
    ) -> None:
        # Eventos parciais do modelo e eventos de estado do workflow não são
        # de nó: só interessam saída e erro de um nó com caminho conhecido.
        if event.partial or not event.node_info.path or not event.node_name:
            return None

        caminho = event.node_info.path
        if event.error_code:
            self._falhas[caminho] = self._falhas.get(caminho, 0) + 1
            await self._gravar(
                invocation_context.session.id,
                "no_falhou",
                {
                    "no": event.node_name,
                    "caminho": caminho,
                    "tentativa": self._falhas[caminho],
                    "erro": event.error_code,
                    "mensagem": event.error_message,
                },
            )
        elif event.output is not None:
            await self._gravar(
                invocation_context.session.id,
                "no_concluido",
                {
                    "no": event.node_name,
                    "caminho": caminho,
                    "tentativa": self._falhas.get(caminho, 0) + 1,
                },
            )
        return None
