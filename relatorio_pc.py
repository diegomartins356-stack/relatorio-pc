#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Relatório do PC — ponte de monitoramento para o Google Drive.

O que ele faz:
- Anota qual programa/janela está ativa e quanto tempo você passa em cada um.
- Anota qualquer programa aberto e fechado (jogos, emuladores e programas):
  nome, caminho, hora que abriu, hora que fechou e duração.
- Anota arquivos criados, modificados, apagados e movidos nas pastas
  configuradas e nas pastas de programas (C:\Program Files e x86).
- Anota sessões de jogo com início, fim e tempo total.
- Monitora erros do Windows: lê o log do sistema na inicialização para
  identificar desligamento inesperado ou tela azul, e lista erros recentes.
- Mantém o estado acumulado no mesmo dia caso o PC seja reiniciado e faz
  o reset automático na virada da meia-noite.
- Salva um relatório diário (JSON + resumo em texto) na pasta configurada.

O que ele NUNCA faz:
- Não registra tecla digitada.
- Não registra senha.
- Não lê o conteúdo dos seus arquivos (só nome, pasta, hora e tamanho).
- Não grava a tela continuamente.
"""

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

# ------------------------------------------------------------------
# CONFIGURAÇÃO PADRÃO (pode ser sobrescrita pelo arquivo config.json)
# ------------------------------------------------------------------

CONFIG_PADRAO = {
    "intervalo_segundos": 10,
    "intervalo_processos": 5,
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
    "jogo_exe": "PBZ.exe",
    "historico_navegador": True,
    "print_jogo": False,
    "janela_erros_horas": 24,
    "processos_ignorados_extras": [],
}

HOME = Path.home()
DIRETORIO_BASE = Path(__file__).resolve().parent
ARQUIVO_CONFIG = DIRETORIO_BASE / "config.json"


def carregar_configuracao():
    """Carrega config.json se existir; caso contrário, cria um modelo e usa o padrão."""
    cfg = dict(CONFIG_PADRAO)
    if ARQUIVO_CONFIG.exists():
        try:
            lido = json.loads(ARQUIVO_CONFIG.read_text(encoding="utf-8"))
            cfg.update(lido)
        except Exception as erro:
            print(f"[aviso] erro ao ler config.json, usando padrao: {erro}")
    else:
        try:
            ARQUIVO_CONFIG.write_text(
                json.dumps(CONFIG_PADRAO, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass
    return cfg


CFG = carregar_configuracao()

INTERVALO_SEGUNDOS = CFG["intervalo_segundos"]
INTERVALO_PROCESSOS = CFG["intervalo_processos"]
PASTA_RELATORIO = CFG["pasta_relatorio"]
PASTAS_OBSERVADAS = CFG["pastas_observadas"]
PASTAS_PROGRAMAS = CFG["pastas_programas"]
JOGO_EXE = CFG["jogo_exe"]
HISTORICO_NAVEGADOR = CFG["historico_navegador"]
PRINT_JOGO = CFG["print_jogo"]
JANELA_ERROS_HORAS = CFG["janela_erros_horas"]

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


class Estado:
    """Tudo que foi observado hoje, guardado com trava para as threads."""

    def __init__(self):
        self.trava = threading.Lock()
        self.data_atual = date.today().isoformat()
        self.tempo_por_app = {}        # exe -> segundos
        self.tempo_por_janela = {}     # (exe, titulo) -> segundos
        self.eventos_arquivo = []      # lista de dicts
        self.jogo_sessoes = []         # {"inicio", "fim", "minutos", "print"}
        self.jogo_ativo_desde = None
        self.jogo_ultima_vez_ativo = None
        self.sistema = {}             # resultado do monitor de erros
        self.programas_abertos = []    # {"programa", "caminho", "aberto_em", "fechado_em", "duracao_min", "tipo", "ainda_aberto"}
        self.processos_vistos = {}     # (pid, create_time) -> registro

    def resetar_para_novo_dia(self, nova_data):
        """Limpa os contadores diários na virada da meia-noite."""
        self.data_atual = nova_data
        self.tempo_por_app.clear()
        self.tempo_por_janela.clear()
        self.eventos_arquivo.clear()
        self.jogo_sessoes.clear()
        self.jogo_ativo_desde = None
        self.jogo_ultima_vez_ativo = None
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
    """A cada INTERVALO_SEGUNDOS, anota a janela ativa."""
    while not parar.is_set():
        try:
            exe, titulo = janela_ativa()
            agora = datetime.now()
            with estado.trava:
                if exe:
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


def rastreador_processos(estado, parar):
    """A cada INTERVALO_PROCESSOS, anota programas abertos e fechados."""
    while not parar.is_set():
        agora = datetime.now()
        try:
            snapshot = {}
            for proc in psutil.process_iter(["pid", "name", "exe", "create_time"]):
                try:
                    info = proc.info
                    pid = info.get("pid")
                    nome = info.get("name") or ""
                    if not pid or pid == os.getpid():
                        continue
                    if nome.lower() in PROCESSOS_IGNORADOS:
                        continue
                    inicio = info.get("create_time")
                    aberto_em = (
                        datetime.fromtimestamp(inicio) if inicio else agora
                    )
                    chave = (pid, inicio)
                    snapshot[chave] = {
                        "programa": nome,
                        "caminho": info.get("exe") or "",
                        "aberto_em": aberto_em,
                        "tipo": classificar_programa(nome),
                    }
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
            with estado.trava:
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
            tempfile.gettempdir(), f"muse_history_{nome.lower()}.db"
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
            return base / "Muse - Relatorio PC"
    print("[aviso] nao achei a pasta do Google Drive.")
    print("        Instale o Google Drive para computador ou ajuste")
    print("        pasta_relatorio no arquivo config.json.")
    print("        Por enquanto vou salvar em ~/Muse - Relatorio PC.")
    return HOME / "Muse - Relatorio PC"


def escrever_relatorio(estado, pasta):
    pasta.mkdir(parents=True, exist_ok=True)
    hoje = date.today().isoformat()
    agora = datetime.now()
    with estado.trava:
        if estado.data_atual != hoje:
            estado.resetar_para_novo_dia(hoje)
        tempo_app = dict(estado.tempo_por_app)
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
        programas = []
        for prog in estado.programas_abertos:
            copia = dict(prog)
            if copia.get("ainda_aberto"):
                inicio = datetime.fromisoformat(copia["aberto_em"])
                copia["duracao_min"] = round(
                    (agora - inicio).total_seconds() / 60, 1
                )
            programas.append(copia)
    total_jogo = round(sum(s.get("minutos", 0) for s in sessoes), 1)

    relatorio = {
        "data": hoje,
        "gerado_em": agora.isoformat(timespec="seconds"),
        "tempo_por_app_segundos": tempo_app,
        "janelas_mais_usadas": janelas,
        "sessoes_jogo": sessoes,
        "tempo_total_jogo_min": total_jogo,
        "arquivos": eventos,
        "programas_abertos_fechados": programas,
        "sistema": sistema,
    }
    if HISTORICO_NAVEGADOR:
        relatorio["sites_navegadores"] = ler_historico_navegadores()

    caminho_json = pasta / f"relatorio-{hoje}.json"
    caminho_json.write_text(
        json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    linhas = [
        f"Relatorio do PC — {hoje}",
        f"Gerado as {agora:%H:%M}",
        "",
        "Tempo por programa:",
    ]
    for exe, seg in sorted(tempo_app.items(), key=lambda x: -x[1])[:15]:
        linhas.append(f"  - {exe}: {formatar_duracao(seg)}")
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
    linhas.append("Sistema:")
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
        linhas.append(
            f"Sites visitados hoje: {len(relatorio['sites_navegadores'])}"
        )
    caminho_txt = pasta / f"resumo-{hoje}.txt"
    caminho_txt.write_text("\n".join(linhas), encoding="utf-8")

    status = (
        f"Ultima atualizacao: {agora:%d/%m/%Y %H:%M:%S}\n"
        f"Programas hoje: {len(tempo_app)}\n"
        f"Arquivos registrados hoje: {len(eventos)}\n"
        f"Tempo de jogo hoje: {total_jogo} min\n"
        f"Programas abertos hoje: {len(programas)}\n"
    )
    (pasta / "status.txt").write_text(status, encoding="utf-8")


def escritor(estado, pasta, parar):
    """Escreve o relatório a cada 60 segundos."""
    while not parar.is_set():
        try:
            escrever_relatorio(estado, pasta)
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
    carregar_estado_hoje(estado, pasta)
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
    print("Monitorando programas abertos/fechados, jogo e arquivos em:")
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
