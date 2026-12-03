"""Contrato do boletim com dupla, sem depender de TTS ou navegador."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'hyperframes'))
import boletim_dupla as D
from gerar_hf import agrupar_cenas
from src.previsao.editorial.formats import batida

def test_regiao_e_cidade_em_duas_vozes(monkeypatch):
    monkeypatch.setattr(D.estado, 'carregar', lambda: {
        'territorios': [{'nome': 'Metropolitano', 'ids': ['a']}],
        'regioes_editoriais': [{'nome': 'Grande Salvador', 'territorios': ['Metropolitano']}]})
    monkeypatch.setattr(D, 'cinco_regioes', lambda locs: [
        {'id':'a','nome':'Litoral Norte','regiao':'Litoral Norte','min':23,'max':31}])
    base = [batida('Atenção à chuva.', 'gancho'), batida('Resumo.', 'resumo'), batida('Compartilhe.', 'cta')]
    beats = D.regionalizar(base, [{'id':'a','name':'Salvador'}], 'bia')
    assert [b['quem'] for b in beats[1:3]] == ['bira','bia']
    assert 'Grande Salvador' in beats[1]['fala']
    assert 'Salvador, máxima de 31 graus' in beats[2]['fala']
    assert beats[0]['fala'] == base[0]['fala']
    assert beats[1]['dados']['cidades'][0]['nome'] == 'Salvador'
    assert agrupar_cenas(beats)[1]['batidas'] == [1,2]
