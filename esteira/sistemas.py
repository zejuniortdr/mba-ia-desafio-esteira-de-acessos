"""Garantia 3: clientes dos quatro sistemas, cada operação segura para repetir.

Nenhuma escrita é feita às cegas: o e-mail aceita 409 como sucesso, o GitHub
é idempotente, o chat usa uma chave de idempotência determinística e a nuvem,
que não tem chave, é consultada antes de cada escrita. A revogação lê antes
de remover e só toca registros da própria pessoa.
"""

from collections.abc import Callable
from typing import Any

import httpx

from esteira.dominio import Acesso, Sistema
from esteira.politica import AlvosDeRevogacao

RegistrarChamada = Callable[[dict[str, Any]], None]

LEITURA = {200: "consultado"}


class ErroSistema(Exception):
    """Base dos erros ao falar com os sistemas da Nimbus."""


class SistemaIndisponivel(ErroSistema):
    """5xx ou falha de rede: o efeito pode ou não ter acontecido; repetir é seguro."""


class RespostaInesperada(ErroSistema):
    """Status fora do contrato do sistema: repetir não resolve."""


class ClienteSistemas:
    def __init__(self, http: httpx.AsyncClient, registrar: RegistrarChamada) -> None:
        self._http = http
        self._registrar = registrar
        # Encontrado em tentativas anteriores da mesma revogação, para o relatório sobreviver a retentativas.
        self._vistos: dict[tuple[str, str], list[Acesso]] = {}

    # Concessão

    async def conceder(self, pedido_id: str, email: str, acesso: Acesso) -> None:
        match acesso.sistema:
            case "email":
                await self._chamar("POST", "/email/contas", {201: "criado", 409: "ja_existia"}, json={"email": email})
            case "github":
                await self._chamar("PUT", f"/github/times/{acesso.recurso}/membros/{email}", {200: "garantido"})
            case "chat":
                chave = f"{pedido_id}:{acesso.recurso}:{email}"
                await self._chamar(
                    "POST",
                    f"/chat/canais/{acesso.recurso}/membros",
                    {201: "criado", 200: "ja_existia"},
                    json={"email": email},
                    headers={"Idempotency-Key": chave},
                )
            case "nuvem":
                if acesso.recurso not in {a["papel"] for a in await self._atribuicoes(email)}:
                    await self._chamar(
                        "POST", "/nuvem/papeis", {201: "criado"}, json={"email": email, "papel": acesso.recurso}
                    )

    # Revogação

    async def revogar(self, sistema: Sistema, email: str, alvos: AlvosDeRevogacao) -> list[Acesso]:
        """Remove tudo da pessoa no sistema e devolve o que ela tinha."""
        vistos = self._vistos.setdefault((sistema, email), [])
        match sistema:
            case "email":
                await self._revogar_email(email, vistos)
            case "github":
                await self._revogar_github(email, alvos.times_github, vistos)
            case "chat":
                await self._revogar_chat(email, alvos.canais, vistos)
            case "nuvem":
                await self._revogar_nuvem(email, vistos)
        return list(dict.fromkeys(vistos))

    async def _revogar_email(self, email: str, vistos: list[Acesso]) -> None:
        contas = (await self._chamar("GET", "/email/contas", LEITURA)).json()["contas"]
        if email in contas:
            vistos.append(Acesso(sistema="email", recurso=email))
            await self._chamar("DELETE", f"/email/contas/{email}", {204: "removido", 404: "nao_encontrado"})

    async def _revogar_github(self, email: str, times: list[str], vistos: list[Acesso]) -> None:
        for time in times:
            membros = (await self._chamar("GET", f"/github/times/{time}/membros", LEITURA)).json()["membros"]
            if email in membros:
                vistos.append(Acesso(sistema="github", recurso=time))
                await self._chamar("DELETE", f"/github/times/{time}/membros/{email}", {204: "removido"})

    async def _revogar_chat(self, email: str, canais: list[str], vistos: list[Acesso]) -> None:
        for canal in canais:
            registros = (await self._chamar("GET", f"/chat/canais/{canal}/membros", LEITURA)).json()["registros"]
            if any(r["email"] == email for r in registros):
                vistos.append(Acesso(sistema="chat", recurso=canal))
                await self._chamar("DELETE", f"/chat/canais/{canal}/membros/{email}", {204: "removido"})

    async def _revogar_nuvem(self, email: str, vistos: list[Acesso]) -> None:
        for atribuicao in await self._atribuicoes(email):
            vistos.append(Acesso(sistema="nuvem", recurso=atribuicao["papel"]))
            await self._chamar("DELETE", f"/nuvem/papeis/{atribuicao['id']}", {204: "removido", 404: "nao_encontrado"})

    # HTTP

    async def _atribuicoes(self, email: str) -> list[dict[str, Any]]:
        resposta = await self._chamar("GET", "/nuvem/papeis", LEITURA, params={"email": email})
        return resposta.json()["atribuicoes"]

    async def _chamar(self, metodo: str, caminho: str, esperados: dict[int, str], **kwargs: Any) -> httpx.Response:
        """Faz a chamada, registra o resultado e traduz falhas em exceções do domínio."""
        sistema = caminho.strip("/").split("/")[0]
        chamada = {"sistema": sistema, "metodo": metodo, "caminho": caminho}
        try:
            resposta = await self._http.request(metodo, caminho, **kwargs)
        except httpx.TransportError as erro:
            self._registrar({**chamada, "status": None, "resultado": "erro_de_rede"})
            raise SistemaIndisponivel(f"{metodo} {caminho}: {erro}") from erro
        resultado = esperados.get(resposta.status_code)
        if resultado is None:
            resultado = "indisponivel" if resposta.status_code >= 500 else "inesperado"
        self._registrar({**chamada, "status": resposta.status_code, "resultado": resultado})
        if resultado == "indisponivel":
            raise SistemaIndisponivel(f"{metodo} {caminho}: {resposta.status_code}")
        if resultado == "inesperado":
            raise RespostaInesperada(f"{metodo} {caminho}: {resposta.status_code} {resposta.text}")
        return resposta
