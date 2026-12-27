"""Plantão BA independente: INMET CAP + dois modelos ICON/GFS.
Não importa componentes dos Reels nem do workflow antigo."""
import datetime as dt
import json
import math
import os
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
import yaml
from urllib.parse import urljoin, urlparse
from politica_alertas import filtrar_oficiais as _pol_oficiais, filtrar_modelos as _pol_modelos

TZ = ZoneInfo("America/Bahia")
def locais():
    doc=yaml.safe_load(Path("config/locais.yaml").read_text(encoding="utf-8"))
    rows=[x for x in doc["locations"] if x.get("type")=="city" and str(x.get("ibge","")).startswith("29")]
    if len({x["ibge"] for x in rows})!=417:
        raise ValueError("Cadastro BA não contém 417 municípios distintos")
    return rows

MODELOS=("icon_seamless","gfs_seamless")
INMET="https://apiprevmet3.inmet.gov.br/avisos/ativos"
API="https://api.open-meteo.com/v1/forecast"
TIPOS={"ONDA DE CALOR":"calor","TEMPESTADE":"temporal","CHUVAS INTENSAS":"chuva",
       "ACUMULADO DE CHUVA":"chuva","GRANIZO":"granizo",
       "VENDAVAL":"vento","CICLONE":"ciclone",
       "CICLONE EXTRATROPICAL":"ciclone",
       "CICLONE TROPICAL":"ciclone","CICLONE SUBTROPICAL":"ciclone",
       "INUNDACAO":"inundacao","ALAGAMENTO":"alagamento","ENXURRADA":"enxurrada",
       "TORNADO":"tornado","TRANSBORDAMENTO":"inundacao"}
PRIORIDADE={"calor":4,"tornado":9,"inundacao":8,"enxurrada":8,"alagamento":7,"ciclone":6,"granizo":5,"temporal":4,"chuva":3,"vento":2}
NS={"c":"urn:oasis:names:tc:emergency:cap:1.2"}

def normal(s):
    return "".join(ch for ch in unicodedata.normalize("NFD",str(s)) if not unicodedata.combining(ch)).upper().strip()

def obter(url,params=None):
    for tentativa in range(3):
        try:
            r=requests.get(url,params=params,timeout=(10,35),
                 headers={"User-Agent":"PlantaoBA/1.0 (monitor meteorologico publico)"})
            if r.status_code in (429,500,502,503,504) and tentativa < 2:
                espera = r.headers.get("Retry-After","")
                if espera:
                    try:
                        segundos = float(espera)
                    except ValueError:
                        from email.utils import parsedate_to_datetime
                        try:
                            segundos=(parsedate_to_datetime(espera)-dt.datetime.now(dt.timezone.utc)).total_seconds()
                        except (TypeError, ValueError):
                            segundos=120
                    if segundos>60:
                        r.raise_for_status()
                else:
                    segundos=20*(tentativa+1)
                time.sleep(max(1,segundos))
                continue
            r.raise_for_status()
            if r.url.split("/")[2] != url.split("/")[2]:
                raise ValueError("Redirecionamento não autorizado")
            return r
        except (requests.Timeout,requests.ConnectionError):
            if tentativa == 2:
                raise
            time.sleep(10*(tentativa+1))

