"""Política de proteção da conta: sem retentativa em erro de credencial/restrição,
no máximo duas novas tentativas em falha temporária, Retry-After respeitado e
trava persistente que impede qualquer nova chamada."""
import json

import pytest
import requests

from src.previsao.publish import meta_guard as mg


class Resp:
    def __init__(self, status, corpo=None, headers=None):
        self.status_code = status
        self._corpo = corpo or {}
        self.headers = headers or {}
        self.ok = 200 <= status < 300

    def json(self):
        return self._corpo


@pytest.fixture(autouse=True)
def trava_temporaria(tmp_path, monkeypatch):
    monkeypatch.setattr(mg, "TRAVA", tmp_path / "trava_meta.json")
    monkeypatch.delenv("META_IGNORAR_TRAVA", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


def _sequencia(monkeypatch, respostas):
    chamadas = []

    def fake(metodo, url, **kw):
        chamadas.append((metodo, url))
        r = respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(mg.requests, "request", fake)
    return chamadas


ERRO_TOKEN = {"error": {"code": 190, "type": "OAuthException", "message": "Invalid OAuth access token", "fbtrace_id": "X"}}
ERRO_OBJETO = {"error": {"code": 100, "error_subcode": 33, "type": "GraphMethodException", "message": "Unsupported get request"}}


@pytest.mark.parametrize("status,corpo", [(400, ERRO_OBJETO), (400, ERRO_TOKEN), (401, ERRO_TOKEN), (403, {"error": {"code": 10}})])
def test_erro_de_autenticacao_nao_repete_e_trava(monkeypatch, status, corpo):
    chamadas = _sequencia(monkeypatch, [Resp(status, corpo)])
    with pytest.raises(mg.MetaErro) as exc:
        mg.chamar("GET", "https://graph.facebook.com/v26.0/1?access_token=SEGREDO",
                  operacao="verificar_destino", seguro_repetir=True, dormir=lambda s: None)
    assert len(chamadas) == 1
    assert exc.value.classe == "bloqueante"
    trava = json.loads(mg.TRAVA.read_text())
    assert trava["ativa"] and trava["http_status"] == status
    assert "SEGREDO" not in mg.TRAVA.read_text() and "SEGREDO" not in str(exc.value)


def test_trava_impede_qualquer_chamada(monkeypatch):
    _sequencia(monkeypatch, [Resp(401, ERRO_TOKEN)])
    with pytest.raises(mg.MetaErro):
        mg.chamar("GET", "u", operacao="x", seguro_repetir=True, dormir=lambda s: None)
    chamadas = _sequencia(monkeypatch, [Resp(200, {"id": "1"})])
    with pytest.raises(mg.TravaAtiva):
        mg.chamar("GET", "u", operacao="x", seguro_repetir=True)
    assert chamadas == []


def test_health_pode_verificar_com_trava(monkeypatch):
    mg.TRAVA.write_text(json.dumps({"ativa": True, "classe": "bloqueante"}))
    monkeypatch.setenv("META_IGNORAR_TRAVA", "1")
    _sequencia(monkeypatch, [Resp(200, {"id": "1", "username": "previsaoba"})])
    assert mg.chamar("GET", "u", operacao="x", seguro_repetir=True)["username"] == "previsaoba"


def test_falha_temporaria_no_maximo_duas_novas_tentativas(monkeypatch):
    esperas = []
    chamadas = _sequencia(monkeypatch, [Resp(500), Resp(503), Resp(502)])
    with pytest.raises(mg.MetaErro) as exc:
        mg.chamar("GET", "u", operacao="x", seguro_repetir=True, dormir=esperas.append)
    assert len(chamadas) == 3 and esperas == [30, 90]
    assert exc.value.classe == "transitorio" and not mg.TRAVA.exists()


def test_conexao_recupera_na_segunda(monkeypatch):
    _sequencia(monkeypatch, [requests.ConnectionError(), Resp(200, {"id": "7"})])
    assert mg.chamar("GET", "u", operacao="x", seguro_repetir=True, dormir=lambda s: None)["id"] == "7"


def test_media_publish_nunca_repete(monkeypatch):
    chamadas = _sequencia(monkeypatch, [Resp(500)])
    with pytest.raises(mg.MetaErro):
        mg.chamar("POST", "u", operacao="media_publish", seguro_repetir=False, dormir=lambda s: None)
    assert len(chamadas) == 1


def test_429_respeita_retry_after_curto(monkeypatch):
    esperas = []
    _sequencia(monkeypatch, [Resp(429, {"error": {"code": 4}}, {"Retry-After": "60"}), Resp(200, {"id": "1"})])
    mg.chamar("GET", "u", operacao="x", seguro_repetir=True, dormir=esperas.append)
    assert esperas == [60]


def test_429_longo_vira_trava_temporaria(monkeypatch):
    chamadas = _sequencia(monkeypatch, [Resp(429, {"error": {"code": 4}}, {"Retry-After": "7200"})])
    with pytest.raises(mg.MetaErro) as exc:
        mg.chamar("GET", "u", operacao="x", seguro_repetir=True, dormir=lambda s: None)
    assert len(chamadas) == 1 and exc.value.classe == "limite"
    assert json.loads(mg.TRAVA.read_text())["nao_antes_de"]
    assert mg.ler_trava() is not None


def test_erro_so_da_midia_nao_trava_o_canal(monkeypatch):
    chamadas = _sequencia(monkeypatch, [Resp(400, {"error": {"code": 100, "error_subcode": 2207026}})])
    with pytest.raises(mg.MetaErro) as exc:
        mg.chamar("POST", "u", operacao="criar_container_story", seguro_repetir=True, dormir=lambda s: None)
    assert len(chamadas) == 1 and exc.value.classe == "midia" and not mg.TRAVA.exists()


def test_conta_restrita_trava(monkeypatch):
    _sequencia(monkeypatch, [Resp(400, {"error": {"code": 100, "error_subcode": 2207050}})])
    with pytest.raises(mg.MetaErro) as exc:
        mg.chamar("GET", "u", operacao="x", seguro_repetir=True, dormir=lambda s: None)
    assert exc.value.classe == "bloqueante" and mg.TRAVA.exists()
