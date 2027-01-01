#!/usr/bin/env python3
"""CreNN: gera a edição do dia, atualiza o site e agenda o e-mail.

Fluxo (modo normal):
  1. Pede ao Claude (API, com busca na web) a edição do dia no formato JSON do site.
  2. Valida e corrige o JSON; grava docs/edition.json, o arquivo do dia e o feed RSS.
  3. Cria o e-mail no Buttondown como rascunho, manda a prévia para EMAIL_PREVIA
     e agenda o envio para as 7h de Brasília.

Modos (variável MODO ou argumento):
  normal    faz tudo acima
  teste     gera a edição, atualiza o site e manda só a prévia (não agenda)
  sem-ia    não chama o Claude: reaproveita docs/edition.json (para testar e-mail e site)
  cancelar  volta para rascunho o e-mail agendado mais recente (cancela o envio)
  publicar  não chama o Claude: usa a edição que a tarefa agendada do Claude salvou em docs/edition.json,
            atualiza o site e manda o e-mail (uma vez por dia; o envio aos amigos só sai uma vez)

Variáveis de ambiente:
  ANTHROPIC_API_KEY    chave da API do Claude            (segredo)
  BUTTONDOWN_API_KEY   chave da API do Buttondown        (segredo)
  BUTTONDOWN_USERNAME  seu usuário no Buttondown         (usado no formulário de inscrição)
  EMAIL_PREVIA         e-mail que recebe a prévia
  SITE_URL             endereço público do site
  MODELO               modelo do Claude (padrão: claude-sonnet-5-5)
  HORA_ENVIO           hora do envio em Brasília (padrão: 7)
"""
from __future__ import annotations

import datetime as dt
import html
import unicodedata
import json
import os
import re
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import requests

RAIZ = Path(__file__).resolve().parent.parent
DOCS = RAIZ / "docs"
ARQUIVO = DOCS / "edicoes"
BRT = dt.timezone(dt.timedelta(hours=-3))  # Brasília, sem horário de verão desde 2019

REG_MUNDO = ["Brasil", "EUA e Europa", "Conflitos e geopolítica", "América Latina e economia"]
REG_GO = ["Goiânia", "Governo de Goiás", "Deputados e vereadores", "No seu bolso"]
NIVEIS = ["alta", "media", "baixa"]
PAISES = set("go br us eu gb fr de it il ps lb sy ir qa ua ru cn tw jp ar uy cl co ve mx".split())
DIAS = ["Segunda-feira", "Terça-feira", "Quarta-feira", "Quinta-feira", "Sexta-feira", "Sábado", "Domingo"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
         "setembro", "outubro", "novembro", "dezembro"]
MES_CURTO = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]

BD_API = "https://api.buttondown.com/v1"


def log(msg: str) -> None:
    print(f"[CreNN] {msg}", flush=True)


def agora() -> dt.datetime:
    return dt.datetime.now(BRT)


def data_extenso(d: dt.datetime) -> str:
    return f"{DIAS[d.weekday()]}, {d.day} de {MESES[d.month - 1]} de {d.year}"


# --------------------------------------------------------------------------- Claude

INSTRUCOES = """Você é o editor do CreNN, um jornal diário em português do Brasil feito para um leitor de Goiânia (GO).
Ele quer acompanhar as notícias mais importantes da política doméstica, internacional e de Goiás e Goiânia,
de forma aprofundada, com cada história classificada como importância alta, média ou baixa.

Hoje é {hoje} ({hora} em Brasília). Esta é a edição da manhã, enviada por e-mail às 7h.

PESQUISA
Use a busca na web para levantar as notícias das últimas ~24 horas. Faça buscas separadas por tema.
Veículos de referência: Folha, Estadão, O Globo/G1, Valor, Agência Brasil, Metrópoles, CNN Brasil, JOTA, Reuters, AP, BBC,
NYT, Washington Post, Guardian, FT, Le Monde, El País, Al Jazeera, Kyiv Independent, Times of Israel, MercoPress.
Para Goiás: O Popular, Jornal Opção, Mais Goiás, O Hoje, Tribuna do Planalto, Diário de Goiás, G1 Goiás, portal da Alego
(portal.al.go.leg.br), Câmara de Goiânia (goiania.go.leg.br), goias.gov.br, goiania.go.gov.br, TRE-GO e Câmara dos Deputados.
Cubra:
- Brasil e mundo: "Brasil" (Planalto, Congresso, STF, governo, oposição, PF), "EUA e Europa", "Conflitos e geopolítica",
  "América Latina e economia" (inclui juros/Copom, câmbio, Mercosul).
- Goiás e Goiânia: "Goiânia" (prefeitura, Câmara, obras, serviços), "Governo de Goiás" (governador, secretariado, orçamento),
  "Deputados e vereadores" (Alego, bancada federal e senadores de Goiás: votos, projetos, posições),
  "No seu bolso" (IPTU, IPVA, ICMS/IBS, taxa do lixo, tarifas, transporte).
Acompanhe também os desdobramentos da edição anterior (lista abaixo).
Confirme cada fato em fonte confiável; fatos decisivos (placar, votação, morte, decisão judicial) em duas. Se as fontes
divergirem, diga isso no texto. Não invente números, nomes, citações nem URLs.

ESCRITA
Escreva com suas próprias palavras: nada de copiar frases das matérias; no máximo uma citação curta (menos de 15 palavras)
por fonte. Seja neutro e equilibrado: descreva o que cada lado disse e fez, sem opinar nem tomar partido. Sem emojis.
Títulos curtos (até ~90 caracteres). Linguagem clara, para quem não acompanha política de perto.

EDIÇÃO ANTERIOR (para continuidade; não repita o que não mudou)
{anterior}

SAÍDA
Responda no final com UM único bloco ```json``` contendo exatamente este formato (JSON válido, UTF-8), e nada depois dele:
{{
 "saudacao": "Bom dia",
 "resumo": "2 a 3 frases com o panorama de Brasil e mundo, escritas para vir logo depois da saudação",
 "historias": [ {{ "id": "slug-curto-unico", "nivel": "alta"|"media"|"baixa",
   "regiao": "Brasil"|"EUA e Europa"|"Conflitos e geopolítica"|"América Latina e economia",
   "paises": ["br"], "titulo": "...", "aconteceu": "3 a 5 frases", "importa": "2 a 3 frases",
   "observar": "1 a 2 frases", "fontes": [ {{"nome": "Veículo", "url": "https://..."}} ] }} ],
 "agenda": [ {{"data": "9 dez", "item": "evento", "regiao": "Brasil"}} ],
 "goias": {{
   "resumo": "2 a 3 frases com o panorama local",
   "historias": [ mesmo formato, com "regiao" exatamente um de "Goiânia"|"Governo de Goiás"|"Deputados e vereadores"|"No seu bolso",
     "paises": ["go"], e o campo extra "afeta": "1 a 2 frases simples sobre como isso afeta quem mora em Goiânia" ],
   "agenda": [ datas locais ],
   "quem": [ {{"cargo": "...", "nome": "...", "nota": "opcional", "lista": [{{"nome": "...", "partido": "..."}}] }} ]
 }}
}}
Regras: Brasil e mundo com 12 a 18 histórias (3 a 5 "alta", ao menos 4 de "Brasil"); a primeira "alta" vira a manchete.
Goiás com 6 a 12 histórias (1 a 3 "alta"), ao menos uma por categoria quando houver notícia.
PLANTÃO URGENTE: no máximo UMA história da edição inteira pode ter "urgente": true, e só quando for um fato
extraordinário, de enorme impacto e das últimas horas (ex.: queda de governo, morte de chefe de Estado, ataque de grande porte,
decisão histórica). Na maioria dos dias NENHUMA história é urgente: na dúvida, não marque. Se marcar, ela deve ser "alta".
Na história urgente, se o fato envolver mortes, tragédia, desastre ou violência, inclua também "reacao": "susto".
LUTO: nunca marque "luto". Essa decisão é sempre do dono do jornal. Se morrer alguém importante, escreva a
história normalmente como "alta", com tom sóbrio e neutro.
"paises": 1 a 3 códigos SOMENTE desta lista: go, br, us, eu, gb, fr, de, it, il, ps, lb, sy, ir, qa, ua, ru, cn, tw, jp, ar, uy, cl, co, ve, mx.
"quem": copie o quem-é-quem da edição anterior (abaixo) e só mude o que mudou de fato, conferindo em fonte.
1 a 3 fontes por história, com URLs reais vindas da sua pesquisa. Agendas em ordem cronológica, só com datas futuras.

QUEM É QUEM ATUAL
{quem}
"""


