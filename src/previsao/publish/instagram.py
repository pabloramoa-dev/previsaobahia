from __future__ import annotations
import os, time, hashlib

from .. import estado
from . import localizacao
from .meta_guard import CODIGOS_MIDIA, SUBCODIGOS_BLOQUEANTES, MetaErro, chamar


def _cfg():
    user = os.environ.get("IG_USER_ID")
    token = os.environ.get("IG_ACCESS_TOKEN")
    # `or`, nao default do get: o workflow injeta a variavel mesmo quando ela
    # nao existe no repositorio, e ai o valor chega vazio em vez de ausente.
    version = os.environ.get("META_GRAPH_VERSION") or "v26.0"
    expected = estado.handle()
    if not user or not token:
        raise RuntimeError("IG_USER_ID/IG_ACCESS_TOKEN ausentes")
    return user, token, version, expected


def base_url(version: str) -> str:
    # Centralizado para permitir regressão controlada de versão/host.
    # Token do "Login do Instagram" (IGAA…) só vale em graph.instagram.com;
    # token do Login do Facebook para Empresas/usuário do sistema (EAA…) só
    # vale em graph.facebook.com. O host acompanha o tipo do token configurado.
    token = os.environ.get("IG_ACCESS_TOKEN") or ""
    host = "graph.instagram.com" if token.startswith("IG") else "graph.facebook.com"
    return f"https://{host}/{version}"


def verify_destination() -> dict:
    user, token, version, expected = _cfg()
    data = chamar("GET", f"{base_url(version)}/{user}", operacao="verificar_destino",
                  seguro_repetir=True, params={"fields":"id,username","access_token":token})
    got = (data.get("username") or "").casefold()
    if got != expected:
        raise RuntimeError(f"DESTINO BLOQUEADO: username retornado={got!r}, esperado={expected!r}")
    return data


def _recusa_da_localizacao(falha: MetaErro) -> bool:
    """A falha pode ser só do `location_id`? Então vale tentar sem ele.

    Token inválido, conta restrita, limite de uso e problema de vídeo ficam de
    fora e seguem a política normal. Se a causa for outra, a tentativa sem
    localização falha igual e aí a trava é gravada.
    """
    if falha.classe == "limite" or falha.status == 401:
        return False
    if falha.code in {1, 102, 190, 368} | CODIGOS_MIDIA or falha.subcode in SUBCODIGOS_BLOQUEANTES:
        return False
    return falha.classe in ("bloqueante", "transitorio") or "location" in falha.mensagem.casefold()


def create_reel(video_url: str, caption: str, com_localizacao: bool = True) -> str:
    user, token, version, _ = _cfg()
    corpo = {
        "media_type":"REELS", "video_url":video_url, "caption":caption,
        "share_to_feed":"true","is_ai_generated":"true", "access_token":token}
    # Capa da grade (o frame 0 do HyperFrames é só o cenário). Vem por variável
    # de ambiente para não mudar a assinatura usada pelo cli e pelos testes.
    capa_url = os.environ.get("PREVISAO_CAPA_URL", "").strip()
    capa_ms = os.environ.get("PREVISAO_CAPA_MS", "").strip()
    if capa_ms.isdigit() and int(capa_ms) > 0:
        corpo["thumb_offset"] = capa_ms
    if capa_url:
        corpo["cover_url"] = capa_url
    lugar = localizacao.escolher(caption) if com_localizacao else None
    if lugar:
        try:
            # Uma tentativa só: em falha, o Reel segue sem a localização.
            cid = chamar("POST", f"{base_url(version)}/{user}/media",
                         operacao="criar_container_com_localizacao", seguro_repetir=False,
                         sem_trava_se=_recusa_da_localizacao,
                         data={**corpo, "location_id": lugar["id"]})["id"]
            print("localizacao=", lugar["nome"], lugar["id"])
            return cid
        except MetaErro as falha:
            if not _recusa_da_localizacao(falha):
                raise
            print(f"::warning title=Localização recusada::{lugar['nome']} ({lugar['id']}): "
                  f"HTTP {falha.status} code={falha.code}; Reel segue sem localização")
    # Container ainda não vai ao ar: repetir só deixa um container órfão.
    return chamar("POST", f"{base_url(version)}/{user}/media", operacao="criar_container",
                  seguro_repetir=True, data=corpo)["id"]


def create_story(video_url: str) -> str:
    """Container de Story em vídeo (sem legenda: Stories não têm legenda)."""
    user, token, version, _ = _cfg()
    return chamar("POST", f"{base_url(version)}/{user}/media", operacao="criar_container_story",
                  seguro_repetir=True, data={"media_type":"STORIES", "video_url":video_url,
                                             "access_token":token})["id"]


def wait_ready(container_id: str, timeout_s: int = 300) -> None:
    _, token, version, _ = _cfg()
    end = time.time() + timeout_s
    while time.time() < end:
        state = chamar("GET", f"{base_url(version)}/{container_id}", operacao="status_container",
                       seguro_repetir=True, params={"fields":"status_code","access_token":token}).get("status_code")
        if state == "FINISHED": return
        if state in {"ERROR","EXPIRED"}: raise RuntimeError(f"container {state}")
        time.sleep(10)
    raise TimeoutError("Instagram container não concluiu")


def publish(container_id: str) -> str:
    user, token, version, _ = _cfg()
    # NUNCA repetido automaticamente: poderia publicar o mesmo Reel duas vezes.
    return chamar("POST", f"{base_url(version)}/{user}/media_publish", operacao="media_publish",
                  seguro_repetir=False, data={"creation_id":container_id,"access_token":token})["id"]


def confirm_media(media_id: str) -> dict:
    """Confere na Meta que o media_id existe e é um Reel desta conta."""
    _, token, version, expected = _cfg()
    dados = chamar("GET", f"{base_url(version)}/{media_id}", operacao="confirmar_media",
                   seguro_repetir=True, params={
                       "fields":"id,permalink,media_product_type,timestamp,username",
                       "access_token":token})
    if str(dados.get("id")) != str(media_id):
        raise RuntimeError(f"media_id {media_id} não confirmado pela Meta")
    if (dados.get("username") or "").casefold() not in ("", expected):
        raise RuntimeError(f"media_id {media_id} pertence a outra conta: {dados.get('username')!r}")
    return dados


def caption_hash(caption: str) -> str:
    return hashlib.sha256(" ".join(caption.split()).encode()).hexdigest()[:16]

def already_published_caption(caption: str, limit: int = 25) -> bool:
    """Consulta mídias recentes e bloqueia legenda equivalente em retry/reexecução."""
    user, token, version, _ = _cfg()
    resp = chamar("GET", f"{base_url(version)}/{user}/media", operacao="listar_midias",
                  seguro_repetir=True, params={
                      "fields":"id,caption,timestamp", "limit":str(limit), "access_token":token})
    target = " ".join((caption or "").split()).casefold()
    for item in resp.get("data", []):
        current = " ".join((item.get("caption") or "").split()).casefold()
        if current and current == target:
            return True
    return False
