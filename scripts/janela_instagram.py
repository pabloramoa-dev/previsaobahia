"""Libera publicação quatro dias após a conexão verificada com a Meta."""

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path


def publicacao_liberada(conectado_em: str, agora: datetime) -> bool:
    try:
        conectado = datetime.fromisoformat(conectado_em)
    except ValueError:
        return False
    if conectado.tzinfo is None or conectado > agora:
        return False
    return agora - conectado >= timedelta(days=4)


if __name__ == "__main__":
    liberada = publicacao_liberada(
        os.environ.get("IG_CONNECTED_AT", ""), datetime.now(timezone.utc)
    )
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(f"liberada={'true' if liberada else 'false'}\n")
    if not liberada:
        print("Publicação desativada até completar 96 horas após a conexão verificada.")
