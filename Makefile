.DEFAULT_GOAL := help

.PHONY: instalar sistemas diretorio api testes lint formatar verificar fluxo-avaliador reset limpar

instalar: ## Instala as dependências
	uv sync

sistemas: ## Sobe os sistemas simulados em http://localhost:8100
	uv run nimbus-sistemas

diretorio: ## Sobe o diretório MCP em http://localhost:8765/mcp
	uv run nimbus-diretorio

api: ## Sobe a API em http://localhost:8000
	uv run esteira-api

testes: ## Roda a suíte (sem rede e sem cota do AI Studio)
	uv run pytest

lint: ## Lint e checagem de formatação
	uv run ruff check .
	uv run ruff format --check .

formatar: ## Formata e corrige o que o ruff consegue
	uv run ruff format .
	uv run ruff check --fix .

verificar: lint testes ## O mesmo que o CI roda

fluxo-avaliador: ## Passos 1 a 11 do avaliador (precisa de sistemas e diretorio no ar; gasta cota do modelo)
	uv run python scripts/fluxo_avaliador.py

reset: ## Devolve os sistemas simulados ao estado inicial
	curl -s -X POST http://localhost:8100/admin/reset

limpar: ## Apaga sessões e trilha locais (var/esteira.db e var/trilha.db)
	rm -f var/esteira.db var/trilha.db

help: ## Lista os comandos
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'
