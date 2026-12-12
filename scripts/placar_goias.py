#!/usr/bin/env python3
"""Placar da bancada goiana: como os deputados federais (e, se der, os senadores) de Goiás
votaram nas votações nominais importantes do plenário. Fonte: dados abertos da Câmara e do Senado.
Grava docs/placar_go.json. Roda no GitHub Actions (tem acesso à internet)."""
import json, re, sys, time, datetime as dt, urllib.request, urllib.parse
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "docs" / "placar_go.json"
CAM = "https://dadosabertos.camara.leg.br/api/v2"
DIAS = int(sys.argv[1]) if len(sys.argv) > 1 else 45
MAXV = 8
DEBUG = "--debug" in sys.argv


def get(url, **params):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    for tentativa in range(4):
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "CreNN/1.0 (jornal pessoal)"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.load(r)
        except Exception as e:  # noqa
            if tentativa == 3:
                print(f"falhou: {url} ({e})")
                return None
            time.sleep(2 + tentativa * 3)


def paginas(url, **params):
    j = get(url, **params)
    while j:
        yield from j.get("dados", [])
        prox = next((l["href"] for l in j.get("links", []) if l.get("rel") == "next"), None)
        j = get(prox) if prox else None


IMPORTANTE = re.compile(r"^(Aprovad[oa]s?|Rejeitad[oa]s?)\b[^.]{0,40}?\b(?:a|o)s?\s+(Proposta de Emenda|Projeto|Substitutivo|Medida Provis|Emenda Aglutinativa|Subemenda Substitutiva)", re.I)
FORA = re.compile(r"requerimento|preferência|adiamento|retirada de pauta|encerramento da discussão|interstício|redação final", re.I)