def resumo_anterior(ed: dict | None) -> tuple[str, str]:
    if not ed:
        return "(sem edição anterior)", "[]"
    linhas = [f"Edição nº {ed.get('numero', '?')} ({ed.get('edicao', '')})"]
    for h in ed.get("historias", []):
        linhas.append(f"- [{h.get('nivel')}] {h.get('titulo')} — observar: {h.get('observar', '')}")
    go = ed.get("goias") or {}
    for h in go.get("historias", []):
        linhas.append(f"- [GO/{h.get('nivel')}] {h.get('titulo')} — observar: {h.get('observar', '')}")
    for a in (ed.get("agenda") or []) + (go.get("agenda") or []):
        linhas.append(f"- agenda {a.get('data')}: {a.get('item')}")
    return "\n".join(linhas), json.dumps(go.get("quem", []), ensure_ascii=False)


def _bloco_para_dict(b):
    for attr in ("to_dict", "model_dump"):
        f = getattr(b, attr, None)
        if f:
            try:
                return f(exclude_none=True) if attr == "model_dump" else f()
            except TypeError:
                return f()
    return b


def pedir_ao_claude(prompt: str, modelo: str) -> str:
    import anthropic

    client = anthropic.Anthropic(timeout=900, max_retries=3)
    mensagens = [{"role": "user", "content": prompt}]
    ferramentas = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 30,
                    "user_location": {"type": "approximate", "city": "Goiânia", "region": "Goiás",
                                      "country": "BR", "timezone": "America/Sao_Paulo"}}]
    partes: list[str] = []
    for rodada in range(8):
        resp = client.messages.create(model=modelo, max_tokens=20000, messages=mensagens, tools=ferramentas)
        uso = getattr(resp, "usage", None)
        log(f"rodada {rodada + 1}: stop_reason={resp.stop_reason} uso={uso}")
        partes = [b.text for b in resp.content if getattr(b, "type", "") == "text"]
        if resp.stop_reason == "pause_turn":
            mensagens.append({"role": "assistant", "content": [_bloco_para_dict(b) for b in resp.content]})
            continue
        break
    return "".join(partes)


def extrair_json(texto: str) -> dict:
    m = re.findall(r"```json\s*(\{.*?\})\s*```", texto, flags=re.S)
    bruto = m[-1] if m else texto[texto.find("{"): texto.rfind("}") + 1]
    return json.loads(bruto)


# --------------------------------------------------------------------------- validação

def _limpa_txt(v, padrao=""):
    return re.sub(r"\s+", " ", str(v if v is not None else padrao)).strip()


