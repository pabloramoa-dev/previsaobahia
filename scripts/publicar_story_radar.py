"""Publica nos Stories do @previsaoba o mesmo vídeo da edição de alerta do radar.

Roda no publicar_radar.yml DEPOIS de o Reel do alerta sair. Travas:
- só aceita vídeo de Release público do previsao-modelo (mesma origem do Reel);
- trava da Meta ativa = nada é feito;
- a conta do token precisa ser exatamente o @ do canal;
- o Story só conta como publicado depois de a Meta confirmar o media_id;
- media_publish nunca é repetido; erro só da mídia não trava o canal.

    python -m scripts.publicar_story_radar --video-url URL
"""
from __future__ import annotations

import argparse
import os
from urllib.parse import urlparse

from src.previsao.publish.instagram import (confirm_media, create_story, publish,
                                            verify_destination, wait_ready)
from src.previsao.publish.meta_guard import MetaErro, exigir_sem_trava

ORIGEM = "/pabloramoa-dev/previsao-modelo/releases/download/"
# Alerta do plantão das 10h: Release público do próprio repositório da Bahia.
ORIGENS = (ORIGEM, "/pabloramoa-dev/previsaobahia/releases/download/")


def url_permitida(url: str) -> bool:
    u = urlparse(url)
    return (u.scheme == "https" and u.netloc == "github.com" and u.path.startswith(ORIGENS)
            and not u.query and not u.fragment)


def resumo(texto: str) -> None:
    print(texto)
    caminho = os.environ.get("GITHUB_STEP_SUMMARY")
    if caminho:
        with open(caminho, "a", encoding="utf-8") as fh:
            fh.write(texto + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video-url", required=True)
    a = ap.parse_args(argv)
    if not url_permitida(a.video_url):
        resumo("Story NÃO publicado: vídeo fora dos Releases públicos permitidos.")
        return 1
    exigir_sem_trava()
    print("destino:", verify_destination().get("username"))
    try:
        container = create_story(a.video_url)
        wait_ready(container)
    except MetaErro as exc:
        if exc.classe == "midia":
            # O Reel do alerta já saiu; o vídeo só não serve para Story.
            resumo(f"Story não publicado (vídeo recusado pela Meta para Stories): {exc.resumo()}")
            return 0
        raise
    except RuntimeError as exc:
        if str(exc).startswith("container"):
            resumo(f"Story não publicado: a Meta não processou o vídeo ({exc}).")
            return 0
        raise
    media_id = publish(container)
    dados = confirm_media(media_id)
    resumo(f"### Story do alerta publicado e confirmado\n\n- media_id: `{media_id}`\n"
           f"- tipo: `{dados.get('media_product_type')}`")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
