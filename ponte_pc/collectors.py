"""Coletores: processos, navegador, hardware e atividade."""
import json
import os
import shutil
import sqlite3
import tempfile
import time
from datetime import date, datetime, timedelta

from .config import (
    ALERTA_DISCO_GB,
    ALERTA_RAM_PERCENTUAL,
    ARQUIVO_PROGRAMAS_CONHECIDOS,
    CAMINHOS_SISTEMA_LEGITIMOS,
    EMULADORES_CONHECIDOS,
    EXECUTAVEIS_SUSPEITOS,
    HISTORICO_INTERVALO_SEGUNDOS,
    HISTORICO_NAVEGADOR,
    HOME,
    INTERVALO_PROCESSOS,
    INTERVALO_SEGUNDOS,
    JOGO_EXE,
    MAPA_EXE_CATEGORIA,
    PRINT_JOGO,
    PROCESSOS_IGNORADOS,
    PROCESSOS_SISTEMA_CRITICOS,
    TEMPO_OCIOSO_SEGUNDOS,
)
from .io_utils import escrever_atomico, log
from .win_api import segundos_ocioso

try:
    import win32gui
    import win32process
    TEM_WIN32 = True
    ERRO_WIN32 = None
except ImportError as erro:
    TEM_WIN32 = False
    ERRO_WIN32 = erro

# Importado fora do bloco do pywin32: a telemetria de RAM também é usada na
# geração do relatório, que não depende das janelas do Windows.
try:
    import psutil
except ImportError:
    psutil = None

def categorizar_app(nome_exe):
    """Retorna a categoria configurada para um executável."""
    nome = (nome_exe or "").lower()
    if nome in MAPA_EXE_CATEGORIA:
        return MAPA_EXE_CATEGORIA[nome]
    if nome == JOGO_EXE.lower() or nome in EMULADORES_CONHECIDOS:
        return "Jogos & Emuladores"
    return "Outros"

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
        log.warning("nao consegui tirar o print: %s", erro)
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
            log.error("erro no amostrador: %s", erro)
        parar.wait(INTERVALO_SEGUNDOS)

def classificar_programa(nome_exe):
    """Classifica um executável: 'jogo', 'emulador' ou 'programa'."""
    nome = (nome_exe or "").lower()
    if nome == JOGO_EXE.lower():
        return "jogo"
    if nome in EMULADORES_CONHECIDOS:
        return "emulador"
    return "programa"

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
        log.warning("nao consegui ler programas conhecidos: %s", erro)
    return set()


