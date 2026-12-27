"""Roteiro do plantão para o estúdio em dupla já aprovado da Bahia."""
import datetime as dt
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo
import yaml

OUT=Path("output/plantao_ba")
TZ=ZoneInfo("America/Bahia")
TITULOS={"calor":"ONDA DE CALOR","ciclone":"AVISO DE CICLONE","granizo":"RISCO DE GRANIZO","temporal":"RISCO DE TEMPORAL",
"chuva":"CHUVA INTENSA","vento":"VENTOS FORTES","inundacao":"RISCO DE INUNDAÇÃO",
"alagamento":"RISCO DE ALAGAMENTO","enxurrada":"RISCO DE ENXURRADA","tornado":"RISCO DE TORNADO"}
NIVEIS={"Extreme":"VERMELHO · GRANDE PERIGO","Severe":"LARANJA · PERIGO","Moderate":"AMARELO · PERIGO POTENCIAL","Minor":"AVISO OFICIAL","Unknown":"AVISO OFICIAL"}

def limpar(s):
    return re.sub(r"\s+"," ",re.sub(r"<[^>]*>"," ",s)).strip()

def horario(s):
    d=dt.datetime.fromisoformat(s).astimezone(TZ)
    return f"dia {d.day} do {d.month}"

def roteiro(rel):
    agora=dt.datetime.now(TZ)
    if not dt.timedelta(0)<=agora-dt.datetime.fromisoformat(rel["emitido_em"])<=dt.timedelta(hours=2):
        raise ValueError("Consulta vencida")
    oficiais=rel.get("avisos_oficiais") or []
    if oficiais:
        from padrao_alertas import montar as padrao,cartazes
        beats,legenda,lista=padrao(oficiais,"Bahia","@previsaoba",agora,TZ)
        OUT.mkdir(parents=True,exist_ok=True)
        (OUT/"LISTA_COMPLETA.txt").write_text(lista,encoding="utf-8")
        fim=min(a["fim"] for a in oficiais if dt.datetime.fromisoformat(a["fim"])>agora)
        return dict(tipo="alerta",apresenta="bia",validade=fim,titulo=beats[0]["dados"]["titulo"].upper(),
                    etiquetas=["AVISOS OFICIAIS"],selo="ALERTA",ceu="tempestade",trilha=False,fonte="Defesa Civil / INMET",
                    ticker=["DEFESA CIVIL 199","BOMBEIROS 193"],falas=cartazes(beats),legenda=legenda)
    e=rel["eventos"][0]
    if dt.datetime.fromisoformat(e["fim"])<=agora:raise ValueError("Aviso vencido")
    oficial=e["fonte"]!="ICON + GFS"
    if not oficial and e["tipo"] in ("tornado","inundacao","alagamento","enxurrada","ciclone"):raise ValueError("Exige fonte oficial")
    titulo=TITULOS[e["tipo"]]
    cidades=list(dict.fromkeys(e["cidades"]))
    if not oficial:
        cidades=list(dict.fromkeys(x["local"] for x in rel["eventos"] if x["fonte"]==e["fonte"] and x["tipo"]==e["tipo"] and x["inicio"]<e["fim"] and x["fim"]>e["inicio"]))
    nivel=NIVEIS.get(e.get("severidade"),"AVISO OFICIAL") if oficial else "PREVISÃO ICON + GFS"
    from fontes_reserva import rotulo_modelos
    fonte=e["fonte"] if oficial else rotulo_modelos(); url=e["url"]
    area = ", ".join(cidades) if len(cidades)<=10 else f"{len(cidades)} municípios"
    falas=[{"cena":"abertura","fala":f"{titulo.capitalize()} na Bahia. {fonte}, nível {nivel.lower()}."}]
    if len(cidades)>10:
        falas.append({"cena":"alerta","titulo":titulo,"detalhe":area,"fala":f"Áreas sob aviso: {area}."})
    else:
        for i in range(0,len(cidades),3):
            grupo=cidades[i:i+3]
            falas.append({"cena":"alerta","titulo":titulo,"detalhe":" · ".join(grupo),
                          "fala":", ".join(grupo)+"."})
    falas.append({"cena":"alerta","titulo":"VALIDADE","detalhe":f"{horario(e['inicio'])} até {horario(e['fim'])}",
                  "fala":f"De {horario(e['inicio'])} até {horario(e['fim'])}."})
    if oficial:
        descricao=limpar(e.get("descricao",""))
        for m in re.finditer(r"(?i)(?:chuva\s+(?:entre|de|até)\s+[^.;]+|(?:ventos intensos|rajadas(?: de vento)?)\s*\([^)]*\))",descricao):
            detalhe=m.group(0)
            fala=re.sub(r"mm/h","milímetros por hora",detalhe,flags=re.I)
            fala=re.sub(r"mm/dia","milímetros por dia",fala,flags=re.I)
            fala=re.sub(r"km/h","quilômetros por hora",fala,flags=re.I)
            falas.append({"cena":"alerta","titulo":"DADOS DO AVISO","detalhe":detalhe,"fala":fala+"."})
    elif e["tipo"] in ("chuva","vento"):
        unidade=e["unidade"].replace("km/h","quilômetros por hora").replace("mm","milímetros")
        falas.append({"cena":"alerta","titulo":e["local"],"detalhe":f"{e['valor']:g} {e['unidade']}","fala":f"Em {e['local']}, os dois modelos apontam pelo menos {e['valor']:g} {unidade}."})
    falas.extend([{"cena":"frase","fala":"Este é um aviso de risco, não confirmação de ocorrência. Não atravesse vias alagadas e acompanhe as orientações oficiais."},
                 {"cena":"frase","fala":"Em emergência, Defesa Civil um nove nove, Bombeiros um nove três."},
                 {"cena":"cta","chamada":"COMPARTILHE O ALERTA","sub":"@previsaoba","fala":"Envie este alerta para quem mora nessas localidades."}])
    legenda=f"{titulo} — {nivel}\nValidade: {horario(e['inicio'])} até {horario(e['fim'])}\nMunicípios: {area}\nFonte: {fonte} — {url}\nDefesa Civil 199 | Bombeiros 193\n@previsaoba"
    if len(legenda)>2100:legenda=f"{titulo} — {nivel}\nMunicípios no vídeo e na fonte: {url}\nValidade: {horario(e['fim'])}\n@previsaoba"
    return dict(tipo="alerta",apresenta="bia",validade=e["fim"],titulo=titulo,etiquetas=[nivel,fonte],selo="ALERTA",
        ceu="tempestade",trilha=False,fonte=fonte,ticker=["DEFESA CIVIL 199","BOMBEIROS 193"],
        falas=falas,legenda=legenda)

if __name__=="__main__":
    rel=json.loads((OUT/"consulta.json").read_text())
    (OUT/"roteiro.yaml").write_text(yaml.safe_dump(roteiro(rel),allow_unicode=True,sort_keys=False),encoding="utf-8")
