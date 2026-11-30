"""/fibras (28/11/2026): "Pendente" sai e entram "Pendente agendamento" e "Pendente retenção".

As vendas que já estavam em Pendente continuam lá com alerta; a importação reclassifica as que ninguém
mexeu à mão (3.2 → Pendente agendamento, 3.3 → Pendente retenção; desde 30/11/2026 3.0 → Pendente instalação,
3.1 → Pendente enriquecimento e 3.4 → Pendente técnica, que antes ia para Vendas com problema).
Transação desfeita no fim; cache em memória; datas de 2031; MySQL e aviso ao vendedor não são chamados.
"""
import io
import os
import sys
from datetime import date, datetime
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
from django.conf import settings

settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pend'},
                   'local': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-pend2'}}
django.setup()
from django.test.utils import setup_test_environment

setup_test_environment()
if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

import pandas as pd
import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client

User = get_user_model()
ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


def sem_rede(*a, **k):
    raise AssertionError('o teste tentou sair para a rede')


D = date(2031, 3, 10)


def analitico(linhas):
    """ANALÍTICO DE VENDAS com as colunas do arquivo real: (ordem, status, agenda)."""
    cols = ['ANOMES', 'DATA_CRIACAO', 'DATA_MOVIMENTO', 'DATA_AGENDA', 'PERIODO_AGENDA', 'SLA AGENDA',
            'ETAPA INSTALACAO', 'STATUS INSTALACAO', 'MOTIVO', 'FONTE', 'ORDEM', 'CPF', 'ORIGEM', 'SEGMENTO_CLIENTE',
            'SERVICO', 'PRODUTO', 'CANAL INSTALACAO', 'ADABAS', 'REGIONAL', 'TERRITORIO', 'UF', 'CIDADE_CLIENTE',
            'ARMARIO', 'LOGRADOURO', 'CEP', 'NUMERO', 'LOGIN', 'NOME VENDEDOR', 'RESULTADO VISITA', 'TIPO PAGAMENTO',
            'ENVIO PAGAMENTO', 'ATUALIZACAO CONTATO', 'CONTATO OK ', 'QUALIDADE CONTATO ', 'VENDA COMISSIONADA']
    etapa = {'1': '1. INSTALADA', '2': '2. CANCELADA', '3': '3. PENDENTE'}
    rows = []
    for ordem, status, agenda in linhas:
        r = dict.fromkeys(cols)
        r.update({'ANOMES': 203103, 'DATA_CRIACAO': pd.Timestamp(D), 'DATA_MOVIMENTO': pd.Timestamp(D),
                  'DATA_AGENDA': pd.Timestamp(agenda) if agenda else None, 'ETAPA INSTALACAO': etapa[status[0]],
                  'STATUS INSTALACAO': status, 'ORDEM': int(ordem), 'SEGMENTO_CLIENTE': 'B2C',
                  'PRODUTO': 'VIVO TOTAL ESSENCIAL 600MEGA', 'ADABAS': 'ZZP001', 'NOME VENDEDOR': 'ZZ VENDEDOR',
                  'VENDA COMISSIONADA': 'S'})
        rows.append(r)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as w:
        pd.DataFrame(rows, columns=cols).to_excel(w, index=False, sheet_name='Export')
    return buf.getvalue()


