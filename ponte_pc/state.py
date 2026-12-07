"""Estado diário em memória e persistência do dia."""
import json
import threading
from datetime import date, datetime

from .config import LIMITE_EVENTOS_ARQUIVO, LIMITE_PROGRAMAS_ABERTOS
from .io_utils import log

class Estado:
    """Tudo que foi observado hoje, guardado com trava para as threads."""

    def __init__(self):
        self.trava = threading.Lock()
        self.data_atual = date.today().isoformat()
        self.tempo_por_app = {}        # exe -> segundos
        self.tempo_por_janela = {}     # (exe, titulo) -> segundos
        self.tempo_ocioso_segundos = 0
        self.eventos_arquivo = []      # lista de dicts
        self.jogo_sessoes = []         # {"inicio", "fim", "minutos", "print"}
        self.jogo_ativo_desde = None
        self.jogo_ultima_vez_ativo = None
        self.sistema = {}             # resultado do monitor de erros
        self.programas_abertos = []    # {"programa", "caminho", "aberto_em", "fechado_em", "duracao_min", "tipo", "ainda_aberto"}
        self.processos_vistos = {}     # (pid, create_time) -> registro
        self.primeira_atividade = None  # datetime da primeira amostra com janela ativa
        self.ultima_atividade = None    # datetime da última amostra com janela ativa
        self.programas_conhecidos = set()  # nomes de exe (minúsculos) já vistos
        self.programas_novos = []       # {"programa", "caminho", "primeira_abertura"}
        self.processos_suspeitos = []   # {"programa", "caminho", "motivo", "hora"}
        self.suspeitos_vistos = set()   # (programa, caminho) já registrados (evita repetir)
        self.ram_pico_percentual = 0.0
        self.ram_pico_hora = None

    def resetar_para_novo_dia(self, nova_data):
        """Limpa os contadores diários na virada da meia-noite."""
        self.data_atual = nova_data
        self.tempo_por_app.clear()
        self.tempo_por_janela.clear()
        self.tempo_ocioso_segundos = 0
        self.eventos_arquivo.clear()
        self.jogo_sessoes.clear()
        self.jogo_ativo_desde = None
        self.jogo_ultima_vez_ativo = None
        self.ram_pico_percentual = 0.0
        self.ram_pico_hora = None
        self.primeira_atividade = None
        self.ultima_atividade = None
        self.programas_novos = []
        self.processos_suspeitos = []
        self.suspeitos_vistos = set()
        self.programas_abertos = [
            p for p in self.programas_abertos if p.get("ainda_aberto")
        ]

    def podar_memoria(self):
        """Mantém limitado o que cresce o dia inteiro.

        Deve ser chamado com a trava já adquirida. Descarta os eventos de
        arquivo mais antigos e os programas fechados mais antigos; um
        programa ainda aberto nunca é descartado, senão a duração dele
        apareceria errada no relatório.
        """
        excesso = len(self.eventos_arquivo) - LIMITE_EVENTOS_ARQUIVO
        if excesso > 0:
            del self.eventos_arquivo[:excesso]
        excesso = len(self.programas_abertos) - LIMITE_PROGRAMAS_ABERTOS
        if excesso > 0:
            restantes = []
            for prog in self.programas_abertos:
                if excesso > 0 and not prog.get("ainda_aberto"):
                    excesso -= 1
                    continue
                restantes.append(prog)
            self.programas_abertos = restantes

def carregar_estado_hoje(estado, pasta):
    """Carrega o relatório de hoje se já existir, evitando perda ao reiniciar o PC."""
    hoje = date.today().isoformat()
    caminho_json = pasta / f"relatorio-{hoje}.json"
    if not caminho_json.exists():
        return
    try:
        dados = json.loads(caminho_json.read_text(encoding="utf-8"))
        with estado.trava:
            estado.tempo_por_app = dados.get("tempo_por_app_segundos", {})
            estado.tempo_ocioso_segundos = dados.get("tempo_ocioso_segundos", 0)
            estado.eventos_arquivo = dados.get("arquivos", [])
            estado.jogo_sessoes = dados.get("sessoes_jogo", [])
            for sessao in estado.jogo_sessoes:
                if sessao.get("fim") is None:
                    sessao["fim"] = dados.get("gerado_em", sessao["inicio"])
            estado.programas_abertos = dados.get("programas_abertos_fechados", [])
            for prog in estado.programas_abertos:
                if prog.get("ainda_aberto"):
                    prog["ainda_aberto"] = False
                    prog["fechado_em"] = dados.get("gerado_em", prog["aberto_em"])
            for j in dados.get("janelas_mais_usadas", []):
                estado.tempo_por_janela[(j["app"], j["titulo"])] = j["segundos"]
            primeira = dados.get("primeira_atividade")
            if primeira:
                estado.primeira_atividade = datetime.fromisoformat(primeira)
            ultima = dados.get("ultima_atividade")
            if ultima:
                estado.ultima_atividade = datetime.fromisoformat(ultima)
            estado.programas_novos = dados.get("programas_novos", [])
            estado.processos_suspeitos = dados.get("processos_suspeitos", [])
            estado.suspeitos_vistos = {
                (s.get("programa", "").lower(), s.get("caminho", "").lower())
                for s in estado.processos_suspeitos
            }
            telemetria = dados.get("telemetria_hardware", {})
            estado.ram_pico_percentual = telemetria.get("ram_pico_percentual", 0.0)
            estado.ram_pico_hora = telemetria.get("ram_pico_hora")
        log.info("estado anterior de hoje (%s) carregado com sucesso.", hoje)
    except Exception as erro:
        log.warning("nao consegui carregar estado anterior de hoje: %s", erro)

def formatar_duracao(segundos):
    segundos = int(segundos)
    horas, resto = divmod(segundos, 3600)
    minutos, seg = divmod(resto, 60)
    if horas:
        return f"{horas}h {minutos}min"
    if minutos:
        return f"{minutos}min"
    return f"{seg}s"
