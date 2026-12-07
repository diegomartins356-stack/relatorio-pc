"""Geração dos relatórios diário, semanal e status."""
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

from .collectors import (
    categorizar_app,
    coletar_telemetria_hardware,
    ler_historico_navegadores,
)
from .config import (
    HISTORICO_NAVEGADOR,
    JANELA_ERROS_HORAS,
    JOGO_EXE,
    PALAVRAS_SITES_ALERTA,
)
from .io_utils import escrever_atomico, log
from .state import formatar_duracao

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
    escrever_atomico(
        pasta / "relatorio-semanal.json",
        json.dumps(consolidado, ensure_ascii=False, indent=2),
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

    escrever_atomico(pasta / "resumo-semanal.txt", "\n".join(linhas))

def escrever_relatorio(estado, pasta):
    """Grava o relatório do dia e fecha o dia anterior na virada da meia-noite."""
    pasta.mkdir(parents=True, exist_ok=True)
    agora = datetime.now()
    hoje = date.today().isoformat()

    with estado.trava:
        dia_anterior = estado.data_atual if estado.data_atual != hoje else None

    if dia_anterior:
        # Fecha o dia anterior ANTES de zerar os contadores; senão os
        # últimos segundos e a sessão de jogo em andamento se perdem.
        fim_do_dia = (
            datetime.fromisoformat(dia_anterior)
            + timedelta(days=1)
            - timedelta(seconds=1)
        )
        try:
            _gravar_relatorio(estado, pasta, dia_anterior, agora, fim_do_dia)
        except Exception as erro:
            log.error("erro ao gravar o fechamento de %s: %s", dia_anterior, erro)
        with estado.trava:
            estado.resetar_para_novo_dia(hoje)
        gerar_resumo_semanal(pasta)

    _gravar_relatorio(estado, pasta, hoje, agora, agora)


def _gravar_relatorio(estado, pasta, dia, agora, momento):
    """Monta e grava o relatório do dia indicado (JSON, TXT e status.txt)."""
    with estado.trava:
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
                    (momento - inicio).total_seconds() / 60, 1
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
                    (momento - inicio).total_seconds() / 60, 1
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
        "data": dia,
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

    caminho_json = pasta / f"relatorio-{dia}.json"
    escrever_atomico(
        caminho_json, json.dumps(relatorio, ensure_ascii=False, indent=2)
    )

    linhas = [
        f"Relatorio do PC — {dia}",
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

    caminho_txt = pasta / f"resumo-{dia}.txt"
    escrever_atomico(caminho_txt, "\n".join(linhas))

    status = (
        f"Ultima atualizacao: {agora:%d/%m/%Y %H:%M:%S}\n"
        f"Tempo ativo hoje: {formatar_duracao(total_ativo_seg)}\n"
        f"Tempo ocioso hoje: {formatar_duracao(tempo_ocioso)}\n"
        f"Programas hoje: {len(tempo_app)}\n"
        f"Arquivos registrados hoje: {len(eventos)}\n"
        f"Tempo de jogo hoje: {total_jogo} min\n"
        f"Pico RAM hoje: {telemetria['ram_pico_percentual']}% | Disco C livre: {telemetria['disco_c_livre_gb']} GB\n"
    )
    escrever_atomico(pasta / "status.txt", status)