def _slug(v) -> str:
    t = unicodedata.normalize("NFKD", _limpa_txt(v)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def validar_historias(lista, regioes, local=False):
    vistos, saida = set(), []
    for h in lista or []:
        if not isinstance(h, dict):
            continue
        titulo = _limpa_txt(h.get("titulo"))
        if not titulo or not _limpa_txt(h.get("aconteceu")):
            continue
        hid = _slug(h.get("id")) or _slug(titulo)[:40] or "historia"
        base, n = hid, 2
        while hid in vistos:
            hid, n = f"{base}-{n}", n + 1
        vistos.add(hid)
        nivel = h.get("nivel") if h.get("nivel") in NIVEIS else "media"
        regiao = h.get("regiao") if h.get("regiao") in regioes else regioes[0]
        paises = [p for p in (h.get("paises") or []) if p in PAISES][:3]
        fontes = [{"nome": _limpa_txt(f.get("nome"), "Fonte"), "url": f.get("url")}
                  for f in (h.get("fontes") or []) if isinstance(f, dict)
                  and str(f.get("url", "")).startswith("https://")][:3]
        item = {"id": hid, "nivel": nivel, "regiao": regiao, "paises": paises, "titulo": titulo,
                "aconteceu": _limpa_txt(h.get("aconteceu")), "importa": _limpa_txt(h.get("importa")),
                "observar": _limpa_txt(h.get("observar")), "fontes": fontes}
        if local and h.get("afeta"):
            item["afeta"] = _limpa_txt(h.get("afeta"))
        if h.get("luto") is True:
            item["luto"] = True
            item["nivel"] = "alta"
        elif h.get("urgente") is True:
            item["urgente"] = True
            item["nivel"] = "alta"
            if h.get("reacao") == "susto":
                item["reacao"] = "susto"
        saida.append(item)
    return saida


def validar_agenda(lista):
    return [{"data": _limpa_txt(a.get("data")), "item": _limpa_txt(a.get("item")),
             "regiao": _limpa_txt(a.get("regiao"))}
            for a in (lista or []) if isinstance(a, dict) and a.get("item")][:12]


def montar_edicao(bruto: dict, anterior: dict | None, quando: dt.datetime) -> dict:
    hist = validar_historias(bruto.get("historias"), REG_MUNDO)
    if len(hist) < 6:
        raise ValueError(f"Só {len(hist)} histórias válidas em Brasil e mundo; edição descartada.")
    go_b = bruto.get("goias") or {}
    go_ant = (anterior or {}).get("goias") or {}
    go_hist = validar_historias(go_b.get("historias"), REG_GO, local=True)
    luto = [h for h in hist + go_hist if h.get("luto")]
    for h in luto[1:]:  # só um luto por edição
        h.pop("luto", None)
    urg = [h for h in hist + go_hist if h.get("urgente")]
    for h in urg[(0 if luto else 1):]:  # só um destaque especial por edição; o luto tem prioridade
        h.pop("urgente", None); h.pop("reacao", None)
    numero = int((anterior or {}).get("numero", 0)) + 1
    return {
        "saudacao": "Bom dia",  # só existe a edição da manhã
        "edicao": data_extenso(quando),
        "atualizado": f"{quando.day} {MES_CURTO[quando.month - 1]} {quando.year}, {quando:%Hh%M} (Brasília)",
        "numero": numero,
        "resumo": _limpa_txt(bruto.get("resumo")),
        "historias": hist,
        "agenda": validar_agenda(bruto.get("agenda")),
        "goias": {
            "resumo": _limpa_txt(go_b.get("resumo")) or go_ant.get("resumo", ""),
            "historias": go_hist or go_ant.get("historias", []),
            "agenda": validar_agenda(go_b.get("agenda")) or go_ant.get("agenda", []),
            "quem": go_b.get("quem") if isinstance(go_b.get("quem"), list) and go_b.get("quem") else go_ant.get("quem", []),
        },
    }


def normalizar_edicao(ed: dict, quando: dt.datetime) -> dict:
    """Valida uma edição pronta (escrita pela tarefa agendada do Claude) sem mudar número nem data."""
    base = montar_edicao(ed, {"numero": int(ed.get("numero", 1)) - 1, "goias": ed.get("goias") or {}}, quando)
    for campo in ("edicao", "atualizado", "saudacao"):
        if ed.get(campo):
            base[campo] = _limpa_txt(ed[campo])
    return base


ULTIMO_ENVIO = DOCS / "ultimo_envio.txt"


# --------------------------------------------------------------------------- saídas

ORD = {"alta": 0, "media": 1, "baixa": 2}

# ---- e-mail em HTML com a identidade do CreNN (cores do painel azul, letreiro de LED, Cre em pixel art)
COR = {"fundo": "#030b1f", "bg": "#061331", "card": "#0c2152", "card2": "#13306e", "ink": "#e2ecff", "ink2": "#d3def3",
       "mute": "#93a8cc", "rule": "#1d3670", "alta": "#ff8a1f", "amb": "#ffc24a", "media": "#7fb4ff", "baixa": "#8193b3"}
NIVEL = {"alta": ("▲ ALTA", COR["alta"]), "media": ("▶ MÉDIA", COR["media"]), "baixa": ("▼ BAIXA", COR["baixa"])}
LED = "font-family:Doto,'Courier New',Courier,monospace;font-weight:700;"
TXT = "font-family:'Libre Franklin',Helvetica,Arial,sans-serif;"
LIMITE_HTML = 88_000  # o Gmail corta e-mails acima de ~102 KB


def _e(t) -> str:
    """Texto que vem da IA entra no e-mail como texto, nunca como código (nem como variável do Buttondown)."""
    return html.escape(str(t or ""), quote=True).replace("{", "&#123;").replace("}", "&#125;").replace("%", "&#37;")


def _fontes(h, cor=None):
    cor = cor or COR["media"]
    links = " · ".join(f'<a href="{_e(f["url"])}" style="color:{cor};text-decoration:underline">{_e(f["nome"])}</a>'
                       for f in h.get("fontes", []))
    return (f'<p style="margin:10px 0 0;{TXT}font-size:13px;line-height:1.5;color:{COR["mute"]}">Fontes: {links}</p>'
            if links else "")


def _par(rotulo, texto, cor_r=None, cor_t=None):
    if not texto:
        return ""
    return (f'<p style="margin:0 0 9px;{TXT}font-size:15px;line-height:1.6;color:{cor_t or COR["ink2"]}">'
            f'<b style="color:{cor_r or COR["amb"]}">{rotulo}</b> {_e(texto)}</p>')


def _cartao(h, modo="completo", manchete=False):
    rot, cor = NIVEL[h["nivel"]]
    kicker = ("MANCHETE · " if manchete else "") + f"{rot} · {h['regiao'].upper()}"
    corpo = _par("O que aconteceu.", h["aconteceu"])
    if modo != "curto":
        corpo += _par("Por que importa.", h["importa"])
    if modo == "completo":
        corpo += _par("O que observar.", h["observar"])
    if h.get("afeta"):
        corpo += (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:4px 0 2px">'
                  f'<tr><td style="border-left:3px solid {COR["amb"]};background:{COR["card2"]};padding:10px 12px;{TXT}'
                  f'font-size:15px;line-height:1.55;color:{COR["ink"]}"><b style="color:{COR["amb"]}">Como isso te afeta.</b> '
                  f'{_e(h["afeta"])}</td></tr></table>')
    tam = 25 if manchete else 20
    return (f'<tr><td style="padding:0 20px 14px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'bgcolor="{COR["card"]}" style="background:{COR["card"]};border-left:4px solid {cor}"><tr><td style="padding:16px 18px">'
            f'<div style="{LED}font-size:13px;letter-spacing:1px;color:{cor}">{_e(kicker)}</div>'
            f'<h3 style="margin:8px 0 10px;{TXT}font-size:{tam}px;line-height:1.25;font-weight:800;color:#ffffff">{_e(h["titulo"])}</h3>'
            f'{corpo}{_fontes(h)}</td></tr></table></td></tr>')


def _secao(titulo, sub=""):
    sub_html = (f'<p style="margin:8px 0 0;{TXT}font-size:15px;line-height:1.6;color:{COR["ink2"]}">{_e(sub)}</p>' if sub else "")
    return (f'<tr><td style="padding:26px 20px 14px"><div style="{LED}font-size:22px;letter-spacing:2px;color:{COR["amb"]};'
            f'border-bottom:1px solid {COR["rule"]};padding-bottom:8px">{_e(titulo)}</div>{sub_html}</td></tr>')


def _plantao(u, img_base):
    gif = "plantao-susto.gif" if u.get("reacao") == "susto" else "plantao.gif"
    alt = "O Cre em pixel art leva um susto com a notícia" if u.get("reacao") == "susto" else \
        "O Cre em pixel art leva um susto e a cabeça explode com a notícia"
    img = (f'<tr><td align="center" style="padding:14px 0 4px"><img src="{img_base}{gif}" width="240" height="210" alt="{alt}" '
           f'style="display:block;width:240px;max-width:100%;height:auto;border:2px solid #6e1418"></td></tr>'
           f'<tr><td align="center" style="{LED}font-size:11px;letter-spacing:1px;color:#ffb3ad;padding-bottom:8px">CRE AO VIVO · REAÇÃO À NOTÍCIA</td></tr>'
           if img_base else "")
    cor_t = "#ffe1de"
    return (f'<tr><td style="padding:8px 20px 18px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'bgcolor="#200406" style="background:#200406;border:2px solid #ff3b30"><tr><td style="padding:16px 18px">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
            f'<tr><td style="{LED}font-size:21px;letter-spacing:1px;color:#ff3b30;border-bottom:1px solid #6e1418;padding-bottom:10px">'
            f'● PLANTÃO CRENN · URGENTE</td></tr>{img}</table>'
            f'<h2 style="margin:10px 0 12px;{TXT}font-size:26px;line-height:1.2;font-weight:800;color:#ffffff">{_e(u["titulo"])}</h2>'
            + _par("O que aconteceu.", u["aconteceu"], "#ff8a80", cor_t) + _par("Por que importa.", u["importa"], "#ff8a80", cor_t)
            + _par("O que observar.", u["observar"], "#ff8a80", cor_t) + _par("Como isso te afeta.", u.get("afeta"), "#ff8a80", cor_t)
            + _fontes(u, "#ffffff") + '</td></tr></table></td></tr>')


def _luto(u, img_base):
    """Bloco preto, sóbrio, para a morte de alguém muito importante."""
    img = (f'<tr><td align="center" style="padding:14px 0 4px"><img src="{img_base}luto.gif" width="240" height="210" '
           f'alt="O Cre em pixel art, de olhos fechados e com uma fita preta de luto no paletó, ao lado de uma vela acesa" '
           f'style="display:block;width:240px;max-width:100%;height:auto;border:2px solid #2e2e2e"></td></tr>'
           f'<tr><td align="center" style="{LED}font-size:11px;letter-spacing:1px;color:#a9a9a9;padding-bottom:8px">CRE DE LUTO · HOMENAGEM</td></tr>'
           if img_base else "")
    cor_r, cor_t = "#bdbdbd", "#e6e6e6"
    return (f'<tr><td style="padding:8px 20px 18px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'bgcolor="#0b0b0b" style="background:#0b0b0b;border:2px solid #7d7d7d"><tr><td style="padding:16px 18px">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
            f'<tr><td style="{LED}font-size:21px;letter-spacing:2px;color:#f2f2f2;border-bottom:1px solid #2e2e2e;padding-bottom:10px">'
            f'CRENN DE LUTO</td></tr>{img}</table>'
            f'<h2 style="margin:10px 0 12px;{TXT}font-size:26px;line-height:1.2;font-weight:800;color:#ffffff">{_e(u["titulo"])}</h2>'
            + _par("O que aconteceu.", u["aconteceu"], cor_r, cor_t) + _par("Por que importa.", u["importa"], cor_r, cor_t)
            + _par("O que observar.", u["observar"], cor_r, cor_t) + _par("Como isso te afeta.", u.get("afeta"), cor_r, cor_t)
            + _fontes(u, "#ffffff") + '</td></tr></table></td></tr>')


def _estreia(img_base):
    """Bloco de demonstração do plantão, usado só na edição de estreia (não é notícia)."""
    return (f'<tr><td style="padding:14px 20px 6px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'bgcolor="#200406" style="background:#200406;border:2px solid #ff3b30"><tr><td style="padding:16px 18px">'
            f'<div style="{LED}font-size:19px;letter-spacing:1px;color:#ff3b30;border-bottom:1px solid #6e1418;padding-bottom:10px">'
            f'● ESTREIA · CONHEÇA O PLANTÃO CRENN</div>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:14px 0 4px">'
            f'<img src="{img_base}plantao.gif" width="240" height="210" alt="O Cre em pixel art leva um susto e a cabeça explode" '
            f'style="display:block;width:240px;max-width:100%;height:auto;border:2px solid #6e1418"></td></tr>'
            f'<tr><td align="center" style="{LED}font-size:11px;letter-spacing:1px;color:#ffb3ad;padding-bottom:8px">CRE AO VIVO · DEMONSTRAÇÃO</td></tr></table>'
            f'<p style="margin:6px 0 0;{TXT}font-size:15px;line-height:1.6;color:#ffe1de">Quando acontecer algo realmente grande '
            f'(a queda de um governo, uma decisão histórica, um choque na economia), o CreNN abre com este plantão vermelho e o Cre reage '
            f'ao vivo. Hoje não teve nada desse tamanho: isto é só uma demonstração para a estreia. Para tragédias, ele não explode, '
            f'só leva um susto.</p></td></tr></table></td></tr>')


def email_html(ed: dict, site_url: str, compacto: int = 0) -> tuple[str, str]:
    """compacto: 0 = tudo completo; 1 = histórias 'baixa' resumidas; 2 = também as 'media'."""
    site = site_url.rstrip("/") + "/" if site_url else ""
    img_base = site + "email/" if site else ""
    go = ed.get("goias") or {}
    todas = ed["historias"] + go.get("historias", [])
    urg = next((h for h in todas if h.get("luto")), None) or next((h for h in todas if h.get("urgente")), None)
    mundo = sorted([h for h in ed["historias"] if h is not urg], key=lambda h: ORD[h["nivel"]])
    local = sorted([h for h in go.get("historias", []) if h is not urg], key=lambda h: ORD[h["nivel"]])
    manchete = urg or (mundo[0] if mundo else None)
    assunto = (f"CreNN nº {ed['numero']}: {urg['titulo']}" if urg and urg.get("luto")
               else f"URGENTE · CreNN nº {ed['numero']}: {urg['titulo']}" if urg
               else f"CreNN nº {ed['numero']}: {manchete['titulo'] if manchete else 'edição do dia'}")[:150]

    def modo(h):
        if compacto >= 2 and h["nivel"] != "alta":
            return "curto"
        if compacto >= 1 and h["nivel"] == "baixa":
            return "curto"
        return "completo"

    L = []
    L.append(f'<tr><td style="background:{COR["fundo"]};border-bottom:1px solid {COR["rule"]};padding:10px 20px">'
             f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
             f'<td style="{LED}font-size:13px;letter-spacing:1px;color:{COR["amb"]}">EDIÇÃO Nº {int(ed["numero"]):03d}</td>'
             f'<td align="right" style="{TXT}font-size:12px;color:{COR["mute"]}">{_e(ed["edicao"])}</td></tr></table></td></tr>')
    if img_base:
        L.append(f'<tr><td style="padding:6px 0 0"><a href="{_e(site)}" style="text-decoration:none">'
                 f'<img src="{img_base}{'topo-luto.gif' if urg and urg.get('luto') else 'topo.gif'}" width="600" alt="CreNN · Acordou? O Cre já apurou. O jornal do Cremosinho." '
                 f'style="display:block;width:100%;max-width:600px;height:auto;border:0"></a></td></tr>')
    else:
        L.append(f'<tr><td style="padding:22px 20px 0;{LED}font-size:52px;color:{COR["alta"]}">CRE<span style="color:{COR["media"]}">NN</span>'
                 f'<div style="font-size:15px;color:{COR["amb"]};padding-top:6px">ACORDOU? O CRE JÁ APUROU.</div></td></tr>')
    L.append(f'<tr><td style="padding:18px 20px 6px"><div style="{LED}font-size:28px;color:{COR["ink"]}">{_e(ed["saudacao"])}, leitor!</div>'
             f'<p style="margin:10px 0 0;{TXT}font-size:16px;line-height:1.65;color:{COR["ink2"]}">{_e(ed["resumo"])}</p></td></tr>')
    if site:  # botão para o site logo no começo, depois do resumo
        L.append(f'<tr><td style="padding:14px 20px 4px"><a href="{_e(site)}" style="display:inline-block;'
                 f'background:{COR["amb"]};color:#1a0a00;{TXT}font-size:15px;font-weight:800;text-decoration:none;padding:12px 20px">'
                 f'Abrir a edição no site &rarr;</a></td></tr>')
    mapa = ed.get("_mapa")
    paises = paises_do_dia(ed)
    if img_base and mapa and paises:
        nomes = " &nbsp;·&nbsp; ".join(f'<span style="white-space:nowrap">{LOC[c][2]} <b style="color:{COR["amb"]}">{n}</b></span>'
                                        for c, n in paises[:8])
        L.append(f'<tr><td style="padding:18px 20px 4px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                 f'bgcolor="{COR["card"]}" style="background:{COR["card"]};border:1px solid {COR["rule"]}"><tr>'
                 f'<td align="center" style="padding:14px 14px 4px">'
                 f'<div style="{LED}font-size:17px;letter-spacing:1px;color:{COR["amb"]};padding-bottom:6px">MAPA DO DIA</div>'
                 f'<a href="{_e(site)}#mapaSec"><img src="{img_base}{mapa}" width="220" height="220" '
                 f'alt="Globo girando com os países das notícias de hoje acesos em laranja" '
                 f'style="display:block;width:220px;height:220px;border:0;margin:0 auto"></a></td></tr>'
                 f'<tr><td align="center" style="padding:4px 16px 14px">'
                 f'<p style="margin:0;{TXT}font-size:14px;line-height:1.7;color:{COR["ink2"]}">{nomes}</p>'
                 f'<p style="margin:6px 0 0;{TXT}font-size:13px"><a href="{_e(site)}#mapaSec" style="color:{COR["media"]}">Girar o globo no site</a></p>'
                 f'</td></tr></table></td></tr>')
    if urg and urg.get("luto"):
        L.append(_luto(urg, img_base))
    elif urg:
        L.append(_plantao(urg, img_base))
    elif img_base and "8 de dezembro de 2026" in ed.get("edicao", ""):
        L.append(_estreia(img_base))  # só na edição de estreia: demonstração do plantão
    L.append(_secao("BRASIL E MUNDO"))
    for i, h in enumerate(mundo):
        L.append(_cartao(h, modo(h), manchete=(i == 0 and not urg)))
    if local:
        L.append(_secao("GOIÁS E GOIÂNIA", go.get("resumo", "")))
        for h in local:
            L.append(_cartao(h, modo(h)))
    def _agenda(itens):
        return "".join(
            f'<tr><td valign="top" style="padding:0 12px 10px 0;width:74px"><div style="{LED}font-size:13px;color:{COR["amb"]};'
            f'background:{COR["card2"]};padding:5px 6px;text-align:center;white-space:nowrap">{_e(a["data"]).upper()}</div></td>'
            f'<td valign="top" style="padding:3px 0 10px;{TXT}font-size:15px;line-height:1.5;color:{COR["ink2"]}">{_e(a["item"])}'
            f' <span style="color:{COR["mute"]};font-size:13px">· {_e(a["regiao"])}</span></td></tr>' for a in itens)
    blocos = [(t, i) for t, i in (("BRASIL E MUNDO", ed.get("agenda") or []), ("GOIÁS E GOIÂNIA", go.get("agenda") or [])) if i]
    if blocos:
        L.append(_secao("O QUE VEM POR AÍ"))
        for t, itens in blocos:
            L.append(f'<tr><td style="padding:0 20px 6px"><div style="{TXT}font-size:12px;font-weight:700;letter-spacing:1px;'
                     f'color:{COR["mute"]};padding:0 0 8px">{t}</div><table role="presentation" width="100%" cellpadding="0" '
                     f'cellspacing="0">{_agenda(itens)}</table></td></tr>')
    L.append(f'<tr><td style="padding:22px 20px 0"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
             f'style="border:2px dashed {COR["amb"]}"><tr><td style="padding:14px 16px">'
             f'<div style="{LED}font-size:15px;letter-spacing:1px;color:{COR["amb"]};padding-bottom:6px">O QUE ACHOU?</div>'
             f'<p style="margin:0;{TXT}font-size:15px;line-height:1.6;color:{COR["ink2"]}">O CreNN está em teste. '
             f'<b style="color:{COR["ink"]}">Responda este e-mail</b> contando o que achou, o que falta e o que sobra. '
             f'Eu leio todas as respostas.</p></td></tr></table></td></tr>')
    if site:
        L.append(f'<tr><td align="center" style="padding:22px 20px 8px"><a href="{_e(site)}" style="display:inline-block;'
                 f'background:{COR["amb"]};color:#1a0a00;{TXT}font-size:15px;font-weight:800;text-decoration:none;padding:14px 24px">'
                 f'Abrir a edição no site, com filtros e agenda</a></td></tr>')
    rodape_insc = (f'Recebeu de alguém? <a href="{_e(site)}#assinar" style="color:{COR["media"]}">Inscreva-se aqui</a>. ' if site else "")
    L.append(f'<tr><td style="padding:22px 20px 26px;border-top:1px solid {COR["rule"]}">'
             f'<div style="{LED}font-size:15px;color:{COR["amb"]};padding-bottom:10px">ACORDOU? O CRE JÁ APUROU.</div>'
             f'<p style="margin:0 0 8px;{TXT}font-size:12px;line-height:1.6;color:{COR["mute"]}">O CreNN é escrito com inteligência '
             f'artificial (Claude, da Anthropic) a partir das fontes citadas em cada história e pode conter erros: confira os '
             f'detalhes nas fontes. O nível de importância é uma avaliação editorial, não um julgamento de valor.</p>'
             f'<p style="margin:0;{TXT}font-size:12px;line-height:1.6;color:{COR["mute"]}">{rodape_insc}'
             f'Não quer mais receber? <a href="{{{{ unsubscribe_url }}}}" style="color:{COR["media"]}">Cancelar inscrição</a>.</p>'
             f'</td></tr>')

    preheader = _e(ed["resumo"])[:180]
    doc = ('<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">'
           '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark">'
           '<meta name="supported-color-schemes" content="dark">'
           '<link href="https://fonts.googleapis.com/css2?family=Doto:wght@700;900&family=Libre+Franklin:wght@400;700;800&display=swap" rel="stylesheet">'
           f'<title>{_e(assunto)}</title>'
           '<style>a{color:#7fb4ff}@media (max-width:620px){.wrap{width:100%!important}}</style></head>'
           f'<body style="margin:0;padding:0;background:{COR["fundo"]}">'
           f'<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:{COR["fundo"]}">{preheader}</div>'
           f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{COR["fundo"]}" style="background:{COR["fundo"]}">'
           f'<tr><td align="center" style="padding:16px 6px">'
           f'<table role="presentation" class="wrap" width="600" cellpadding="0" cellspacing="0" bgcolor="{COR["bg"]}" '
           f'style="width:600px;max-width:600px;background:{COR["bg"]};border:1px solid {COR["rule"]}">'
           + "".join(L) + '</table></td></tr></table></body></html>')
    if len(doc.encode()) > LIMITE_HTML and compacto < 2:
        return email_html(ed, site_url, compacto + 1)
    return assunto, doc


def gerar_feed(site_url: str) -> None:
    eds = sorted(ARQUIVO.glob("????-??-??.json"), reverse=True)[:30]
    itens = []
    for p in eds:
        try:
            ed = json.loads(p.read_text("utf-8"))
        except Exception:
            continue
        data = dt.datetime.strptime(p.stem, "%Y-%m-%d").replace(hour=7, tzinfo=BRT)
        hs = sorted(ed.get("historias", []), key=lambda h: ORD.get(h.get("nivel"), 1))
        titulo = f"CreNN nº {ed.get('numero')}: {hs[0]['titulo'] if hs else ed.get('edicao', '')}"
        link = site_url
        itens.append(
            f"<item><title>{xml_escape(titulo)}</title><link>{xml_escape(link)}</link>"
            f"<guid isPermaLink=\"false\">crenn-{p.stem}</guid>"
            f"<pubDate>{data.strftime('%a, %d %b %Y %H:%M:%S -0300')}</pubDate>"
            f"<description>{xml_escape(ed.get('resumo', ''))}</description></item>")
    rss = ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
           f"<title>CreNN</title><link>{xml_escape(site_url)}</link>"
           "<description>Política do Brasil, do mundo e de Goiás, explicada todo dia às 7h.</description>"
           "<language>pt-br</language>" + "".join(itens) + "</channel></rss>\n")
    (DOCS / "feed.xml").write_text(rss, "utf-8")


