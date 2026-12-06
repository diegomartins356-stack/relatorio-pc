#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
Relatório do PC — ponte de monitoramento para o Google Drive.

O que ele faz:
- Anota qual programa/janela está ativa e quanto tempo você passa em cada um.
- Detecta ociosidade (tempo longe do PC sem teclado/mouse, pausando a contagem).
- Agrupa automaticamente o tempo por categoria (Estudos/Código, Trabalho, Jogos, Navegação).
- Anota qualquer programa aberto e fechado (jogos, emuladores e programas):
  nome, caminho, hora que abriu, hora que fechou e duração.
- Anota arquivos criados, modificados, apagados e movidos nas pastas
  configuradas e nas pastas de programas (C:\Program Files e x86).
- Anota sessões de jogo com início, fim e tempo total.
- Mostra os sites mais visitados, a primeira e a última atividade do dia
  e o tempo total de tela.
- Detecta programas novos (nunca vistos antes) e processos suspeitos, e
  alerta sobre sites impróprios (conteúdo adulto e apostas).
- Mostra as janelas mais usadas, com o título e o tempo de cada uma.
- Monitora saúde do hardware (picos de RAM e espaço livre em C:\) e logs de
  erro do Windows (desligamento inesperado, tela azul e falhas de apps).
- Mantém o estado acumulado no mesmo dia caso o PC seja reiniciado, faz
  o reset automático à meia-noite e gera um consolidado semanal.