def avisos_inmet(agora):
    j=obter(INMET).json()
    if not isinstance(j.get("hoje"),list) or not isinstance(j.get("futuro"),list):
        raise ValueError("Lista INMET incompleta")
    ids=set()
    for item in j["hoje"]+j["futuro"]:
        municipios=normal(item.get("municipios",""))
        if re.search(r"\s-\sBA\s+\(29\d{5}\)",municipios):
            ids.add(str(item["id"]))
    out=[]
    for ident in sorted(ids):
        if not ident.isdigit(): raise ValueError("ID inválido do INMET")
        root=ET.fromstring(obter("https://apiprevmet3.inmet.gov.br/avisos/rss/"+ident).content)
        def top(k):return root.findtext("c:"+k,"",NS)
        if top("status")!="Actual" or top("msgType") not in ("Alert","Update") or top("scope")!="Public":
            continue
        if not top("sender").lower().endswith("@inmet.gov.br"):continue
        emitido=dt.datetime.fromisoformat(top("sent"))
        if not emitido.tzinfo or emitido > agora+dt.timedelta(minutes=5):continue
        for info in root.findall("c:info",NS):
            def field(k):return info.findtext("c:"+k,"",NS)
            if field("language") not in ("pt","pt-BR"):continue
            tipo=TIPOS.get(normal(field("event")))
            if not tipo:continue
            inicio=dt.datetime.fromisoformat(field("onset") or field("effective"))
            fim=dt.datetime.fromisoformat(field("expires"))
            if not inicio.tzinfo or not fim.tzinfo or fim<=agora or inicio>agora+dt.timedelta(hours=24):
                continue
            params={p.findtext("c:valueName","",NS):p.findtext("c:value","",NS)
                    for p in info.findall("c:parameter",NS)}
            municipios_ba=re.findall(
                r"(?:^|,)\s*([^,]+?)\s+-\s+BA\s+\(\d{7}\)",params.get("Municipios",""))
            cidades=list(dict.fromkeys(x.strip() for x in municipios_ba))
            url=field("web")
            if not cidades or not url.startswith("https://avisos.inmet.gov.br/"):
                continue
            out.append({"tipo":tipo,"inicio":inicio.isoformat(),"fim":fim.isoformat(),
                        "local":cidades[0],"cidades":cidades,"aviso_id":top("identifier"),
                        "severidade":field("severity"),"evento":field("event"),
                        "url":url,"fonte":"INMET","descricao":field("description")})
    return list({(x["aviso_id"],x["tipo"],x["inicio"]):x for x in out}.values())

def horas(resposta,agora):
    hourly=resposta["hourly"]; units=resposta["hourly_units"]
    if units["precipitation"]!="mm" or units["wind_gusts_10m"]!="km/h":
        raise ValueError("Unidades inesperadas")
    first=agora.replace(minute=0,second=0,microsecond=0)+dt.timedelta(hours=1)
    out={}
    for i,raw in enumerate(hourly["time"]):
        h=dt.datetime.fromisoformat(raw).replace(tzinfo=TZ)
        if first<=h<first+dt.timedelta(hours=24):
            x={k:hourly[k][i] for k in ("precipitation","wind_gusts_10m","weather_code")}
            if any(v is None or not math.isfinite(float(v)) or float(v)<0 for v in x.values()):
                raise ValueError("Previsão incompleta")
            out[h]=x
    if len(out)!=24:raise ValueError("Janela horária incompleta")
    return out

def sinais(h):
    resultado=[]
    for instante,r in sorted(h.items()):
        def adicionar(tipo,val,unidade,dur=1):
            resultado.append({"tipo":tipo,"inicio":instante.isoformat(),
                "fim":(instante+dt.timedelta(hours=dur)).isoformat(),
                "valor":round(float(val),1),"unidade":unidade})
        w=int(r["weather_code"])
        if w in (95,96,99):adicionar("temporal",w,"WMO")
        if w in (96,99):adicionar("granizo",w,"WMO")
        if r["wind_gusts_10m"]>=60:adicionar("vento",r["wind_gusts_10m"],"km/h")
        if r["precipitation"]>=20:adicionar("chuva",r["precipitation"],"mm em 1h")
        for n,lim in ((3,30),(24,50)):
            janela=[h.get(instante+dt.timedelta(hours=k)) for k in range(n)]
            if all(janela):
                mm=sum(z["precipitation"] for z in janela)
                if mm>=lim:adicionar("chuva",mm,f"mm em {n}h",n)
    return resultado


IDAP="https://idapfile.mdr.gov.br/idap/api/rss/cap"

def campo(n,k):
    return next((x.text or "" for x in n if x.tag.split("}")[-1]==k),"")