LOC = {"br": (-10, -52, "Brasil"), "us": (39, -98, "EUA"), "mx": (23.5, -102, "México"), "co": (4.5, -74, "Colômbia"),
       "ve": (7, -66, "Venezuela"), "ar": (-34.5, -64, "Argentina"), "uy": (-32.8, -56, "Uruguai"), "cl": (-33, -71, "Chile"),
       "eu": (50.8, 4.4, "União Europeia"), "gb": (54, -2, "Reino Unido"), "fr": (46.5, 2.5, "França"), "de": (51, 10.5, "Alemanha"),
       "it": (42.8, 12.5, "Itália"), "ua": (49, 31.5, "Ucrânia"), "ru": (56, 40, "Rússia"), "il": (31.6, 34.9, "Israel"),
       "ps": (31.4, 34.3, "Palestina"), "lb": (33.9, 35.9, "Líbano"), "sy": (35, 38.5, "Síria"), "ir": (32.5, 53.7, "Irã"),
       "qa": (25.3, 51.2, "Catar"), "cn": (35, 104, "China"), "tw": (23.7, 121, "Taiwan"), "jp": (36.5, 138.5, "Japão")}


def paises_do_dia(ed: dict) -> list[tuple[str, int]]:
    cont: dict[str, int] = {}
    for h in ed.get("historias", []):
        for c in h.get("paises", []):
            if c in LOC:
                cont[c] = cont.get(c, 0) + 1
    return sorted(cont.items(), key=lambda kv: (-kv[1], kv[0]))