def salvar_programas_conhecidos(conhecidos):
    """Grava o arquivo com os executáveis já vistos."""
    try:
        escrever_atomico(
            ARQUIVO_PROGRAMAS_CONHECIDOS,
            json.dumps(sorted(conhecidos), ensure_ascii=False, indent=2),
        )
    except Exception as erro:
        log.warning("nao consegui salvar programas conhecidos: %s", erro)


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
            for proc in psutil.process_iter(["pid", "name", "create_time"]):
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
                    # O caminho (exe) só é lido quando realmente importa:
                    # processos ignorados comuns nem tocam no campo.
                    if nome_lower in PROCESSOS_IGNORADOS:
                        # Processos do sistema fora do caminho legítimo
                        # são suspeitos mesmo sendo ignorados no rastreio.
                        if nome_lower not in PROCESSOS_SISTEMA_CRITICOS:
                            continue
                        try:
                            caminho = proc.exe() or ""
                        except (
                            psutil.NoSuchProcess,
                            psutil.AccessDenied,
                            psutil.ZombieProcess,
                        ):
                            caminho = ""
                        if (
                            caminho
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
                    try:
                        caminho = proc.exe() or ""
                    except (
                        psutil.NoSuchProcess,
                        psutil.AccessDenied,
                        psutil.ZombieProcess,
                    ):
                        caminho = ""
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
                estado.podar_memoria()
        except Exception as erro:
            log.error("erro no rastreador de processos: %s", erro)
        parar.wait(INTERVALO_PROCESSOS)

_HISTORICO_CACHE = {
    "dia": None,
    "proxima_verificacao": 0.0,
    "assinaturas": {},   # navegador -> (mtime_ns, tamanho) já lido
    "ultimo_ts": {},     # navegador -> maior last_visit_time já lido
    "chaves": set(),     # (navegador, url, ts) já contabilizados
    "visitas": [],       # acumulado do dia
}


def ler_historico_navegadores(forcar=False):
    """Lê os sites visitados hoje no Chrome e no Edge. Só roda se HISTORICO_NAVEGADOR.

    Lote 2: o arquivo History só é copiado/lido quando o mtime ou o tamanho
    mudam de verdade, no máximo uma vez a cada HISTORICO_INTERVALO_SEGUNDOS,
    e a consulta pede apenas visitas a partir do último timestamp lido.
    """
    if not HISTORICO_NAVEGADOR:
        return []
    origens = {
        "Chrome": HOME / "AppData" / "Local" / "Google" / "Chrome"
        / "User Data" / "Default" / "History",
        "Edge": HOME / "AppData" / "Local" / "Microsoft" / "Edge"
        / "User Data" / "Default" / "History",
    }
    hoje = date.today().isoformat()
    if _HISTORICO_CACHE["dia"] != hoje:
        _HISTORICO_CACHE.update(
            dia=hoje,
            proxima_verificacao=0.0,
            assinaturas={},
            ultimo_ts={},
            chaves=set(),
            visitas=[],
        )
    agora_mono = time.monotonic()
    if not forcar and agora_mono < _HISTORICO_CACHE["proxima_verificacao"]:
        return list(_HISTORICO_CACHE["visitas"])
    _HISTORICO_CACHE["proxima_verificacao"] = (
        agora_mono + HISTORICO_INTERVALO_SEGUNDOS
    )

    inicio_hoje = datetime.combine(date.today(), datetime.min.time())
    inicio_chromium = int(
        (inicio_hoje - datetime(1601, 1, 1)).total_seconds() * 1_000_000
    )
    for nome, origem in origens.items():
        if not origem.exists():
            continue
        try:
            st = origem.stat()
            assinatura = (st.st_mtime_ns, st.st_size)
        except OSError as erro:
            log.warning("nao consegui ver o historico do %s: %s", nome, erro)
            continue
        if _HISTORICO_CACHE["assinaturas"].get(nome) == assinatura:
            continue  # nada mudou desde a última leitura
        tmp = os.path.join(
            tempfile.gettempdir(), f"relatorio_history_{nome.lower()}.db"
        )
        try:
            shutil.copy2(str(origem), tmp)
        except Exception as erro:
            log.warning("nao consegui copiar o historico do %s: %s", nome, erro)
            continue
        try:
            limite = max(
                inicio_chromium, _HISTORICO_CACHE["ultimo_ts"].get(nome, 0)
            )
            con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
            try:
                cur = con.cursor()
                cur.execute(
                    "SELECT title, url, last_visit_time FROM urls "
                    "WHERE last_visit_time >= ? ORDER BY last_visit_time",
                    (limite,),
                )
                for titulo, url, ts in cur.fetchall():
                    chave = (nome, url, ts)
                    if chave in _HISTORICO_CACHE["chaves"]:
                        continue
                    _HISTORICO_CACHE["chaves"].add(chave)
                    hora = datetime(1601, 1, 1) + timedelta(microseconds=ts)
                    _HISTORICO_CACHE["visitas"].append(
                        {
                            "hora": hora.isoformat(timespec="seconds"),
                            "titulo": titulo or "",
                            "url": url or "",
                            "navegador": nome,
                        }
                    )
                    if ts > _HISTORICO_CACHE["ultimo_ts"].get(nome, 0):
                        _HISTORICO_CACHE["ultimo_ts"][nome] = ts
            finally:
                con.close()
            _HISTORICO_CACHE["assinaturas"][nome] = assinatura
        except Exception as erro:
            log.warning("nao consegui ler o historico do %s: %s", nome, erro)
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass
    return sorted(_HISTORICO_CACHE["visitas"], key=lambda v: v["hora"])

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
