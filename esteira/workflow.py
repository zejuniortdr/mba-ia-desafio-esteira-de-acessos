"""O grafo da esteira: o modelo lê, o código confere, a política decide e os sistemas são atendidos em paralelo.

START -> carregar_diretorio -> interpretar_pedido -> conferir_pedido
  conferir_pedido --incompleto--> perguntar_rh -> interpretar_pedido        (laço até o pedido fechar)
  conferir_pedido --admissao--> calcular_acessos
      -> (prov_email, prov_github, prov_chat, prov_nuvem, aprovar_sensiveis) -> juntar_admissao -> concluir
  conferir_pedido --desligamento--> (rev_email, rev_github, rev_chat, rev_nuvem) -> juntar_desligamento -> concluir
"""

import asyncio
import uuid
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from google.adk.agents.context import Context
from google.adk.events import RequestInput
from google.adk.events.event import Event
from google.adk.models.base_llm import BaseLlm
from google.adk.workflow import BaseNode, JoinNode, RetryConfig, Workflow, node
from google.genai import types

from esteira.agente import criar_agente_extrator
from esteira.conferencia import Diretorio, conferir
from esteira.dominio import Acesso, PedidoEstruturado, PedidoExtraido, Sistema
from esteira.politica import PlanoDeAcessos, Politica, alvos_de_revogacao, calcular_plano
from esteira.sistemas import ClienteSistemas, SistemaIndisponivel
from esteira.trilha import Trilha

SISTEMAS: tuple[Sistema, ...] = ("email", "github", "chat", "nuvem")
PEDIDO_DE_ENTRADA = "adk_request_input"
# O modelo pode falhar por cota ou resposta inválida: repetir a leitura é seguro, ela não escreve nada.
RETRY_MODELO = RetryConfig(max_attempts=4, initial_delay=2.0, max_delay=20.0)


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


def mensagem_de_resposta(pendencia_id: str, resposta: dict[str, Any]) -> types.Content:
    """A mensagem que retoma o nó pausado na pendência `pendencia_id`."""
    resposta_adk = types.FunctionResponse(id=pendencia_id, name=PEDIDO_DE_ENTRADA, response=resposta)
    return types.Content(role="user", parts=[types.Part(function_response=resposta_adk)])


def montar_texto(texto_pedido: str, conversa: list[dict[str, str]]) -> str:
    linhas = [texto_pedido] + [f"Pergunta: {c['pergunta']}\nResposta do RH: {c['resposta']}" for c in conversa]
    return "\n".join(linhas)


def _acessos(itens: list[Acesso]) -> list[dict[str, str]]:
    return [a.model_dump() for a in itens]