def tipo_hidro(texto):
    t=normal(texto)
    for padrao,tipo in [(r"TORNADO","tornado"),(r"TRANSBORD|INUNDAC|ENCHENTE","inundacao"),(r"ENXURRADA","enxurrada"),(r"ALAGAMENTO","alagamento"),(r"GRANIZO","granizo"),(r"TEMPESTADE|TEMPORAL","temporal"),(r"CHUVA","chuva"),(r"VENDAVAL|VENTO","vento"),(r"CICLONE","ciclone")]:
        if re.search(padrao,t):return tipo

def avisos_defesa(agora, cadastro):
    root=ET.fromstring(obter(IDAP).content)
    validos={str(x["ibge"]):x["name"] for x in cadastro}
    avisos=list(root.findall(".//{*}alert"))
    if root.tag.split("}")[-1]=="alert":avisos=[root]
    links=[]
    for item in root.findall(".//{*}item")+root.findall(".//{*}entry"):
        for node in item:
            if node.tag.split("}")[-1] in ("link","enclosure"):
                url=urljoin(IDAP,node.get("href") or node.get("url") or node.text or "")
                u=urlparse(url)
                if u.scheme=="https" and u.hostname in ("idapfile.mdr.gov.br","idap.mdr.gov.br","idapfile.midr.gov.br") and url!=IDAP:
                    links.append(url)
    erros=[]
    for url in list(dict.fromkeys(links))[:150]:
        try:
            el=ET.fromstring(obter(url).content)
            if el.tag.split("}")[-1]=="alert":avisos.append(el)
        except Exception as exc:erros.append(str(exc))
    if links and erros and not avisos:raise ValueError("CAP Defesa Civil indisponível: "+erros[0])
    if not avisos and not links and root.tag.split("}")[-1] not in ("rss","feed"):
        raise ValueError("Formato IDAP desconhecido")
    if root.findall(".//{*}item") and not avisos and not links:
        raise ValueError("RSS IDAP sem CAP acessível")
    out=[]
    for a in avisos:
        if campo(a,"status")!="Actual" or campo(a,"scope")!="Public" or campo(a,"msgType") not in ("Alert","Update"):continue
        for info in a.findall("{*}info"):
            tipo=tipo_hidro(campo(info,"event"))
            if not tipo:continue
            try:
                inicio=dt.datetime.fromisoformat(campo(info,"onset") or campo(info,"effective") or campo(a,"sent"))
                fim=dt.datetime.fromisoformat(campo(info,"expires"))
                if not inicio.tzinfo or not fim.tzinfo or fim<=agora or inicio>agora+dt.timedelta(hours=24):continue
            except ValueError:continue
            cidades=[]
            for area in info.findall("{*}area"):
                for g in area.findall("{*}geocode"):
                    for cod in re.findall(r"\b29\d{5}\b",campo(g,"value")):
                        if cod in validos:cidades.append(validos[cod])
                # Aceitar nomes explicitamente associados à UF, nunca por substring.
                for nome in re.split(r"[,;]",campo(area,"areaDesc")):
                    m=re.fullmatch(r"\s*(.*?)\s*[-/]\s*BA\s*",nome,flags=re.I)
                    if m:
                        cidades.extend(v for v in validos.values() if normal(v)==normal(m.group(1)))
            cidades=list(dict.fromkeys(cidades))
            if not cidades:continue
            out.append(dict(tipo=tipo,local=cidades[0],cidades=cidades,inicio=inicio.isoformat(),fim=fim.isoformat(),
                aviso_id=campo(a,"identifier"),severidade=campo(info,"severity"),evento=campo(info,"event"),
                url=campo(info,"web") or IDAP,fonte="Defesa Civil (IDAP)",descricao=campo(info,"description")))
    return out,erros

