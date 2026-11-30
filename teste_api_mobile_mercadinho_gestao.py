"""App mobile — gestão do Mercadinho (/api/mobile/v1/m/mercadinho/gestao/) e os campos do resgate.

Tudo numa transação desfeita no fim; a foto do prêmio fica em memória (InMemoryStorage), push
mockado. As ações passam pelas views da web (prizes/views.py) e o resultado é conferido no banco.
"""
import io
import os
import sys
from datetime import timedelta
from decimal import Decimal
from unittest import mock

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
import redeconfianca.settings as _cfg  # noqa: E402
_cfg.CACHES = {n: {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': f'teste-{n}'} for n in _cfg.CACHES}
django.setup()

from django.conf import settings
from django.core import signing
from django.core.cache import caches
from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile

if 'testserver' not in settings.ALLOWED_HOSTS:
    settings.ALLOWED_HOSTS.append('testserver')

from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client
from django.utils import timezone

from core.models import Notification
from prizes.models import CSTransaction, Prize, PrizeCategory, PrizeDiscount, Redemption, SugestaoProduto
from users.models import Sector

User = get_user_model()
ok = fail = 0
BASE = '/api/mobile/v1'
M = f'{BASE}/m/mercadinho'
G = f'{M}/gestao'


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


for nome in settings.CACHES:
    caches[nome].clear()

# PNG 1x1 válido (o ImageField confere a imagem).
PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
       b'\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82')

memoria = InMemoryStorage()
marcador = transaction.atomic()
marcador.__enter__()
try:
    with mock.patch.object(Prize._meta.get_field('image'), 'storage', memoria), \
            mock.patch('api_mobile.push._enfileirar'):
        setor = Sector.objects.create(name='ZZ Setor Mercadinho Gestão')

        def novo(apelido, hierarquia='PADRAO', saldo='0', **kw):
            return User.objects.create_user(
                username=f'zzmg.{apelido}', email=f'zzmg.{apelido}@exemplo-teste.local', password='S3nha!teste',
                first_name=f'ZZ{apelido.title()}', last_name='Teste', sector=setor, hierarchy=hierarquia,
                balance_cs=Decimal(saldo), **kw)

        ana = novo('ana', saldo='200')
        gestor = novo('gestor', 'ADMINISTRATIVO')
        cat = PrizeCategory.objects.create(name='ZZ Cat Gestão')

        def entrar(user):
            r = Client().post(f'{BASE}/auth/login/', {'email': user.email, 'senha': 'S3nha!teste',
                                                      'plataforma': 'ios', 'dispositivo': 'ZZ'},
                              content_type='application/json')
            return Client(HTTP_AUTHORIZATION=f'Bearer {r.json()["token"]}')

        ca, cg = entrar(ana), entrar(gestor)

        print('== ACESSO ==')
        for rota in ('', 'premios/', 'resgates/', 'descontos/', 'sugestoes/', 'formulario/'):
            t(f'PADRÃO: 403 em gestao/{rota}', ca.get(f'{G}/{rota}').status_code == 403)
        r = cg.get(f'{G}/')
        t('gestor: painel 200', r.status_code == 200, r.content[:300])
        js = r.json()
        t('painel: números de prêmios e resgates', {'total', 'ativos', 'pausados', 'excluidos', 'esgotados'} <= set(js.get('premios', {}))
          and set(js.get('resgates', {})) == {'PENDENTE', 'APROVADO', 'ENTREGUE', 'CANCELADO'}, js)
        t('formulário: categorias ativas e prioridades',
          any(c['nome'] == 'ZZ Cat Gestão' for c in cg.get(f'{G}/formulario/').json()['categorias']))

        print('\n== CADASTRAR PRÊMIO (create_prize) ==')
        r = cg.post(f'{G}/premios/', {
            'nome': 'ZZ Prêmio Novo', 'descricao': 'Descrição ZZ', 'categoria': str(cat.pk), 'valor': '100',
            'desconto': '10', 'prioridade': 'ALTA', 'estoque': '3', 'termos': 'Termos ZZ',
            'campos': '[{"nome": "Numeração", "obrigatorio": true}, {"nome": "Cor", "obrigatorio": false}]',
            'imagem': SimpleUploadedFile('foto.png', PNG, content_type='image/png'),
        })
        t('cadastro: 201', r.status_code == 201, r.content[:400])
        novo_id = (r.json().get('premio') or {}).get('id')
        p = Prize.objects.filter(pk=novo_id).first()
        t('cadastro: gravou pela view da web', p is not None and p.name == 'ZZ Prêmio Novo' and p.created_by_id == gestor.pk
          and p.value_cs == Decimal('100') and p.has_discount and p.discounted_value == Decimal('90')
          and p.priority == 'ALTA' and p.stock == 3 and p.category_id == cat.pk)
        t('cadastro: campos do resgate', p and p.campos == [{'nome': 'Numeração', 'obrigatorio': True}, {'nome': 'Cor', 'obrigatorio': False}],
          p and p.campos)
        t('cadastro: foto no storage (memória)', p and bool(p.image) and memoria.exists(p.image.name))
        r = cg.post(f'{G}/premios/', {'nome': 'ZZ Sem valor', 'descricao': 'x', 'valor': 'abc', 'estoque': '1'})
        t('cadastro inválido: 400 com a mensagem da web', r.status_code == 400 and 'Erro ao criar' in r.json().get('erro', ''), r.content[:300])

        print('\n== RESGATE COM CAMPOS (app) ==')
        r = ca.get(f'{M}/premios/{p.pk}/')
        t('detalhe traz os campos', r.json().get('campos') == p.campos)
        r = ca.post(f'{M}/premios/{p.pk}/resgatar/', {}, content_type='application/json')
        t('sem o obrigatório: 400 "Preencha: Numeração."', r.status_code == 400 and 'Numeração' in r.json().get('erro', ''), r.content[:200])
        r = ca.post(f'{M}/premios/{p.pk}/resgatar/', {'respostas': ['42', '']}, content_type='application/json')
        t('com o obrigatório: 201', r.status_code == 201, r.content[:200])
        resg = Redemption.objects.filter(user=ana, prize=p).first()
        t('respostas gravadas', resg and resg.respostas_preenchidas == [{'nome': 'Numeração', 'valor': '42'}], resg and resg.respostas)
        ana.refresh_from_db()
        t('saldo debitado (valor com desconto)', ana.balance_cs == Decimal('110'), ana.balance_cs)

        print('\n== EDITAR PRÊMIO (edit_prize) ==')
        r = cg.get(f'{G}/premios/{p.pk}/')
        js = r.json()
        t('edição: estoque disponível = total − ativos', js.get('estoque_disponivel') == 2 and js.get('resgates_ativos') == 1, js.get('estoque_disponivel'))
        t('edição: resgates recentes com informações',
          js.get('resgates_recentes') and js['resgates_recentes'][0]['informacoes'] == [{'nome': 'Numeração', 'valor': '42'}])
        r = cg.post(f'{G}/premios/{p.pk}/', {'nome': 'ZZ Prêmio Editado', 'descricao': 'Nova', 'categoria': str(cat.pk),
                                              'valor': '80', 'desconto': '', 'prioridade': 'NORMAL', 'estoque': '5',
                                              'ativo': '1', 'campos': '[]', 'remover_imagem': '1'},
                    content_type='application/json')
        t('edição: 200', r.status_code == 200, r.content[:300])
        p.refresh_from_db()
        t('edição: estoque gravado = 5 disponíveis + 1 ativo', p.stock == 6, p.stock)
        t('edição: nome, valor, sem desconto, sem campos, sem foto', p.name == 'ZZ Prêmio Editado' and p.value_cs == Decimal('80')
          and not p.has_discount and p.campos == [] and not p.image)
        r = cg.post(f'{G}/premios/{p.pk}/', {'nome': 'ZZ', 'descricao': '', 'valor': '0', 'estoque': '1'}, content_type='application/json')
        t('edição inválida: 400 "maior que zero"', r.status_code == 400 and 'maior que zero' in r.json().get('erro', ''), r.content[:200])

        print('\n== PAUSAR / EXCLUIR / RESTAURAR ==')
        r = cg.post(f'{G}/premios/{p.pk}/status/')
        p.refresh_from_db()
        t('pausar: toggle_prize', r.status_code == 200 and p.is_active is False and r.json()['premio']['ativo'] is False)
        cg.post(f'{G}/premios/{p.pk}/status/')
        r = cg.post(f'{G}/premios/{p.pk}/excluir/')
        p.refresh_from_db()
        t('excluir: lógico (excluido_em, pausado)', r.status_code == 200 and p.excluido_em is not None and not p.is_active)
        t('excluído some da vitrine', ca.get(f'{M}/premios/{p.pk}/').status_code == 404)
        lista = cg.get(f'{G}/premios/?excluidos=1&busca=ZZ Prêmio').json()['resultados']
        t('excluído na lista de excluídos', any(x['id'] == p.pk for x in lista))
        t('excluído fora da lista normal', not any(x['id'] == p.pk for x in cg.get(f'{G}/premios/?busca=ZZ Prêmio').json()['resultados']))
        r = cg.post(f'{G}/premios/{p.pk}/restaurar/')
        p.refresh_from_db()
        t('restaurar: volta pausado', r.status_code == 200 and p.excluido_em is None and not p.is_active)
        t('PADRÃO não exclui', ca.post(f'{G}/premios/{p.pk}/excluir/').status_code == 403)
        cg.post(f'{G}/premios/{p.pk}/status/')     # reativa

        print('\n== RESGATES (aprovar / avisar / entregar / cancelar) ==')
        r = cg.get(f'{G}/resgates/?busca=ZZAna')
        js = r.json()
        t('lista: 200 com a pessoa e as ações', r.status_code == 200 and js['resultados'] and js['resultados'][0]['pessoa']['nome'].startswith('ZZAna')
          and js['resultados'][0]['acoes']['aprovar'] is True, r.content[:300])
        t('lista: link da planilha', bool(js.get('planilha')))
        t('lista: filtro por prêmio', all(x['premio']['id'] == p.pk for x in cg.get(f'{G}/resgates/?premio={p.pk}').json()['resultados']))
        r = cg.post(f'{G}/resgates/{resg.pk}/status/', {'status': 'APROVADO', 'observacao': 'Pode retirar'}, content_type='application/json')
        resg.refresh_from_db()
        t('aprovar: update_redemption_status', r.status_code == 200 and resg.status == 'APROVADO' and resg.approved_by_id == gestor.pk
          and resg.delivery_notes == 'Pode retirar', r.content[:200])
        antes = Notification.objects.filter(user=ana).count()
        prazo = (timezone.localdate() + timedelta(days=5)).isoformat()
        r = cg.post(f'{G}/resgates/{resg.pk}/retirada/', {'prazo': prazo}, content_type='application/json')
        resg.refresh_from_db()
        t('avisar retirada: prazo + notificação', r.status_code == 200 and resg.pickup_deadline.isoformat() == prazo
          and Notification.objects.filter(user=ana).count() == antes + 1, r.content[:200])
        r = cg.post(f'{G}/resgates/{resg.pk}/retirada/', {'prazo': '2000-01-01'}, content_type='application/json')
        t('avisar retirada no passado: 400', r.status_code == 400 and 'passado' in r.json().get('erro', ''))
        r = cg.post(f'{G}/resgates/{resg.pk}/status/', {'status': 'ENTREGUE'}, content_type='application/json')
        resg.refresh_from_db()
        t('entregar', r.status_code == 200 and resg.status == 'ENTREGUE' and resg.delivered_at is not None)
        r = cg.post(f'{G}/resgates/{resg.pk}/status/', {'status': 'XYZ'}, content_type='application/json')
        t('status inválido: 400', r.status_code == 400)
        saldo_antes = User.objects.get(pk=ana.pk).balance_cs
        r = cg.post(f'{G}/resgates/{resg.pk}/status/', {'status': 'CANCELADO'}, content_type='application/json')
        resg.refresh_from_db()
        saldo_depois = User.objects.get(pk=ana.pk).balance_cs
        t('cancelar: devolve o C$ como a web (valor do prêmio)', r.status_code == 200 and resg.status == 'CANCELADO'
          and saldo_depois - saldo_antes == p.value_cs
          and CSTransaction.objects.filter(related_redemption=resg, transaction_type='CREDIT').exists(), (saldo_antes, saldo_depois))
        t('PADRÃO não aprova', ca.post(f'{G}/resgates/{resg.pk}/status/', {'status': 'APROVADO'}, content_type='application/json').status_code == 403)

        print('\n== PLANILHA (link assinado) ==')
        url = cg.get(f'{G}/resgates/?busca=ZZAna').json()['planilha']
        caminho = url.split('testserver', 1)[-1]
        r = Client().get(caminho)
        t('planilha: xlsx', r.status_code == 200 and 'spreadsheet' in r['Content-Type'], r.status_code)
        dados_link = signing.loads(caminho.rstrip('/').split('/')[-1], salt='api_mobile.arquivo')
        falso = signing.dumps({**dados_link, 'u': ana.pk}, salt='api_mobile.arquivo', compress=True)
        t('planilha: link de quem não gere → 404', Client().get(f'{BASE}/arquivo/{falso}/').status_code == 404)

        print('\n== DESCONTOS ==')
        hoje = timezone.localdate()
        r = cg.post(f'{G}/descontos/', {'nome': 'ZZ Desconto', 'codigo': 'zzcod1', 'tipo': 'PERCENTAGE', 'valor': '15',
                                         'valido_de': hoje.isoformat(), 'valido_ate': (hoje + timedelta(days=10)).isoformat(),
                                         'categorias': [cat.pk]}, content_type='application/json')
        t('criar desconto: 201', r.status_code == 201, r.content[:300])
        dsc = PrizeDiscount.objects.filter(code='ZZCOD1').first()
        t('criar desconto: código em maiúsculas e categoria', dsc and dsc.discount_value == Decimal('15')
          and list(dsc.applies_to_categories.values_list('pk', flat=True)) == [cat.pk])
        r = cg.post(f'{G}/descontos/{dsc.pk}/', {'nome': 'ZZ Desconto 2', 'codigo': 'ZZCOD1', 'tipo': 'FIXED', 'valor': '5',
                                                  'valido_de': hoje.isoformat(), 'valido_ate': hoje.isoformat(), 'ativo': '0'},
                    content_type='application/json')
        dsc.refresh_from_db()
        t('editar desconto', r.status_code == 200 and dsc.name == 'ZZ Desconto 2' and dsc.discount_type == 'FIXED'
          and not dsc.is_active and not dsc.applies_to_categories.exists(), r.content[:300])
        t('lista de descontos (inativos)', any(x['id'] == dsc.pk for x in cg.get(f'{G}/descontos/?status=inactive').json()['resultados']))
        r = cg.post(f'{G}/descontos/', {'nome': 'ZZ Ruim', 'codigo': 'ZZCOD2', 'tipo': 'PERCENTAGE', 'valor': 'x',
                                         'valido_de': hoje.isoformat(), 'valido_ate': hoje.isoformat()}, content_type='application/json')
        t('desconto inválido: 400', r.status_code == 400 and 'Erro ao criar' in r.json().get('erro', ''))
        r = cg.post(f'{G}/descontos/{dsc.pk}/excluir/')
        t('excluir desconto', r.status_code == 200 and not PrizeDiscount.objects.filter(pk=dsc.pk).exists())

        print('\n== SUGESTÕES ==')
        sug = SugestaoProduto.objects.create(user=ana, link='https://exemplo-teste.local/produto', nome='ZZ Garrafa')
        js = cg.get(f'{G}/sugestoes/').json()
        t('sugestões pendentes', any(x['id'] == sug.pk for x in js['resultados']) and js.get('pendentes', 0) >= 1)
        antes = Notification.objects.filter(user=ana).count()
        r = cg.post(f'{G}/sugestoes/{sug.pk}/', {'decisao': 'RECUSADA', 'resposta': 'Fora do orçamento'}, content_type='application/json')
        sug.refresh_from_db()
        t('recusar sugestão: grava e avisa', r.status_code == 200 and sug.status == 'RECUSADA' and sug.resposta == 'Fora do orçamento'
          and sug.analisado_por_id == gestor.pk and Notification.objects.filter(user=ana).count() == antes + 1)
        t('decisão inválida: 400', cg.post(f'{G}/sugestoes/{sug.pk}/', {'decisao': 'X'}, content_type='application/json').status_code == 400)
        t('PADRÃO não responde', ca.post(f'{G}/sugestoes/{sug.pk}/', {'decisao': 'APROVADA'}, content_type='application/json').status_code == 403)
finally:
    transaction.set_rollback(True)
    marcador.__exit__(None, None, None)

print(f'\n{ok} OK, {fail} falha(s)')
sys.exit(1 if fail else 0)
