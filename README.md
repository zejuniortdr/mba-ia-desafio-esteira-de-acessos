# Esteira de acessos da Nimbus

[![testes](https://github.com/zejuniortdr/mba-ia-desafio-esteira-de-acessos/actions/workflows/testes.yml/badge.svg?branch=main)](https://github.com/zejuniortdr/mba-ia-desafio-esteira-de-acessos/actions/workflows/testes.yml)
![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![Google ADK](https://img.shields.io/badge/google--adk-2.15.1-4285F4?logo=google&logoColor=white)
![Gemini](https://img.shields.io/badge/modelo-gemini--3.5--flash-8E75B2?logo=googlegemini&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
[![uv](https://img.shields.io/badge/uv-gerenciado-DE5FE9?logo=uv&logoColor=white)](https://docs.astral.sh/uv/)
[![Ruff](https://img.shields.io/badge/lint-ruff-D7FF64?logo=ruff&logoColor=black)](https://docs.astral.sh/ruff/)

API que recebe pedidos de admissão e de desligamento escritos pelo RH em texto livre e os transforma nos acessos que a política manda, criados uma vez só, nos quatro sistemas em paralelo, com aprovação do gestor para o que é sensível. Feita com Google ADK 2 (`google-adk==2.15.1`) e Gemini.

O enunciado original do desafio está em [docs/enunciado.md](docs/enunciado.md).

O modelo lê o pedido. A política decide o acesso. O código garante que ele aconteça uma vez só.

## Arquitetura

Caminho de um pedido, da API até o grafo:

```mermaid
flowchart LR
    rh([RH / gestor]) -->|"POST /pedidos<br/>POST /pedidos/{id}/respostas"| api[api.py<br/>FastAPI]
    api --> servico[ServicoPedidos<br/>servico.py]
    servico --> runner[Runner ADK<br/>App resumível]
    runner <--> sessoes[(SqliteSessionService<br/>var/esteira.db)]
    runner --> grafo[[Workflow<br/>criar_workflow]]
    grafo -.->|agente| gemini([Gemini])
    grafo -.->|MCP| diretorio([nimbus-diretorio<br/>:8765/mcp])
    grafo -.->|HTTP| sistemas([nimbus-sistemas<br/>:8100])
    grafo -.->|trilha| trilha[(var/trilha.db)]
```

O grafo do workflow:

```mermaid
flowchart TD
    start((START)) --> carregar[carregar_diretorio]
    carregar --> interpretar[/interpretar_pedido<br/>LlmAgent/]
    interpretar --> conferir{conferir_pedido}
    conferir -->|incompleto| perguntar>perguntar_rh<br/>RequestInput]
    perguntar -->|resposta do RH| interpretar
    conferir -->|admissao| calcular[calcular_acessos]
    conferir -->|desligamento| rev_email & rev_github & rev_chat & rev_nuvem

    calcular --> prov_email & prov_github & prov_chat & prov_nuvem & aprovar>aprovar_sensiveis<br/>RequestInput]
    prov_email & prov_github & prov_chat & prov_nuvem & aprovar --> juntar_admissao[[juntar_admissao<br/>JoinNode]]
    rev_email & rev_github & rev_chat & rev_nuvem --> juntar_desligamento[[juntar_desligamento<br/>JoinNode]]
    juntar_admissao --> concluir((concluir))
    juntar_desligamento --> concluir

    classDef modelo fill:#efe3ff,stroke:#8e75b2
    classDef pausa fill:#fff4d6,stroke:#d4a017
    classDef juncao fill:#e3f2fd,stroke:#4285f4
    class interpretar modelo
    class perguntar,aprovar pausa
    class juntar_admissao,juntar_desligamento juncao
```

Lilás é o único nó com modelo, amarelo são os nós que pausam esperando uma pessoa (`RequestInput`) e azul são as junções. Os ramos que saem de `calcular_acessos` e de `conferir_pedido --desligamento` rodam em paralelo.

O grafo é montado em `criar_workflow` ([esteira/workflow.py](esteira/workflow.py)), que só liga os nós e define a retentativa. Os nós de código são métodos de `NosDaEsteira` ([esteira/nos.py](esteira/nos.py)). Cada pedido é uma sessão do ADK, e o `pedido_id` é o id da sessão.

| Nó | Tipo | O que faz e por quê |
|---|---|---|
| `carregar_diretorio` | código | Busca cargos e níveis no diretório pelo MCP e monta o texto que o agente vai ler. As listas entram na instrução para o modelo normalizar "engenheira plena" em `engenheiro-de-software` / `pleno`. |
| `interpretar_pedido` | `LlmAgent` ([esteira/agente.py](esteira/agente.py)) | Único ponto com modelo. Só extrai `tipo`, `pessoa`, `time_informado`, `cargo` e `nivel`, com `output_schema=PedidoExtraido`, sem ferramentas e com `include_contents="none"`. Sem ferramentas há uma chamada ao modelo por rodada, e o erro de "resposta vazia depois de chamar ferramenta" dos modelos menores não acontece. O time vem como o RH escreveu, para o código conferir e para "Jurídico" nunca virar um time parecido. |
| `conferir_pedido` | código | Confere no diretório (MCP) o time, o cargo, o nível e, no desligamento, a pessoa ([esteira/conferencia.py](esteira/conferencia.py)). Roteia para `incompleto`, `admissao` ou `desligamento` e grava o pedido extraído e o estruturado na trilha. |
| `perguntar_rh` | código + `RequestInput` | Pausa com a pergunta montada em código. A resposta volta pela API, entra no texto e o grafo volta ao agente. Repete até o pedido fechar. |
| `calcular_acessos` | código | Aplica `dados/politica.json` ao time e ao nível ([esteira/politica.py](esteira/politica.py)). |
| `prov_*` (4) | código | Um nó por sistema, concedendo só os acessos não sensíveis daquele sistema. Rodam em paralelo. |
| `aprovar_sensiveis` | código + `RequestInput` | Em paralelo com os quatro. Sem sensível no perfil, termina na hora; com sensível, pausa pedindo a aprovação ao gestor do time e, na volta, concede ou não. Concentrar a decisão num nó só evita uma rota não tomada pendurando a junção. |
| `rev_*` (4) | código | Revoga tudo da pessoa em cada sistema, em paralelo. |
| `juntar_*` | `JoinNode` | Espera todos os ramos. |
| `concluir` | código | Marca o pedido como concluído. |

Peças em volta do grafo:

- [esteira/sistemas.py](esteira/sistemas.py): clientes HTTP dos quatro sistemas, com a estratégia de idempotência de cada um.
- [esteira/diretorio.py](esteira/diretorio.py): cliente MCP (`streamablehttp_client`) do diretório em `http://localhost:8765/mcp`. O código nunca lê `dados/diretorio.json`.
- [esteira/plugin.py](esteira/plugin.py): `PluginAuditoria`, que registra na trilha cada pergunta, pedido de aprovação, resposta do RH e decisão do gestor.
- [esteira/trilha.py](esteira/trilha.py): trilha por pedido em SQLite (`var/trilha.db`).
- [esteira/servico.py](esteira/servico.py): `ServicoPedidos`, que roda o `Runner` até o pedido concluir ou parar numa pendência e monta o objeto do contrato.
- [esteira/api.py](esteira/api.py): rotas FastAPI e montagem das dependências reais.

Nenhum arquivo de `esteira/`, `tests/` ou `scripts/` importa `nimbus/`.

### Limitações do ADK e como foram contornadas

- **Retentativa e exceções**: `RetryConfig.model_copy(update={"exceptions": [...]})` passa por fora do validador que converte classes em nomes, e a retentativa deixa de reconhecer a exceção. A config é construída de novo (`_retry_de_sistema` em [esteira/workflow.py](esteira/workflow.py)).
- **Contagem de tentativas**: o ADK avisa que a contagem não persiste entre retomadas. Não afeta o desafio, porque o reinício só acontece na espera humana e cada escrita é idempotente.
- **Saída do agente fora do plugin**: a saída de um agente não chega ao plugin como saída de nó. O pedido extraído e o estruturado são gravados na trilha pelo nó `conferir_pedido`. O plugin fica com perguntas, aprovações e respostas: `on_event_callback` vê o `adk_request_input`, e `on_user_message_callback` vê a `function_response` da retomada.
- **Respostas repetidas no laço**: ao retomar, as iterações anteriores do laço de perguntas são reproduzidas a partir dos eventos. As respostas ficam numa lista no estado, e o texto é remontado a partir dela, sem concatenar a cada execução.
- **Ramos paralelos no estado**: ramos paralelos escrevendo na mesma lista do estado perderiam itens. Cada ramo grava a própria chave (`criados_email`, `revogados_chat`...), e o serviço junta.

## Garantias

### 1. Quem decide acesso é a política

- `calcular_plano` em [esteira/politica.py](esteira/politica.py) soma `todos`, o bloco do time e o bloco do nível, tira repetidos e separa os sensíveis. Time ou nível fora da política levanta `ValueError`, e o código nunca inventa acesso.
- O nó `calcular_acessos` ([esteira/nos.py](esteira/nos.py)) chama essa função com o time e o nível **já conferidos no diretório**.
- O modelo nunca vê nem devolve lista de acessos. O `output_schema` do agente (`PedidoExtraido` em [esteira/dominio.py](esteira/dominio.py)) não tem campo de acesso, e o time que o modelo cita só vale depois de `consultar_time` achá-lo (`_conferir_admissao` em [esteira/conferencia.py](esteira/conferencia.py)).
- O e-mail (regra 3) sai de `gerar_email` em [esteira/dominio.py](esteira/dominio.py).
- Testes: [tests/test_politica.py](tests/test_politica.py), [tests/test_dominio.py](tests/test_dominio.py), [tests/test_conferencia.py](tests/test_conferencia.py).

### 2. Nada sensível sem o gestor

- `aprovar_sensiveis` e `_pedir_aprovacao` ([esteira/nos.py](esteira/nos.py)) emitem um `RequestInput` com o gestor do time (vindo do MCP) e a lista de sensíveis. O nó é `rerun_on_resume=True`: na volta, lê a decisão em `ctx.resume_inputs[pendencia_id]` (`_resposta_da_pendencia`) e só então concede.
- Se uma escrita falhar depois da aprovação, o ADK repete o nó com os mesmos `resume_inputs`, e ele não pede a aprovação de novo (`test_falha_transitoria_depois_da_aprovacao_conclui_sem_pedir_de_novo_nem_duplicar`).
- O nó pausa só o próprio ramo. Os quatro `prov_*` terminam antes de a API devolver `aguardando_resposta`, então os acessos não sensíveis já existem.
- A pendência sobrevive ao reinício. As sessões ficam no `SqliteSessionService` (`montar_servico` em [esteira/api.py](esteira/api.py)) e o `App` é resumível (`ServicoPedidos.__init__` em [esteira/servico.py](esteira/servico.py)). A resposta vira uma `function_response` com o id da pendência (`mensagem_de_resposta` em [esteira/workflow.py](esteira/workflow.py)), e o `Runner` retoma do ponto exato.
- Resposta para pendência que não está aberta, inclusive repetida depois da conclusão, recebe `409` sem rodar nada (`ServicoPedidos.responder`). Resposta no formato errado recebe `422` e a pendência continua aberta (`_validar`).
- Testes: `test_sensivel_espera_o_gestor_com_os_comuns_ja_criados` e `test_decisao_do_gestor_conclui_com_ou_sem_os_sensiveis` em [tests/test_workflow.py](tests/test_workflow.py); `test_pendencia_sobrevive_a_um_novo_servico_e_a_aprovacao_cria_os_sensiveis` em [tests/test_servico.py](tests/test_servico.py).

### 3. Cada acesso acontece uma vez só

`ClienteSistemas.conceder` em [esteira/sistemas.py](esteira/sistemas.py) torna cada escrita segura para repetir:

| Sistema | Como não duplica |
|---|---|
| E-mail | `409` conta como sucesso. |
| GitHub | `PUT` é idempotente. |
| Chat | `Idempotency-Key` determinística `pedido_id:canal:email`. A tentativa repetida, mesmo depois de um `504` que gravou, recebe `200` com o registro anterior. |
| Nuvem | Não tem chave. Antes de cada `POST`, `GET /nuvem/papeis?email=`; só escreve se o papel não está lá. Depois de um `grava_e_falha`, a nova tentativa vê a atribuição e não escreve. |

- 5xx e erro de rede viram `SistemaIndisponivel` (`_chamar`). Só essa exceção é repetida, por `RetryConfig` nos nós de sistema (`_retry_de_sistema` em [esteira/workflow.py](esteira/workflow.py) e `RETRY_SISTEMAS` em [esteira/api.py](esteira/api.py): 8 tentativas, espera de 0,5 s dobrando até 4 s). Status fora do contrato vira `RespostaInesperada` e não é repetido.
- Repetir o nó inteiro é seguro porque cada operação dele é idempotente. Nada é criado duplicado para limpar depois.
- Se as tentativas acabarem, o pedido fica `falhou` e a API responde normalmente (`ServicoPedidos._rodar`).
- Testes: [tests/test_sistemas_idempotentes.py](tests/test_sistemas_idempotentes.py) e `test_falhas_transitorias_concluem_sem_duplicar_nada` em [tests/test_workflow.py](tests/test_workflow.py). Eles rodam contra um dublê dos sistemas ([tests/sistemas_falsos.py](tests/sistemas_falsos.py)) que marca `duplicado` como o sistema real.

### 4. Os quatro sistemas em paralelo

- O fan-out `(calculo, admissao)` e a junção `(admissao, JoinNode(name="juntar_admissao"), fim)` em `criar_workflow` ([esteira/workflow.py](esteira/workflow.py)) disparam os quatro `prov_*` (mais `aprovar_sensiveis`) ao mesmo tempo. O `JoinNode` só libera `concluir` quando todos terminam. O mesmo vale para `rev_*` no desligamento.
- Os sensíveis aprovados (GitHub e nuvem) são concedidos com `asyncio.gather`.
- No registro dos sistemas, as escritas do passo 2 começam todas no mesmo instante (diferença de ~10 ms) e duram ~800 ms cada.
- Teste: `test_os_quatro_sistemas_sao_atendidos_em_paralelo` em [tests/test_workflow.py](tests/test_workflow.py) exige que as escritas dos quatro sistemas se sobreponham no tempo.

### 5. Desligamento não deixa sobra

- `ClienteSistemas.revogar` em [esteira/sistemas.py](esteira/sistemas.py) lê antes de remover e só toca registros da própria pessoa:
  - no e-mail, lista as contas e remove a dela;
  - no GitHub e no chat, consulta cada time e canal que aparece na política (`alvos_de_revogacao` em [esteira/politica.py](esteira/politica.py), inclusive `infraestrutura`) e remove só onde ela está;
  - na nuvem, lista as atribuições dela por e-mail e remove cada uma, inclusive `deploy-producao`.
- A pessoa e o e-mail vêm do diretório (`_conferir_desligamento` em [esteira/conferencia.py](esteira/conferencia.py)). Quem não está no diretório gera pergunta ao RH, e nada é revogado.
- Sistema fora do ar é repetido pelo mesmo `RetryConfig`. `404` na remoção conta como sucesso, o que cobre a tentativa que gravou e respondeu erro.
- Testes: `test_revogar_remove_so_da_pessoa_e_devolve_o_que_saiu` em [tests/test_sistemas_idempotentes.py](tests/test_sistemas_idempotentes.py) e `test_desligamento_remove_tudo_da_pessoa_e_preserva_os_outros` em [tests/test_workflow.py](tests/test_workflow.py).

### Trilha de auditoria

`GET /pedidos/{id}/trilha` lê [esteira/trilha.py](esteira/trilha.py), que fica em SQLite e por isso sobrevive ao reinício. Cada item tem `horario`, `etapa` e `detalhe`. As etapas são:

| Etapa | Quem grava |
|---|---|
| `pedido_recebido` | `ServicoPedidos.abrir` |
| `pedido_extraido`, `pedido_estruturado` | nó `conferir_pedido` |
| `pergunta_rh`, `resposta_rh`, `aprovacao_solicitada`, `decisao_gestor` | `PluginAuditoria` |
| `chamada_sistema` (método, caminho, status, resultado) | `ClienteSistemas._chamar`, via `Dependencias.sistemas` |
| `pedido_concluido`, `pedido_falhou` | nó `concluir` e `ServicoPedidos._marcar_falha` |

## Como rodar

### Pré-requisitos

- Python 3.12+ e [uv](https://docs.astral.sh/uv/).
- Uma chave do [Google AI Studio](https://aistudio.google.com/apikey).

### Variáveis do `.env`

```
cp .env.example .env
```

| Variável | Padrão | Uso |
|---|---|---|
| `GOOGLE_API_KEY` | (obrigatória) | Chave do AI Studio. |
| `ESTEIRA_MODELO` | `gemini-3.5-flash` | Modelo do agente. Para desenvolver e poupar a cota do modelo de validação, `gemini-3.5-flash-lite`. Os dois acertaram os pedidos do fluxo do avaliador; o `flash` leva ~3 s por leitura e o `flash-lite`, ~1 s. |
| `NIMBUS_SISTEMAS_URL` | `http://localhost:8100` | Sistemas simulados. |
| `NIMBUS_DIRETORIO_URL` | `http://localhost:8765/mcp` | Servidor MCP do diretório. |
| `ESTEIRA_DB` | `var/esteira.db` | Sessões do ADK. A trilha fica em `trilha.db` na mesma pasta. |

### Subir tudo

Três terminais, a partir da raiz do projeto:

```
uv sync
uv run nimbus-sistemas     # http://localhost:8100
uv run nimbus-diretorio    # http://localhost:8765/mcp
uv run esteira-api         # http://localhost:8000
```

Ou com o Makefile: `make instalar`, depois `make sistemas`, `make diretorio` e `make api`, cada um num terminal. `make` sozinho lista os comandos.

Exemplo:

```
curl -s -X POST localhost:8000/pedidos -H 'content-type: application/json' \
  -d '{"texto": "Admissão da Carla Mendes, engenheira de software plena no time de Risco, início em 10/03."}'
```

### Comandos do Makefile

| Comando | O que faz |
|---|---|
| `make instalar` | `uv sync` |
| `make sistemas` / `make diretorio` / `make api` | Sobem os sistemas simulados, o diretório MCP e a API. |
| `make testes` | Roda a suíte, sem rede e sem cota do AI Studio. |
| `make lint` | `ruff check` e `ruff format --check`. |
| `make formatar` | Formata e aplica as correções automáticas do ruff. |
| `make verificar` | Lint e testes: o mesmo que o CI roda. |
| `make reset` | `POST /admin/reset` nos sistemas simulados. |
| `make limpar` | Apaga as sessões e a trilha locais (`var/esteira.db`, `var/trilha.db`). |
| `make fluxo-avaliador` | Roteiro dos passos 1 a 11 contra os serviços reais. Gasta cota do modelo. |

### Testes

```
make verificar   # ou: uv run pytest
```

A suíte em `tests/` roda sem rede e sem cota: usa dublês do modelo, do diretório e dos sistemas. O dublê dos sistemas também simula a demora de cada escrita, o que permite testar o paralelismo da Garantia 4 sem os serviços reais.

O CI ([.github/workflows/testes.yml](.github/workflows/testes.yml)) roda lint, formatação e testes a cada push na `main` e a cada pull request. Ele não tem chave do AI Studio: `GOOGLE_API_KEY` fica vazia de propósito, então uma chamada real ao modelo falharia em vez de consumir cota.

### Fluxo do avaliador de ponta a ponta

Com `nimbus-sistemas` e `nimbus-diretorio` no ar e a porta 8000 livre:

```
make fluxo-avaliador   # ou: uv run python scripts/fluxo_avaliador.py
```

O roteiro sobe a API, executa os passos 1 a 11 do enunciado (inclusive o reinício com Ctrl+C no passo 7) e imprime OK ou FALHOU por verificação. Ele usa algumas dezenas de chamadas ao modelo configurado.