def gerar_globo(ed: dict, destino: Path) -> bool:
    """GIF do Mapa do dia: globo de LED girando, com os países das notícias acesos."""
    import base64, math
    from PIL import Image, ImageDraw
    paises = paises_do_dia(ed)
    if not paises:
        return False
    mb = base64.b64decode((Path(__file__).with_name("terra.b64")).read_text().strip())
    W, H, R = 180, 90, math.pi / 180

    def terra(la, lo):
        x, y = int((lo + 180) // 2) % W, max(0, min(H - 1, int((90 - la) // 2)))
        i = y * W + x
        return (mb[i >> 3] >> (i & 7)) & 1

    pts = []
    la = -82.0
    while la <= 84:
        st = 2.5 / max(.22, math.cos(la * R))
        lo = -180.0
        while lo < 180:
            if terra(la, lo):
                pts.append((math.cos(la * R) * math.sin(lo * R), math.sin(la * R), math.cos(la * R) * math.cos(lo * R)))
            lo += st
        la += 2.5
    mk = [((math.cos(LOC[c][0] * R) * math.sin(LOC[c][1] * R), math.sin(LOC[c][0] * R),
            math.cos(LOC[c][0] * R) * math.cos(LOC[c][1] * R)), n) for c, n in paises]
    S, r, cx, cy = 360, 160, 180, 180
    fundo = Image.new("RGB", (S, S), (12, 33, 82))  # mesma cor do cartão do e-mail
    d0 = ImageDraw.Draw(fundo)
    for k in range(r, 0, -8):  # disco com leve brilho no centro
        t = k / r
        cor = tuple(int(a + (b - a) * (1 - t) * .7) for a, b in zip((3, 11, 31), (19, 48, 110)))
        d0.ellipse((cx - k, cy - k, cx + k, cy + k), fill=cor)
    d0.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(29, 54, 112), width=2)
    quadros, N, inc = [], 24, 15 * R
    for f in range(N):
        a = (LOC[paises[0][0]][1] + 25 - f * (360 / N)) * R  # o 1º quadro mostra o país com mais notícias
        im = fundo.copy()
        dr = ImageDraw.Draw(im)

        def rot(p):
            x, y, z = p
            x1, z1 = x * math.cos(a) - z * math.sin(a), x * math.sin(a) + z * math.cos(a)
            return x1, y * math.cos(inc) - z1 * math.sin(inc), y * math.sin(inc) + z1 * math.cos(inc)

        for p in pts:
            x, y, z = rot(p)
            if z <= 0:
                continue
            k = .25 + .75 * z
            c = (int(19 + (127 - 19) * k), int(48 + (180 - 48) * k), int(110 + (255 - 110) * k))
            px, py = cx + x * r, cy - y * r
            dr.rectangle((px - 1, py - 1, px + 1, py + 1), fill=c)
        for i, (p, n) in enumerate(mk):
            x, y, z = rot(p)
            if z < -.02:
                continue
            px, py, rr = cx + x * r, cy - y * r, 3.5 + 2.2 * math.sqrt(n)
            fase = ((f / N) * 3 + i * .37) % 1
            rg = rr * (1 + fase * 1.8)
            ca = tuple(int(c1 * (1 - fase) + c2 * fase) for c1, c2 in zip((255, 138, 31), (19, 48, 110)))
            dr.ellipse((px - rg, py - rg, px + rg, py + rg), outline=ca, width=2)
            dr.rectangle((px - rr / 2, py - rr / 2, px + rr / 2, py + rr / 2), fill=(255, 194, 74) if i == 0 else (255, 138, 31))
        quadros.append(im)
    amostra = Image.new("RGB", (S * 2, S))
    amostra.paste(quadros[0], (0, 0)); amostra.paste(quadros[N // 2], (S, 0))
    ImageDraw.Draw(amostra).rectangle((0, 0, 40, 20), fill=(255, 138, 31))
    ImageDraw.Draw(amostra).rectangle((40, 0, 80, 20), fill=(255, 194, 74))
    pal = amostra.quantize(colors=40, method=Image.Quantize.MEDIANCUT)
    q = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in quadros]
    destino.parent.mkdir(parents=True, exist_ok=True)
    q[0].save(destino, save_all=True, append_images=q[1:], duration=130, loop=0, optimize=True, disposal=1)
    return True


def gerar_indice_arquivo() -> None:
    """docs/edicoes/index.json: a lista das edições guardadas, para a página de arquivo."""
    itens = []
    for p in sorted(ARQUIVO.glob("????-??-??.json"), reverse=True):
        try:
            ed = json.loads(p.read_text("utf-8"))
        except Exception:
            continue
        hs = ed.get("historias", [])
        top = next((h for h in hs if h.get("luto") or h.get("urgente")), None) or \
            next((h for h in sorted(hs, key=lambda h: ORD.get(h.get("nivel"), 1))), None)
        itens.append({"data": p.stem, "numero": ed.get("numero"), "edicao": ed.get("edicao", ""),
                      "saudacao": ed.get("saudacao", ""), "manchete": (top or {}).get("titulo", ""),
                      "resumo": ed.get("resumo", "")})
    (ARQUIVO / "index.json").write_text(json.dumps(itens, ensure_ascii=False, indent=1), "utf-8")


def gravar_site(ed: dict, quando: dt.datetime) -> None:
    ARQUIVO.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(ed, ensure_ascii=False, indent=1)
    (DOCS / "edition.json").write_text(texto, "utf-8")
    (ARQUIVO / f"{quando:%Y-%m-%d}.json").write_text(texto, "utf-8")
    cfg = {"buttondown_user": os.environ.get("BUTTONDOWN_USERNAME", "").strip(),
           "site_url": os.environ.get("SITE_URL", "").strip()}
    (DOCS / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), "utf-8")
    gerar_feed(cfg["site_url"])
    gerar_indice_arquivo()
    nome = f"mapa-{quando:%Y-%m-%d}.gif"
    try:
        if gerar_globo(ed, DOCS / "email" / nome):
            log(f"mapa do dia gerado: {nome}")
            antigos = sorted((DOCS / "email").glob("mapa-????-??-??.gif"))[:-30]
            for a in antigos:
                a.unlink()
    except Exception as erro:  # o mapa é enfeite: se falhar, a edição sai sem ele
        log(f"não consegui gerar o mapa do dia: {erro}")
    log(f"site atualizado: edição nº {ed['numero']}")


