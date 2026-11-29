"""API HTTP da esteira, no contrato do desafio. Sobe com `uv run esteira-api` em http://localhost:8000."""

import logging
from typing import Annotated, Any

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.adk.workflow import RetryConfig
from pydantic import BaseModel, StringConstraints

from esteira.config import carregar_config
from esteira.diretorio import DiretorioMcp
from esteira.plugin import PluginAuditoria
from esteira.politica import carregar_politica
from esteira.servico import PedidoNaoEncontrado, PendenciaInexistente, RespostaInvalida, ServicoPedidos
from esteira.trilha import Trilha
from esteira.nos import Dependencias
from esteira.workflow import criar_workflow

HOST = "127.0.0.1"
PORTA = 8000
# Insiste nos sistemas fora do ar: até 8 tentativas por nó, espera de 0,5 s dobrando até 4 s.
RETRY_SISTEMAS = RetryConfig(max_attempts=8, initial_delay=0.5, max_delay=4.0, backoff_factor=2.0, jitter=0.0)

TextoNaoVazio = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class NovoPedido(BaseModel):
    texto: TextoNaoVazio


class NovaResposta(BaseModel):
    pendencia_id: str
    resposta: dict[str, Any]


def criar_api(servico: ServicoPedidos) -> FastAPI:
    api = FastAPI(title="Esteira de acessos da Nimbus")

    @api.exception_handler(PedidoNaoEncontrado)
    async def nao_encontrado(_: Request, erro: PedidoNaoEncontrado) -> JSONResponse:
        return JSONResponse(status_code=404, content={"erro": f"pedido não encontrado: {erro}"})

    @api.exception_handler(PendenciaInexistente)
    async def pendencia_inexistente(_: Request, erro: PendenciaInexistente) -> JSONResponse:
        return JSONResponse(status_code=409, content={"erro": f"não existe pendência {erro} neste pedido"})

    @api.exception_handler(RespostaInvalida)
    async def resposta_invalida(_: Request, erro: RespostaInvalida) -> JSONResponse:
        return JSONResponse(status_code=422, content={"erro": str(erro)})

    @api.post("/pedidos", status_code=201)
    async def abrir(corpo: NovoPedido) -> dict[str, Any]:
        return await servico.abrir(corpo.texto)

    @api.post("/pedidos/{pedido_id}/respostas")
    async def responder(pedido_id: str, corpo: NovaResposta) -> dict[str, Any]:
        return await servico.responder(pedido_id, corpo.pendencia_id, corpo.resposta)

    @api.get("/pedidos/{pedido_id}")
    async def consultar(pedido_id: str) -> dict[str, Any]:
        return await servico.consultar(pedido_id)

    @api.get("/pedidos/{pedido_id}/trilha")
    async def trilha(pedido_id: str) -> list[dict[str, Any]]:
        return await servico.trilha(pedido_id)

    return api


def montar_servico() -> ServicoPedidos:
    config = carregar_config()
    config.caminho_db.parent.mkdir(parents=True, exist_ok=True)
    trilha = Trilha(config.caminho_db.with_name("trilha.db"))
    dependencias = Dependencias(
        diretorio=DiretorioMcp(config.url_diretorio),
        http=httpx.AsyncClient(base_url=config.url_sistemas, timeout=10.0),
        trilha=trilha,
        politica=carregar_politica(config.caminho_politica),
        retry=RETRY_SISTEMAS,
    )
    return ServicoPedidos(
        workflow=criar_workflow(dependencias, config.modelo),
        sessoes=SqliteSessionService(str(config.caminho_db)),
        trilha=trilha,
        plugins=[PluginAuditoria(trilha)],
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(criar_api(montar_servico()), host=HOST, port=PORTA)
