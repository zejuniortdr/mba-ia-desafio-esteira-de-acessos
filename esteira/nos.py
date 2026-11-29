"""Os nós de código da esteira. O grafo que os liga está em `esteira/workflow.py`.

Cada nó lê e grava o estado da sessão (`ctx.state`) e não sabe nada do grafo:
quem decide a ordem e o paralelismo é o `Workflow`.
"""

import asyncio
import uuid
from collections.abc import AsyncGenerator, Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

import httpx
from google.adk.agents.context import Context
from google.adk.events import RequestInput
from google.adk.events.event import Event
from google.adk.workflow import RetryConfig

from esteira.conferencia import Diretorio, conferir
from esteira.dominio import Acesso, PedidoEstruturado, PedidoExtraido, Sistema
from esteira.politica import PlanoDeAcessos, Politica, alvos_de_revogacao, calcular_plano
from esteira.sistemas import ClienteSistemas
from esteira.trilha import Trilha

NoDeSistema = Callable[[Context], Coroutine[Any, Any, list[dict[str, str]]]]


@dataclass
class Dependencias:
    diretorio: Diretorio
    http: httpx.AsyncClient
    trilha: Trilha
    politica: Politica
    retry: RetryConfig
    _clientes: dict[str, ClienteSistemas] = field(default_factory=dict)

    def sistemas(self, pedido_id: str) -> ClienteSistemas:
        """Um cliente por pedido: registra cada chamada na trilha do pedido e guarda o que já viu entre tentativas."""
        if pedido_id not in self._clientes:

            def registrar(chamada: dict[str, Any]) -> None:
                self.trilha.registrar(pedido_id, "chamada_sistema", chamada)

            self._clientes[pedido_id] = ClienteSistemas(self.http, registrar)
        return self._clientes[pedido_id]


def montar_texto(texto_pedido: str, conversa: list[dict[str, str]]) -> str:
    linhas = [texto_pedido] + [f"Pergunta: {c['pergunta']}\nResposta do RH: {c['resposta']}" for c in conversa]
    return "\n".join(linhas)


def _acessos(itens: list[Acesso]) -> list[dict[str, str]]:
    return [a.model_dump() for a in itens]


def _resposta_da_pendencia(ctx: Context) -> dict[str, Any] | None:
    """A resposta humana à pendência aberta, se esta execução é a retomada dela."""
    pendencia = ctx.state.get("pendencia")
    return ctx.resume_inputs.get(pendencia["id"]) if pendencia else None


def _abrir_pendencia(ctx: Context, tipo: str, mensagem: str, **extras: Any) -> RequestInput:
    """Grava a pendência no estado (é o que a API mostra) e devolve o pedido de pausa do ADK."""
    pendencia = {"id": str(uuid.uuid4()), "tipo": tipo, "mensagem": mensagem, **extras}
    ctx.state["pendencia"] = pendencia
    return RequestInput(interrupt_id=pendencia["id"], message=mensagem, payload={"tipo": tipo, **extras})