def criar_workflow(dep: Dependencias, modelo: str | BaseLlm) -> Workflow:
    # Leitura e conferência

    async def carregar_diretorio(ctx: Context) -> None:
        cargos, niveis = await dep.diretorio.listar_cargos()
        ctx.state["cargos"] = ", ".join(c["id"] for c in cargos)
        ctx.state["niveis"] = ", ".join(niveis)
        ctx.state["texto_completo"] = montar_texto(ctx.state["texto_pedido"], ctx.state.get("conversa", []))

    async def conferir_pedido(ctx: Context) -> AsyncGenerator[Event, None]:
        extraido = PedidoExtraido.model_validate(ctx.state["extraido"])
        dep.trilha.registrar(ctx.session.id, "pedido_extraido", extraido.model_dump())
        resultado = await conferir(extraido, dep.diretorio, ctx.state["texto_completo"])
        if resultado.pedido is None:
            ctx.state["perguntas"] = resultado.perguntas
            yield Event(route="incompleto")
            return
        ctx.state["pedido"] = resultado.pedido.model_dump()
        ctx.state["gestor"] = resultado.gestor
        dep.trilha.registrar(ctx.session.id, "pedido_estruturado", resultado.pedido.para_contrato())
        yield Event(route=resultado.pedido.tipo)

    async def perguntar_rh(ctx: Context) -> AsyncGenerator[Any, None]:
        pendencia = ctx.state.get("pendencia")
        if pendencia and pendencia["id"] in ctx.resume_inputs:
            resposta = ctx.resume_inputs[pendencia["id"]]["texto"]
            conversa = [*ctx.state.get("conversa", []), {"pergunta": pendencia["mensagem"], "resposta": resposta}]
            ctx.state["conversa"] = conversa
            ctx.state["texto_completo"] = montar_texto(ctx.state["texto_pedido"], conversa)
            ctx.state["pendencia"] = None
            yield resposta
            return
        pendencia = {"id": str(uuid.uuid4()), "tipo": "dado_faltante", "mensagem": " ".join(ctx.state["perguntas"])}
        ctx.state["pendencia"] = pendencia
        yield RequestInput(
            interrupt_id=pendencia["id"], message=pendencia["mensagem"], payload={"tipo": "dado_faltante"}
        )

    # Admissão

    async def calcular_acessos(ctx: Context) -> None:
        pedido = PedidoEstruturado.model_validate(ctx.state["pedido"])
        plano = calcular_plano(dep.politica, pedido.time, pedido.nivel, pedido.email)
        ctx.state["plano"] = plano.model_dump()

    def provisionar(sistema: Sistema) -> Callable[[Context], Any]:
        async def prov(ctx: Context) -> list[dict[str, str]]:
            email = ctx.state["pedido"]["email"]
            acessos = [a for a in PlanoDeAcessos.model_validate(ctx.state["plano"]).comuns if a.sistema == sistema]
            for acesso in acessos:
                await dep.sistemas(ctx.session.id).conceder(ctx.session.id, email, acesso)
            ctx.state[f"criados_{sistema}"] = _acessos(acessos)
            return _acessos(acessos)

        return prov

    async def aprovar_sensiveis(ctx: Context) -> AsyncGenerator[Any, None]:
        sensiveis = PlanoDeAcessos.model_validate(ctx.state["plano"]).sensiveis
        if not sensiveis:
            yield []
            return
        pendencia = ctx.state.get("pendencia")
        if ctx.state.get("decisao") is None and not (pendencia and pendencia["id"] in ctx.resume_inputs):
            yield _pedir_aprovacao(ctx, sensiveis)
            return
        if ctx.state.get("decisao") is None:
            ctx.state["decisao"] = {"aprovado": ctx.resume_inputs[pendencia["id"]]["aprovado"] is True}
        if ctx.state["decisao"]["aprovado"]:
            cliente = dep.sistemas(ctx.session.id)
            email = ctx.state["pedido"]["email"]
            await asyncio.gather(*(cliente.conceder(ctx.session.id, email, a) for a in sensiveis))
            ctx.state["criados_sensiveis"] = _acessos(sensiveis)
        ctx.state["pendencia"] = None
        yield ctx.state["decisao"]

    def _pedir_aprovacao(ctx: Context, sensiveis: list[Acesso]) -> RequestInput:
        gestor = ctx.state["gestor"]
        pendencia = {
            "id": str(uuid.uuid4()),
            "tipo": "aprovacao",
            "mensagem": f"{gestor['nome']}, aprova os acessos sensíveis de {ctx.state['pedido']['pessoa']}?",
            "gestor": gestor,
            "acessos_sensiveis": _acessos(sensiveis),
        }
        ctx.state["pendencia"] = pendencia
        return RequestInput(
            interrupt_id=pendencia["id"],
            message=pendencia["mensagem"],
            payload={"tipo": "aprovacao", "gestor": gestor, "acessos_sensiveis": pendencia["acessos_sensiveis"]},
        )

    # Desligamento

    def revogar(sistema: Sistema) -> Callable[[Context], Any]:
        async def rev(ctx: Context) -> list[dict[str, str]]:
            email = ctx.state["pedido"]["email"]
            revogados = await dep.sistemas(ctx.session.id).revogar(sistema, email, alvos_de_revogacao(dep.politica))
            ctx.state[f"revogados_{sistema}"] = _acessos(revogados)
            return _acessos(revogados)

        return rev

    async def concluir(ctx: Context) -> None:
        ctx.state["situacao"] = "concluido"
        dep.trilha.registrar(ctx.session.id, "pedido_concluido", {})

    def no_de_sistema(func: Callable[[Context], Any], nome: str, **opcoes: Any) -> BaseNode:
        # Só falha transitória é repetida; RespostaInesperada sobe sem retentativa.
        retry = RetryConfig(**{**dep.retry.model_dump(), "exceptions": [SistemaIndisponivel]})
        return node(func, name=nome, retry_config=retry, **opcoes)

    leitor = node(criar_agente_extrator(modelo), retry_config=RETRY_MODELO)
    conferidor = node(conferir_pedido, name="conferir_pedido")
    pergunta = node(perguntar_rh, name="perguntar_rh", rerun_on_resume=True)
    calculo = node(calcular_acessos, name="calcular_acessos")
    admissao = tuple(no_de_sistema(provisionar(s), f"prov_{s}") for s in SISTEMAS) + (
        no_de_sistema(aprovar_sensiveis, "aprovar_sensiveis", rerun_on_resume=True),
    )
    desligamento = tuple(no_de_sistema(revogar(s), f"rev_{s}") for s in SISTEMAS)
    fim = node(concluir, name="concluir")
    juntar_admissao = JoinNode(name="juntar_admissao")
    juntar_desligamento = JoinNode(name="juntar_desligamento")

    return Workflow(
        name="esteira",
        edges=[
            ("START", node(carregar_diretorio, name="carregar_diretorio"), leitor, conferidor),
            (conferidor, {"incompleto": pergunta, "admissao": calculo, "desligamento": desligamento}),
            (pergunta, leitor),
            (calculo, admissao),
            (admissao, juntar_admissao, fim),
            (desligamento, juntar_desligamento, fim),
        ],
    )
