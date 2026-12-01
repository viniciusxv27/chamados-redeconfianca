"""API do app — Gestão de metas, parte de gestão (/api/mobile/v1/m/gestao_metas/: abrir, importar,
importacoes/<id>, lojas, acessos).

- Tudo pelas views do portal (abrir, importar, importacao_ver, lojas, acessos).
- Competências em 2099 e lojas "ZZ" (nada real é tocado); o banco de vendas (MySQL) e a leitura dos
  arquivos viram dublê — o arquivo sobe de verdade (multipart) e chega à view com o mesmo nome.
- Cache em LocMem (nunca o Redis do dev); tudo numa transação desfeita no fim.
"""
import os
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402

_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-gmg-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings  # noqa: E402
from django.core.cache import caches  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model  # noqa: E402
from django.db import transaction  # noqa: E402
from django.test import Client  # noqa: E402

from communications.models import CommunicationGroup  # noqa: E402
from gestao_metas.models import (AcessoGestaoMetas, Competencia, ImportacaoMetas, LojaMeta, MetaLoja,  # noqa: E402
                                 Realizado)
from users.models import Sector  # noqa: E402

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/gestao_metas'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


for nome in settings.CACHES:
    assert 'locmem' in settings.CACHES[nome]['BACKEND'].lower()
    caches[nome].clear()

# Nada sai daqui: banco de vendas, push. (Nenhum arquivo é guardado: a prévia fica só no JSON.)
dubles = []


def _agregado_do_banco(mes):
    ag = defaultdict(lambda: [0.0, 0, 0])
    ag[('ZZ LOJA GMG A', mes.strftime('%Y-%m'), 'movel')] = [1234.5, 0, 0]
    ag[('ZZ LOJA GMG A', mes.strftime('%Y-%m'), 'fixa')] = [900.0, 2, 5]
    ag[('ZZ NAO EXISTE', mes.strftime('%Y-%m'), 'movel')] = [10.0, 0, 0]
    return ag


lidos = []


def _ler_base(arquivo, nome):
    lidos.append((nome, arquivo.read()))
    return {'tipo': 'servicos', 'agregado': {('ZZ LOJA GMG A', '2098-12', 'sva'): [321.0, 0, 0]},
            'linhas_lidas': 7, 'ignoradas': {'venda cancelada': 2}}


def _ler_meta_vivo(arquivo):
    lidos.append((arquivo.name, arquivo.read()))
    return [['ZZ LOJA GMG A', 'movel', 50000.0], ['ZZ LOJA GMG A', 'fixa', 30.0], ['ZZ OUTRA', 'movel', 1.0]], 'META ZZ', {'meses': [date(2099, 3, 1)]}


for alvo, kw in (('gestao_metas.importacao.buscar_mes_no_banco', {'side_effect': _agregado_do_banco}),
                 ('gestao_metas.importacao.ler_base', {'side_effect': _ler_base}),
                 ('gestao_metas.importacao.ler_meta_vivo', {'side_effect': _ler_meta_vivo}),
                 ('api_mobile.push._enfileirar', {'return_value': None})):
    p = mock.patch(alvo, **kw)
    p.start()
    dubles.append(p)