# --------------------------------------------------------------------------- Buttondown

def _bd_headers(enviar=False):
    h = {"Authorization": f"Token {os.environ['BUTTONDOWN_API_KEY']}", "Content-Type": "application/json",
         "X-API-Version": "2026-04-01"}
    if enviar:
        # Confirmação exigida pelo Buttondown para envios via API (o dono do jornal optou pelo envio automático).
        h["X-Buttondown-Live-Dangerously"] = "true"
    return h


def _bd(metodo, caminho, enviar=False, **kw):
    r = requests.request(metodo, BD_API + caminho, headers=_bd_headers(enviar), timeout=60, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"Buttondown {metodo} {caminho} -> {r.status_code}: {r.text[:500]}")
    return r.json() if r.text.strip() else {}


def _texto_simples(ed: dict, site: str) -> str:
    """Versão só texto do e-mail (ajuda a não cair no spam)."""
    linhas = [f"{ed['saudacao']}, leitor!", "", ed["resumo"], ""]
    go = ed.get("goias") or {}
    for titulo, hs in (("BRASIL E MUNDO", ed["historias"]), ("GOIÁS E GOIÂNIA", go.get("historias", []))):
        if not hs:
            continue
        linhas += [titulo, ""]
        for h in sorted(hs, key=lambda h: ORD[h["nivel"]]):
            linhas += [f"[{h['nivel'].upper()}] {h['titulo']}", h["aconteceu"], ""]
    if site:
        linhas += [f"Edição completa: {site}", ""]
    linhas += ["O CreNN é escrito com inteligência artificial (Claude) a partir das fontes citadas e pode conter erros.",
               "Não quer mais receber? Responda este e-mail com a palavra SAIR."]
    return "\n".join(linhas)


