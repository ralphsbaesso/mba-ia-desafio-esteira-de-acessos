"""Aplicação de `dados/politica.json` em código: acessos de cada pessoa e e-mail."""

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

CAMINHO_POLITICA = Path(__file__).resolve().parent.parent / "dados" / "politica.json"
DOMINIO_EMAIL = "nimbus.dev"

# Ordem em que os acessos são listados e chave de cada sistema na política.
CHAVES_POR_SISTEMA = {
    "github": "times_github",
    "chat": "canais",
    "nuvem": "papeis_nuvem",
}


class ErroDePolitica(Exception):
    pass


@dataclass(frozen=True)
class Acesso:
    sistema: str
    recurso: str

    def __str__(self) -> str:
        return f"{self.sistema}:{self.recurso}"

    @classmethod
    def de_texto(cls, texto: str) -> "Acesso":
        sistema, separador, recurso = texto.partition(":")
        if not separador or not sistema or not recurso:
            raise ValueError(f"Acesso inválido: {texto!r}. Use '<sistema>:<recurso>'.")
        return cls(sistema, recurso)


CONTA_EMAIL = Acesso("email", "conta")


def carregar_politica(caminho: str | Path = CAMINHO_POLITICA) -> dict[str, Any]:
    return json.loads(Path(caminho).read_text(encoding="utf-8"))


def _sem_repetir(itens: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(itens))


def calcular_acessos(
    politica: dict[str, Any], time: str, nivel: str
) -> tuple[list[Acesso], list[Acesso]]:
    """Soma `todos`, o bloco do time e o bloco do nível e devolve (comuns, sensíveis)."""
    por_time = politica.get("por_time", {})
    por_nivel = politica.get("por_nivel", {})
    if time not in por_time:
        raise ErroDePolitica(f"Time {time!r} não existe na política de acessos.")
    if nivel not in por_nivel:
        raise ErroDePolitica(f"Nível {nivel!r} não existe na política de acessos.")

    blocos = (politica.get("todos", {}), por_time[time], por_nivel[nivel])
    sensiveis_da_politica = politica.get("sensiveis", {})

    acessos = [CONTA_EMAIL] if any(bloco.get("email", False) for bloco in blocos) else []
    sensiveis = []
    for sistema, chave in CHAVES_POR_SISTEMA.items():
        for recurso in _sem_repetir(r for bloco in blocos for r in bloco.get(chave, [])):
            acesso = Acesso(sistema, recurso)
            if recurso in sensiveis_da_politica.get(chave, []):
                sensiveis.append(acesso)
            else:
                acessos.append(acesso)
    return acessos, sensiveis


def planejar_revogacao(politica: dict[str, Any]) -> list[Acesso]:
    """Todos os recursos em que alguém pode ter acesso, independente de time e nível.

    A nuvem fica de fora: lá se revogam todas as atribuições que o sistema
    devolver para o e-mail da pessoa.
    """
    blocos = [
        politica.get("todos", {}),
        *politica.get("por_time", {}).values(),
        *politica.get("por_nivel", {}).values(),
        politica.get("sensiveis", {}),
    ]
    acessos = [CONTA_EMAIL]
    for sistema in ("github", "chat"):
        chave = CHAVES_POR_SISTEMA[sistema]
        recursos = _sem_repetir(r for bloco in blocos for r in bloco.get(chave, []))
        acessos.extend(Acesso(sistema, recurso) for recurso in recursos)
    return acessos


def agrupar_por_sistema(acessos: Iterable[Acesso]) -> dict[str, list[str]]:
    grupos: dict[str, list[str]] = {}
    for acesso in acessos:
        grupos.setdefault(acesso.sistema, []).append(acesso.recurso)
    return grupos


def montar_email(nome_completo: str) -> str:
    """Primeiro nome e último sobrenome, sem acentos, em minúsculas e só com letras."""
    sem_acentos = "".join(
        letra
        for letra in unicodedata.normalize("NFKD", nome_completo)
        if not unicodedata.combining(letra)
    )
    # O nome vem de texto livre e o e-mail vai em caminhos de URL: só letras
    # de a a z entram no endereço.
    palavras = [re.sub(r"[^a-z]", "", palavra) for palavra in sem_acentos.lower().split()]
    palavras = [palavra for palavra in palavras if palavra]
    if len(palavras) < 2:
        raise ValueError(f"Nome incompleto para montar o e-mail: {nome_completo!r}.")
    return f"{palavras[0]}.{palavras[-1]}@{DOMINIO_EMAIL}"
