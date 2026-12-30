"""CLI de publicacao — Plano Mestre v1.1, secoes 13.4 e 18.

Com `--queue`, o publicador deixa de ser cego: reivindica o item na fila antes
de falar com a Meta e grava o resultado nela depois. E isso que arma os vetos
de duplicata e de gancho repetido do motor editorial, que leem `status`
'published' e `published_at`.

Sem `--queue` o comportamento antigo continua valendo, para nao quebrar o
workflow manual que ja roda.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import localizacao, state
from .. import estado
from .instagram import (already_published_caption, caption_hash, confirm_media,
                        create_reel, publish, verify_destination, wait_ready)
from .meta_guard import exigir_sem_trava


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--video-url', required=True)
    parser.add_argument('--caption-file', required=True)
    parser.add_argument('--publish', action='store_true')
    parser.add_argument('--queue', help='fila do motor editorial (JSON) a atualizar')
    parser.add_argument('--dedupe-key', help='item da fila a publicar; sem isso, o melhor pronto')
    args = parser.parse_args()

    caption = open(args.caption_file, encoding='utf-8').read().strip()
    if estado.arroba() not in caption.casefold():
        raise SystemExit(f'marca {estado.arroba()} ausente: publicação bloqueada')
    print('caption_hash=', caption_hash(caption))

    key = args.dedupe_key
    if args.queue and not key:
        candidate = state.next_ready(args.queue)
        if candidate is None:
            raise SystemExit('fila sem item pronto e dentro da validade: nada a publicar')
        key = candidate['dedupe_key']
        print('item_escolhido=', key, candidate.get('format'), candidate.get('topic'))

    exigir_sem_trava()  # trava persistente: nem consulta a Meta
    destination = verify_destination()
    print('destino_verificado=', destination.get('username'))

    if not args.publish:
        print('DRY-RUN: nenhum container foi criado; fila intacta')
        return

    if already_published_caption(caption):
        raise SystemExit('DUPLICATA BLOQUEADA: legenda equivalente já publicada')

    if args.queue:
        state.claim(args.queue, key)
        print('item_reivindicado=', key)

    # Antes de media_publish nada foi ao ar: falha aqui devolve o item para a fila.
    try:
        container = create_reel(args.video_url, caption)
        try:
            wait_ready(container)
        except RuntimeError as exc:
            # Container recusado no processamento: nada foi ao ar. Refaz uma
            # vez sem a localização, que é opcional.
            if str(exc) != 'container ERROR' or localizacao.escolher(caption) is None:
                raise
            print('::warning::container com localização falhou; refazendo sem ela')
            container = create_reel(args.video_url, caption, com_localizacao=False)
            wait_ready(container)
    except BaseException as exc:
        if args.queue:
            state.release(args.queue, key, f'falha antes de publicar: {type(exc).__name__}')
        raise

    # Daqui em diante a midia pode existir: falha vira 'unknown', nunca 'ready'.
    try:
        media_id = publish(container)
    except BaseException as exc:
        if args.queue:
            state.mark_unknown(args.queue, key,
                               f'falha durante media_publish: {type(exc).__name__}: {exc}')
        raise

    print('media_id=', media_id)
    # Só conta como publicado depois de a Meta confirmar a mídia. Se a
    # confirmação falhar, o item fica 'unknown' (nunca volta a 'ready'), para
    # não haver Reel duplicado; a conferência fica para o administrador.
    try:
        confirmada = confirm_media(media_id)
    except BaseException as exc:
        if args.queue:
            state.mark_unknown(args.queue, key,
                               f'media_id {media_id} sem confirmação: {type(exc).__name__}')
        raise
    print('media_confirmada=', confirmada.get('id'), confirmada.get('media_product_type'),
          confirmada.get('permalink'))
    _resumo(f"### Reel publicado e confirmado\n\n- media_id: `{media_id}`\n"
            f"- link: {confirmada.get('permalink')}\n")
    if args.queue:
        retencao = None
        try:
            dados = json.loads((Path(args.caption_file).parent / "REEL.json").read_text(encoding="utf-8"))
            if dados.get("demo") is False and isinstance(dados.get("retencao"), dict):
                r = dados["retencao"]
                retencao = {k:r[k] for k in ("versao","gancho","tema","cta","duracao_s","capa_s", "aviso", "confirmou") if k in r}
        except (OSError, ValueError, TypeError):
            pass
        if retencao:
            state.commit(args.queue, key, media_id, retencao=retencao)
        else:
            state.commit(args.queue, key, media_id)
        print('fila_atualizada=', key, '-> published')


def _resumo(texto: str) -> None:
    import os
    caminho = os.environ.get('GITHUB_STEP_SUMMARY')
    if caminho:
        with open(caminho, 'a', encoding='utf-8') as fh:
            fh.write(texto)


if __name__ == '__main__':
    main()
