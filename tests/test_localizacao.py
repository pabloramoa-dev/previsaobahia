"""Localização do Reel: escolha da cidade e garantia de que recusa não trava o canal."""
from datetime import datetime, timezone

import pytest
import yaml

from src.previsao.publish import instagram, localizacao, meta_guard as mg


class Resp:
    headers = {}

    def __init__(self, status, corpo):
        self.status_code, self._corpo, self.ok = status, corpo, status < 300

    def json(self):
        return self._corpo


@pytest.fixture(autouse=True)
def ambiente(tmp_path, monkeypatch):
    cfg = tmp_path / "localizacoes.yaml"
    cfg.write_text(yaml.safe_dump({"ativo": True, "reserva": "florianopolis", "cidades": {
        "florianopolis": {"nome": "Florianópolis", "id": "11"},
        "lages": {"nome": "Lages", "id": "22"}}}), encoding="utf-8")
    monkeypatch.setattr(localizacao, "CONFIG", cfg)
    monkeypatch.setattr(mg, "TRAVA", tmp_path / "trava.json")
    for nome in ("GITHUB_TOKEN", "GH_TOKEN", "GITHUB_STEP_SUMMARY", "META_IGNORAR_TRAVA", "PREVISAO_SIMULACAO"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setenv("IG_USER_ID", "1")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "EAAx")
    monkeypatch.setenv("IG_CONNECTED_AT", datetime.now(timezone.utc).isoformat())
    monkeypatch.setenv("IG_LIBERACAO_ANTECIPADA", "autorizada")
    return cfg


def _meta(monkeypatch, *respostas):
    corpos, fila = [], list(respostas)

    def fake(metodo, url, **kw):
        corpos.append(kw.get("data"))
        return fila.pop(0)
    monkeypatch.setattr(mg.requests, "request", fake)
    return corpos


def test_primeira_cidade_citada_ou_reserva():
    assert localizacao.escolher("Frio em Lages e em Florianópolis")["id"] == "22"
    assert localizacao.escolher("Frio em Vilages")["id"] == "11"


def test_desligada_ou_config_quebrada_nao_impede(ambiente):
    ambiente.write_text("ativo: false", encoding="utf-8")
    assert localizacao.escolher("Lages") is None
    ambiente.write_text("ativo: [", encoding="utf-8")
    assert localizacao.escolher("Lages") is None
    ambiente.unlink()
    assert localizacao.escolher("Lages") is None


def test_envia_location_id(monkeypatch):
    corpos = _meta(monkeypatch, Resp(200, {"id": "9"}))
    assert instagram.create_reel("https://x/v.mp4", "Lages") == "9"
    assert corpos[0]["location_id"] == "22"


@pytest.mark.parametrize("status,code", [(400, 100), (400, 10), (403, 200), (500, 2)])
def test_recusa_publica_sem_localizacao_e_nao_trava(monkeypatch, status, code):
    corpos = _meta(monkeypatch, Resp(status, {"error": {"code": code}}), Resp(200, {"id": "9"}))
    assert instagram.create_reel("https://x/v.mp4", "Lages") == "9"
    assert "location_id" not in corpos[1]
    assert not mg.TRAVA.exists()


@pytest.mark.parametrize("status,erro", [(400, {"code": 190}), (400, {"code": 368}), (429, {"code": 4}),
                                         (400, {"code": 100, "error_subcode": 2207050})])
def test_erro_de_conta_continua_travando_sem_repetir(monkeypatch, status, erro):
    corpos = _meta(monkeypatch, Resp(status, {"error": erro}))
    with pytest.raises(mg.MetaErro):
        instagram.create_reel("https://x/v.mp4", "Lages")
    assert len(corpos) == 1 and mg.TRAVA.exists()


def test_causa_que_nao_era_a_localizacao_trava_na_segunda(monkeypatch):
    erro = Resp(400, {"error": {"code": 100}})
    _meta(monkeypatch, erro, erro)
    with pytest.raises(mg.MetaErro):
        instagram.create_reel("https://x/v.mp4", "Lages")
    assert mg.TRAVA.exists()


def test_config_real_do_canal():
    from pathlib import Path
    raiz = Path(localizacao.__file__).resolve().parents[3]
    cfg = yaml.safe_load((raiz / "config/localizacoes.yaml").read_text(encoding="utf-8"))
    assert cfg["reserva"] in cfg["cidades"]
    assert all(c["id"].isdigit() for c in cfg["cidades"].values())