O que ele não faz:
- Não registra tecla digitada.
- Não registra senha.
- Não lê o conteúdo dos seus arquivos (só nome, pasta, hora e tamanho).
- Não grava a tela continuamente.
"""

import ctypes
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from collections import Counter
from ctypes import wintypes
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

# ------------------------------------------------------------------
# CONFIGURAÇÃO PADRÃO (mesclada automaticamente com config.json)
# ------------------------------------------------------------------

CONFIG_PADRAO = {
    "intervalo_segundos": 10,
    "intervalo_processos": 5,
    "tempo_ocioso_minutos": 5,
    "pasta_relatorio": "",
    "pastas_observadas": [
        str(Path.home() / "Downloads"),
        str(Path.home() / "Documents"),
        str(Path.home() / "Desktop"),
    ],
    "pastas_programas": [
        r"C:\Program Files",
        r"C:\Program Files (x86)",
    ],
    "jogo_exe": "SeuJogo.exe",
    "historico_navegador": False,
    "print_jogo": False,
    "janela_erros_horas": 24,
    "alerta_ram_percentual": 90,
    "alerta_disco_gb": 15,
    "processos_ignorados_extras": [],
    "palavras_sites_alerta": [
        "porno", "porn", "xxx", "xvideos", "pornhub", "redtube",
        "xhamster", "onlyfans", "hentai", "sexo", "erotico", "camgirl",
        "aposta", "apostas", "cassino", "casino", "bet", "blaze", "bet365",
    ],
    "categorias": {
        "Desenvolvimento & Estudos": [
            "code.exe", "pycharm64.exe", "windowsterminal.exe",
            "cmd.exe", "powershell.exe", "python.exe", "pythonw.exe",
            "ssms.exe", "pgadmin4.exe", "dbeaver.exe", "git-bash.exe",
        ],
        "Trabalho & Escritório": [
            "excel.exe", "winword.exe", "powerpnt.exe", "soffice.bin",
            "teams.exe", "ms-teams.exe", "outlook.exe", "acrobat.exe",
            "acrord32.exe", "foxitpdfreader.exe",
        ],
        "Jogos & Emuladores": [
            "steam.exe", "epicgameslauncher.exe",
            "retroarch.exe", "pcsx2.exe", "dolphin.exe", "rpcs3.exe",
            "yuzu.exe", "ryujinx.exe", "shadps4.exe",
        ],
        "Navegação & Mídia": [
            "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe",
            "opera.exe", "spotify.exe", "vlc.exe", "mpv.exe",
        ],
    },
}

HOME = Path.home()
DIRETORIO_BASE = Path(__file__).resolve().parent
ARQUIVO_CONFIG = DIRETORIO_BASE / "config.json"


def carregar_configuracao():
    """Carrega config.json, preserva ajustes do usuário e adiciona novas chaves padrão."""
    cfg = dict(CONFIG_PADRAO)
    precisa_salvar = False
    if ARQUIVO_CONFIG.exists():
        try:
            lido = json.loads(ARQUIVO_CONFIG.read_text(encoding="utf-8"))
            for chave in CONFIG_PADRAO:
                if chave not in lido:
                    precisa_salvar = True
            cfg.update(lido)
        except Exception as erro:
            print(f"[aviso] erro ao ler config.json, usando padrao: {erro}")
    else:
        precisa_salvar = True

    if precisa_salvar:
        try:
            ARQUIVO_CONFIG.write_text(
                json.dumps(cfg, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass
    return cfg


CFG = carregar_configuracao()

INTERVALO_SEGUNDOS = CFG["intervalo_segundos"]
INTERVALO_PROCESSOS = CFG["intervalo_processos"]
TEMPO_OCIOSO_SEGUNDOS = max(60, int(CFG["tempo_ocioso_minutos"] * 60))
PASTA_RELATORIO = CFG["pasta_relatorio"]
PASTAS_OBSERVADAS = CFG["pastas_observadas"]
PASTAS_PROGRAMAS = CFG["pastas_programas"]
JOGO_EXE = CFG["jogo_exe"]
HISTORICO_NAVEGADOR = CFG["historico_navegador"]
PRINT_JOGO = CFG["print_jogo"]
JANELA_ERROS_HORAS = CFG["janela_erros_horas"]
ALERTA_RAM_PERCENTUAL = CFG["alerta_ram_percentual"]
ALERTA_DISCO_GB = CFG["alerta_disco_gb"]
CATEGORIAS_CONFIG = CFG.get("categorias", CONFIG_PADRAO["categorias"])

# Palavras que disparam o alerta de sites quando aparecem no título ou
# no host de um site visitado. A lista vem do config.json (chave
# "palavras_sites_alerta"); se não existir, usa a lista padrão abaixo.
# A comparação é por palavra inteira (o texto é separado por qualquer
# caractere que não é letra ou número), então "sex" não casa com
# "sexta" nem "bet" com "bet365" (mas "bet365" está na lista).
PALAVRAS_SITES_ALERTA_PADRAO = {
    "porno", "porn", "xxx", "xvideos", "pornhub", "redtube",
    "xhamster", "onlyfans", "hentai", "sexo", "erotico", "camgirl",
    "aposta", "apostas", "cassino", "casino", "bet", "blaze", "bet365",
}
PALAVRAS_SITES_ALERTA = {
    str(p).lower()
    for p in CFG.get("palavras_sites_alerta", PALAVRAS_SITES_ALERTA_PADRAO)
}

# Nomes de executáveis associados a mineração de criptomoeda e outros
# usos suspeitos. Só o nome é verificado, junto com as regras de caminho
# em verificar_processo_suspeito.
EXECUTAVEIS_SUSPEITOS = {
    "xmrig.exe", "minerd.exe", "nicehash.exe", "ethminer.exe",
    "claymore.exe",
}

# Processos do sistema que só podem rodar do caminho legítimo do
# Windows. Se um deles aparecer em outro caminho, é suspeito.
PROCESSOS_SISTEMA_CRITICOS = {
    "svchost.exe", "csrss.exe", "smss.exe", "lsass.exe",
}
CAMINHOS_SISTEMA_LEGITIMOS = (
    "c:\\windows\\system32\\",
    "c:\\windows\\syswow64\\",
)

# Arquivo com os nomes de executáveis já vistos (fica ao lado do
# script, não vai para a pasta de relatórios). Serve para detectar
# programas novos: o que nunca foi visto antes.
ARQUIVO_PROGRAMAS_CONHECIDOS = (
    Path(__file__).resolve().parent / "programas_conhecidos.json"
)

PASTAS_IGNORADAS = {"AppData", "Temp", ".git", "__pycache__", "$Recycle.Bin", "Cache", "Code Cache"}
EXTENSOES_IGNORADAS = {".tmp", ".log", ".cache", ".crdownload", ".part", ".lock", ".etl"}

IDS_DESLIGAMENTO = {6008, 41, 1001, 1074, 6006}

PROCESSOS_IGNORADOS = {
    "svchost.exe", "csrss.exe", "smss.exe", "wininit.exe",
    "winlogon.exe", "services.exe", "lsass.exe", "spoolsv.exe",
    "dwm.exe", "fontdrvhost.exe", "conhost.exe", "dllhost.exe",
    "runtimebroker.exe", "searchindexer.exe", "system", "idle",
    "registry",
} | {p.lower() for p in CFG.get("processos_ignorados_extras", [])}

EMULADORES_CONHECIDOS = {
    "retroarch.exe", "pcsx2.exe", "dolphin.exe", "rpcs3.exe",
    "yuzu.exe", "ryujinx.exe", "citra.exe", "mgba.exe",
    "duckstation.exe", "duckstation-qt.exe", "ppsspp.exe",
    "ppssppwindows64.exe", "cemu.exe", "xenia.exe",
    "desmume.exe", "snes9x.exe", "project64.exe", "melonds.exe",
    "vita3k.exe", "shadps4.exe", "xemu.exe", "flycast.exe",
    "mesen.exe", "bsnes.exe", "fceux.exe",
}

MAPA_EXE_CATEGORIA = {}
for _cat, _exes in CATEGORIAS_CONFIG.items():
    for _exe in _exes:
        MAPA_EXE_CATEGORIA[_exe.lower()] = _cat

try:
    import win32gui
    import win32process
    import psutil
    TEM_WIN32 = True
    ERRO_WIN32 = None
except ImportError as erro:
    TEM_WIN32 = False
    ERRO_WIN32 = erro

try:
    import win32evtlog
    TEM_EVTLOG = True
except ImportError:
    TEM_EVTLOG = False

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer
    TEM_WATCHDOG = True
except ImportError:
    TEM_WATCHDOG = False


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]


def segundos_ocioso():
    """Retorna há quantos segundos o usuário não mexe no mouse ou teclado."""
    try:
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            millis = ctypes.windll.kernel32.GetTickCount() - lii.dwTime
            if millis < 0:
                millis += 2**32
            return millis / 1000.0
    except Exception:
        pass
    return 0.0


def categorizar_app(nome_exe):
    """Retorna a categoria configurada para um executável."""
    nome = (nome_exe or "").lower()
    if nome in MAPA_EXE_CATEGORIA:
        return MAPA_EXE_CATEGORIA[nome]
    if nome == JOGO_EXE.lower() or nome in EMULADORES_CONHECIDOS:
        return "Jogos & Emuladores"
    return "Outros"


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
        print(f"[info] estado anterior de hoje ({hoje}) carregado com sucesso.")
    except Exception as erro:
        print(f"[aviso] nao consegui carregar estado anterior de hoje: {erro}")


def formatar_duracao(segundos):
    segundos = int(segundos)
    horas, resto = divmod(segundos, 3600)
    minutos, seg = divmod(resto, 60)
    if horas:
        return f"{horas}h {minutos}min"
    if minutos:
        return f"{minutos}min"
    return f"{seg}s"


def janela_ativa():
    """Retorna (exe, titulo) da janela em primeiro plano, ou (None, None)."""
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return None, None
        titulo = win32gui.GetWindowText(hwnd) or "(sem titulo)"
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        exe = psutil.Process(pid).name()
        return exe, titulo
    except Exception:
        return None, None


def tirar_print(caminho):
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab()
        img.save(str(caminho))
        return True
    except Exception as erro:
        print(f"[aviso] nao consegui tirar o print: {erro}")
        return False


def fechar_sessao_jogo(estado, pasta, agora):
    """Fecha a sessão do jogo se ele não está ativo há mais de 60 segundos."""
    if estado.jogo_ativo_desde is None or estado.jogo_ultima_vez_ativo is None:
        return
    if (agora - estado.jogo_ultima_vez_ativo).total_seconds() < 60:
        return
    inicio = estado.jogo_ativo_desde
    fim = estado.jogo_ultima_vez_ativo
    minutos = round((fim - inicio).total_seconds() / 60, 1)
    if estado.jogo_sessoes and estado.jogo_sessoes[-1].get("fim") is None:
        sessao = estado.jogo_sessoes[-1]
        sessao["fim"] = fim.isoformat(timespec="seconds")
        sessao["minutos"] = minutos
        if PRINT_JOGO:
            caminho = pasta / f"print-jogo-{fim:%H%M}.png"
            if tirar_print(caminho):
                sessao["print"] = caminho.name
    estado.jogo_ativo_desde = None


def amostrador(estado, pasta, parar):
    """A cada INTERVALO_SEGUNDOS, verifica ociosidade, janela ativa e pico de RAM."""
    while not parar.is_set():
        try:
            exe, titulo = janela_ativa()
            agora = datetime.now()
            ocioso = segundos_ocioso()
            ram_atual = psutil.virtual_memory().percent

            eh_jogo_ou_emulador = bool(
                exe
                and (
                    exe.lower() == JOGO_EXE.lower()
                    or exe.lower() in EMULADORES_CONHECIDOS
                )
            )
            esta_afk = (ocioso >= TEMPO_OCIOSO_SEGUNDOS) and (not eh_jogo_ou_emulador)

            with estado.trava:
                if ram_atual > estado.ram_pico_percentual:
                    estado.ram_pico_percentual = ram_atual
                    estado.ram_pico_hora = agora.strftime("%H:%M")

                if esta_afk:
                    estado.tempo_ocioso_segundos += INTERVALO_SEGUNDOS
                    fechar_sessao_jogo(estado, pasta, agora)
                elif exe:
                    if estado.primeira_atividade is None:
                        estado.primeira_atividade = agora
                    estado.ultima_atividade = agora
                    estado.tempo_por_app[exe] = (
                        estado.tempo_por_app.get(exe, 0) + INTERVALO_SEGUNDOS
                    )
                    chave = (exe, titulo[:120])
                    estado.tempo_por_janela[chave] = (
                        estado.tempo_por_janela.get(chave, 0) + INTERVALO_SEGUNDOS
                    )
                    if exe.lower() == JOGO_EXE.lower():
                        if estado.jogo_ativo_desde is None:
                            estado.jogo_ativo_desde = agora
                            estado.jogo_sessoes.append(
                                {
                                    "inicio": agora.isoformat(timespec="seconds"),
                                    "fim": None,
                                    "minutos": 0,
                                    "print": None,
                                }
                            )
                        estado.jogo_ultima_vez_ativo = agora
                    else:
                        fechar_sessao_jogo(estado, pasta, agora)
                else:
                    fechar_sessao_jogo(estado, pasta, agora)
        except Exception as erro:
            print(f"[aviso] erro no amostrador: {erro}")
        parar.wait(INTERVALO_SEGUNDOS)


def classificar_programa(nome_exe):
    """Classifica um executável: 'jogo', 'emulador' ou 'programa'."""
    nome = (nome_exe or "").lower()
    if nome == JOGO_EXE.lower():
        return "jogo"
    if nome in EMULADORES_CONHECIDOS:
        return "emulador"
    return "programa"


def host_da_url(url):
    """Devolve o host de uma URL em minúsculas, sem o www. inicial."""
    try:
        host = urlparse(url or "").netloc.lower()
    except Exception:
        host = ""
    if host.startswith("www."):
        host = host[4:]
    return host or (url or "").lower()


def palavras_de(texto):
    """Separa o texto em palavras (letras e números), em minúsculas."""
    return {
        p for p in re.split(r"[^0-9a-zà-ú]+", (texto or "").lower()) if p
    }


def verificar_sites_alerta(visitas):
    """Compara os sites visitados hoje com PALAVRAS_SITES_ALERTA.

    Casa por palavra inteira no título ou no host da URL. Retorna a
    lista de visitas que casaram: {"hora", "titulo", "url"}.
    """
    alertas = []
    for visita in visitas:
        palavras = palavras_de(visita.get("titulo")) | palavras_de(
            host_da_url(visita.get("url"))
        )
        if palavras & PALAVRAS_SITES_ALERTA:
            alertas.append(
                {
                    "hora": visita.get("hora") or "",
                    "titulo": visita.get("titulo") or "",
                    "url": visita.get("url") or "",
                }
            )
    return alertas


def carregar_programas_conhecidos():
    """Lê o arquivo com os executáveis já vistos (ou vazio se não existir)."""
    try:
        if ARQUIVO_PROGRAMAS_CONHECIDOS.exists():
            dados = json.loads(
                ARQUIVO_PROGRAMAS_CONHECIDOS.read_text(encoding="utf-8")
            )
            if isinstance(dados, list):
                return {str(nome).lower() for nome in dados}
    except Exception as erro:
        print(f"[aviso] nao consegui ler programas conhecidos: {erro}")
    return set()


def salvar_programas_conhecidos(conhecidos):
    """Grava o arquivo com os executáveis já vistos."""
    try:
        ARQUIVO_PROGRAMAS_CONHECIDOS.write_text(
            json.dumps(sorted(conhecidos), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as erro:
        print(f"[aviso] nao consegui salvar programas conhecidos: {erro}")


def verificar_processo_suspeito(nome, caminho):
    """Devolve o motivo se o processo parecer suspeito, ou None.

    Checagem simples por nome e caminho — NÃO substitui antivírus.
    O Windows Defender continua sendo a proteção real. Regras:
    (a) executável rodando de pasta Temp ou Downloads;
    (b) nome na lista de mineradores conhecidos;
    (c) processo do sistema fora do caminho legítimo do Windows
    (essa regra é verificada à parte, em rastreador_processos,
    porque esses processos são ignorados no rastreio normal).
    """
    nome_lower = (nome or "").lower()
    caminho_lower = (caminho or "").lower()
    if nome_lower in EXECUTAVEIS_SUSPEITOS:
        return "executavel conhecido de mineracao de criptomoeda"
    if caminho_lower:
        partes = caminho_lower.replace("/", "\\").split("\\")
        if "temp" in partes:
            return "executavel rodando de pasta temporaria (Temp)"
        if "downloads" in partes:
            return "executavel rodando da pasta Downloads"
    return None


def rastreador_processos(estado, parar):
    """A cada INTERVALO_PROCESSOS, anota programas abertos e fechados.

    Compara o snapshot atual de processos com o anterior: processo novo
    é 'aberto', processo que sumiu é 'fechado' (com duração). A chave é
    (pid, create_time), então se o Windows reutilizar um pid o processo
    antigo ainda é fechado e o novo é aberto. Processos do sistema
    (PROCESSOS_IGNORADOS) e o próprio script são ignorados. Processos
    que vivem menos que o intervalo podem não ser vistos.
    Também marca programas novos (executáveis nunca vistos antes, salvos
    em programas_conhecidos.json) e processos suspeitos (regras em
    verificar_processo_suspeito; processos do sistema fora do caminho
    legítimo são verificados à parte, antes do filtro de ignorados).
    """
    while not parar.is_set():
        agora = datetime.now()
        try:
            snapshot = {}
            suspeitos_sistema = []
            for proc in psutil.process_iter(["pid", "name", "exe", "create_time"]):
                try:
                    info = proc.info
                    pid = info.get("pid")
                    nome = info.get("name") or ""
                    if not pid or pid == os.getpid():
                        continue
                    nome_lower = nome.lower()
                    inicio = info.get("create_time")
                    aberto_em = (
                        datetime.fromtimestamp(inicio) if inicio else agora
                    )
                    caminho = info.get("exe") or ""
                    if nome_lower in PROCESSOS_IGNORADOS:
                        # Processos do sistema fora do caminho legítimo
                        # são suspeitos mesmo sendo ignorados no rastreio.
                        if (
                            nome_lower in PROCESSOS_SISTEMA_CRITICOS
                            and caminho
                            and not caminho.lower().startswith(
                                CAMINHOS_SISTEMA_LEGITIMOS
                            )
                        ):
                            suspeitos_sistema.append(
                                {
                                    "programa": nome,
                                    "caminho": caminho,
                                    "motivo": "processo do sistema fora do caminho legitimo do Windows",
                                    "hora": aberto_em.isoformat(timespec="seconds"),
                                }
                            )
                        continue
                    chave = (pid, inicio)
                    snapshot[chave] = {
                        "programa": nome,
                        "caminho": caminho,
                        "aberto_em": aberto_em,
                        "tipo": classificar_programa(nome),
                    }
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
            with estado.trava:
                for sus in suspeitos_sistema:
                    chave_sus = (sus["programa"].lower(), sus["caminho"].lower())
                    if chave_sus not in estado.suspeitos_vistos:
                        estado.suspeitos_vistos.add(chave_sus)
                        estado.processos_suspeitos.append(sus)
                for chave, dados in snapshot.items():
                    if chave not in estado.processos_vistos:
                        registro = {
                            "programa": dados["programa"],
                            "caminho": dados["caminho"],
                            "aberto_em": dados["aberto_em"].isoformat(timespec="seconds"),
                            "fechado_em": None,
                            "duracao_min": 0,
                            "tipo": dados["tipo"],
                            "ainda_aberto": True,
                        }
                        estado.programas_abertos.append(registro)
                        estado.processos_vistos[chave] = registro
                        # Programa novo: executável nunca visto antes.
                        nome_lower = dados["programa"].lower()
                        if nome_lower not in estado.programas_conhecidos:
                            estado.programas_conhecidos.add(nome_lower)
                            estado.programas_novos.append(
                                {
                                    "programa": dados["programa"],
                                    "caminho": dados["caminho"],
                                    "primeira_abertura": dados["aberto_em"].isoformat(
                                        timespec="seconds"
                                    ),
                                }
                            )
                            salvar_programas_conhecidos(
                                estado.programas_conhecidos
                            )
                        # Processo suspeito pelas regras de nome/caminho.
                        motivo = verificar_processo_suspeito(
                            dados["programa"], dados["caminho"]
                        )
                        if motivo:
                            chave_sus = (
                                dados["programa"].lower(),
                                dados["caminho"].lower(),
                            )
                            if chave_sus not in estado.suspeitos_vistos:
                                estado.suspeitos_vistos.add(chave_sus)
                                estado.processos_suspeitos.append(
                                    {
                                        "programa": dados["programa"],
                                        "caminho": dados["caminho"],
                                        "motivo": motivo,
                                        "hora": dados["aberto_em"].isoformat(
                                            timespec="seconds"
                                        ),
                                    }
                                )
                for chave in list(estado.processos_vistos):
                    if chave not in snapshot:
                        registro = estado.processos_vistos.pop(chave)
                        fim = agora
                        inicio = datetime.fromisoformat(registro["aberto_em"])
                        registro["fechado_em"] = fim.isoformat(timespec="seconds")
                        registro["duracao_min"] = round(
                            (fim - inicio).total_seconds() / 60, 1
                        )
                        registro["ainda_aberto"] = False
        except Exception as erro:
            print(f"[aviso] erro no rastreador de processos: {erro}")
        parar.wait(INTERVALO_PROCESSOS)


class ManipuladorArquivos(FileSystemEventHandler):
    """Anota arquivos criados, modificados, apagados e movidos."""

    def __init__(self, estado, pasta_relatorio):
        super().__init__()
        self.estado = estado
        self.pasta_relatorio = str(Path(pasta_relatorio).resolve())
        self.ultimo_evento = {}

    def _ignorar(self, caminho):
        p = Path(caminho)
        if set(p.parts) & PASTAS_IGNORADAS:
            return True
        if p.suffix.lower() in EXTENSOES_IGNORADAS:
            return True
        try:
            if str(p.resolve()).startswith(self.pasta_relatorio):
                return True
        except Exception:
            pass
        return False

    def _registrar(self, tipo, caminho, destino=None):
        if self._ignorar(caminho):
            return
        agora = time.time()
        chave = (tipo, caminho)
        if agora - self.ultimo_evento.get(chave, 0) < 5:
            return
        self.ultimo_evento[chave] = agora
        tamanho_kb = None
        try:
            if os.path.isfile(caminho):
                tamanho_kb = round(os.path.getsize(caminho) / 1024, 1)
        except Exception:
            pass
        evento = {
            "hora": datetime.now().isoformat(timespec="seconds"),
            "tipo": tipo,
            "arquivo": os.path.basename(caminho),
            "pasta": os.path.dirname(caminho),
            "tamanho_kb": tamanho_kb,
        }
        if destino:
            evento["destino"] = destino
        with self.estado.trava:
            self.estado.eventos_arquivo.append(evento)

    def on_created(self, event):
        self._registrar("criado", event.src_path)

    def on_modified(self, event):
        if event.is_directory:
            return
        self._registrar("modificado", event.src_path)

    def on_deleted(self, event):
        self._registrar("apagado", event.src_path)

    def on_moved(self, event):
        self._registrar("movido", event.src_path, event.dest_path)


def ler_historico_navegadores():
    """Lê os sites visitados hoje no Chrome e no Edge. Só roda se HISTORICO_NAVEGADOR."""
    origens = {
        "Chrome": HOME / "AppData" / "Local" / "Google" / "Chrome"
        / "User Data" / "Default" / "History",
        "Edge": HOME / "AppData" / "Local" / "Microsoft" / "Edge"
        / "User Data" / "Default" / "History",
    }
    inicio_hoje = datetime.combine(date.today(), datetime.min.time())
    inicio_chromium = int(
        (inicio_hoje - datetime(1601, 1, 1)).total_seconds() * 1_000_000
    )
    visitas = []
    vistos = set()
    for nome, origem in origens.items():
        if not origem.exists():
            continue
        tmp = os.path.join(
            tempfile.gettempdir(), f"relatorio_history_{nome.lower()}.db"
        )
        try:
            shutil.copy2(str(origem), tmp)
        except Exception as erro:
            print(f"[aviso] nao consegui copiar o historico do {nome}: {erro}")
            continue
        try:
            con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
            cur = con.cursor()
            cur.execute(
                "SELECT title, url, last_visit_time FROM urls "
                "WHERE last_visit_time >= ? ORDER BY last_visit_time",
                (inicio_chromium,),
            )
            for titulo, url, ts in cur.fetchall():
                chave = (url, ts)
                if chave in vistos:
                    continue
                vistos.add(chave)
                hora = datetime(1601, 1, 1) + timedelta(microseconds=ts)
                visitas.append(
                    {
                        "hora": hora.isoformat(timespec="seconds"),
                        "titulo": titulo or "",
                        "url": url or "",
                        "navegador": nome,
                    }
                )
            con.close()
        except Exception as erro:
            print(f"[aviso] nao consegui ler o historico do {nome}: {erro}")
        try:
            os.remove(tmp)
        except Exception:
            pass
    visitas.sort(key=lambda v: v["hora"])
    return visitas


def _eventos_log(nome_log, ids, desde, limite=300):
    """Lê eventos recentes de um log do Windows."""
    if not TEM_EVTLOG:
        return []
    eventos = []
    try:
        handle = win32evtlog.OpenEventLog(None, nome_log)
        flags = (
            win32evtlog.EVENTLOG_BACKWARDS_READ
            | win32evtlog.EVENTLOG_SEQUENTIAL_READ
        )
        lidos = 0
        while lidos < limite:
            lote = win32evtlog.ReadEventLog(handle, flags, 0)
            if not lote:
                break
            for ev in lote:
                lidos += 1
                eid = ev.EventID & 0xFFFF
                if eid not in ids:
                    continue
                hora = ev.TimeGenerated
                if getattr(hora, "tzinfo", None) is not None:
                    hora = hora.replace(tzinfo=None)
                if hora < desde:
                    win32evtlog.CloseEventLog(handle)
                    eventos.sort(key=lambda e: e["hora"])
                    return eventos
                try:
                    textos = list(ev.StringInserts or [])
                except Exception:
                    textos = []
                eventos.append({"hora": hora, "id": eid, "textos": textos})
        win32evtlog.CloseEventLog(handle)
    except Exception as erro:
        print(f"[aviso] nao consegui ler o log {nome_log}: {erro}")
    eventos.sort(key=lambda e: e["hora"])
    return eventos


def verificar_desligamento_anterior(pasta):
    """Descobre como foi o desligamento anterior lendo o log do Windows."""
    resultado = {
        "tipo": "sem_dados",
        "descricao": "Nao consegui ler o log do Windows.",
        "hora": None,
        "codigo_tela_azul": None,
        "sessao_anterior_sem_fechar": False,
        "erros_aplicativos": [],
    }
    marcador = pasta / "rodando.flag"
    if marcador.exists():
        resultado["sessao_anterior_sem_fechar"] = True
        try:
            resultado["hora_marcador"] = marcador.read_text(
                encoding="utf-8"
            ).strip()
        except Exception:
            pass
    if not TEM_EVTLOG:
        resultado["descricao"] = (
            "Log do Windows indisponivel (pywin32 sem win32evtlog)."
        )
        return resultado
    agora = datetime.now()
    eventos = _eventos_log(
        "System", IDS_DESLIGAMENTO, agora - timedelta(hours=48)
    )
    if not eventos:
        if resultado["sessao_anterior_sem_fechar"]:
            resultado["tipo"] = "inesperado"
            resultado["descricao"] = (
                "Sessao anterior nao fechou direito (sem detalhe no log)."
            )
        else:
            resultado["descricao"] = (
                "Nenhum evento de desligamento encontrado no log."
            )
        return resultado
    ultimo = eventos[-1]
    if ultimo["id"] in (6008, 41):
        resultado["tipo"] = "inesperado"
        resultado["hora"] = ultimo["hora"].isoformat(timespec="seconds")
        tela_azul = [
            e
            for e in eventos
            if e["id"] == 1001
            and (ultimo["hora"] - e["hora"]).total_seconds() < 600
        ]
        if tela_azul:
            resultado["tipo"] = "tela_azul"
            textos = tela_azul[-1]["textos"]
            resultado["codigo_tela_azul"] = textos[0] if textos else None
            resultado["descricao"] = "Tela azul (BugCheck)."
        else:
            resultado["descricao"] = (
                "Desligamento inesperado (queda de energia ou travamento)."
            )
    elif ultimo["id"] == 1001:
        resultado["tipo"] = "tela_azul"
        resultado["hora"] = ultimo["hora"].isoformat(timespec="seconds")
        textos = ultimo["textos"]
        resultado["codigo_tela_azul"] = textos[0] if textos else None
        resultado["descricao"] = "Tela azul (BugCheck)."
    elif ultimo["id"] in (1074, 6006):
        resultado["tipo"] = "normal"
        resultado["hora"] = ultimo["hora"].isoformat(timespec="seconds")
        resultado["descricao"] = "Desligamento normal."
    else:
        resultado["descricao"] = "Ultimo evento nao e de desligamento."

    erros = _eventos_log(
        "Application", {1000}, agora - timedelta(hours=JANELA_ERROS_HORAS)
    )
    for e in erros[-10:]:
        textos = e["textos"]
        resultado["erros_aplicativos"].append(
            {
                "hora": e["hora"].isoformat(timespec="seconds"),
                "app": textos[0] if len(textos) > 0 else "?",
                "modulo": textos[3] if len(textos) > 3 else "",
                "codigo": textos[4] if len(textos) > 4 else "",
            }
        )
    return resultado


def coletar_telemetria_hardware(ram_pico, ram_pico_hora):
    """Coleta uso de RAM e espaço em disco C:\\ e gera alertas preventivos."""
    ram_atual = psutil.virtual_memory().percent
    if ram_atual > ram_pico:
        ram_pico = ram_atual
        ram_pico_hora = datetime.now().strftime("%H:%M")

    disco_livre_gb = None
    disco_total_gb = None
    try:
        uso_disco = shutil.disk_usage("C:\\")
        disco_livre_gb = round(uso_disco.free / (1024**3), 1)
        disco_total_gb = round(uso_disco.total / (1024**3), 1)
    except Exception:
        pass

    alertas = []
    if ram_pico >= ALERTA_RAM_PERCENTUAL:
        hora_txt = f" as {ram_pico_hora}" if ram_pico_hora else ""
        alertas.append(f"Pico de uso de RAM atingiu {ram_pico}%{hora_txt}.")
    if disco_livre_gb is not None and disco_livre_gb < ALERTA_DISCO_GB:
        alertas.append(
            f"Espaco livre no disco C: esta baixo ({disco_livre_gb} GB livres)."
        )

    return {
        "ram_atual_percentual": ram_atual,
        "ram_pico_percentual": ram_pico,
        "ram_pico_hora": ram_pico_hora,
        "disco_c_livre_gb": disco_livre_gb,
        "disco_c_total_gb": disco_total_gb,
        "alertas": alertas,
    }


def descobrir_pasta_relatorio():
    if PASTA_RELATORIO:
        return Path(PASTA_RELATORIO)
    candidatos = [
        HOME / "Meu Drive",
        HOME / "Google Drive",
        Path("G:/Meu Drive"),
        Path("G:/"),
    ]
    for base in candidatos:
        if base.exists():
            return base / "Relatorio PC"
    print("[aviso] nao achei a pasta do Google Drive.")
    print("        Instale o Google Drive para computador ou ajuste")
    print("        pasta_relatorio no arquivo config.json.")
    print("        Por enquanto vou salvar em ~/Relatorio PC.")
    return HOME / "Relatorio PC"


def gerar_resumo_semanal(pasta):
    """Consolida os últimos 7 dias de relatórios em resumo-semanal.txt e JSON."""
    hoje = date.today()
    dias = [hoje - timedelta(days=i) for i in range(6, -1, -1)]

    total_ativo_seg = 0
    total_ocioso_seg = 0
    total_jogo_min = 0.0
    total_arquivos = 0
    tempo_apps_semana = {}
    tempo_cats_semana = {}
    resumo_dias = []
    incidentes_sistema = []

    for dia in dias:
        dia_str = dia.isoformat()
        arq = pasta / f"relatorio-{dia_str}.json"
        if not arq.exists():
            continue
        try:
            dados = json.loads(arq.read_text(encoding="utf-8"))
        except Exception:
            continue

        apps_dia = dados.get("tempo_por_app_segundos", {})
        ativo_dia = sum(apps_dia.values())
        ocioso_dia = dados.get("tempo_ocioso_segundos", 0)
        jogo_dia = dados.get("tempo_total_jogo_min", 0.0)
        arqs_dia = len(dados.get("arquivos", []))

        total_ativo_seg += ativo_dia
        total_ocioso_seg += ocioso_dia
        total_jogo_min += jogo_dia
        total_arquivos += arqs_dia

        for exe, seg in apps_dia.items():
            tempo_apps_semana[exe] = tempo_apps_semana.get(exe, 0) + seg
            cat = categorizar_app(exe)
            tempo_cats_semana[cat] = tempo_cats_semana.get(cat, 0) + seg

        sis = dados.get("sistema", {})
        if sis.get("tipo") in ("inesperado", "tela_azul"):
            incidentes_sistema.append(
                f"{dia_str}: {sis.get('descricao', sis.get('tipo'))}"
            )

        resumo_dias.append(
            {
                "data": dia_str,
                "ativo_segundos": ativo_dia,
                "ocioso_segundos": ocioso_dia,
                "jogo_min": round(jogo_dia, 1),
                "arquivos": arqs_dia,
            }
        )

    periodo_inicio = dias[0].isoformat()
    periodo_fim = dias[-1].isoformat()

    consolidado = {
        "periodo_inicio": periodo_inicio,
        "periodo_fim": periodo_fim,
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "dias_com_registro": len(resumo_dias),
        "tempo_ativo_total_segundos": total_ativo_seg,
        "tempo_ocioso_total_segundos": total_ocioso_seg,
        "tempo_jogo_total_min": round(total_jogo_min, 1),
        "arquivos_movimentados_total": total_arquivos,
        "tempo_por_categoria_segundos": tempo_cats_semana,
        "tempo_por_app_segundos": tempo_apps_semana,
        "detalhe_por_dia": resumo_dias,
        "incidentes_sistema": incidentes_sistema,
    }
    (pasta / "relatorio-semanal.json").write_text(
        json.dumps(consolidado, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    linhas = [
        f"Resumo Semanal do PC ({periodo_inicio} a {periodo_fim})",
        f"Dias registrados: {len(resumo_dias)} de 7",
        "",
        "Totais da Semana:",
        f"  - Tempo ativo no PC: {formatar_duracao(total_ativo_seg)}",
        f"  - Tempo ocioso (AFK): {formatar_duracao(total_ocioso_seg)}",
        f"  - Tempo de jogo ({JOGO_EXE}): {round(total_jogo_min, 1)} min",
        f"  - Arquivos movimentados: {total_arquivos}",
        "",
        "Tempo por Categoria na Semana:",
    ]
    for cat, seg in sorted(tempo_cats_semana.items(), key=lambda x: -x[1]):
        linhas.append(f"  - {cat}: {formatar_duracao(seg)}")

    linhas.append("")
    linhas.append("Top 15 Programas da Semana:")
    for exe, seg in sorted(tempo_apps_semana.items(), key=lambda x: -x[1])[:15]:
        linhas.append(f"  - {exe}: {formatar_duracao(seg)}")

    linhas.append("")
    linhas.append("Historico Diario:")
    for d in resumo_dias:
        linhas.append(
            f"  - {d['data']}: {formatar_duracao(d['ativo_segundos'])} ativos | "
            f"{formatar_duracao(d['ocioso_segundos'])} AFK | "
            f"{d['jogo_min']} min jogo"
        )

    if incidentes_sistema:
        linhas.append("")
        linhas.append("Incidentes de Sistema na Semana:")
        for inc in incidentes_sistema:
            linhas.append(f"  - {inc}")

    (pasta / "resumo-semanal.txt").write_text("\n".join(linhas), encoding="utf-8")


def escrever_relatorio(estado, pasta):
    pasta.mkdir(parents=True, exist_ok=True)
    hoje = date.today().isoformat()
    agora = datetime.now()
    virou_dia = False

    with estado.trava:
        if estado.data_atual != hoje:
            estado.resetar_para_novo_dia(hoje)
            virou_dia = True
        tempo_app = dict(estado.tempo_por_app)
        tempo_ocioso = estado.tempo_ocioso_segundos
        janelas = sorted(
            (
                {"app": exe, "titulo": titulo, "segundos": seg}
                for (exe, titulo), seg in estado.tempo_por_janela.items()
            ),
            key=lambda x: -x["segundos"],
        )[:20]
        eventos = list(estado.eventos_arquivo)
        sessoes = []
        for sessao in estado.jogo_sessoes:
            copia = dict(sessao)
            if copia.get("fim") is None:
                inicio = datetime.fromisoformat(copia["inicio"])
                copia["minutos"] = round(
                    (agora - inicio).total_seconds() / 60, 1
                )
            sessoes.append(copia)
        sistema = dict(estado.sistema)
        primeira = estado.primeira_atividade
        ultima = estado.ultima_atividade
        novos = list(estado.programas_novos)
        suspeitos = list(estado.processos_suspeitos)
        programas = []
        for prog in estado.programas_abertos:
            copia = dict(prog)
            if copia.get("ainda_aberto"):
                inicio = datetime.fromisoformat(copia["aberto_em"])
                copia["duracao_min"] = round(
                    (agora - inicio).total_seconds() / 60, 1
                )
            programas.append(copia)
        ram_pico = estado.ram_pico_percentual
        ram_pico_hora = estado.ram_pico_hora

    total_ativo_seg = sum(tempo_app.values())
    total_jogo = round(sum(s.get("minutos", 0) for s in sessoes), 1)
    tempo_total_tela_seg = total_ativo_seg
    sites = []
    top_sites = []
    sites_alerta = []
    if HISTORICO_NAVEGADOR:
        sites = ler_historico_navegadores()
        contagem = Counter(
            host_da_url(v.get("url")) for v in sites if v.get("url")
        )
        top_sites = [
            {"host": host, "visitas": n}
            for host, n in contagem.most_common(10)
            if host
        ]
        sites_alerta = verificar_sites_alerta(sites)

    tempo_por_categoria = {}
    for exe, seg in tempo_app.items():
        cat = categorizar_app(exe)
        tempo_por_categoria[cat] = tempo_por_categoria.get(cat, 0) + seg

    telemetria = coletar_telemetria_hardware(ram_pico, ram_pico_hora)

    relatorio = {
        "data": hoje,
        "gerado_em": agora.isoformat(timespec="seconds"),
        "tempo_ativo_total_segundos": total_ativo_seg,
        "tempo_ocioso_segundos": tempo_ocioso,
        "tempo_por_categoria_segundos": tempo_por_categoria,
        "tempo_por_app_segundos": tempo_app,
        "janelas_mais_usadas": janelas,
        "sessoes_jogo": sessoes,
        "tempo_total_jogo_min": total_jogo,
        "arquivos": eventos,
        "programas_abertos_fechados": programas,
        "telemetria_hardware": telemetria,
        "sistema": sistema,
        "primeira_atividade": primeira.isoformat(timespec="seconds") if primeira else None,
        "ultima_atividade": ultima.isoformat(timespec="seconds") if ultima else None,
        "tempo_total_tela_min": round(tempo_total_tela_seg / 60, 1),
        "programas_novos": novos,
        "processos_suspeitos": suspeitos,
        "top_sites": top_sites,
        "sites_alerta": sites_alerta,
    }
    if HISTORICO_NAVEGADOR:
        relatorio["sites_navegadores"] = sites

    caminho_json = pasta / f"relatorio-{hoje}.json"
    caminho_json.write_text(
        json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    linhas = [
        f"Relatorio do PC — {hoje}",
        f"Gerado as {agora:%H:%M}",
        f"Tempo ativo: {formatar_duracao(total_ativo_seg)} | Tempo ocioso (AFK): {formatar_duracao(tempo_ocioso)}",
        "",
    ]
    if primeira and ultima:
        linhas.append(
            f"Primeira atividade: {primeira:%H:%M}, "
            f"ultima atividade: {ultima:%H:%M}, "
            f"tempo total de tela: {formatar_duracao(tempo_total_tela_seg)}"
        )
        linhas.append("")
    linhas.append("Tempo por categoria:")
    for cat, seg in sorted(tempo_por_categoria.items(), key=lambda x: -x[1]):
        linhas.append(f"  - {cat}: {formatar_duracao(seg)}")

    linhas.append("")
    linhas.append("Tempo por programa:")
    for exe, seg in sorted(tempo_app.items(), key=lambda x: -x[1])[:15]:
        linhas.append(f"  - {exe}: {formatar_duracao(seg)}")
    linhas.append("")
    linhas.append("Janelas mais usadas:")
    if janelas:
        for janela in janelas[:10]:
            titulo = janela["titulo"]
            if len(titulo) > 80:
                titulo = titulo[:77] + "..."
            linhas.append(
                f"  - {titulo} ({janela['app']}): "
                f"{formatar_duracao(janela['segundos'])}"
            )
    else:
        linhas.append("  - Nenhuma janela registrada ainda.")
    linhas.append("")
    linhas.append(f"Tempo de jogo ({JOGO_EXE}): {total_jogo} min")
    for sessao in sessoes:
        fim = sessao.get("fim") or "agora"
        linhas.append(
            f"  - {sessao['inicio'][11:16]} ate {fim[11:16] if fim != 'agora' else fim} "
            f"({sessao['minutos']} min)"
        )

    linhas.append("")
    linhas.append("Programas abertos e fechados hoje:")
    if programas:
        for prog in programas[-30:]:
            aberto = prog["aberto_em"][11:16]
            if prog["ainda_aberto"]:
                linhas.append(
                    f"  - {prog['programa']} [{prog['tipo']}] aberto as {aberto} "
                    f"(ainda aberto, {prog['duracao_min']} min)"
                )
            else:
                fechado = (prog["fechado_em"] or "")[11:16]
                linhas.append(
                    f"  - {prog['programa']} [{prog['tipo']}] {aberto} ate {fechado} "
                    f"({prog['duracao_min']} min)"
                )
    else:
        linhas.append("  - Nenhum programa registrado ainda.")
    linhas.append("")
    linhas.append("Programas novos hoje:")
    if novos:
        for novo in novos:
            linhas.append(
                f"  - {novo['programa']} ({novo['caminho']}) — "
                f"primeira abertura {novo['primeira_abertura'][11:16]}"
            )
    else:
        linhas.append("  - Nenhum programa novo hoje.")
    linhas.append("")
    if suspeitos:
        linhas.append("Atenção — processos suspeitos:")
        for sus in suspeitos:
            linhas.append(
                f"  - {sus['programa']} ({sus['caminho']}) — {sus['motivo']} "
                f"({sus['hora'][11:16]})"
            )
        linhas.append("")
    linhas.append(f"Arquivos mexidos hoje: {len(eventos)}")
    for tipo in ("criado", "modificado", "apagado", "movido"):
        do_tipo = [e for e in eventos if e["tipo"] == tipo]
        if not do_tipo:
            continue
        linhas.append(f"  {tipo.capitalize()}s: {len(do_tipo)}")
        for evento in do_tipo[-10:]:
            linhas.append(
                f"    - {evento['hora'][11:19]} {evento['arquivo']} "
                f"({evento['pasta']})"
            )

    linhas.append("")
    linhas.append("Saude do Hardware & Sistema:")
    disco_txt = (
        f"{telemetria['disco_c_livre_gb']} GB livres de {telemetria['disco_c_total_gb']} GB"
        if telemetria["disco_c_livre_gb"] is not None
        else "indisponivel"
    )
    pico_txt = (
        f"{telemetria['ram_pico_percentual']}% (as {telemetria['ram_pico_hora']})"
        if telemetria["ram_pico_hora"]
        else f"{telemetria['ram_pico_percentual']}%"
    )
    linhas.append(f"  - RAM atual: {telemetria['ram_atual_percentual']}% | Pico hoje: {pico_txt}")
    linhas.append(f"  - Disco C: {disco_txt}")
    for alerta in telemetria["alertas"]:
        linhas.append(f"  - [ALERTA] {alerta}")

    linhas.append(f"  - Desligamento anterior: {sistema.get('descricao', 'sem dados')}")
    if sistema.get("hora"):
        linhas.append(f"    hora: {sistema['hora']}")
    if sistema.get("codigo_tela_azul"):
        linhas.append(f"    codigo da tela azul: {sistema['codigo_tela_azul']}")
    if sistema.get("sessao_anterior_sem_fechar"):
        linhas.append("    (a sessao anterior do script nao fechou direito)")
    erros_app = sistema.get("erros_aplicativos") or []
    if erros_app:
        linhas.append(
            f"  - Programas que fecharam com erro (ultimas {JANELA_ERROS_HORAS}h): {len(erros_app)}"
        )
        for err in erros_app[-10:]:
            linhas.append(
                f"    - {err['hora'][11:19]} {err['app']} {err.get('codigo', '')}"
            )
    else:
        linhas.append(
            f"  - Nenhum programa fechou com erro nas ultimas {JANELA_ERROS_HORAS}h."
        )

    if HISTORICO_NAVEGADOR:
        linhas.append("")
        linhas.append(f"Sites visitados hoje: {len(sites)}")
        if top_sites:
            linhas.append("Sites mais visitados:")
            for item in top_sites:
                linhas.append(f"  - {item['host']}: {item['visitas']}")
        if sites_alerta:
            linhas.append("Sites em alerta:")
            for alerta in sites_alerta:
                titulo = alerta["titulo"] or alerta["url"]
                linhas.append(
                    f"  - {alerta['hora'][11:16]} {titulo} ({alerta['url']})"
                )

    caminho_txt = pasta / f"resumo-{hoje}.txt"
    caminho_txt.write_text("\n".join(linhas), encoding="utf-8")

    status = (
        f"Ultima atualizacao: {agora:%d/%m/%Y %H:%M:%S}\n"
        f"Tempo ativo hoje: {formatar_duracao(total_ativo_seg)}\n"
        f"Tempo ocioso hoje: {formatar_duracao(tempo_ocioso)}\n"
        f"Programas hoje: {len(tempo_app)}\n"
        f"Arquivos registrados hoje: {len(eventos)}\n"
        f"Tempo de jogo hoje: {total_jogo} min\n"
        f"Pico RAM hoje: {telemetria['ram_pico_percentual']}% | Disco C livre: {telemetria['disco_c_livre_gb']} GB\n"
    )
    (pasta / "status.txt").write_text(status, encoding="utf-8")

    if virou_dia:
        gerar_resumo_semanal(pasta)


def escritor(estado, pasta, parar):
    """Escreve o relatório diário a cada 60s e atualiza o semanal a cada 30 min."""
    ciclos = 0
    while not parar.is_set():
        try:
            escrever_relatorio(estado, pasta)
            ciclos += 1
            if ciclos >= 30:
                gerar_resumo_semanal(pasta)
                ciclos = 0
        except Exception as erro:
            print(f"[aviso] erro ao escrever relatorio: {erro}")
        parar.wait(60)


def main():
    if sys.platform != "win32":
        print("Este script foi feito para Windows.")
        return 1
    if not TEM_WIN32:
        print("Faltam bibliotecas. Instale com:")
        print("    pip install -r requirements.txt")
        print(f"Detalhe: {ERRO_WIN32}")
        return 1

    pasta = descobrir_pasta_relatorio()
    pasta.mkdir(parents=True, exist_ok=True)

    sistema = verificar_desligamento_anterior(pasta)
    try:
        (pasta / "rodando.flag").write_text(
            datetime.now().isoformat(timespec="seconds"), encoding="utf-8"
        )
    except Exception:
        pass

    estado = Estado()
    estado.sistema = sistema
    estado.programas_conhecidos = carregar_programas_conhecidos()
    carregar_estado_hoje(estado, pasta)
    gerar_resumo_semanal(pasta)
    parar = threading.Event()

    observadores = []
    if TEM_WATCHDOG:
        for caminho in PASTAS_OBSERVADAS:
            if not os.path.isdir(caminho):
                print(f"[aviso] pasta nao existe, ignorando: {caminho}")
                continue
            obs = Observer()
            obs.schedule(ManipuladorArquivos(estado, pasta), caminho, recursive=True)
            obs.start()
            observadores.append(obs)
        for caminho in PASTAS_PROGRAMAS:
            if not os.path.isdir(caminho):
                print(f"[aviso] pasta nao existe, ignorando: {caminho}")
                continue
            obs = Observer()
            obs.schedule(ManipuladorArquivos(estado, pasta), caminho, recursive=True)
            obs.start()
            observadores.append(obs)
    else:
        print("[aviso] watchdog nao instalado: arquivos nao serao observados.")
        print("        Rode: pip install watchdog")

    t_amostra = threading.Thread(
        target=amostrador, args=(estado, pasta, parar), daemon=True
    )
    t_amostra.start()
    t_processos = threading.Thread(
        target=rastreador_processos, args=(estado, parar), daemon=True
    )
    t_processos.start()
    t_escrita = threading.Thread(
        target=escritor, args=(estado, pasta, parar), daemon=True
    )
    t_escrita.start()

    print("Relatorio do PC rodando. Pressione Ctrl+C para parar.")
    print(f"Relatorios em: {pasta}")
    print(f"Deteccao de ociosidade: {CFG['tempo_ocioso_minutos']} min sem interacao")
    print("Monitorando programas, categorias, hardware, jogo e arquivos em:")
    for caminho in PASTAS_OBSERVADAS:
        print(f"  - {caminho}")
    for caminho in PASTAS_PROGRAMAS:
        print(f"  - {caminho} (programas)")
    print(f"Desligamento anterior: {sistema.get('descricao', 'sem dados')}")
    print("Nunca registra tecla digitada, senha ou conteudo de arquivo.")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nParando... escrevendo relatorio final.")
    parar.set()
    for obs in observadores:
        obs.stop()
        obs.join()
    t_amostra.join()
    t_processos.join()
    t_escrita.join()
    try:
        escrever_relatorio(estado, pasta)
        gerar_resumo_semanal(pasta)
    except Exception as erro:
        print(f"[aviso] erro no relatorio final: {erro}")
    try:
        (pasta / "rodando.flag").unlink(missing_ok=True)
    except Exception:
        pass
    print("Pronto. Relatorio final salvo.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
