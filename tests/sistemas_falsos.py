"""Dublê HTTP dos quatro sistemas da Nimbus, escrito a partir do enunciado.

Não importa `nimbus/`: reproduz só o comportamento documentado de cada rota,
as falhas `indisponivel` e `grava_e_falha` e o efeito de cada escrita.
"""

import asyncio
import json
import time
from urllib.parse import unquote

import httpx


class SistemasFalsos:
    def __init__(self, espera_escrita: float = 0.0) -> None:
        self.espera_escrita = espera_escrita
        self.intervalos: list[tuple[str, float, float]] = []
        self.contas: set[str] = set()
        self.times: dict[str, set[str]] = {}
        self.canais: dict[str, list[dict]] = {}
        self.chaves_chat: dict[tuple[str, str], dict] = {}
        self.papeis: list[dict] = []
        self.efeitos: list[str] = []
        self.escritas: list[tuple[str, str, str]] = []
        self._falhas: dict[str, list] = {}
        self._seq = 0

    # Preparação e inspeção

    def falhar(self, sistema: str, modo: str, vezes: int) -> None:
        self._falhas[sistema] = [modo, vezes]

    def conceder_direto(self, email: str, plano: list[tuple[str, str]]) -> None:
        for sistema, recurso in plano:
            if sistema == "email":
                self.contas.add(email)
            elif sistema == "github":
                self.times.setdefault(recurso, set()).add(email)
            elif sistema == "chat":
                self._novo_registro(recurso, email)
            else:
                self._nova_atribuicao(email, recurso)

    def acessos_de(self, email: str) -> set[tuple[str, str]]:
        acessos = {("email", email)} if email in self.contas else set()
        acessos |= {("github", t) for t, membros in self.times.items() if email in membros}
        acessos |= {("chat", c) for c, regs in self.canais.items() if any(r["email"] == email for r in regs)}
        acessos |= {("nuvem", a["papel"]) for a in self.papeis if a["email"] == email}
        return acessos

    def registros_chat(self, canal: str, email: str) -> int:
        return sum(1 for r in self.canais.get(canal, []) if r["email"] == email)

    def atribuicoes(self, email: str, papel: str) -> int:
        return sum(1 for a in self.papeis if a["email"] == email and a["papel"] == papel)

    def transporte(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._atender_com_espera)

    async def _atender_com_espera(self, request: httpx.Request) -> httpx.Response:
        """Como os sistemas reais, cada escrita demora; o intervalo fica registrado por sistema."""
        if request.method == "GET":
            return self._atender(request)
        inicio = time.monotonic()
        await asyncio.sleep(self.espera_escrita)
        resposta = self._atender(request)
        self.intervalos.append((request.url.path.strip("/").split("/")[0], inicio, time.monotonic()))
        return resposta

    # Internos

    def _novo_registro(self, canal: str, email: str) -> dict:
        self._seq += 1
        registro = {"id": f"chat-{self._seq}", "canal": canal, "email": email}
        self.canais.setdefault(canal, []).append(registro)
        return registro

    def _nova_atribuicao(self, email: str, papel: str) -> dict:
        self._seq += 1
        atribuicao = {"id": f"atr-{self._seq}", "email": email, "papel": papel}
        self.papeis.append(atribuicao)
        return atribuicao

    def _consumir_falha(self, sistema: str) -> str:
        falha = self._falhas.get(sistema)
        if not falha:
            return "nenhum"
        falha[1] -= 1
        if falha[1] <= 0:
            del self._falhas[sistema]
        return falha[0]

    def _atender(self, request: httpx.Request) -> httpx.Response:
        partes = [unquote(p) for p in request.url.path.strip("/").split("/")]
        sistema = partes[0]
        if request.method == "GET":
            return self._ler(sistema, partes, request)
        modo = self._consumir_falha(sistema)
        if modo == "indisponivel":
            self.efeitos.append("nenhum")
            return httpx.Response(503, json={"erro": "sistema indisponível"})
        status, efeito, corpo = self._escrever(sistema, partes, request)
        self.efeitos.append(efeito)
        self.escritas.append((sistema, request.method, request.url.path))
        if modo == "grava_e_falha":
            return httpx.Response(504, json={"erro": "tempo esgotado"})
        return httpx.Response(status, json=corpo) if status != 204 else httpx.Response(204)

    def _ler(self, sistema: str, partes: list[str], request: httpx.Request) -> httpx.Response:
        if sistema == "github":
            return httpx.Response(200, json={"time": partes[2], "membros": sorted(self.times.get(partes[2], set()))})
        if sistema == "chat":
            return httpx.Response(200, json={"canal": partes[2], "registros": list(self.canais.get(partes[2], []))})
        if sistema == "nuvem":
            email = request.url.params.get("email")
            return httpx.Response(200, json={"atribuicoes": [a for a in self.papeis if a["email"] == email]})
        return httpx.Response(200, json={"contas": sorted(self.contas)})

    def _escrever(self, sistema: str, partes: list[str], request: httpx.Request) -> tuple[int, str, dict | None]:
        corpo = json.loads(request.content) if request.content else {}
        escrever = getattr(self, f"_{sistema}_{request.method.lower()}")
        return escrever(partes, corpo, request)

    def _email_post(self, partes: list[str], corpo: dict, request: httpx.Request) -> tuple[int, str, dict | None]:
        if corpo["email"] in self.contas:
            return 409, "ja_existia", {"erro": "conta já existe"}
        self.contas.add(corpo["email"])
        return 201, "criado", {"email": corpo["email"]}

    def _email_delete(self, partes: list[str], corpo: dict, request: httpx.Request) -> tuple[int, str, dict | None]:
        if partes[2] not in self.contas:
            return 404, "nao_encontrado", {"erro": "conta não encontrada"}
        self.contas.discard(partes[2])
        return 204, "removido", None

    def _github_put(self, partes: list[str], corpo: dict, request: httpx.Request) -> tuple[int, str, dict | None]:
        membros = self.times.setdefault(partes[2], set())
        ja = partes[4] in membros
        membros.add(partes[4])
        return 200, "ja_existia" if ja else "criado", {"ja_era_membro": ja}

    def _github_delete(self, partes: list[str], corpo: dict, request: httpx.Request) -> tuple[int, str, dict | None]:
        membros = self.times.setdefault(partes[2], set())
        efeito = "removido" if partes[4] in membros else "nao_encontrado"
        membros.discard(partes[4])
        return 204, efeito, None

    def _chat_post(self, partes: list[str], corpo: dict, request: httpx.Request) -> tuple[int, str, dict | None]:
        canal, chave = partes[2], request.headers.get("Idempotency-Key")
        if chave and (canal, chave) in self.chaves_chat:
            return 200, "ja_existia", self.chaves_chat[(canal, chave)]
        ja = self.registros_chat(canal, corpo["email"]) > 0
        registro = self._novo_registro(canal, corpo["email"])
        if chave:
            self.chaves_chat[(canal, chave)] = registro
        return 201, "duplicado" if ja else "criado", registro

    def _chat_delete(self, partes: list[str], corpo: dict, request: httpx.Request) -> tuple[int, str, dict | None]:
        canal, email = partes[2], partes[4]
        antes = len(self.canais.get(canal, []))
        self.canais[canal] = [r for r in self.canais.get(canal, []) if r["email"] != email]
        self.chaves_chat = {k: v for k, v in self.chaves_chat.items() if not (k[0] == canal and v["email"] == email)}
        return 204, "removido" if len(self.canais[canal]) < antes else "nao_encontrado", None

    def _nuvem_post(self, partes: list[str], corpo: dict, request: httpx.Request) -> tuple[int, str, dict | None]:
        ja = self.atribuicoes(corpo["email"], corpo["papel"]) > 0
        return 201, "duplicado" if ja else "criado", self._nova_atribuicao(corpo["email"], corpo["papel"])

    def _nuvem_delete(self, partes: list[str], corpo: dict, request: httpx.Request) -> tuple[int, str, dict | None]:
        for atribuicao in self.papeis:
            if atribuicao["id"] == partes[2]:
                self.papeis.remove(atribuicao)
                return 204, "removido", None
        return 404, "nao_encontrado", {"erro": "atribuição não encontrada"}