def camara():
    hoje = dt.date.today()
    ini = hoje - dt.timedelta(days=DIAS)
    deps = list(paginas(f"{CAM}/deputados", siglaUf="GO", ordem="ASC", ordenarPor="nome", itens=100))
    bancada = []
    for d in deps:
        info = (get(f"{CAM}/deputados/{d['id']}") or {}).get("dados") or {}
        bancada.append({"id": d["id"], "nome": d["nome"], "partido": d.get("siglaPartido") or "", "sexo": info.get("sexo") or ""})
    print(f"Câmara: {len(bancada)} deputados de GO em exercício")
    cand = []
    for v in paginas(f"{CAM}/votacoes", dataInicio=ini.isoformat(), dataFim=hoje.isoformat(), itens=200, ordem="DESC", ordenarPor="dataHoraRegistro"):
        if (v.get("siglaOrgao") or "").upper() != "PLEN":
            continue
        desc = v.get("descricao") or ""
        if DEBUG:
            print("  PLEN", v.get("id"), v.get("data"), desc[:110])
        if FORA.search(desc) or not IMPORTANTE.search(desc):
            continue
        cand.append(v)
    print(f"Câmara: {len(cand)} votações de plenário candidatas")
    saida = []
    for v in cand:
        if len(saida) >= MAXV:
            break
        vid = v["id"]
        votos = list(paginas(f"{CAM}/votacoes/{vid}/votos"))
        if not votos:
            continue  # votação simbólica: não há voto por deputado
        det = (get(f"{CAM}/votacoes/{vid}") or {}).get("dados", {}) or {}
        prop = None
        for chave in ("proposicoesAfetadas", "objetosPossiveis"):
            for p in det.get(chave) or []:
                if p.get("siglaTipo") in ("PEC", "PLP", "PL", "MPV", "PDL", "PLN", "PRC"):
                    prop = p
                    break
            if prop:
                break
        # o nome que vale é o que está escrito na votação (às vezes a proposta vem apensada a outra mais antiga)
        m = re.search(r"(Proposta de Emenda à Constituição|Projeto de Lei Complementar|Projeto de Lei|Medida Provisória|Projeto de Decreto Legislativo)\s+n[º°o.]*\s*([\d.]+),?\s+de\s+(\d{4})", v.get("descricao") or "", re.I)
        if m:
            sig = {"proposta de emenda à constituição": "PEC", "projeto de lei complementar": "PLP", "projeto de lei": "PL", "medida provisória": "MPV", "projeto de decreto legislativo": "PDL"}[m[1].lower()]
            num, ano = m[2].replace(".", ""), m[3]
            todas = (det.get("proposicoesAfetadas") or []) + (det.get("objetosPossiveis") or [])
            achou = next((p for p in todas if p.get("siglaTipo") == sig and str(p.get("numero")) == num and str(p.get("ano")) == ano), None)
            if not achou:
                lst = (get(f"{CAM}/proposicoes", siglaTipo=sig, numero=num, ano=ano) or {}).get("dados") or []
                if lst:
                    achou = (get(f"{CAM}/proposicoes/{lst[0]['id']}") or {}).get("dados")
            if achou:
                prop = achou
            nome_prop = f"{sig} {num}/{ano}"
        else:
            nome_prop = f"{prop['siglaTipo']} {prop['numero']}/{prop['ano']}" if prop else (v.get("proposicaoObjeto") or "")
        ementa = (prop or {}).get("ementa") or ""
        cont = {"Sim": 0, "Não": 0, "Abstenção": 0, "Obstrução": 0}
        go = {}
        extra = {}
        for x in votos:
            t = (x.get("tipoVoto") or "").strip()
            if t in cont:
                cont[t] += 1
            d = x.get("deputado_") or {}
            if (d.get("siglaUf") or "").upper() == "GO":
                go[str(d.get("id"))] = t
                extra[str(d.get("id"))] = {"nome": d.get("nome"), "partido": d.get("siglaPartido") or ""}
        gov = None
        for o in (get(f"{CAM}/votacoes/{vid}/orientacoes") or {}).get("dados", []) or []:
            sig = (o.get("siglaPartidoBloco") or "") + " " + (o.get("codTipoLideranca") or "")
            if DEBUG:
                print("    orientação", o.get("siglaPartidoBloco"), o.get("codTipoLideranca"), o.get("orientacaoVoto"))
            if re.search(r"\bGov", sig, re.I) or (o.get("codTipoLideranca") or "").upper() == "G":
                gov = o.get("orientacaoVoto")
        saida.append({
            "id": vid, "casa": "Câmara", "data": v.get("data"), "hora": (v.get("dataHoraRegistro") or "")[11:16],
            "proposicao": nome_prop, "turno": (re.search(r"em (primeiro|segundo) turno", v.get("descricao") or "", re.I) or [None, None])[1], "ementa": ementa[:400], "descricao": (v.get("descricao") or "")[:500],
            "aprovada": bool(v.get("aprovacao")), "placar": cont, "governo": gov, "votos": go, "extra": extra,
            "link": (f"https://www.camara.leg.br/proposicoesWeb/fichadetramitacao?idProposicao={prop['id']}"
                     if prop and prop.get("id") else "https://www.camara.leg.br/busca-portal/votacoes"),
        })
        print(f"  ok {vid} {nome_prop} {v.get('data')} sim={cont['Sim']} não={cont['Não']} GO={len(go)}")
    for v in saida:  # quem votou por GO mas saiu da lista atual também aparece
        for i, info in v.pop("extra").items():
            if not any(str(b["id"]) == i for b in bancada):
                bancada.append({"id": int(i), "nome": info["nome"], "partido": info["partido"], "fora": True})
    return bancada, saida


def main():
    bancada, vot = camara()
    if not bancada:
        print("Sem dados da Câmara; mantendo o arquivo anterior.")
        return
    dados = {
        "atualizado": dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).strftime("%d/%m/%Y %H:%M"),
        "fonte": "Câmara dos Deputados · Dados Abertos",
        "bancada": bancada,
        "votacoes": vot,
    }
    novo = json.dumps(dados, ensure_ascii=False, indent=1)
    velho = SAIDA.read_text(encoding="utf-8") if SAIDA.exists() else ""
    def sem_hora(s):
        return re.sub(r'"atualizado": "[^"]*"', "", s)
    if sem_hora(novo) == sem_hora(velho):
        print("Nada mudou no placar.")
        return
    SAIDA.write_text(novo, encoding="utf-8")
    print(f"Placar gravado: {len(vot)} votações, {len(bancada)} parlamentares.")


if __name__ == "__main__":
    main()
