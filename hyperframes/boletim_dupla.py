"""Roteiro regional da dupla; usa somente cidades e dados da coleta."""
from src.previsao import estado
from src.previsao.editorial.cinco import cinco_regioes
from src.previsao.editorial.formats import batida

def regioes_por_id(dados):
    grupos = {t: r['nome'] for r in dados.get('regioes_editoriais', [])
              for t in r['territorios']}
    return {i: grupos.get(t['nome'], t['nome'])
            for t in dados.get('territorios', []) for i in t['ids']}

def regionalizar(batidas, locations, lider):
    """Bira diz região; Bia diz cidade e máxima. Preserva abertura e alertas."""
    reais = {l.get('id'): l for l in locations}
    regioes = regioes_por_id(estado.carregar())
    linhas = cinco_regioes(locations)
    pares = []
    for n, row in enumerate(linhas):
        loc = reais.get(row['id'])
        regiao = regioes.get(row['id']) or row.get('regiao')
        if not loc or not regiao:
            continue
        cidade = loc['name']
        row = dict(row, nome=cidade, regiao=regiao)
        dados = dict(cidades=[row], titulo=regiao.upper())
        a = batida(f"Região: {regiao}.", 'resumo', **dados)
        b = batida(f"{cidade}, máxima de {round(row['max'])} graus.", 'resumo', **dados)
        pares.extend([dict(a, quem='bira', par_regional=n),
                      dict(b, quem='bia', par_regional=n)])
    resultado = []
    inseriu = False
    for i, b in enumerate(batidas):
        if b['tipo'] == 'resumo' and pares:
            if not inseriu:
                resultado.extend(pares)
                inseriu = True
            continue
        if b['tipo'] in ('cta', 'fecho') and pares and not inseriu:
            resultado.extend(pares)
            inseriu = True
        # Mantém gancho de chuva severa, alertas e demais informações da pauta.
        resultado.append(dict(b, quem=lider if i % 2 == 0 else ('bia' if lider == 'bira' else 'bira')))
    if pares and not inseriu:
        resultado.extend(pares)
    return resultado
