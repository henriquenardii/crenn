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


# --------------------------------------------------------------------------- saídas

ORD = {"alta": 0, "media": 1, "baixa": 2}
SELO = {"alta": "▲ ALTA", "media": "▶ MÉDIA", "baixa": "▼ BAIXA"}


def _md(texto: str) -> str:
    """Texto que vem da IA entra no e-mail como texto, nunca como markup."""
    t = html.escape(texto or "", quote=False)
    return re.sub(r"([\\`*_\[\]#>|])", r"\\\1", t)


def _hist_md(h: dict, local=False) -> str:
    fontes = " · ".join(f"[{_md(f['nome'])}]({f['url']})" for f in h.get("fontes", []))
    partes = [f"**{SELO[h['nivel']]} · {_md(h['regiao'])}**  ", f"### {_md(h['titulo'])}", "",
              f"**O que aconteceu.** {_md(h['aconteceu'])}", "",
              f"**Por que importa.** {_md(h['importa'])}", "",
              f"**O que observar.** {_md(h['observar'])}"]
    if local and h.get("afeta"):
        partes += ["", f"**Como isso te afeta.** {_md(h['afeta'])}"]
    if fontes:
        partes += ["", f"Fontes: {fontes}"]
    return "\n".join(partes)


def email_markdown(ed: dict, site_url: str) -> tuple[str, str]:
    hs = sorted(ed["historias"], key=lambda h: ORD[h["nivel"]])
    manchete = hs[0]["titulo"] if hs else "Edição do dia"
    assunto = f"CreNN nº {ed['numero']}: {manchete}"[:150]
    linhas = [f"## {ed['saudacao']}, leitor!", "", _md(ed["resumo"]), ""]
    if site_url:
        linhas += [f"[Abrir a edição no site, com filtros e agenda]({site_url})", ""]
    linhas += ["---", "", "## Brasil e mundo", ""]
    for h in hs:
        linhas += [_hist_md(h), "", "---", ""]
    go = ed.get("goias") or {}
    if go.get("historias"):
        linhas += ["## Goiás e Goiânia", "", _md(go.get("resumo", "")), ""]
        for h in sorted(go["historias"], key=lambda h: ORD[h["nivel"]]):
            linhas += [_hist_md(h, local=True), "", "---", ""]
    agenda = (ed.get("agenda") or []) + (go.get("agenda") or [])
    if agenda:
        linhas += ["## O que vem por aí", ""]
        linhas += [f"- **{_md(a['data'])}**: {_md(a['item'])} ({_md(a['regiao'])})" for a in agenda]
        linhas += [""]
    linhas += ["---", "",
               "*O CreNN é produzido com inteligência artificial (Claude) a partir das fontes citadas em cada história. "
               "Pode conter erros: confira os detalhes nas fontes. Tá na pauta, tá no CreNN.*", "",
               "Gostou? Encaminhe para um amigo."]
    return assunto, "\n".join(linhas)


def gerar_feed(site_url: str) -> None:
    eds = sorted(ARQUIVO.glob("*.json"), reverse=True)[:30]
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


def gravar_site(ed: dict, quando: dt.datetime) -> None:
    ARQUIVO.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(ed, ensure_ascii=False, indent=1)
    (DOCS / "edition.json").write_text(texto, "utf-8")
    (ARQUIVO / f"{quando:%Y-%m-%d}.json").write_text(texto, "utf-8")
    cfg = {"buttondown_user": os.environ.get("BUTTONDOWN_USERNAME", "").strip(),
           "site_url": os.environ.get("SITE_URL", "").strip()}
    (DOCS / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), "utf-8")
    gerar_feed(cfg["site_url"])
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


def enviar_email(ed: dict, modo: str) -> None:
    if not os.environ.get("BUTTONDOWN_API_KEY"):
        log("sem BUTTONDOWN_API_KEY: pulei o e-mail")
        return
    assunto, corpo = email_markdown(ed, os.environ.get("SITE_URL", "").strip())
    email = _bd("POST", "/emails", json={"subject": assunto, "body": corpo, "status": "draft",
                                          "description": ed.get("resumo", "")[:300]})
    eid = email.get("id")
    log(f"rascunho criado: {eid}")
    previa = os.environ.get("EMAIL_PREVIA", "").strip()
    if previa:
        _bd("POST", f"/emails/{eid}/send-draft", json={"recipients": [previa]})
        log(f"prévia enviada para {previa}")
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
    if modo not in {"normal", "teste", "sem-ia", "cancelar"}:
        log(f"modo desconhecido: {modo}")
        return 2
    if modo == "cancelar":
        cancelar()
        return 0
    quando = agora()
    caminho_ant = DOCS / "edition.json"
    anterior = json.loads(caminho_ant.read_text("utf-8")) if caminho_ant.exists() else None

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
