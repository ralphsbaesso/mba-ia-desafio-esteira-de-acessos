"""Banco da esteira: pedidos e trilha de auditoria em SQLite.

É a fonte das respostas da API e sobrevive ao reinício. Uma conexão única,
em modo autocommit: cada escrita é gravada no momento em que acontece.
"""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import aiosqlite

Situacao = Literal["aguardando_resposta", "concluido", "falhou"]
TipoDeAcesso = Literal["criados", "revogados"]

ESPERA_BANCO_OCUPADO_MS = 5000

TABELAS = """
CREATE TABLE IF NOT EXISTS pedidos (
    pedido_id TEXT PRIMARY KEY,
    situacao TEXT NOT NULL,
    pendencia TEXT,
    pedido TEXT,
    acessos TEXT NOT NULL,
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trilha (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pedido_id TEXT NOT NULL,
    horario TEXT NOT NULL,
    etapa TEXT NOT NULL,
    detalhe TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS trilha_por_pedido ON trilha (pedido_id, id);
"""


def agora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _para_json(valor: Any) -> str | None:
    if valor is None:
        return None
    return json.dumps(valor, ensure_ascii=False, default=str)


def _de_json(texto: str | None) -> Any:
    return None if texto is None else json.loads(texto)


class Banco:
    def __init__(self, conexao: aiosqlite.Connection):
        self._conexao = conexao
        # Protege as operações de ler, alterar e gravar: sem ela, dois ramos
        # paralelos leem a mesma lista de acessos e um sobrescreve o outro.
        self._trava = asyncio.Lock()

    @classmethod
    async def abrir(cls, caminho: str | Path) -> "Banco":
        caminho = Path(caminho)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        conexao = await aiosqlite.connect(caminho, isolation_level=None)
        await conexao.execute(f"PRAGMA busy_timeout={ESPERA_BANCO_OCUPADO_MS}")
        await conexao.execute("PRAGMA journal_mode=WAL")
        await conexao.executescript(TABELAS)
        return cls(conexao)

    async def fechar(self) -> None:
        await self._conexao.close()

    async def criar_pedido(self, pedido_id: str) -> dict:
        horario = agora_iso()
        await self._conexao.execute(
            "INSERT INTO pedidos"
            " (pedido_id, situacao, pendencia, pedido, acessos, criado_em, atualizado_em)"
            " VALUES (?, ?, NULL, NULL, ?, ?, ?)",
            (
                pedido_id,
                "aguardando_resposta",
                _para_json({"criados": [], "revogados": []}),
                horario,
                horario,
            ),
        )
        return await self.ler_pedido(pedido_id)

    async def ler_pedido(self, pedido_id: str) -> dict | None:
        """Devolve o pedido no formato do objeto de resposta da API."""
        async with self._conexao.execute(
            "SELECT situacao, pendencia, pedido, acessos FROM pedidos WHERE pedido_id = ?",
            (pedido_id,),
        ) as cursor:
            linha = await cursor.fetchone()
        if linha is None:
            return None
        situacao, pendencia, pedido, acessos = linha
        return {
            "pedido_id": pedido_id,
            "situacao": situacao,
            "pendencia": _de_json(pendencia),
            "pedido": _de_json(pedido),
            "acessos": _de_json(acessos),
        }

    async def atualizar_situacao(
        self, pedido_id: str, situacao: Situacao, pendencia: dict | None
    ) -> None:
        await self._conexao.execute(
            "UPDATE pedidos SET situacao = ?, pendencia = ?, atualizado_em = ?"
            " WHERE pedido_id = ?",
            (situacao, _para_json(pendencia), agora_iso(), pedido_id),
        )

    async def gravar_pedido_estruturado(self, pedido_id: str, pedido: dict) -> None:
        await self._conexao.execute(
            "UPDATE pedidos SET pedido = ?, atualizado_em = ? WHERE pedido_id = ?",
            (_para_json(pedido), agora_iso(), pedido_id),
        )

    async def acrescentar_acesso(
        self, pedido_id: str, tipo: TipoDeAcesso, acesso: str
    ) -> None:
        """Acrescenta o acesso à lista, sem repetir um item que já está lá."""
        async with self._trava:
            async with self._conexao.execute(
                "SELECT acessos FROM pedidos WHERE pedido_id = ?", (pedido_id,)
            ) as cursor:
                linha = await cursor.fetchone()
            if linha is None:
                raise KeyError(f"pedido {pedido_id} não existe")
            acessos = json.loads(linha[0])
            if acesso in acessos[tipo]:
                return
            acessos[tipo].append(acesso)
            await self._conexao.execute(
                "UPDATE pedidos SET acessos = ?, atualizado_em = ? WHERE pedido_id = ?",
                (_para_json(acessos), agora_iso(), pedido_id),
            )

    async def fechar_pendencia(self, pedido_id: str, pendencia_id: str) -> dict | None:
        """Fecha a pendência aberta com esse id.

        Devolve a pendência fechada só se esta chamada a fechou; se ela não
        existe, já foi fechada ou o pedido não existe, devolve None.
        """
        async with self._trava:
            async with self._conexao.execute(
                "SELECT pendencia FROM pedidos WHERE pedido_id = ?", (pedido_id,)
            ) as cursor:
                linha = await cursor.fetchone()
            pendencia = _de_json(linha[0]) if linha else None
            if pendencia is None or pendencia.get("id") != pendencia_id:
                return None
            cursor = await self._conexao.execute(
                "UPDATE pedidos SET pendencia = NULL, atualizado_em = ?"
                " WHERE pedido_id = ? AND json_extract(pendencia, '$.id') = ?",
                (agora_iso(), pedido_id, pendencia_id),
            )
            return pendencia if cursor.rowcount == 1 else None

    async def registrar(self, pedido_id: str, etapa: str, detalhe: Any = None) -> None:
        """Grava um item na trilha. O detalhe não pode conter segredo."""
        await self._conexao.execute(
            "INSERT INTO trilha (pedido_id, horario, etapa, detalhe) VALUES (?, ?, ?, ?)",
            (pedido_id, agora_iso(), etapa, _para_json({} if detalhe is None else detalhe)),
        )

    async def listar_trilha(self, pedido_id: str) -> list[dict]:
        async with self._conexao.execute(
            "SELECT horario, etapa, detalhe FROM trilha WHERE pedido_id = ? ORDER BY id",
            (pedido_id,),
        ) as cursor:
            linhas = await cursor.fetchall()
        return [
            {"horario": horario, "etapa": etapa, "detalhe": json.loads(detalhe)}
            for horario, etapa, detalhe in linhas
        ]
