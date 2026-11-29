"""O grafo da esteira: o modelo lê, o código confere, a política decide e os sistemas são atendidos em paralelo.

START -> carregar_diretorio -> interpretar_pedido -> conferir_pedido
  conferir_pedido --incompleto--> perguntar_rh -> interpretar_pedido        (laço até o pedido fechar)
  conferir_pedido --admissao--> calcular_acessos
      -> (prov_email, prov_github, prov_chat, prov_nuvem, aprovar_sensiveis) -> juntar_admissao -> concluir
  conferir_pedido --desligamento--> (rev_email, rev_github, rev_chat, rev_nuvem) -> juntar_desligamento -> concluir

Os nós de código estão em `esteira/nos.py`; aqui só a ligação entre eles e a política de repetição.
"""

from collections.abc import Callable
from typing import Any

from google.adk.agents.context import Context
from google.adk.models.base_llm import BaseLlm
from google.adk.workflow import BaseNode, JoinNode, RetryConfig, Workflow, node
from google.genai import types

from esteira.agente import criar_agente_extrator
from esteira.dominio import Sistema
from esteira.nos import Dependencias, NosDaEsteira
from esteira.sistemas import SistemaIndisponivel

SISTEMAS: tuple[Sistema, ...] = ("email", "github", "chat", "nuvem")
PEDIDO_DE_ENTRADA = "adk_request_input"
# O modelo pode falhar por cota ou resposta inválida: repetir a leitura é seguro, ela não escreve nada.
RETRY_MODELO = RetryConfig(max_attempts=4, initial_delay=2.0, max_delay=20.0)


def mensagem_de_resposta(pendencia_id: str, resposta: dict[str, Any]) -> types.Content:
    """A mensagem que retoma o nó pausado na pendência `pendencia_id`."""
    resposta_adk = types.FunctionResponse(id=pendencia_id, name=PEDIDO_DE_ENTRADA, response=resposta)
    return types.Content(role="user", parts=[types.Part(function_response=resposta_adk)])


def _retry_de_sistema(base: RetryConfig) -> RetryConfig:
    # Só falha transitória é repetida; RespostaInesperada sobe sem retentativa.
    # Construída de novo (e não com model_copy) para o validador converter a exceção em nome.
    return RetryConfig(**{**base.model_dump(), "exceptions": [SistemaIndisponivel]})


def criar_workflow(dep: Dependencias, modelo: str | BaseLlm) -> Workflow:
    nos = NosDaEsteira(dep)
    retry = _retry_de_sistema(dep.retry)

    def de_sistema(func: Callable[[Context], Any], nome: str, **opcoes: Any) -> BaseNode:
        return node(func, name=nome, retry_config=retry, **opcoes)

    leitor = node(criar_agente_extrator(modelo), retry_config=RETRY_MODELO)
    conferidor = node(nos.conferir_pedido, name="conferir_pedido")
    pergunta = node(nos.perguntar_rh, name="perguntar_rh", rerun_on_resume=True)
    calculo = node(nos.calcular_acessos, name="calcular_acessos")
    admissao = (
        *(de_sistema(nos.provisionar(s), f"prov_{s}") for s in SISTEMAS),
        de_sistema(nos.aprovar_sensiveis, "aprovar_sensiveis", rerun_on_resume=True),
    )
    desligamento = tuple(de_sistema(nos.revogar(s), f"rev_{s}") for s in SISTEMAS)
    fim = node(nos.concluir, name="concluir")

    return Workflow(
        name="esteira",
        edges=[
            ("START", node(nos.carregar_diretorio, name="carregar_diretorio"), leitor, conferidor),
            (conferidor, {"incompleto": pergunta, "admissao": calculo, "desligamento": desligamento}),
            (pergunta, leitor),
            (calculo, admissao),
            (admissao, JoinNode(name="juntar_admissao"), fim),
            (desligamento, JoinNode(name="juntar_desligamento"), fim),
        ],
    )