def _lista_emails(texto: str) -> list[str]:
    vistos, saida = set(), []
    for e in re.split(r"[\s,;]+", texto or ""):
        e = e.strip().lower()
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e) and e not in vistos:
            vistos.add(e)
            saida.append(e)
    return saida


def enviar_gmail(ed: dict, modo: str) -> None:
    """Envio pelo Gmail do dono do jornal, para um grupo pequeno de teste (enquanto o Buttondown não libera)."""
    import smtplib
    from email.message import EmailMessage
    from email.utils import formataddr, make_msgid

    usuario = os.environ.get("GMAIL_USUARIO", "").strip()
    senha = re.sub(r"\s", "", os.environ.get("GMAIL_SENHA_APP", ""))
    if not usuario:
        log("falta a variável GMAIL_USUARIO: pulei o e-mail")
        return
    site = os.environ.get("SITE_URL", "").strip()
    previa = os.environ.get("EMAIL_PREVIA", "").strip() or usuario
    amigos = [e for e in _lista_emails(os.environ.get("DESTINATARIOS_TESTE", "")) if e not in (previa.lower(), usuario.lower())]
    assunto, corpo = email_html(ed, site)
    corpo = corpo.replace(
        'Não quer mais receber? <a href="{{ unsubscribe_url }}" style="color:%s">Cancelar inscrição</a>.' % COR["media"],
        'Não quer mais receber? Responda este e-mail com a palavra <b>SAIR</b>.')
    texto = _texto_simples(ed, site)

    def mandar(titulo, ocultos):
        msg = EmailMessage()
        msg["Subject"] = titulo
        msg["From"] = formataddr(("CreNN", usuario))
        msg["To"] = previa if not ocultos else usuario
        msg["Message-ID"] = make_msgid(domain="crenn.local")
        msg.set_content(texto)
        msg.add_alternative(corpo, subtype="html")
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as smtp:
            smtp.login(usuario, senha)
            for i in range(0, max(len(ocultos), 1), 40):
                lote = ocultos[i:i + 40]
                smtp.send_message(msg, to_addrs=(lote + [usuario]) if ocultos else [previa])

    mandar("Prévia · " + assunto, [])
    log("prévia enviada pelo Gmail")
    if modo != "normal" or not amigos:
        log("só a prévia foi enviada" + ("" if amigos else " (nenhum amigo na lista DESTINATARIOS_TESTE)"))
        return
    hora = int(os.environ.get("HORA_ENVIO", "7"))
    alvo = agora().replace(hour=hora, minute=0, second=0, microsecond=0)
    espera = (alvo - agora()).total_seconds()
    if espera > 0:
        log(f"aguardando até {alvo:%H:%M} para enviar aos amigos. Para cancelar, cancele esta execução no GitHub (Actions).")
        time.sleep(espera)
    mandar(assunto, amigos)
    log(f"edição enviada para {len(amigos)} amigo(s), em cópia oculta")


