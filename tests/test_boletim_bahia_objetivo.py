from copy import deepcopy

from src.previsao.editorial import boletim_util as bu


def test_boletim_sem_conselhos_e_sem_chuva_generica_repetida(monkeypatch):
    monkeypatch.setattr(bu, 'hora_agora', lambda: 6)
    locs = [
        {'id': str(i), 'name': nome, 'zone': 'interior', 'min_c': 22,
         'max_c': 36, 'rain_mm': 8, 'uv_index_max': 12,
         'inmet': {'umidade_min': 25},
         'hourly': [{'time': f'2026-12-21T{hora}:00:00', 'precipitation': 2}]}
        for i, (nome, hora) in enumerate([('Barreiras', '07'), ('Juazeiro', '20')])
    ]
    bloco = {'date': '2026-12-21', 'locations': locs}
    snapshot = {'forecast': {'today': bloco, 'tomorrow': deepcopy(bloco)}}
    cidades = [{'id': l['id'], 'nome': l['name'], 'min': 22, 'max': 36} for l in locs]
    for amanha in (False, True):
        batidas = bu.batidas_util(snapshot, amanha, deepcopy(cidades))
        texto = ' '.join(b['fala'] + ' ' + b['legenda'] for b in batidas).lower()
        for proibido in ('beba água', 'exercício', 'protetor', 'leve guarda-chuva',
                         'leve um casaco', 'vários momentos', 'em algum momento'):
            assert proibido not in texto
        chuva = [b for b in batidas if b['dados'].get('tema') == 'chuva']
        assert len(chuva) == 1
        assert 'Barreiras' in chuva[0]['fala'] and 'Juazeiro' in chuva[0]['fala']
        assert 'chuva' not in batidas[0]['fala'].lower()
        assert any(b['tipo'] == 'resumo' for b in batidas)
        assert 'umidade de até 25' in texto