marcador = transaction.atomic()
marcador.__enter__()
try:
    from fibras import quadro, services
    from fibras.models import AcessoFibras, Fibra
    from fibras.permissoes import CHAVES, completar
    from users.models import Sector

    print('== Códigos da Esteira ==')
    m = services._map_planilha_status
    t('3.2 → Pendente agendamento', m('3.2 PENDENTE AGENDAMENTO') == Fibra.STATUS_PENDENTE_AGENDAMENTO)
    t('3.3 → Pendente retenção', m('3.3 PENDENTE RETENÇÃO') == Fibra.STATUS_PENDENTE_RETENCAO)
    t('3.0 → Pendente instalação', m('3.0 PENDENTE INSTALAÇÃO') == Fibra.STATUS_PENDENTE_INSTALACAO)
    t('3.1 → Pendente enriquecimento', m('3.1 PENDENTE ENRIQUECIMENTO') == Fibra.STATUS_PENDENTE_ENRIQUECIMENTO)
    t('3.4 → Pendente técnica (não é mais Problema)', m('3.4 PENDENTE TÉCNICA') == Fibra.STATUS_PENDENTE_TECNICA
      and m('3.4 PENDENTE TECNICA') == Fibra.STATUS_PENDENTE_TECNICA)
    t('chave cabe na coluna (20)', all(len(k) <= 20 for k, _l in Fibra.STATUS_CHOICES))
    t('texto sem código: PENDENTE AGENDAMENTO', m('PENDENTE AGENDAMENTO') == Fibra.STATUS_PENDENTE_AGENDAMENTO)
    t('"Pendente" fora da escolha', 'pendente' not in dict(Fibra.STATUS_ESCOLHA)
      and {'pendente_agendamento', 'pendente_retencao', 'pendente_instalacao', 'pendente_enriquec',
           'pendente_tecnica'} <= set(dict(Fibra.STATUS_ESCOLHA)))

    with mock.patch.object(requests, 'post', sem_rede), mock.patch.object(requests, 'get', sem_rede), \
            mock.patch.object(services, 'sync_fibras', return_value={'created': 0, 'updated': 0, 'total_in_source': 0}), \
            mock.patch.object(services, '_notify_vendor', lambda *a, **k: None):
        Sector.objects.create(name='ZZ LOJA PEND', adabas='ZZP001')
        ilha = User.objects.create_user(username='zzpend.ilha', email='zzpend.ilha@exemplo-teste.local', password='x',
                                        first_name='ZZ', last_name='Ilha', hierarchy='SUPERVISOR')
        AcessoFibras.objects.create(user=ilha, permissoes=completar(CHAVES))
        ci = Client()
        ci.force_login(ilha)

        def fibra(venda, prot, **kw):
            return Fibra.objects.create(numero_da_venda=venda, numero_protocolo=prot, pdv='ZZ LOJA PEND', data_da_venda=D,
                                        cpf='12345678909', cliente=f'Cliente {venda}', vendedor='ZZ VENDEDOR', pilar='FIXA',
                                        servico_tecnico='Alta Banda Larga', valor=100, status=Fibra.STATUS_PENDENTE, **kw)

        f_ag = fibra('ZZP1', '8200000001')                       # Esteira 3.2 → Pendente agendamento
        f_ret = fibra('ZZP2', '8200000002')                      # Esteira 3.3 → Pendente retenção
        f_ins = fibra('ZZP3', '8200000003')                      # Esteira 3.0 → Pendente instalação
        f_enr = fibra('ZZP5', '8200000005')                      # Esteira 3.1 → Pendente enriquecimento
        f_tec = fibra('ZZP6', '8200000006')                      # em Problema pelo 3.4 antigo → Pendente técnica
        Fibra.objects.filter(pk=f_tec.pk).update(status=Fibra.STATUS_PROBLEMA)
        # à mão em Pendente numa venda já localizada: continua, com alerta. (Venda ainda "Não localizado"
        # que acha a ORDEM segue a Esteira mesmo com o à mão — 30/11/2026, ver teste_fibras_nao_localizado.py.)
        from django.utils import timezone
        f_man = fibra('ZZP4', '8200000004', status_manual=True, status_cruzamento='Localizada',
                      ordem_vinculada='8200000004', last_planilha_at=timezone.now())

        print('== Ninguém escolhe "Pendente" ==')
        try:
            services.change_status(f_ag, Fibra.STATUS_PENDENTE, changed_by=ilha)
            recusou = False
        except ValueError as e:
            recusou = 'saiu' in str(e)
        t('mudar para Pendente é recusado', recusou)
        r = ci.post(f'/fibras/{f_ag.pk}/status/ajax/', {'status': 'pendente'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        t('pela lista também', r.status_code == 400 and not r.json()['ok'], r.content[:150])

        arq = analitico([('8200000001', '3.2 PENDENTE AGENDAMENTO', None), ('8200000002', '3.3 PENDENTE RETENÇÃO', None),
                         ('8200000003', '3.0 PENDENTE INSTALAÇÃO', None), ('8200000004', '3.2 PENDENTE AGENDAMENTO', None),
                         ('8200000005', '3.1 PENDENTE ENRIQUECIMENTO', None), ('8200000006', '3.4 PENDENTE TÉCNICA', None)])
        r = ci.post('/fibras/importar/', {'planilha': SimpleUploadedFile('ANALITICO DE VENDAS.xlsx', arq),
                                          'voltar': '/fibras/?periodo=todos'})
        t('importou', r.status_code == 302, r.status_code)
        for f in (f_ag, f_ret, f_ins, f_man, f_enr, f_tec):
            f.refresh_from_db()
        print('== A importação reclassifica ==')
        t('3.2 vira Pendente agendamento', f_ag.status == Fibra.STATUS_PENDENTE_AGENDAMENTO, f_ag.status)
        t('3.3 vira Pendente retenção', f_ret.status == Fibra.STATUS_PENDENTE_RETENCAO, f_ret.status)
        t('3.0 vira Pendente instalação', f_ins.status == Fibra.STATUS_PENDENTE_INSTALACAO, f_ins.status)
        t('3.1 vira Pendente enriquecimento', f_enr.status == Fibra.STATUS_PENDENTE_ENRIQUECIMENTO, f_enr.status)
        t('a que estava em Problema pelo 3.4 vira Pendente técnica', f_tec.status == Fibra.STATUS_PENDENTE_TECNICA, f_tec.status)
        t('Pendente posto à mão continua', f_man.status == Fibra.STATUS_PENDENTE, f_man.status)

        print('== A lista ==')
        r = ci.get('/fibras/', {'periodo': 'todos', 'pdv': 'ZZ LOJA PEND'})
        h = r.content.decode()
        t('cartões dos cinco pendentes', all(f'data-chip="{k}"' in h for k in (
            'pendente_agendamento', 'pendente_retencao', 'pendente_instalacao', 'pendente_enriquec', 'pendente_tecnica')))
        t('cartão do Pendente antigo aparece com alerta enquanto houver venda nele',
          'fb-kpi fb-kpi-alerta" data-st="pendente"' in h)
        t('selo "reclassificar" só na que ficou (a posta à mão)', h.count('fb-alerta-pend"') == 1, h.count('fb-alerta-pend"'))
        t('por quê avisa para reclassificar', h.count('Atenção: &quot;Pendente&quot; saiu') == 1
          or h.count('Atenção: "Pendente" saiu') == 1)
        import re as _re
        linhas = _re.findall(r'<select class="fb-st-select"[^>]*data-mudar-status[^>]*>(.*?)</select>', h, _re.S)
        com_pend = [x for x in linhas if 'value="pendente"' in x]
        t('"Pendente" só aparece no seletor de quem ainda está nele (desabilitado)',
          len(linhas) == 6 and len(com_pend) == 1 and all('value="pendente" selected disabled' in x for x in com_pend),
          (len(linhas), len(com_pend)))
        r = ci.get(f'/fibras/{f_man.pk}/')
        t('detalhe pede para reclassificar', 'Reclassifique esta venda' in r.content.decode())
        t('detalhe não oferece "Pendente"', 'value="pendente"' not in r.content.decode())
        ci.post(f'/fibras/{f_man.pk}/status/ajax/', {'status': 'pendente_retencao'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        h = ci.get('/fibras/', {'periodo': 'todos', 'pdv': 'ZZ LOJA PEND'}).content.decode()
        t('sem venda em Pendente, o cartão some', 'data-chip="pendente"' not in h and 'fb-alerta-pend"' not in h)
finally:
    marcador.__exit__(Exception, Exception('desfaz'), None)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
