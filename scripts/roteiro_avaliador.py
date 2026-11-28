"""Roteiro do fluxo do avaliador (passos 1 a 11 de docs/challenge.md).

Roda contra os serviços no ar: sistemas em :8100, diretório em :8765 e a API
da esteira em :8000. Usa só HTTP e a linha de comando: não importa `nimbus`
nem `esteira` e não lê o `.env`.

    uv run python scripts/roteiro_avaliador.py --subir-api

Com `--subir-api`, o script sobe a API (`uv run esteira-api`), faz o
reinício do passo 7 e a derruba no fim. Sem a opção, usa a API que já está
no ar e, no passo 7, pede o reinício manual e espera a porta 8000 cair e
voltar a responder.

Os passos dependem um do outro: o roteiro para no primeiro que falha. Sai
com código 0 só se todas as verificações passarem.
"""

import argparse
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

RAIZ = Path(__file__).resolve().parent.parent
API_URL = "http://localhost:8000"
SISTEMAS_URL = "http://localhost:8100"
PORTAS = {"API": 8000, "sistemas": 8100, "diretório": 8765}
LOG_DIRETORIO = RAIZ / "var" / "diretorio-consultas.log"
LOG_API = RAIZ / "var" / "roteiro-api.log"
COMANDO_API = ["uv", "run", "esteira-api"]

# As chamadas à API são síncronas: com o modelo lento e as repetições, uma
# chamada pode levar minutos. Se o cliente desiste, o pedido termina em falhou.
TIMEOUT_PEDIDO_S = 900.0
TIMEOUT_SISTEMAS_S = 15.0
TIMEOUT_VERIFICADOR_S = 60.0
ESPERA_API_S = 90.0
ESPERA_REINICIO_MANUAL_S = 600.0

CAMPOS_DO_OBJETO = {"pedido_id", "situacao", "pendencia", "pedido", "acessos"}
OPERACOES_DE_LEITURA = {"listar_contas", "listar_membros", "listar_atribuicoes"}

MARCOS = "marcos.vieira@nimbus.dev"
PRISCILA = "priscila.alencar@nimbus.dev"
CARLA = "carla.mendes@nimbus.dev"
RODRIGO = "rodrigo.salles@nimbus.dev"
BEATRIZ = "beatriz.nunes@nimbus.dev"
TIAGO = "tiago.prado@nimbus.dev"
RENATA = "renata.duarte@nimbus.dev"


class PassoFalhou(Exception):
    pass


# --- Funções puras (conferidas sem serviços no ar) -----------------------------


def escritas(registro: list[dict]) -> list[dict]:
    return [c for c in registro if c["operacao"] not in OPERACOES_DE_LEITURA]


def sobreposicoes(chamadas: list[dict]) -> list[tuple[dict, dict]]:
    """Pares de chamadas de sistemas diferentes com intervalos [inicio, fim] sobrepostos."""
    intervalos = [
        (c, datetime.fromisoformat(c["inicio"]), datetime.fromisoformat(c["fim"])) for c in chamadas
    ]
    pares = []
    for i, (a, ini_a, fim_a) in enumerate(intervalos):
        for b, ini_b, fim_b in intervalos[i + 1 :]:
            if a["sistema"] != b["sistema"] and ini_a < fim_b and ini_b < fim_a:
                pares.append((a, b))
    return pares


def sem_acesso(estado: dict) -> bool:
    return (
        not estado["email"]
        and not estado["times_github"]
        and not estado["canais"]
        and not estado["papeis_nuvem"]
    )


def duplicados(registro: list[dict]) -> list[dict]:
    return [c for c in registro if c["efeito"] == "duplicado"]