class NosDaEsteira:
    def __init__(self, dep: Dependencias) -> None:
        self._dep = dep

    # Leitura e conferência

    async def carregar_diretorio(self, ctx: Context) -> None:
        cargos, niveis = await self._dep.diretorio.listar_cargos()
        ctx.state["cargos"] = ", ".join(c["id"] for c in cargos)
        ctx.state["niveis"] = ", ".join(niveis)
        ctx.state["texto_completo"] = montar_texto(ctx.state["texto_pedido"], ctx.state.get("conversa", []))

    async def conferir_pedido(self, ctx: Context) -> AsyncGenerator[Event, None]:
        extraido = PedidoExtraido.model_validate(ctx.state["extraido"])
        self._dep.trilha.registrar(ctx.session.id, "pedido_extraido", extraido.model_dump())
        resultado = await conferir(extraido, self._dep.diretorio, ctx.state["texto_completo"])
        if resultado.pedido is None:
            ctx.state["perguntas"] = resultado.perguntas
            yield Event(route="incompleto")
            return
        ctx.state["pedido"] = resultado.pedido.model_dump()
        ctx.state["gestor"] = resultado.gestor
        self._dep.trilha.registrar(ctx.session.id, "pedido_estruturado", resultado.pedido.para_contrato())
        yield Event(route=resultado.pedido.tipo)

    async def perguntar_rh(self, ctx: Context) -> AsyncGenerator[Any, None]:
        resposta = _resposta_da_pendencia(ctx)
        if resposta is None:
            yield _abrir_pendencia(ctx, "dado_faltante", " ".join(ctx.state["perguntas"]))
            return
        pergunta = ctx.state["pendencia"]["mensagem"]
        conversa = [*ctx.state.get("conversa", []), {"pergunta": pergunta, "resposta": resposta["texto"]}]
        ctx.state["conversa"] = conversa
        ctx.state["texto_completo"] = montar_texto(ctx.state["texto_pedido"], conversa)
        ctx.state["pendencia"] = None
        yield resposta["texto"]

    # Admissão

    async def calcular_acessos(self, ctx: Context) -> None:
        pedido = PedidoEstruturado.model_validate(ctx.state["pedido"])
        plano = calcular_plano(self._dep.politica, pedido.time, pedido.nivel, pedido.email)
        ctx.state["plano"] = plano.model_dump()

    def provisionar(self, sistema: Sistema) -> NoDeSistema:
        async def prov(ctx: Context) -> list[dict[str, str]]:
            acessos = [a for a in PlanoDeAcessos.model_validate(ctx.state["plano"]).comuns if a.sistema == sistema]
            for acesso in acessos:
                await self._conceder(ctx, acesso)
            ctx.state[f"criados_{sistema}"] = _acessos(acessos)
            return _acessos(acessos)

        return prov

    async def aprovar_sensiveis(self, ctx: Context) -> AsyncGenerator[Any, None]:
        sensiveis = PlanoDeAcessos.model_validate(ctx.state["plano"]).sensiveis
        resposta = _resposta_da_pendencia(ctx)
        if sensiveis and resposta is None:
            yield self._pedir_aprovacao(ctx, sensiveis)
            return
        aprovado = bool(resposta) and resposta.get("aprovado") is True
        if aprovado:
            await asyncio.gather(*(self._conceder(ctx, a) for a in sensiveis))
            ctx.state["criados_sensiveis"] = _acessos(sensiveis)
        ctx.state["pendencia"] = None
        yield {"aprovado": aprovado}

    def _pedir_aprovacao(self, ctx: Context, sensiveis: list[Acesso]) -> RequestInput:
        gestor = ctx.state["gestor"]
        mensagem = f"{gestor['nome']}, aprova os acessos sensíveis de {ctx.state['pedido']['pessoa']}?"
        return _abrir_pendencia(ctx, "aprovacao", mensagem, gestor=gestor, acessos_sensiveis=_acessos(sensiveis))

    async def _conceder(self, ctx: Context, acesso: Acesso) -> None:
        cliente = self._dep.sistemas(ctx.session.id)
        await cliente.conceder(ctx.session.id, ctx.state["pedido"]["email"], acesso)

    # Desligamento

    def revogar(self, sistema: Sistema) -> NoDeSistema:
        async def rev(ctx: Context) -> list[dict[str, str]]:
            cliente = self._dep.sistemas(ctx.session.id)
            alvos = alvos_de_revogacao(self._dep.politica)
            revogados = await cliente.revogar(sistema, ctx.state["pedido"]["email"], alvos)
            ctx.state[f"revogados_{sistema}"] = _acessos(revogados)
            return _acessos(revogados)

        return rev

    async def concluir(self, ctx: Context) -> None:
        ctx.state["situacao"] = "concluido"
        self._dep.trilha.registrar(ctx.session.id, "pedido_concluido", {})
