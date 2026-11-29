"""Cliente do diretório da Nimbus, consultado só pelo servidor MCP."""

import json
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


class DiretorioMcp:
    def __init__(self, url: str) -> None:
        self._url = url

    async def _chamar(self, ferramenta: str, argumentos: dict[str, str] | None = None) -> dict[str, Any]:
        # ponytail: uma sessão MCP por consulta; reaproveitar sessão se a latência pesar.
        async with streamablehttp_client(self._url) as (leitura, escrita, _), ClientSession(leitura, escrita) as sessao:
            await sessao.initialize()
            resultado = await sessao.call_tool(ferramenta, argumentos or {})
        if resultado.isError:
            raise RuntimeError(f"diretório respondeu erro em {ferramenta}: {resultado.content}")
        if resultado.structuredContent is not None:
            return resultado.structuredContent
        return json.loads(resultado.content[0].text)

    async def listar_cargos(self) -> tuple[list[dict[str, Any]], list[str]]:
        resposta = await self._chamar("listar_cargos")
        return resposta["cargos"], resposta["niveis"]

    async def consultar_time(self, nome_ou_id: str) -> dict[str, Any] | None:
        return _encontrado(await self._chamar("consultar_time", {"nome_ou_id": nome_ou_id}))

    async def consultar_colaborador(self, nome_ou_email: str) -> dict[str, Any] | None:
        return _encontrado(await self._chamar("consultar_colaborador", {"nome_ou_email": nome_ou_email}))


def _encontrado(resposta: dict[str, Any]) -> dict[str, Any] | None:
    return resposta if resposta.get("encontrado") else None