def modelos(agora,cadastro):
    # Consulta todos os municípios, em lotes limitados.
    eventos=[]; erros=[]; consultadas=0
    for i in range(0,len(cadastro),25):
        lote=cadastro[i:i+25]
        try:
            respostas=[]
            for modelo in MODELOS:
                params={"latitude":",".join(str(x["latitude"]) for x in lote),
                        "longitude":",".join(str(x["longitude"]) for x in lote),
                        "hourly":"precipitation,wind_gusts_10m,weather_code","models":modelo,
                        "timezone":"America/Bahia","forecast_days":3,"wind_speed_unit":"kmh","precipitation_unit":"mm"}
                j=obter(API,params).json()
                if not isinstance(j,list) or len(j)!=len(lote):raise ValueError("Lote incompleto")
                respostas.append(j)
            for k,x in enumerate(lote):
                aa,bb=[sinais(horas(respostas[n][k],agora)) for n in range(2)]
                consultadas+=1
                for e in aa:
                    pares=[b for b in bb if b["tipo"]==e["tipo"] and b["unidade"]==e["unidade"]
                           and max(e["inicio"],b["inicio"])<min(e["fim"],b["fim"])]
                    if pares:
                        b=max(pares,key=lambda x:x["valor"])
                        eventos.append(dict(e,local=x["name"],cidades=[x["name"]],fonte="ICON + GFS",
                            valor=min(e["valor"],b["valor"]),url="https://open-meteo.com/"))
        except Exception as exc:
            erros.append({"lote":i,"erro":str(exc)})
            # Evita multiplicar 429 quando o provedor esgota a cota.
            if isinstance(exc,requests.HTTPError) and exc.response is not None and exc.response.status_code==429:
                break
    eventos.sort(key=lambda e:(-PRIORIDADE[e["tipo"]],-e["valor"],e["inicio"]))
    return eventos,consultadas,erros

def verificar():
    agora=dt.datetime.now(TZ); cadastro=locais()
    fontes={}; oficiais=[]
    for nome,func in (("INMET",lambda:(avisos_inmet(agora),[])),("Defesa Civil (IDAP)",lambda:avisos_defesa(agora,cadastro))):
        try:
            aa,erros=func(); oficiais.extend(aa)
            fontes[nome]={"status":"parcial" if erros else "ok","avisos":len(aa),"erros":erros}
        except Exception as exc:fontes[nome]={"status":"falha","erro":str(exc)}
    # Modelos não impedem um aviso oficial válido de gerar o vídeo.
    previstos,n,erros=modelos(agora,cadastro)
    fontes["ICON + GFS"]={"status":"ok" if n==417 else "parcial" if n else "falha","cidades":n,"erros":erros}
    niveis={"Extreme":3,"Severe":2,"Moderate":1,"Minor":0,"Unknown":0}
    oficiais.sort(key=lambda a:(-niveis.get(a["severidade"],0),-PRIORIDADE[a["tipo"]]))
    oficiais,_motivo_politica=_pol_oficiais(oficiais,agora)
    from alerta_amanha import completar
    oficiais=completar(oficiais,agora,cadastro)   # opcional: sem ele o alerta sai igual
    eventos=oficiais+_pol_modelos(previstos,agora)
    rel={"emitido_em":agora.isoformat(),"data":agora.date().isoformat(),"canal":"@previsaoba",
         "eventos":eventos,"publicar":bool(eventos),"publicacao_real":False,"avisos_oficiais":oficiais,
         "fontes":fontes,"municipios_cadastrados":len(cadastro),"municipios_modelos":n,
         "decisao":"alerta elegível" if eventos else "sem risco elegível" if all(x["status"]=="ok" for x in fontes.values()) else "inconclusivo: fonte indisponível ou parcial"}
    p=Path("output/plantao_ba/consulta.json");p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(rel,ensure_ascii=False,indent=2),encoding="utf-8")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write("publicar="+str(rel["publicar"]).lower()+"\n")
    print(json.dumps({k:v for k,v in rel.items() if k not in ("eventos","avisos_oficiais")},ensure_ascii=False))
    return rel

if __name__=="__main__":
    resultado = verificar()
    # A consulta inconclusiva não é uma previsão sem risco. Sinalizar
    # a falha para a segunda tentativa já definida no workflow.
    if resultado["decisao"].startswith("inconclusivo"):
        print("::error::Consulta parcial ou indisponível; repetir antes de concluir sem alerta.")
        raise SystemExit(2)