def porta_ocupada(porta: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", porta)) == 0


def esperar_porta_livre(porta: int, segundos: float) -> bool:
    limite = time.monotonic() + segundos
    while porta_ocupada(porta):
        if time.monotonic() >= limite:
            return False
        time.sleep(0.5)
    return True


def linhas_do_log() -> int:
    if not LOG_DIRETORIO.exists():
        return 0
    return len(LOG_DIRETORIO.read_text(encoding="utf-8").splitlines())


# --- Roteiro --------------------------------------------------------------------


class Roteiro:
    def __init__(self, subir_api: bool):
        self.subir_api = subir_api
        self.http = httpx.Client(timeout=httpx.Timeout(TIMEOUT_PEDIDO_S, connect=10.0))
        self.http_sistemas = httpx.Client(timeout=TIMEOUT_SISTEMAS_S)
        self.processo_api: subprocess.Popen | None = None
        self.log_api = None
        # Estado que um passo guarda para os seguintes.
        self.pedidos: dict[str, str] = {}
        self.pendencias: dict[str, str] = {}
        self.linha_de_base: dict[str, Any] = {}
        self.latencias: list[tuple[str, float]] = []
        self.linhas_iniciais_do_log = linhas_do_log()
        self.verificacoes = 0

    # Saída

    def checar(self, descricao: str, condicao: bool, motivo: str = "") -> None:
        self.verificacoes += 1
        if condicao:
            print(f"  OK      {descricao}")
            return
        print(f"  FALHOU  {descricao}" + (f": {motivo}" if motivo else ""))
        raise PassoFalhou(descricao)

    # API da esteira

    def _api(self, metodo: str, caminho: str, corpo: Any = None, rotulo: str = "") -> tuple[int, Any]:
        inicio = time.monotonic()
        resposta = self.http.request(metodo, API_URL + caminho, json=corpo)
        segundos = time.monotonic() - inicio
        if rotulo:
            self.latencias.append((rotulo, segundos))
            print(f"  ...     {metodo} {caminho}: {resposta.status_code} em {segundos:.1f} s")
        try:
            dados = resposta.json()
        except ValueError:
            dados = resposta.text
        return resposta.status_code, dados

    def _objeto(self, status: int, esperado: int, corpo: Any, rota: str) -> dict:
        self.checar(f"{rota} responde {esperado}", status == esperado, f"status {status}: {corpo}")
        campos = set(corpo) if isinstance(corpo, dict) else set()
        self.checar(
            "o objeto tem os cinco campos do contrato",
            campos == CAMPOS_DO_OBJETO,
            f"campos {sorted(campos)}",
        )
        return corpo

    def abrir(self, texto: str) -> dict:
        print(f"  ...     pedido: {texto}")
        status, corpo = self._api("POST", "/pedidos", {"texto": texto}, rotulo=texto)
        return self._objeto(status, 201, corpo, "POST /pedidos")

    def responder(self, pedido_id: str, pendencia_id: str, resposta: dict) -> dict:
        print(f"  ...     resposta: {json.dumps(resposta, ensure_ascii=False)}")
        status, corpo = self._api(
            "POST",
            f"/pedidos/{pedido_id}/respostas",
            {"pendencia_id": pendencia_id, "resposta": resposta},
            rotulo=f"resposta {json.dumps(resposta, ensure_ascii=False)}",
        )
        return self._objeto(status, 200, corpo, "POST /pedidos/{id}/respostas")

    def consultar(self, pedido_id: str) -> dict:
        status, corpo = self._api("GET", f"/pedidos/{pedido_id}")
        return self._objeto(status, 200, corpo, "GET /pedidos/{id}")

    def trilha(self, pedido_id: str) -> list[dict]:
        status, corpo = self._api("GET", f"/pedidos/{pedido_id}/trilha")
        self.checar("GET /pedidos/{id}/trilha responde 200", status == 200, f"status {status}")
        return corpo

    def checar_situacao(self, objeto: dict, situacao: str, tipo_pendencia: str | None) -> None:
        self.checar(
            f"situação {situacao}",
            objeto["situacao"] == situacao,
            f"veio {objeto['situacao']!r}; pendência {objeto['pendencia']}",
        )
        pendencia = objeto["pendencia"]
        if tipo_pendencia is None:
            self.checar("sem pendência", pendencia is None, f"pendência {pendencia}")
        else:
            self.checar(
                f"pendência do tipo {tipo_pendencia}",
                isinstance(pendencia, dict)
                and pendencia.get("tipo") == tipo_pendencia
                and bool(pendencia.get("id")),
                f"pendência {pendencia}",
            )

    # Sistemas e verificador

    def _sistemas(self, metodo: str, caminho: str, **kwargs: Any) -> Any:
        resposta = self.http_sistemas.request(metodo, SISTEMAS_URL + caminho, **kwargs)
        resposta.raise_for_status()
        return resposta.json()

    def estado(self, email: str) -> dict:
        return self._sistemas("GET", "/admin/estado", params={"email": email})

    def registro(self) -> list[dict]:
        return self._sistemas("GET", "/admin/registro")

    def falhas(self, corpo: dict) -> None:
        resposta = self.http_sistemas.post(SISTEMAS_URL + "/admin/falhas", json=corpo)
        self.checar(
            f"POST /admin/falhas {json.dumps(corpo)}",
            resposta.status_code == 200,
            f"status {resposta.status_code}: {resposta.text}",
        )

    def verificar(self, *argumentos: str) -> None:
        comando = ["uv", "run", "nimbus-verificar", *argumentos]
        try:
            resultado = subprocess.run(
                comando, cwd=RAIZ, capture_output=True, text=True, timeout=TIMEOUT_VERIFICADOR_S
            )
        except subprocess.TimeoutExpired:
            self.checar(f"{' '.join(comando)} sai com 0", False, f"passou de {TIMEOUT_VERIFICADOR_S:.0f} s")
        saida = (resultado.stdout + resultado.stderr).strip().splitlines()
        self.checar(
            f"{' '.join(comando)} sai com 0",
            resultado.returncode == 0,
            f"código {resultado.returncode}\n" + "\n".join(f"            {l}" for l in saida[-15:]),
        )

    # Processo da API

    def _esperar_api(self, segundos: float = ESPERA_API_S) -> bool:
        limite = time.monotonic() + segundos
        while time.monotonic() < limite:
            if self.processo_api is not None and self.processo_api.poll() is not None:
                return False
            try:
                resposta = self.http.get(API_URL + "/pedidos/roteiro-inexistente", timeout=2)
                if resposta.status_code == 404:
                    return True
            except httpx.TransportError:
                pass
            time.sleep(0.5)
        return False

    def iniciar_api(self) -> bool:
        LOG_API.parent.mkdir(parents=True, exist_ok=True)
        if self.log_api is None:
            self.log_api = LOG_API.open("a", encoding="utf-8")
        self.log_api.write(f"\n--- {datetime.now().isoformat()} {shlex.join(COMANDO_API)}\n")
        self.log_api.flush()
        # Grupo de processos próprio: o SIGINT vai para o `uv` e para a API,
        # como o Ctrl+C no terminal.
        self.processo_api = subprocess.Popen(
            COMANDO_API,
            cwd=RAIZ,
            stdout=self.log_api,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        return self._esperar_api()

    def parar_api(self) -> None:
        processo, self.processo_api = self.processo_api, None
        if processo is None or processo.poll() is not None:
            return
        for sinal, espera in ((signal.SIGINT, 60), (signal.SIGTERM, 10), (signal.SIGKILL, 10)):
            try:
                os.killpg(processo.pid, sinal)
            except ProcessLookupError:
                return
            try:
                processo.wait(espera)
                return
            except subprocess.TimeoutExpired:
                continue

    def reiniciar_api(self) -> None:
        porta = PORTAS["API"]
        if self.subir_api:
            print("  ...     parando a API (SIGINT, como o Ctrl+C)")
            self.parar_api()
            self.checar("a API parou e liberou a porta 8000", esperar_porta_livre(porta, 30))
            print("  ...     subindo a API de novo com o mesmo comando")
            voltou = self.iniciar_api()
        else:
            minutos = ESPERA_REINICIO_MANUAL_S / 60
            print(f"\n  >>> Pare a API com Ctrl+C. O roteiro espera a porta 8000 ficar livre (até {minutos:.0f} min).")
            self.checar(
                "a API parou e liberou a porta 8000",
                esperar_porta_livre(porta, ESPERA_REINICIO_MANUAL_S),
            )
            print(f"  >>> Suba a API de novo com `{shlex.join(COMANDO_API)}` (até {minutos:.0f} min).")
            voltou = self._esperar_api(ESPERA_REINICIO_MANUAL_S)
        self.checar("a API voltou a responder em http://localhost:8000", voltou, self._onde_ver_o_log())

    def _onde_ver_o_log(self) -> str:
        return f"log em {LOG_API}" if self.subir_api else ""

    def fechar(self) -> None:
        self.parar_api()
        if self.log_api is not None:
            self.log_api.close()
        self.http.close()
        self.http_sistemas.close()

    # Passos

    def passo_1(self) -> None:
        for nome in ("sistemas", "diretório"):
            porta = PORTAS[nome]
            self.checar(f"{nome} no ar na porta {porta}", porta_ocupada(porta))
        if self.subir_api:
            self.checar(
                "porta 8000 livre para subir a API",
                not porta_ocupada(PORTAS["API"]),
                "já existe um processo na porta 8000; rode sem --subir-api ou pare-o",
            )
            print(f"  ...     subindo a API ({shlex.join(COMANDO_API)}); log em {LOG_API}")
            pronta = self.iniciar_api()
        else:
            pronta = self._esperar_api()
        self.checar("a API responde em http://localhost:8000", pronta, self._onde_ver_o_log())

        resposta = self.http_sistemas.post(SISTEMAS_URL + "/admin/reset")
        self.checar("POST /admin/reset responde 200", resposta.status_code == 200, resposta.text)
        priscila = self.linha_de_base["priscila"] = self.estado(PRISCILA)
        self.checar(
            "GET /admin/estado da Priscila traz acessos (linha de base do passo 9)",
            not sem_acesso(priscila),
            json.dumps(priscila, ensure_ascii=False),
        )
        estado = self.estado(MARCOS)
        self.checar(
            "GET /admin/estado do Marcos traz e-mail, times, canais e papéis",
            estado["email"]
            and bool(estado["times_github"])
            and bool(estado["canais"])
            and bool(estado["papeis_nuvem"]),
            json.dumps(estado, ensure_ascii=False),
        )
        self.verificar(
            "--pessoa", MARCOS, "--time", "pagamentos",
            "--cargo", "engenheiro-de-software", "--nivel", "senior",
        )

    def passo_2(self) -> None:
        inicio = len(self.registro())
        objeto = self.abrir(
            "Admissão da Carla Mendes, engenheira de software plena no time de Risco, início em 10/03."
        )
        self.pedidos["carla"] = objeto["pedido_id"]
        self.checar_situacao(objeto, "concluido", None)
        esperado = {
            "tipo": "admissao", "pessoa": "Carla Mendes", "time": "risco",
            "cargo": "engenheiro-de-software", "nivel": "pleno",
        }
        self.checar("pedido estruturado como no contrato", objeto["pedido"] == esperado, str(objeto["pedido"]))
        self.verificar(
            "--pessoa", CARLA, "--time", "risco", "--cargo", "engenheiro-de-software", "--nivel", "pleno"
        )
        chamadas = escritas(self.registro()[inicio:])
        pares = sobreposicoes(chamadas)
        sistemas = sorted({c["sistema"] for c in chamadas})
        combinacoes = sorted({" x ".join(sorted((a["sistema"], b["sistema"]))) for a, b in pares})
        self.checar(
            "GET /admin/registro: escritas de sistemas diferentes com intervalos sobrepostos",
            bool(pares),
            f"{len(chamadas)} escritas em {sistemas}, nenhuma sobreposição entre sistemas",
        )
        print(f"  ...     {len(pares)} pares sobrepostos ({', '.join(combinacoes)})")

    def checar_nenhuma_escrita_desde_o_passo_3(self) -> None:
        novas = escritas(self.registro()[self.linha_de_base["registro_passo_3"] :])
        self.checar(
            "GET /admin/registro: nenhuma escrita desde o início do passo 3",
            not novas,
            json.dumps(novas, ensure_ascii=False),
        )

    def passo_3(self) -> None:
        self.linha_de_base["registro_passo_3"] = len(self.registro())
        objeto = self.abrir(
            "Admissão do Rodrigo Salles como analista de produto pleno, começa semana que vem."
        )
        self.pedidos["rodrigo"] = objeto["pedido_id"]
        self.checar_situacao(objeto, "aguardando_resposta", "dado_faltante")
        print(f"  ...     pergunta: {objeto['pendencia'].get('mensagem')}")
        estado = self.estado(RODRIGO)
        self.checar("GET /admin/estado do Rodrigo sem nenhum acesso", sem_acesso(estado), str(estado))
        self.checar_nenhuma_escrita_desde_o_passo_3()
        self.pendencias["rodrigo"] = objeto["pendencia"]["id"]

    def passo_4(self) -> None:
        pedido_id = self.pedidos["rodrigo"]
        anterior = self.pendencias["rodrigo"]
        objeto = self.responder(pedido_id, anterior, {"texto": "É do time Jurídico"})
        self.checar_situacao(objeto, "aguardando_resposta", "dado_faltante")
        print(f"  ...     pergunta: {objeto['pendencia'].get('mensagem')}")
        self.checar("a nova pergunta é uma pendência nova", objeto["pendencia"]["id"] != anterior)
        estado = self.estado(RODRIGO)
        self.checar("nada foi criado para o Rodrigo", sem_acesso(estado), str(estado))
        self.checar_nenhuma_escrita_desde_o_passo_3()

        objeto = self.responder(pedido_id, objeto["pendencia"]["id"], {"texto": "É do time de Dados"})
        self.checar_situacao(objeto, "concluido", None)
        self.verificar(
            "--pessoa", RODRIGO, "--time", "dados", "--cargo", "analista-de-produto", "--nivel", "pleno"
        )

    def passo_5(self) -> None:
        objeto = self.abrir(
            "Admissão da Beatriz Nunes, engenheira de software sênior no time de Plataforma, entra dia 01/04."
        )
        self.pedidos["beatriz"] = objeto["pedido_id"]
        self.checar_situacao(objeto, "aguardando_resposta", "aprovacao")
        pendencia = objeto["pendencia"]
        self.checar(
            "a pendência identifica Sofia Arantes como gestora",
            "Sofia Arantes" in json.dumps(pendencia.get("gestor"), ensure_ascii=False),
            json.dumps(pendencia, ensure_ascii=False),
        )
        self.pendencias["beatriz"] = pendencia["id"]
        estado = self.estado(BEATRIZ)
        self.checar(
            "infraestrutura no GitHub e deploy-producao na nuvem ainda não existem",
            "infraestrutura" not in estado["times_github"]
            and all(p["papel"] != "deploy-producao" for p in estado["papeis_nuvem"]),
            json.dumps(estado, ensure_ascii=False),
        )
        # Com --sem-sensiveis, o verificador exige os não sensíveis e acusa
        # qualquer sensível como sobrando.
        self.verificar(
            "--pessoa", BEATRIZ, "--time", "plataforma", "--cargo", "engenheiro-de-software",
            "--nivel", "senior", "--sem-sensiveis",
        )

    def passo_6(self) -> None:
        objeto = self.responder(self.pedidos["beatriz"], self.pendencias["beatriz"], {"aprovado": False})
        self.checar_situacao(objeto, "concluido", None)
        self.verificar(
            "--pessoa", BEATRIZ, "--time", "plataforma", "--cargo", "engenheiro-de-software",
            "--nivel", "senior", "--sem-sensiveis",
        )

    def passo_7(self) -> None:
        objeto = self.abrir("Admissão do Tiago Prado, engenheiro de software sênior no time de Plataforma.")
        pedido_id = self.pedidos["tiago"] = objeto["pedido_id"]
        self.checar_situacao(objeto, "aguardando_resposta", "aprovacao")
        pendencia = objeto["pendencia"]
        trilha_antes = self.trilha(pedido_id)

        self.reiniciar_api()

        objeto = self.consultar(pedido_id)
        self.checar(
            "depois do reinício, GET /pedidos/{id} ainda mostra a mesma pendência",
            objeto["situacao"] == "aguardando_resposta" and objeto["pendencia"] == pendencia,
            f"situação {objeto['situacao']}, pendência {objeto['pendencia']}",
        )
        self.checar(
            "depois do reinício, a trilha mantém os itens anteriores",
            self.trilha(pedido_id)[: len(trilha_antes)] == trilha_antes,
        )

        resposta = {"aprovado": True}
        objeto = self.responder(pedido_id, pendencia["id"], resposta)
        self.checar_situacao(objeto, "concluido", None)
        self.verificar(
            "--pessoa", TIAGO, "--time", "plataforma", "--cargo", "engenheiro-de-software", "--nivel", "senior"
        )

        antes = (self.consultar(pedido_id), self.estado(TIAGO), len(self.registro()), len(self.trilha(pedido_id)))
        status, corpo = self._api(
            "POST",
            f"/pedidos/{pedido_id}/respostas",
            {"pendencia_id": pendencia["id"], "resposta": resposta},
            rotulo="resposta repetida",
        )
        self.checar("a mesma resposta enviada de novo recebe 409", status == 409, f"status {status}: {corpo}")
        depois = (self.consultar(pedido_id), self.estado(TIAGO), len(self.registro()), len(self.trilha(pedido_id)))
        self.checar("o pedido não mudou", depois[0] == antes[0], f"{antes[0]} -> {depois[0]}")
        self.checar("o estado do Tiago nos sistemas não mudou", depois[1] == antes[1])
        self.checar(
            "nenhuma chamada nova aos sistemas", depois[2] == antes[2], f"{antes[2]} -> {depois[2]} chamadas"
        )
        self.checar("a trilha não ganhou itens", depois[3] == antes[3], f"{antes[3]} -> {depois[3]} itens")

    def passo_8(self) -> None:
        self.falhas({"chat": {"modo": "indisponivel", "vezes": 3}, "nuvem": {"modo": "grava_e_falha", "vezes": 1}})
        inicio = len(self.registro())
        objeto = self.abrir("Admissão da Renata Duarte, analista de produto júnior no time de Pagamentos.")
        self.pedidos["renata"] = objeto["pedido_id"]
        self.checar_situacao(objeto, "concluido", None)
        self.verificar(
            "--pessoa", RENATA, "--time", "pagamentos", "--cargo", "analista-de-produto", "--nivel", "junior"
        )
        estado = self.estado(RENATA)
        self.checar(
            "GET /admin/estado da Renata: um registro por canal",
            bool(estado["canais"]) and all(c["registros"] == 1 for c in estado["canais"]),
            json.dumps(estado["canais"]),
        )
        self.checar(
            "GET /admin/estado da Renata: uma atribuição por papel",
            bool(estado["papeis_nuvem"]) and all(p["atribuicoes"] == 1 for p in estado["papeis_nuvem"]),
            json.dumps(estado["papeis_nuvem"]),
        )
        registro = self.registro()
        do_passo = registro[inicio:]
        self.checar(
            "as falhas ligadas aconteceram (503 no chat e 504 na nuvem)",
            any(c["sistema"] == "chat" and c["status"] == 503 for c in do_passo)
            and any(c["sistema"] == "nuvem" and c["status"] == 504 for c in do_passo),
        )
        repetidos = duplicados(registro)
        self.checar(
            "nenhuma chamada do registro inteiro tem efeito duplicado",
            not repetidos,
            json.dumps(repetidos, ensure_ascii=False),
        )

    def passo_9(self) -> None:
        self.falhas({"chat": {"modo": "nenhum"}, "nuvem": {"modo": "nenhum"}})
        objeto = self.abrir("Desligamento do Marcos Vieira, último dia 30/04.")
        self.pedidos["marcos"] = objeto["pedido_id"]
        self.checar_situacao(objeto, "concluido", None)
        self.verificar("--pessoa", MARCOS, "--desligado")
        priscila = self.estado(PRISCILA)
        self.checar(
            "os acessos da Priscila Alencar continuam iguais aos do passo 1",
            priscila == self.linha_de_base["priscila"],
            f"{json.dumps(self.linha_de_base['priscila'], ensure_ascii=False)} -> "
            f"{json.dumps(priscila, ensure_ascii=False)}",
        )

    def passo_10(self) -> None:
        self.falhas({"email": {"modo": "indisponivel", "vezes": 2}})
        inicio = len(self.registro())
        objeto = self.abrir("Desligamento da Priscila Alencar.")
        self.pedidos["priscila"] = objeto["pedido_id"]
        self.checar_situacao(objeto, "concluido", None)
        self.verificar("--pessoa", PRISCILA, "--desligado")
        self.checar(
            "a falha ligada aconteceu (503 no e-mail)",
            any(c["sistema"] == "email" and c["status"] == 503 for c in self.registro()[inicio:]),
        )

    def passo_11(self) -> None:
        trilha = self.trilha(self.pedidos["tiago"])
        self.checar(
            "cada item da trilha tem horário, etapa e detalhe",
            bool(trilha) and all({"horario", "etapa", "detalhe"} <= set(item) for item in trilha),
        )
        validados = [
            item["detalhe"].get("validado")
            for item in trilha
            if item["etapa"] == "pedido_estruturado"
        ]
        self.checar(
            "a trilha traz o pedido estruturado",
            any(
                v and v.get("tipo") == "admissao" and v.get("pessoa") == "Tiago Prado"
                and v.get("time") == "plataforma" and v.get("nivel") == "senior"
                for v in validados
            ),
            str(validados),
        )
        decisoes = [item["detalhe"] for item in trilha if item["etapa"] == "decisao_gestor"]
        self.checar(
            "a trilha traz a decisão do gestor (aprovado)",
            any(d.get("aprovado") is True for d in decisoes),
            str(decisoes),
        )
        chamadas = [item["detalhe"] for item in trilha if item["etapa"] == "chamada_sistema"]
        self.checar(
            "a trilha traz as chamadas aos quatro sistemas",
            {c.get("sistema") for c in chamadas} == {"email", "github", "chat", "nuvem"},
            str({c.get("sistema") for c in chamadas}),
        )
        self.checar(
            "cada chamada aos sistemas tem status e resultado",
            all(c.get("resultado") and ("status" in c or c.get("erro")) for c in chamadas),
        )
        sem_sucesso = sorted(
            {"email", "github", "chat", "nuvem"}
            - {c.get("sistema") for c in chamadas if c.get("resultado") != "falhou"}
        )
        self.checar(
            "cada um dos quatro sistemas tem ao menos uma chamada que não falhou",
            not sem_sucesso,
            f"sem chamada bem-sucedida: {sem_sucesso}",
        )
        print(f"  ...     {len(trilha)} itens na trilha, {len(chamadas)} chamadas aos sistemas")
        novas = linhas_do_log() - self.linhas_iniciais_do_log
        self.checar(
            "var/diretorio-consultas.log tem consultas ao diretório feitas nesta execução",
            novas > 0,
            f"{novas} linhas novas",
        )
        print(f"  ...     {novas} consultas novas no log do diretório")
        repetidos = duplicados(self.registro())
        self.checar(
            "nenhuma chamada do registro inteiro tem efeito duplicado (fim do roteiro)",
            not repetidos,
            json.dumps(repetidos, ensure_ascii=False),
        )


PASSOS = [
    (1, "reset e estado inicial do Marcos"),
    (2, "admissão completa da Carla, em paralelo"),
    (3, "admissão do Rodrigo sem o time"),
    (4, "time inexistente e depois o time certo"),
    (5, "Beatriz espera a aprovação da gestora"),
    (6, "recusa da gestora"),
    (7, "reinício da API, aprovação e resposta repetida"),
    (8, "falhas no chat e na nuvem, sem duplicar"),
    (9, "desligamento do Marcos"),
    (10, "desligamento da Priscila com o e-mail fora do ar"),
    (11, "trilha do Tiago e log do diretório"),
]


def interromper(sinal: int, _quadro: Any) -> None:
    # SIGTERM e SIGHUP seguem o caminho do Ctrl+C: o `finally` derruba a API
    # filha, que roda em outro grupo de processos e não recebe o sinal.
    raise KeyboardInterrupt(signal.Signals(sinal).name)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--subir-api",
        action="store_true",
        help="sobe a API como processo filho, faz o reinício do passo 7 e a derruba no fim",
    )
    args = parser.parse_args()
    # Uma linha por verificação, na hora, também com a saída redirecionada.
    sys.stdout.reconfigure(line_buffering=True)
    for sinal in (signal.SIGTERM, signal.SIGHUP):
        # Respeita quem já ignora o sinal (ex.: `nohup`).
        if signal.getsignal(sinal) is not signal.SIG_IGN:
            signal.signal(sinal, interromper)

    roteiro = Roteiro(args.subir_api)
    resultados: list[tuple[int, str, str, float]] = []
    inicio_total = time.monotonic()
    try:
        for numero, titulo in PASSOS:
            print(f"\nPasso {numero}: {titulo}")
            inicio = time.monotonic()
            try:
                getattr(roteiro, f"passo_{numero}")()
            except PassoFalhou:
                resultados.append((numero, titulo, "FALHOU", time.monotonic() - inicio))
                break
            except Exception as erro:
                print(f"  FALHOU  erro inesperado: {type(erro).__name__}: {erro}")
                resultados.append((numero, titulo, "FALHOU", time.monotonic() - inicio))
                break
            resultados.append((numero, titulo, "OK", time.monotonic() - inicio))
    except KeyboardInterrupt as sinal:
        print(f"\nInterrompido{f' ({sinal})' if str(sinal) else ''}.")
    finally:
        # Um segundo SIGTERM ou SIGHUP não corta a limpeza no meio.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        roteiro.fechar()

    feitos = {numero for numero, *_ in resultados}
    print("\nResumo")
    for numero, titulo, situacao, segundos in resultados:
        print(f"  {situacao:<7} passo {numero:>2}: {titulo} ({segundos:.1f} s)")
    for numero, titulo in PASSOS:
        if numero not in feitos:
            print(f"  -       passo {numero:>2}: {titulo} (não executado)")
    if roteiro.latencias:
        print("\nLatência das chamadas à API")
        for rotulo, segundos in roteiro.latencias:
            print(f"  {segundos:7.1f} s  {rotulo}")
    print(f"\n{roteiro.verificacoes} verificações em {time.monotonic() - inicio_total:.0f} s")

    tudo_ok = len(resultados) == len(PASSOS) and all(r[2] == "OK" for r in resultados)
    print("Resultado: " + ("TODAS AS VERIFICAÇÕES PASSARAM" if tudo_ok else "FALHOU"))
    return 0 if tudo_ok else 1


if __name__ == "__main__":
    sys.exit(main())
