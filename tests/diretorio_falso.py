"""Dublê do diretório: as mesmas consultas do servidor MCP, sobre dicionários."""


def _gestor(id_: str, nome: str) -> dict:
    return {"id": id_, "nome": nome, "email": f"{nome.lower().replace(' ', '.')}@nimbus.dev"}


TIMES = [
    {"id": "pagamentos", "nome": "Pagamentos", "gestor": _gestor("g1", "Helena Braga")},
    {"id": "risco", "nome": "Risco", "gestor": _gestor("g2", "Otavio Lins")},
    {"id": "plataforma", "nome": "Plataforma", "gestor": _gestor("g3", "Sofia Arantes")},
    {"id": "dados", "nome": "Dados", "gestor": _gestor("g4", "Caio Ferraz")},
]
COLABORADORES = [
    {
        "nome": "Marcos Vieira",
        "email": "marcos.vieira@nimbus.dev",
        "time": "pagamentos",
        "cargo": "engenheiro-de-software",
        "nivel": "senior",
        "situacao": "ativo",
    },
    {
        "nome": "Priscila Alencar",
        "email": "priscila.alencar@nimbus.dev",
        "time": "dados",
        "cargo": "engenheiro-de-dados",
        "nivel": "pleno",
        "situacao": "ativo",
    },
]


class DiretorioFalso:
    def __init__(self) -> None:
        self.consultas: list[str] = []

    async def listar_cargos(self) -> tuple[list[dict], list[str]]:
        cargos = [{"id": "engenheiro-de-software"}, {"id": "engenheiro-de-dados"}, {"id": "analista-de-produto"}]
        return cargos, ["junior", "pleno", "senior"]

    async def consultar_time(self, nome_ou_id: str) -> dict | None:
        self.consultas.append(nome_ou_id)
        chave = nome_ou_id.strip().lower()
        return next((t for t in TIMES if chave in (t["id"], t["nome"].lower())), None)

    async def consultar_colaborador(self, nome_ou_email: str) -> dict | None:
        alvo = nome_ou_email.strip().lower()
        return next((c for c in COLABORADORES if alvo in (c["nome"].lower(), c["email"])), None)
