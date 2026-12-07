"""APIs do Windows: ociosidade e Event Log."""
import ctypes
from ctypes import wintypes
from datetime import datetime, timedelta

from .config import (
    HISTORICO_MAX_EVENTOS_LOG,
    IDS_DESLIGAMENTO,
    JANELA_ERROS_HORAS,
)
from .io_utils import log

try:
    import win32evtlog
    TEM_EVTLOG = True
except ImportError:
    TEM_EVTLOG = False

class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]

def _tick_count_ms():
    """Retorna o contador de milissegundos desde o boot, como 64 bits.

    GetTickCount() estoura em ~49,7 dias e voltava negativo depois disso.
    GetTickCount64() não estoura, mas o dwTime do GetLastInputInfo continua
    tendo só 32 bits, então a conta é feita com a máscara de 32 bits.
    """
    kernel32 = ctypes.windll.kernel32
    kernel32.GetTickCount64.restype = ctypes.c_ulonglong
    kernel32.GetTickCount64.argtypes = []
    return kernel32.GetTickCount64()

def segundos_ocioso():
    """Retorna há quantos segundos o usuário não mexe no mouse ou teclado."""
    try:
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            agora_ms = _tick_count_ms() & 0xFFFFFFFF
            millis = (agora_ms - lii.dwTime) & 0xFFFFFFFF
            return millis / 1000.0
    except Exception:
        pass
    return 0.0

def _eventos_log(nome_log, ids, desde, max_eventos=HISTORICO_MAX_EVENTOS_LOG):
    """Lê eventos recentes de um log do Windows.

    Lote 2: o handle é sempre fechado no `finally` e a varredura para
    quando sai da janela de tempo, não quando junta N eventos filtrados.
    Era esse o furo: em um log movimentado, o limite antigo de 300
    eventos acabava consumido por eventos irrelevantes e os eventos
    antigos do desligamento nunca chegavam a ser lidos.
    """
    if not TEM_EVTLOG:
        return []
    eventos = []
    handle = None
    try:
        handle = win32evtlog.OpenEventLog(None, nome_log)
        flags = (
            win32evtlog.EVENTLOG_BACKWARDS_READ
            | win32evtlog.EVENTLOG_SEQUENTIAL_READ
        )
        lidos = 0
        while lidos < max_eventos:
            lote = win32evtlog.ReadEventLog(handle, flags, 0)
            if not lote:
                break
            fora_da_janela = False
            for ev in lote:
                lidos += 1
                hora = ev.TimeGenerated
                if getattr(hora, "tzinfo", None) is not None:
                    hora = hora.replace(tzinfo=None)
                # A leitura é de trás para frente: ao passar do início da
                # janela, todo o resto é mais antigo e pode ser descartado.
                if hora < desde:
                    fora_da_janela = True
                    break
                eid = ev.EventID & 0xFFFF
                if eid not in ids:
                    continue
                try:
                    textos = list(ev.StringInserts or [])
                except Exception:
                    textos = []
                eventos.append({"hora": hora, "id": eid, "textos": textos})
            if fora_da_janela:
                break
    except Exception as erro:
        log.warning("nao consegui ler o log %s: %s", nome_log, erro)
    finally:
        if handle is not None:
            try:
                win32evtlog.CloseEventLog(handle)
            except Exception:
                pass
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