def enviar_email(ed: dict, modo: str) -> None:
    if os.environ.get("GMAIL_SENHA_APP", "").strip():
        enviar_gmail(ed, modo)
        return
    if not os.environ.get("BUTTONDOWN_API_KEY"):
        log("sem BUTTONDOWN_API_KEY: pulei o e-mail")
        return
    site = os.environ.get("SITE_URL", "").strip()
    assunto, corpo = email_html(ed, site)
    # sem "description": no modelo padrão do Buttondown ela repetia o resumo em cinza acima do jornal
    dados = {"subject": assunto, "body": corpo, "status": "draft", "template": "naked"}
    if site:
        dados["image"] = site.rstrip("/") + "/email/topo.png"
    try:
        email = _bd("POST", "/emails", json=dados)
    except RuntimeError as erro:
        # se o plano não aceitar o modo "naked", manda o mesmo HTML dentro do modelo padrão do Buttondown
        log(f"modo naked recusado ({erro}); usando o modelo padrão")
        dados.pop("template")
        dados["body"] = "<!-- buttondown-editor-mode: fancy -->\n" + corpo
        email = _bd("POST", "/emails", json=dados)
    eid = email.get("id")
    log(f"rascunho criado: {eid}")
    previa = os.environ.get("EMAIL_PREVIA", "").strip()
    if previa:
        _bd("POST", f"/emails/{eid}/send-draft", json={"recipients": [previa]})
        log("prévia enviada")
    if modo != "normal":
        log("modo teste: o e-mail ficou como rascunho e NÃO será enviado aos inscritos")
        return
    hora = int(os.environ.get("HORA_ENVIO", "7"))
    alvo = agora().replace(hour=hora, minute=0, second=0, microsecond=0)
    minimo = agora() + dt.timedelta(minutes=10)
    if alvo < minimo:
        alvo = minimo  # a geração atrasou: sai assim que possível, ainda com alguns minutos para cancelar
    quando_utc = alvo.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _bd("PATCH", f"/emails/{eid}", enviar=True, json={"status": "scheduled", "publish_date": quando_utc})
    log(f"envio agendado para {alvo:%d/%m %H:%M} (Brasília)")


def cancelar() -> None:
    dados = _bd("GET", "/emails", params={"status": "scheduled"})
    emails = dados.get("results", [])
    if not emails:
        log("nenhum e-mail agendado para cancelar")
        return
    alvo = sorted(emails, key=lambda e: e.get("publish_date") or "")[-1]
    _bd("PATCH", f"/emails/{alvo['id']}", json={"status": "draft"})
    log(f"envio cancelado: '{alvo.get('subject')}' voltou para rascunho no Buttondown")


# --------------------------------------------------------------------------- main

def main() -> int:
    modo = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MODO", "normal")).strip() or "normal"
    if modo not in {"normal", "teste", "sem-ia", "cancelar", "publicar", "publicar-teste"}:
        log(f"modo desconhecido: {modo}")
        return 2
    if modo == "cancelar":
        cancelar()
        return 0
    quando = agora()
    caminho_ant = DOCS / "edition.json"
    anterior = json.loads(caminho_ant.read_text("utf-8")) if caminho_ant.exists() else None

    if modo.startswith("publicar"):
        if not anterior:
            log("não há docs/edition.json para publicar")
            return 1
        etapa = os.environ.get("ETAPA", "tudo").strip() or "tudo"
        ed = normalizar_edicao(anterior, quando)
        hoje = f"{quando.day} de {MESES[quando.month - 1]}"
        if etapa in ("site", "tudo"):
            gravar_site(ed, quando)
        # aceita "1º de janeiro" (ordinal do dia 1) e evita casar "11 de" com "1 de"
        if not re.search(rf"(?<!\d){quando.day}[º°]?\s+de\s+{MESES[quando.month - 1]}\b", ed["edicao"]):
            log(f"a edição em docs/edition.json não é de hoje ({ed['edicao']}): não mando e-mail")
            return 0
        if etapa == "site":
            return 0
        if (DOCS / "email" / f"mapa-{quando:%Y-%m-%d}.gif").exists():
            ed["_mapa"] = f"mapa-{quando:%Y-%m-%d}.gif"
        ja_foi = ULTIMO_ENVIO.exists() and ULTIMO_ENVIO.read_text().strip() == f"{quando:%Y-%m-%d}"
        if modo == "publicar" and not ja_foi:
            enviar_email(ed, "normal")
            ULTIMO_ENVIO.write_text(f"{quando:%Y-%m-%d}\n")
        else:
            log("edição de hoje já enviada aos amigos: mando só a prévia" if ja_foi else "modo de teste: só a prévia")
            enviar_email(ed, "teste")
        return 0

    if modo == "sem-ia":
        if not anterior:
            log("não há docs/edition.json para reaproveitar")
            return 1
        bruto = dict(anterior)
        anterior_para_numero = dict(anterior, numero=int(anterior.get("numero", 1)) - 1)
        ed = montar_edicao(bruto, anterior_para_numero, quando)
    else:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            log("falta ANTHROPIC_API_KEY")
            return 1
        modelo = os.environ.get("MODELO", "").strip() or "claude-sonnet-5-5"
        ant_txt, quem = resumo_anterior(anterior)
        prompt = INSTRUCOES.format(hoje=data_extenso(quando), hora=f"{quando:%H:%M}", anterior=ant_txt, quem=quem)
        ultimo_erro = None
        ed = None
        for tentativa in range(2):
            try:
                texto = pedir_ao_claude(prompt, modelo)
                ed = montar_edicao(extrair_json(texto), anterior, quando)
                break
            except Exception as e:  # JSON quebrado ou edição fraca: tenta mais uma vez
                ultimo_erro = e
                log(f"tentativa {tentativa + 1} falhou: {e}")
                time.sleep(5)
        if ed is None:
            log(f"não foi possível gerar a edição: {ultimo_erro}")
            return 1

    gravar_site(ed, quando)
    enviar_email(ed, "normal" if modo == "normal" else "teste")
    return 0


if __name__ == "__main__":
    sys.exit(main())
