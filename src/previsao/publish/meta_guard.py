"""Proteção da conta contra bloqueios: toda chamada à Meta passa por aqui.

Regras (decididas pelo titular em 02/12/2026, depois da falha da Bahia):

* erro de autenticação, permissão ou restrição (HTTP 400 de token/conta,
  401, 403, códigos 190/10/200-299/368 etc.) NUNCA é repetido: grava a trava
  persistente `data/trava_meta.json`, abre um aviso administrativo (issue) e
  encerra. Nenhuma execução seguinte fala com a Meta enquanto a trava existir;
* HTTP 429 / limite de uso: respeita o Retry-After. Espera curta (até 2 min)
  conta como uma das duas novas tentativas; espera longa vira trava com
  `nao_antes_de`;
* falha temporária de servidor (5xx) ou de conexão: no máximo duas novas
  tentativas espaçadas, e só em operação segura de repetir (consultas e criação
  de container). `media_publish` nunca é repetido;
* o log guarda status HTTP, código, subcódigo, tipo e fbtrace_id — nunca a URL
  com o token nem o próprio token.

A trava só sai pelo workflow "Health — conexão com a Meta" (uma verificação
de identidade, sem publicar) ou apagando o arquivo de propósito.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[3]
TRAVA = Path(os.environ.get("META_TRAVA_PATH") or ROOT / "data" / "trava_meta.json")

ESPERAS_TRANSITORIAS = (30, 90)     # duas novas tentativas, espaçadas
MAX_RETRY_AFTER_CURTO = 120         # acima disso não espera no runner: trava
# Códigos da Graph API que significam limite de uso (e não credencial ruim).
CODIGOS_LIMITE = {4, 17, 32, 613, 80001, 80002, 80006, 80008}
# Códigos de token, permissão ou restrição da conta: nunca repetir.
CODIGOS_BLOQUEANTES = {1, 102, 190, 10, 368}
# Subcódigos de conta restrita/bloqueada pela Meta: travam o canal.
SUBCODIGOS_BLOQUEANTES = {2207050, 2207051}
# Problema só com a mídia (vídeo fora do formato, download falhou, mídia ainda
# não pronta): não repete e não trava o canal, que segue publicando o resto.
CODIGOS_MIDIA = {9004, 9007, 36000, 36001, 36003, 36004}


class MetaErro(RuntimeError):
    """Erro da Meta já sem credenciais, com a classificação da política."""

    def __init__(self, operacao: str, status: int | None, erro: dict[str, Any],
                 classe: str, retry_after: int | None = None) -> None:
        self.operacao = operacao
        self.status = status
        self.code = erro.get("code")
        self.subcode = erro.get("error_subcode")
        self.tipo = erro.get("type")
        self.mensagem = (erro.get("message") or "")[:300]
        self.fbtrace_id = erro.get("fbtrace_id")
        self.classe = classe
        self.retry_after = retry_after
        super().__init__(self.resumo())

    def resumo(self) -> str:
        return (f"Meta {self.operacao}: HTTP {self.status} classe={self.classe} "
                f"code={self.code} subcode={self.subcode} type={self.tipo} "
                f"fbtrace_id={self.fbtrace_id} msg={self.mensagem!r}")

    def como_dict(self) -> dict[str, Any]:
        return {"operacao": self.operacao, "http_status": self.status, "code": self.code,
                "error_subcode": self.subcode, "type": self.tipo,
                "message": self.mensagem, "fbtrace_id": self.fbtrace_id,
                "classe": self.classe, "retry_after": self.retry_after}


class TravaAtiva(RuntimeError):
    """Há bloqueio registrado: nenhuma chamada à Meta é feita."""


# ------------------------------------------------------------------ trava

def agora() -> datetime:
    return datetime.now(timezone.utc)


def ler_trava() -> dict[str, Any] | None:
    try:
        dados = json.loads(TRAVA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(dados, dict) or not dados.get("ativa"):
        return None
    limite = dados.get("nao_antes_de")
    if dados.get("classe") == "limite" and limite:
        try:
            if agora() >= datetime.fromisoformat(limite):
                return None  # limite de uso vencido: libera sozinho
        except ValueError:
            pass
    return dados


def exigir_sem_trava() -> None:
    if os.environ.get("META_IGNORAR_TRAVA") == "1":
        return  # só o Health (verificação única, sem publicar) usa isto
    dados = ler_trava()
    if dados:
        raise TravaAtiva(
            f"PUBLICAÇÃO SUSPENSA: trava da Meta ativa desde {dados.get('desde')} "
            f"({dados.get('classe')}: HTTP {dados.get('http_status')} code={dados.get('code')} "
            f"subcode={dados.get('error_subcode')}). Rode o workflow Health para revalidar.")


def gravar_trava(erro: MetaErro) -> None:
    dados = {"ativa": True, "desde": agora().isoformat(timespec="seconds"), **erro.como_dict()}
    if erro.classe == "limite" and erro.retry_after:
        dados["nao_antes_de"] = (agora() + timedelta(seconds=erro.retry_after)).isoformat(timespec="seconds")
    TRAVA.parent.mkdir(parents=True, exist_ok=True)
    TRAVA.write_text(json.dumps(dados, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    notificar(dados)


def limpar_trava() -> bool:
    if TRAVA.exists():
        TRAVA.unlink()
        return True
    return False


def notificar(dados: dict[str, Any]) -> None:
    """Aviso administrativo: issue no próprio repositório (o GitHub manda e-mail
    ao dono). Sem credencial da Meta no texto. Falha aqui nunca derruba o fluxo."""
    resumo = os.environ.get("GITHUB_STEP_SUMMARY")
    texto = ("## Publicação bloqueada — trava da Meta ativada\n\n```json\n"
             + json.dumps(dados, indent=2, ensure_ascii=False) + "\n```\n"
             "Nenhuma nova tentativa automática será feita. Corrija a conexão e rode "
             "o workflow **Health — conexão com a Meta** uma vez.\n")
    if resumo:
        with open(resumo, "a", encoding="utf-8") as fh:
            fh.write(texto)
    print(f"::error title=Publicação bloqueada pela Meta::HTTP {dados.get('http_status')} "
          f"code={dados.get('code')} subcode={dados.get('error_subcode')} ({dados.get('classe')})")
    token, repo = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        return
    try:
        api = f"https://api.github.com/repos/{repo}/issues"
        cab = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
        abertas = requests.get(api, headers=cab, params={"state": "open", "labels": "bloqueio-meta"}, timeout=20)
        if abertas.ok and abertas.json():
            requests.post(f"{abertas.json()[0]['url']}/comments", headers=cab, json={"body": texto}, timeout=20)
        else:
            requests.post(api, headers=cab, timeout=20, json={
                "title": "Publicação bloqueada: trava da Meta ativa", "body": texto,
                "labels": ["bloqueio-meta"]})
    except requests.RequestException as exc:
        print(f"aviso administrativo não enviado: {type(exc).__name__}")


# --------------------------------------------------------------- chamadas

def _erro_json(resp: requests.Response) -> dict[str, Any]:
    try:
        return (resp.json() or {}).get("error") or {}
    except ValueError:
        return {}


def classificar(status: int, erro: dict[str, Any]) -> str:
    code = erro.get("code")
    sub = erro.get("error_subcode")
    if status == 429 or code in CODIGOS_LIMITE or sub == 2207042:
        return "limite"
    if status in (401, 403) or code in CODIGOS_BLOQUEANTES or sub in SUBCODIGOS_BLOQUEANTES:
        return "bloqueante"
    if code in CODIGOS_MIDIA or (isinstance(sub, int) and 2207000 <= sub < 2208000):
        return "midia"
    if status >= 500 and code not in CODIGOS_BLOQUEANTES:
        return "transitorio"
    # Todo o resto (400 de token/conta, 401, 403, 404, códigos 190/10/2xx/368…)
    # é configuração, credencial ou restrição: repetir só piora a conta.
    return "bloqueante"


def _retry_after(resp: requests.Response) -> int | None:
    valor = resp.headers.get("Retry-After", "").strip()
    return int(valor) if valor.isdigit() else None


def chamar(metodo: str, url: str, *, operacao: str, seguro_repetir: bool,
           dormir=time.sleep, sem_trava_se=None, **kwargs) -> dict[str, Any]:
    """Faz a chamada com a política acima e devolve o JSON.

    `sem_trava_se(falha)`: recusa de um parâmetro opcional (ex.: localização),
    que o chamador resolve sem ele; levanta o erro sem travar o canal.
    """
    exigir_sem_trava()
    kwargs.setdefault("timeout", 30)
    esperas = list(ESPERAS_TRANSITORIAS) if seguro_repetir else []
    while True:
        try:
            resp = requests.request(metodo, url, **kwargs)
        except (requests.ConnectionError, requests.Timeout) as exc:
            if esperas:
                espera = esperas.pop(0)
                print(f"{operacao}: falha de conexão ({type(exc).__name__}); nova tentativa em {espera}s")
                dormir(espera)
                continue
            raise MetaErro(operacao, None, {"message": type(exc).__name__}, "transitorio") from None
        if resp.ok:
            return resp.json()
        erro = _erro_json(resp)
        classe = classificar(resp.status_code, erro)
        espera_meta = _retry_after(resp)
        if classe == "transitorio" and esperas:
            espera = max(esperas.pop(0), espera_meta or 0)
            print(f"{operacao}: HTTP {resp.status_code} code={erro.get('code')}; nova tentativa em {espera}s")
            dormir(espera)
            continue
        if (classe == "limite" and seguro_repetir and esperas and espera_meta is not None
                and espera_meta <= MAX_RETRY_AFTER_CURTO):
            esperas.pop(0)
            print(f"{operacao}: limite da Meta; respeitando Retry-After de {espera_meta}s")
            dormir(espera_meta)
            continue
        falha = MetaErro(operacao, resp.status_code, erro, classe,
                         retry_after=espera_meta if classe == "limite" else None)
        print(falha.resumo())
        if sem_trava_se is not None and sem_trava_se(falha):
            raise falha
        if classe in ("bloqueante", "limite"):
            if classe == "limite" and not falha.retry_after:
                falha.retry_after = 3600  # sem Retry-After: uma hora de respiro
            gravar_trava(falha)
        raise falha