marcador = transaction.atomic()
marcador.__enter__()
try:
    setor = Sector.objects.create(name='Loja ZZ GMG App')

    def novo(apelido, hierarquia='PADRAO'):
        return User.objects.create_user(
            username=f'zzgmg.{apelido}', email=f'zzgmg.{apelido}@exemplo-teste.local', password='S3nha!teste',
            first_name=f'ZZGmg{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia)

    sa, editor, visual, nada = novo('sa', 'SUPERADMIN'), novo('editor', 'SUPERVISOR'), novo('visual'), novo('nada')
    AcessoGestaoMetas.objects.create(user=editor, papel=AcessoGestaoMetas.EDITOR)
    AcessoGestaoMetas.objects.create(user=visual, papel=AcessoGestaoMetas.VISUALIZADOR)
    grupo = CommunicationGroup.objects.create(name='ZZ Grupo GMG App', created_by=sa)

    loja_a = LojaMeta.objects.create(nome='ZZ LOJA GMG A', chave='ZZ LOJA GMG A', regiao='RJ', ordem=99990)
    comp = Competencia.objects.create(mes=date(2099, 1, 1), criada_por=sa)

    def entrar(u):
        r = Client().post(f'{BASE}/auth/login/', {'email': u.email, 'senha': 'S3nha!teste', 'dispositivo': 'ZZ'},
                          content_type='application/json')
        return Client(HTTP_AUTHORIZATION=f"Bearer {r.json()['token']}")

    c_sa, c_ed, c_vi, c_na = (entrar(u) for u in (sa, editor, visual, nada))

    def post(c, url, corpo=None):
        return c.post(url, corpo or {}, content_type='application/json')

    print('== INÍCIO ==')
    j = c_ed.get(f'{M}/').json()
    t('início: mês sugerido = o seguinte à competência mais nova', j.get('sugestao') == '2099-02', j.get('sugestao'))
    t('início: últimas importações e meses com realizado', isinstance(j.get('importacoes'), list)
      and isinstance(j.get('meses_com_dado'), list) and j.get('e_superadmin') is False)
    t('SUPERADMIN: e_superadmin', c_sa.get(f'{M}/').json().get('e_superadmin') is True)
    t('sem acesso: 403 nas rotas novas', all(c_na.get(f'{M}/{x}/').status_code == 403 for x in ('importar', 'lojas', 'acessos')))
    t('competência continua abrindo (a rota nova não engole o <codigo>/)', c_ed.get(f'{M}/2099-01/').status_code == 200)

    print('\n== ABRIR COMPETÊNCIA (view abrir) ==')
    r = post(c_vi, f'{M}/abrir/', {'mes': '2099-02'})
    t('visualizador não abre: 403', r.status_code == 403 and not Competencia.objects.filter(mes=date(2099, 2, 1)).exists(), r.content[:200])
    r = post(c_ed, f'{M}/abrir/', {'mes': 'xx'})
    t('mês torto: 400 "Escolha o mês."', r.status_code == 400 and 'mês' in r.json().get('erro', ''), r.content[:200])
    r = post(c_ed, f'{M}/abrir/', {'mes': '2099-02'})
    t('editor abre fevereiro/2099', r.status_code == 200 and r.json().get('codigo') == '2099-02'
      and Competencia.objects.filter(mes=date(2099, 2, 1)).exists() and 'aberta' in r.json().get('mensagem', ''), r.content[:300])
    r = post(c_ed, f'{M}/abrir/', {'mes': '2099-02'})
    t('abrir de novo: devolve a que já existe', r.status_code == 200 and r.json().get('codigo') == '2099-02', r.content[:200])

    print('\n== IMPORTAR (view importar) ==')
    j = c_vi.get(f'{M}/importar/', {'competencia': '2099-01'}).json()
    t('tela de importar: competências, meses do banco (4 + ano anterior) e outros meses',
      any(c['codigo'] == '2099-01' for c in j['competencias']) and j['competencia'] == '2099-01'
      and [m['codigo'] for m in j['meses_banco']] == ['2098-01', '2098-09', '2098-10', '2098-11', '2098-12']
      and len(j['outros_meses']) == 20 and j['pode_editar'] is False, j.get('meses_banco'))
    r = c_vi.post(f'{M}/importar/', {'tipo': 'banco', 'meses': ['2098-12']})
    t('visualizador não importa: 400 com o aviso do portal', r.status_code == 400 and 'visualização' in r.json().get('erro', ''), r.content[:200])
    antes = ImportacaoMetas.objects.count()
    r = post(c_ed, f'{M}/importar/', {'tipo': 'banco', 'meses': [], 'substituir': True})
    t('banco sem mês: 400 "Marque pelo menos um mês."', r.status_code == 400 and 'mês' in r.json().get('erro', '')
      and ImportacaoMetas.objects.count() == antes, r.content[:200])
    r = post(c_ed, f'{M}/importar/', {'tipo': 'banco', 'meses': ['2098-12'], 'substituir': True})
    j = r.json()
    imp_banco = ImportacaoMetas.objects.filter(pk=j.get('id')).first()
    t('banco (JSON): prévia criada pela view, nada gravado ainda', r.status_code == 200 and imp_banco
      and imp_banco.tipo == 'BANCO' and imp_banco.status == 'PREVIA' and imp_banco.criado_por == editor
      and not Realizado.objects.filter(loja=loja_a, mes=date(2098, 12, 1)).exists(), r.content[:300])

    arq1 = SimpleUploadedFile('ZZ base servicos.csv', b'a;b\n1;2\n', content_type='text/csv')
    arq2 = SimpleUploadedFile('ZZ base produtos.csv', b'c;d\n3;4\n', content_type='text/csv')
    lidos.clear()
    r = c_ed.post(f'{M}/importar/', {'tipo': 'base', 'substituir': '1', 'arquivos': [arq1, arq2]})
    imp_base = ImportacaoMetas.objects.filter(pk=r.json().get('id')).first() if r.status_code == 200 else None
    t('bases (multipart, 2 arquivos): chegam à view com nome e conteúdo', r.status_code == 200 and imp_base
      and [n for n, _ in lidos] == ['ZZ base servicos.csv', 'ZZ base produtos.csv'] and lidos[0][1] == b'a;b\n1;2\n'
      and imp_base.arquivo_nome == 'ZZ base servicos.csv, ZZ base produtos.csv', (r.content[:300], lidos))
    r = c_ed.post(f'{M}/importar/', {'tipo': 'base'})
    t('base sem arquivo: 400', r.status_code == 400 and 'arquivo' in r.json().get('erro', ''), r.content[:200])

    lidos.clear()
    arq = SimpleUploadedFile('ZZ metas vivo.xlsx', b'PK-falso', content_type='application/octet-stream')
    r = c_ed.post(f'{M}/importar/', {'tipo': 'meta_vivo', 'competencia_id': str(comp.pk), 'arquivo': arq})
    imp_vivo = ImportacaoMetas.objects.filter(pk=r.json().get('id')).first() if r.status_code == 200 else None
    t('meta Vivo (multipart): prévia da competência', imp_vivo is not None and imp_vivo.competencia_id == comp.pk
      and lidos and lidos[0][0] == 'ZZ metas vivo.xlsx', r.content[:300])
    r = c_ed.post(f'{M}/importar/', {'tipo': 'meta_vivo', 'arquivo': SimpleUploadedFile('x.xlsx', b'x')})
    t('meta Vivo sem competência: 400', r.status_code == 400, r.content[:200])
    r = post(c_ed, f'{M}/importar/', {'tipo': 'nada'})
    t('tipo desconhecido: 400 "Escolha o que importar."', r.status_code == 400 and 'importar' in r.json().get('erro', ''))

    print('\n== CONFERIR E GRAVAR (view importacao_ver) ==')
    j = c_vi.get(f'{M}/importacoes/{imp_banco.pk}/').json()
    g = (j.get('grades') or [{}])[0]
    la = next((x for x in g.get('linhas', []) if x['nome'] == 'ZZ LOJA GMG A'), None)
    t('conferência do banco: grade por mês, loja reconhecida e a outra não', g.get('mes') == '2098-12' and la
      and la['reconhecida'] and la['pilares']['movel']['valor'] == 1234.5 and la['pilares']['fixa']['qtd'] == 7
      and 'ZZ NAO EXISTE' in j['nao_reconhecidas'] and j['pode_editar'] is False and j['status'] == 'PREVIA', j)
    jb = c_vi.get(f'{M}/importacoes/{imp_base.pk}/').json()
    t('conferência das bases: linhas ignoradas com o motivo (somadas dos 2 arquivos)', {'motivo': 'venda cancelada', 'n': 4} in jb.get('ignoradas', []), jb.get('ignoradas'))
    jv = c_vi.get(f'{M}/importacoes/{imp_vivo.pk}/').json()
    lv = next((x for x in jv.get('linhas_vivo', []) if x['nome'] == 'ZZ LOJA GMG A'), None)
    t('conferência da meta Vivo: valor por pilar e a aba lida', lv and lv['pilares']['movel']['valor'] == 50000.0
      and jv.get('aba') == 'META ZZ' and jv.get('competencia') == '2099-01'
      and 'março de 2099' in (jv.get('aviso_mes') or ''), jv)
    # 01/12/2026: base sem "Serviço Técnico" avisa que cada venda de Fixa conta 1 (gestao_metas/importacao.py).
    imp_base.dados = {**(imp_base.dados or {}), 'aviso_fixa': 'ZZ aviso da Fixa'}
    imp_base.save(update_fields=['dados'])
    t('conferência traz o aviso da Fixa', c_vi.get(f'{M}/importacoes/{imp_base.pk}/').json().get('aviso_fixa') == 'ZZ aviso da Fixa')
    t('importação que não existe: 404', c_vi.get(f'{M}/importacoes/999999999/').status_code == 404)

    r = post(c_vi, f'{M}/importacoes/{imp_banco.pk}/', {'acao': 'aplicar'})
    imp_banco.refresh_from_db()
    t('visualizador não grava: 400 e segue em prévia', r.status_code == 400 and imp_banco.status == 'PREVIA', r.content[:200])
    r = post(c_ed, f'{M}/importacoes/{imp_banco.pk}/', {'acao': 'aplicar'})
    imp_banco.refresh_from_db()
    real = Realizado.objects.filter(loja=loja_a, mes=date(2098, 12, 1), pilar='movel').first()
    t('editor grava: realizado no banco e importação "Gravada"', r.status_code == 200 and imp_banco.status == 'APLICADA'
      and real and real.valor == Decimal('1234.50') and 'gravado' in r.json().get('mensagem', ''), r.content[:300])
    r = post(c_ed, f'{M}/importacoes/{imp_banco.pk}/', {'acao': 'aplicar'})
    t('gravar de novo: 400 "já foi gravada"', r.status_code == 400 and 'já foi' in r.json().get('erro', ''), r.content[:200])
    r = post(c_ed, f'{M}/importacoes/{imp_vivo.pk}/', {'acao': 'aplicar'})
    ml = MetaLoja.objects.filter(competencia=comp, loja=loja_a, pilar='movel').first()
    t('meta Vivo gravada na competência; destino = a competência', r.status_code == 200 and ml and ml.meta_vivo == Decimal('50000')
      and r.json().get('competencia') == '2099-01', r.content[:300])
    r = post(c_ed, f'{M}/importacoes/{imp_base.pk}/', {'acao': 'descartar'})
    imp_base.refresh_from_db()
    t('descartar: nada gravado', r.status_code == 200 and imp_base.status == 'DESCARTADA'
      and not Realizado.objects.filter(loja=loja_a, pilar='sva').exists(), r.content[:200])
    t('descartar de novo: 400', post(c_ed, f'{M}/importacoes/{imp_base.pk}/', {'acao': 'descartar'}).status_code == 400)
    t('ação desconhecida: 400', post(c_ed, f'{M}/importacoes/{imp_vivo.pk}/', {'acao': 'x'}).status_code == 400)
    lista = c_ed.get(f'{M}/importar/').json()['importacoes']
    t('lista de importações com a situação', any(i['id'] == imp_banco.pk and i['status_nome'] == 'Gravada' for i in lista))

    print('\n== LOJAS (view lojas) ==')
    j = c_vi.get(f'{M}/lojas/').json()
    t('lojas: lista, setores de loja e regiões', any(x['id'] == loja_a.pk for x in j['lojas'])
      and any(s['id'] == setor.pk for s in j['setores']) and [r_['valor'] for r_ in j['regioes']] == ['RJ', 'ES', 'SP']
      and j['pode_editar'] is False)
    r = post(c_vi, f'{M}/lojas/', {'acao': 'nova', 'nome': 'ZZ LOJA GMG NOVA'})
    t('visualizador não inclui: 400', r.status_code == 400 and not LojaMeta.objects.filter(nome='ZZ LOJA GMG NOVA').exists())
    r = post(c_ed, f'{M}/lojas/', {'acao': 'nova', 'nome': '  ZZ LOJA   GMG NOVA '})
    t('editor inclui loja (nome limpo)', r.status_code == 200 and LojaMeta.objects.filter(nome='ZZ LOJA GMG NOVA').exists(), r.content[:200])
    r = post(c_ed, f'{M}/lojas/', {'acao': 'nova', 'nome': 'ZZ LOJA GMG NOVA'})
    t('nome repetido: 400', r.status_code == 400, r.content[:200])
    r = post(c_ed, f'{M}/lojas/', {'loja': loja_a.pk, 'nome': 'ZZ LOJA GMG A2', 'pdv_vivo': 'ZZ VIVO A', 'apelidos': 'zz a',
                                   'setor': setor.pk, 'regiao': 'ES', 'ordem': 7, 'ativa': False})
    loja_a.refresh_from_db()
    t('editor salva uma loja (todos os campos)', r.status_code == 200 and loja_a.nome == 'ZZ LOJA GMG A2'
      and loja_a.pdv_vivo == 'ZZ VIVO A' and loja_a.regiao == 'ES' and loja_a.ordem == 7 and loja_a.setor_id == setor.pk
      and loja_a.ativa is False and r.json()['loja']['ativa'] is False, r.content[:300])
    r = post(c_ed, f'{M}/lojas/', {'loja': loja_a.pk, 'ativa': True})
    loja_a.refresh_from_db()
    t('reativar mantendo o resto', r.status_code == 200 and loja_a.ativa and loja_a.nome == 'ZZ LOJA GMG A2' and loja_a.regiao == 'ES')
    t('loja que não existe: 400', post(c_ed, f'{M}/lojas/', {'loja': 'abc'}).status_code == 400)

    print('\n== ACESSOS (view acessos, só SUPERADMIN) ==')
    t('editor não vê nem muda acessos: 403', c_ed.get(f'{M}/acessos/').status_code == 403
      and post(c_ed, f'{M}/acessos/', {'acao': 'adicionar', 'alvo': f'u:{nada.pk}'}).status_code == 403)
    j = c_sa.get(f'{M}/acessos/').json()
    t('lista: liberados, pessoas sem acesso e grupos', any(a['nome'].startswith('ZZGmgEditor') and a['papel'] == 'EDITOR' for a in j['acessos'])
      and any(p['id'] == nada.pk for p in j['pessoas']) and not any(p['id'] == editor.pk for p in j['pessoas'])
      and any(g['id'] == grupo.pk for g in j['grupos']) and len(j['papeis']) == 2, str(j)[:300])
    r = post(c_sa, f'{M}/acessos/', {'acao': 'adicionar', 'alvo': f'u:{nada.pk}', 'papel': 'EDITOR'})
    nada = User.objects.get(pk=nada.pk)
    t('liberar pessoa: ela passa a entrar', r.status_code == 200 and AcessoGestaoMetas.objects.filter(user=nada, papel='EDITOR').exists()
      and c_na.get(f'{M}/').status_code == 200, r.content[:200])
    r = post(c_sa, f'{M}/acessos/', {'acao': 'adicionar', 'alvo': f'g:{grupo.pk}'})
    ag = AcessoGestaoMetas.objects.filter(grupo=grupo).first()
    t('liberar grupo (papel padrão Visualizador)', r.status_code == 200 and ag and ag.papel == 'VISUALIZADOR', r.content[:200])
    r = post(c_sa, f'{M}/acessos/', {'acao': 'papel', 'acesso': ag.pk, 'papel': 'EDITOR'})
    ag.refresh_from_db()
    t('trocar o papel', r.status_code == 200 and ag.papel == 'EDITOR')
    r = post(c_sa, f'{M}/acessos/', {'acao': 'adicionar', 'alvo': 'x:1'})
    t('alvo torto: 400', r.status_code == 400, r.content[:200])
    t('acesso que não existe: 404', post(c_sa, f'{M}/acessos/', {'acao': 'remover', 'acesso': '999999999'}).status_code == 404)
    r = post(c_sa, f'{M}/acessos/', {'acao': 'remover', 'acesso': AcessoGestaoMetas.objects.get(user=nada).pk})
    t('remover: a pessoa deixa de entrar', r.status_code == 200 and not AcessoGestaoMetas.objects.filter(user=nada).exists()
      and c_na.get(f'{M}/').status_code == 403)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)
    for p in dubles:
        p.stop()
    print('\nrollback: nada deste teste foi gravado no banco.')

print(f'\n{ok} OK / {fail} falhas')
sys.exit(1 if fail else 0)
