"""Rescisões (13/12/2026): fluxo completo DP → gestores → Contas a Pagar → documentos finais, devolução,
travas de avanço, prazos legais e operacionais, acesso por papel e pedido de desligamento do Acess.
Banco SQLite descartável; nada sai (push e WhatsApp nunca enviam em teste).
"""
import os
import pathlib
import sys
import tempfile

import django

PASTA = pathlib.Path(tempfile.mkdtemp(prefix='zz-rescisoes-'))
(PASTA / 'zz_rescisoes_settings.py').write_text(f"""
from redeconfianca.settings import *              # noqa: F401,F403

DATABASES = {{'default': {{'ENGINE': 'django.db.backends.sqlite3',
                          'NAME': r'{PASTA}/banco.sqlite3'}}}}


class SemMigrations:
    def __contains__(self, item):
        return True

    def __getitem__(self, item):
        return None


MIGRATION_MODULES = SemMigrations()

USE_S3 = False
MEDIA_ROOT = r'{PASTA}/media'
MEDIA_URL = '/media/'
STORAGES = {{
    'default': {{'BACKEND': 'django.core.files.storage.FileSystemStorage'}},
    'staticfiles': {{'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
}}
DEBUG = False
OPENAI_API_KEY = ''
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
CACHES = {{
    'default': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-resc'}},
    'local': {{'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'zz-resc-2'}},
}}
""")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(PASTA))
os.environ['DJANGO_SETTINGS_MODULE'] = 'zz_rescisoes_settings'
os.environ.setdefault('RC_VARREDURA_ROTINA', '0')

django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
call_command('migrate', run_syncdb=True, verbosity=0)

from datetime import date, timedelta  # noqa: E402
from decimal import Decimal  # noqa: E402

from django.contrib.auth import get_user_model  # noqa: E402
from django.core.cache import caches  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.utils import timezone  # noqa: E402

import core.evolution as evolution  # noqa: E402
import notifications.push_utils as push_utils  # noqa: E402
from acess.models import Colaborador, PedidoDesligamento  # noqa: E402
from notifications.models import UserNotification  # noqa: E402
from rescisoes import prazos, servicos  # noqa: E402
from rescisoes.context_processors import rescisoes_menu  # noqa: E402
from rescisoes.models import AcessoRescisoes, ConfigRescisoes, Documento, Evento, Rescisao, TipoDocumento  # noqa: E402
from users.models import Sector  # noqa: E402

User = get_user_model()
R = Rescisao
T = TipoDocumento
ok = fail = 0
SAIU = []
evolution.enviar_texto = lambda *a, **k: (SAIU.append(('whatsapp', a)) or (True, '{}'))
push_utils.send_push_notification_to_users = lambda *a, **k: (SAIU.append(('push', a)) or {'success': True})


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  OK   {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra}')


loja_a = Sector.objects.create(name='Loja ZZ Centro', cnpj_vivo='11.111.111/0001-11')
loja_b = Sector.objects.create(name='Loja ZZ Praia')


def pessoa(login, hierarquia='PADRAO', nome='ZZ', papel=None, lojas=()):
    u = User.objects.create_user(username=login, email=f'{login}@exemplo-teste.local', password='S3nha!teste',
                                 first_name=nome, last_name=login, hierarchy=hierarquia, sector=loja_a)
    if papel:
        a = AcessoRescisoes.objects.create(user=u, papel=papel)
        a.lojas.set(lojas)
    c = Client()
    c.force_login(u)
    return u, c


superadmin, c_super = pessoa('zz.r.super', 'SUPERADMIN', 'Vini')
dp, c_dp = pessoa('zz.r.dp', nome='Dani', papel='DP')
gestor_a, c_ga = pessoa('zz.r.gestora', nome='Gabi', papel='GESTOR', lojas=[loja_a])
gestor_b, c_gb = pessoa('zz.r.gestorb', nome='Beto', papel='GESTOR', lojas=[loja_b])
gestor_t, c_gt = pessoa('zz.r.gestort', nome='Tito', papel='GESTOR')  # sem lojas = todas
cp, c_cp = pessoa('zz.r.cp', nome='Caio', papel='CONTAS_PAGAR')
curioso, c_cur = pessoa('zz.r.curioso', 'ADMIN', 'Cris')
colab = User.objects.create_user(username='zz.r.colab', email='zz.r.colab@exemplo-teste.local', password='x',
                                 first_name='Maria', last_name='Saída', sector=loja_a, cpf='12345678901',
                                 job_title='Consultora', admission_date=date(2020, 3, 10), salary=Decimal('2500.00'),
                                 branch_cnpj='22.222.222/0001-22', empresa_contratacao='Rede ZZ LTDA',
                                 pix_key='12345678901')


def arq(nome='doc.pdf'):
    return SimpleUploadedFile(nome, b'%PDF-1.4 teste', content_type='application/pdf')


def avisos_de(u):
    return UserNotification.objects.filter(user=u).count()


def recarregar(r):
    return R.objects.get(pk=r.pk)


print('Prazos legais')
t('anos completos (aniversário ainda não chegou)', prazos.anos_completos(date(2020, 3, 10), date(2025, 3, 9)) == 4)
t('aviso proporcional: 5 anos = 45 dias',
  prazos.dias_aviso(R.SEM_JUSTA_CAUSA, R.INDENIZADO, date(2020, 1, 1), date(2025, 6, 1)) == 45)
t('aviso proporcional: teto de 90 dias',
  prazos.dias_aviso(R.SEM_JUSTA_CAUSA, R.TRABALHADO, date(1980, 1, 1), date(2025, 6, 1)) == 90)
t('aviso com menos de 1 ano = 30 dias',
  prazos.dias_aviso(R.ACORDO, R.INDENIZADO, date(2025, 1, 1), date(2025, 6, 1)) == 30)
t('pedido de demissão = 30 dias (sem proporcional)',
  prazos.dias_aviso(R.PEDIDO_DEMISSAO, R.TRABALHADO, date(2010, 1, 1), date(2025, 6, 1)) == 30)
t('pedido de demissão com aviso dispensado = 0',
  prazos.dias_aviso(R.PEDIDO_DEMISSAO, R.DISPENSADO, date(2010, 1, 1), date(2025, 6, 1)) == 0)
t('justa causa = sem aviso', prazos.dias_aviso(R.JUSTA_CAUSA, R.NAO_SE_APLICA, date(2010, 1, 1), date(2025, 6, 1)) == 0)

cfg = ConfigRescisoes.atual()
t('configuração padrão: TRCT para enviar; TRCT assinado e eSocial para encerrar',
  cfg.docs_envio == [T.TRCT] and cfg.docs_encerramento == [T.TRCT_ASSINADO, T.ESOCIAL])


def prazo_de(desligamento, antecipar=True, **extra):
    cfg.antecipar_dia_util = antecipar
    r = R(nome='x', filial=loja_a, motivo=R.SEM_JUSTA_CAUSA, tipo_aviso=R.INDENIZADO,
          data_desligamento=desligamento, **extra)
    return prazos.calcular(r, cfg, hoje=desligamento)


calc = prazo_de(date(2026, 12, 2))
t('pagamento em 10 dias corridos; sábado antecipa para sexta', calc['pagamento'] == date(2026, 12, 11), calc['pagamento'])
t('eSocial S-2299 no 10º dia (antecipado)', calc['esocial'] == date(2026, 12, 11))
calc = prazo_de(date(2026, 12, 15))
t('feriado nacional (Natal) antecipa para o dia útil anterior', calc['pagamento'] == date(2026, 12, 24), calc['pagamento'])
calc = prazo_de(date(2026, 12, 15), antecipar=False)
t('sem antecipar: fica no 10º dia', calc['pagamento'] == date(2026, 12, 25))
cfg.antecipar_dia_util = True
calc = prazo_de(date(2026, 12, 2))
envio = calc['por_chave']['envio']
t('prazo interno do DP: desligamento + 2 dias', envio.data == date(2026, 12, 4))
t('Contas a Pagar recebe 3 dias antes do pagamento', calc['por_chave']['aprovacao'].data == date(2026, 12, 8))
t('situação: vencido / vencendo / ok',
  prazos.situacao(date(2026, 12, 1), date(2026, 12, 2), 2)[0] == 'vencido'
  and prazos.situacao(date(2026, 12, 4), date(2026, 12, 2), 2)[0] == 'vencendo'
  and prazos.situacao(date(2026, 12, 10), date(2026, 12, 2), 2)[0] == 'ok')
calc = prazo_de(date(2026, 12, 2), admissao=date(2020, 3, 10))
t('projeção do aviso indenizado (fim + 48 dias para 6 anos)', calc['dias_aviso'] == 48
  and calc['projecao_aviso'] == date(2026, 12, 2) + timedelta(days=48), (calc['dias_aviso'], calc['projecao_aviso']))

print('Acesso por papel')
rf = RequestFactory()


def menu(u):
    req = rf.get('/')
    req.user = User.objects.get(pk=u.pk)
    return rescisoes_menu(req)['rescisoes_liberado']


t('menu: liberado para SUPERADMIN, DP, gestor e Contas a Pagar',
  all(menu(u) for u in (superadmin, dp, gestor_a, cp)))
t('menu: escondido de quem não foi escolhido (mesmo ADMIN)', not menu(curioso))
t('quem não foi escolhido: 404', c_cur.get('/rescisoes/').status_code == 404)
t('painel abre para DP, gestor, Contas a Pagar e SUPERADMIN',
  all(c.get('/rescisoes/').status_code == 200 for c in (c_dp, c_ga, c_cp, c_super)))
t('só o DP abre "Nova rescisão"', c_dp.get('/rescisoes/nova/').status_code == 200
  and c_ga.get('/rescisoes/nova/').status_code == 404 and c_cp.get('/rescisoes/nova/').status_code == 404)
t('configurações: só o SUPERADMIN', c_super.get('/rescisoes/configuracoes/').status_code == 200
  and c_dp.get('/rescisoes/configuracoes/').status_code == 404)

busca = c_dp.get('/rescisoes/colaboradores/', {'q': 'Maria'}).json()['resultados']
t('busca do colaborador traz os dados do cadastro', busca and busca[0]['cargo'] == 'Consultora'
  and busca[0]['admissao'] == '2020-03-10' and busca[0]['cnpj_filial'] == '22.222.222/0001-22', busca)
t('busca do colaborador: só o DP', c_ga.get('/rescisoes/colaboradores/', {'q': 'Maria'}).status_code == 404)

print('Formulário: campos obrigatórios')
antes = R.objects.count()
resp = c_dp.post('/rescisoes/nova/', {'motivo': R.SEM_JUSTA_CAUSA})
html = resp.content.decode()
t('sem colaborador/filial/aviso/data: não lança e diz o que falta', R.objects.count() == antes
  and 'Escolha o colaborador' in html and 'Escolha a filial' in html and 'Escolha o tipo de aviso' in html
  and 'Informe a data do desligamento' in html)

hoje = timezone.localdate()
deslig = hoje + timedelta(days=1)
resp = c_dp.post('/rescisoes/nova/', {
    'colaborador': colab.pk, 'filial': loja_a.pk, 'motivo': R.SEM_JUSTA_CAUSA, 'tipo_aviso': R.TRABALHADO,
    'data_desligamento': deslig.isoformat(), 'observacao': 'Dispensa por reestruturação.'})
r1 = R.objects.order_by('-id').first()
t('lança como rascunho e abre o detalhe', resp.status_code == 302 and r1 and r1.status == R.RASCUNHO)
t('copia do cadastro: nome, cargo, admissão, salário, CNPJ, empresa e PIX',
  r1.nome == 'Maria Saída' and r1.cargo == 'Consultora' and r1.admissao == date(2020, 3, 10)
  and r1.salario == Decimal('2500.00') and r1.cnpj_filial == '22.222.222/0001-22' and r1.empresa == 'Rede ZZ LTDA'
  and r1.dados_pagamento == 'PIX: 12345678901')
t('linha do tempo: criou', r1.eventos.filter(acao=Evento.CRIOU).exists())

print('Travas para enviar')
resp = c_dp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'enviar'}, follow=True)
html = resp.content.decode()
r1 = recarregar(r1)
t('não envia sem valor, data do aviso, TRCT e aviso assinado', r1.status == R.RASCUNHO
  and 'valor líquido a pagar' in html and 'data do aviso' in html and 'TRCT para conferência' in html
  and 'Aviso prévio / pedido de demissão assinado' in html)
t('detalhe mostra "O que está travando"', 'O que está travando' in html)
c_ga.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'anexar', 'tipo': T.TRCT, 'arquivo': arq()})
t('gestor não anexa documento', not r1.documentos.exists())
dados = {'colaborador': colab.pk, 'filial': loja_a.pk, 'motivo': R.SEM_JUSTA_CAUSA, 'tipo_aviso': R.TRABALHADO,
         'data_desligamento': deslig.isoformat(), 'data_aviso': (deslig - timedelta(days=30)).isoformat(),
         'valor_liquido': '7.890,12', 'dados_pagamento': 'PIX: 12345678901', 'cargo': 'Consultora',
         'admissao': '2020-03-10', 'cnpj_filial': '22.222.222/0001-22'}
resp = c_dp.post(f'/rescisoes/{r1.pk}/editar/', dados)
r1 = recarregar(r1)
t('DP edita: valor em formato brasileiro e data do aviso', r1.valor_liquido == Decimal('7890.12') and r1.data_aviso)
t('edição registrada na linha do tempo com o antes e o depois',
  'Valor líquido a pagar' in (r1.eventos.filter(acao=Evento.EDITOU).last().texto or ''))
c_dp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'anexar', 'tipo': T.TRCT, 'arquivo': arq('trct.pdf')})
resp = c_dp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'enviar'})
t('ainda trava sem o aviso assinado', recarregar(r1).status == R.RASCUNHO)
ruim = SimpleUploadedFile('virus.exe', b'MZ', content_type='application/octet-stream')
c_dp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'anexar', 'tipo': T.AVISO, 'arquivo': ruim})
t('arquivo de tipo não aceito é recusado', not r1.documentos.filter(tipo=T.AVISO).exists())
c_dp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'anexar', 'tipo': T.AVISO, 'arquivo': arq('aviso.pdf')})
ga0, gb0 = avisos_de(gestor_a), avisos_de(gestor_b)
c_dp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'enviar'})
r1 = recarregar(r1)
t('com tudo preenchido e anexado: vai para a conferência dos gestores', r1.status == R.APROVACAO and r1.enviada_em)
t('avisa o gestor da alçada (e não o de outra loja)', avisos_de(gestor_a) == ga0 + 1 and avisos_de(gestor_b) == gb0)

print('Alçada e visão de cada papel')
t('gestor de outra loja não vê a rescisão', c_gb.get(f'/rescisoes/{r1.pk}/').status_code == 404)
t('gestor de outra loja não aprova', c_gb.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'aprovar'}).status_code == 404
  and recarregar(r1).status == R.APROVACAO)
t('Contas a Pagar ainda não abre (está na aprovação)', c_cp.get(f'/rescisoes/{r1.pk}/').status_code == 404)
t('Contas a Pagar vê o que vem "a caminho"', 'A caminho' in c_cp.get('/rescisoes/').content.decode())
t('DP não edita depois de enviar', c_dp.get(f'/rescisoes/{r1.pk}/editar/').status_code == 404)

print('Devolução')
c_ga.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'devolver', 'motivo': ''})
t('devolver sem motivo: não devolve', recarregar(r1).status == R.APROVACAO)
dp0 = avisos_de(dp)
c_ga.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'devolver', 'motivo': 'Valor do aviso indenizado está errado.'})
r1 = recarregar(r1)
t('gestor devolve com motivo: volta ao DP', r1.status == R.DEVOLVIDA and 'aviso indenizado' in r1.ultima_devolucao)
t('DP é avisado da devolução', avisos_de(dp) == dp0 + 1)
t('a devolução fica na linha do tempo', r1.eventos.filter(acao=Evento.DEVOLVEU, para_status=R.DEVOLVIDA).exists())
dados['valor_liquido'] = '8100,00'
c_dp.post(f'/rescisoes/{r1.pk}/editar/', dados)
c_dp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'enviar'})
r1 = recarregar(r1)
t('DP corrige e reenvia: nova rodada', r1.status == R.APROVACAO and r1.rodada == 2 and r1.valor_liquido == Decimal('8100.00'))

print('Aprovação com dois gestores')
ConfigRescisoes.objects.update(aprovacoes_necessarias=2)
c_ga.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'aprovar'})
t('uma aprovação de duas: continua na conferência', recarregar(r1).status == R.APROVACAO)
resp = c_ga.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'aprovar'}, follow=True)
t('o mesmo gestor não aprova duas vezes', 'já aprovou' in resp.content.decode()
  and recarregar(r1).status == R.APROVACAO)
cp0 = avisos_de(cp)
c_gt.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'aprovar'})
r1 = recarregar(r1)
t('segunda aprovação libera para o Contas a Pagar', r1.status == R.PAGAMENTO and r1.aprovada_em)
t('Contas a Pagar é avisado', avisos_de(cp) == cp0 + 1)
ConfigRescisoes.objects.update(aprovacoes_necessarias=1)

print('Pagamento')
pagina = c_cp.get(f'/rescisoes/{r1.pk}/').content.decode()
t('Contas a Pagar abre e vê o necessário (valor, PIX), mas não o salário',
  'Registrar o pagamento' in pagina and 'PIX: 12345678901' in pagina and '2500,00' not in pagina
  and 'Salário' not in pagina)
t('gestor não registra pagamento', c_ga.post(f'/rescisoes/{r1.pk}/acao/', {
    'acao': 'pagar', 'pago_em': hoje.isoformat(), 'comprovante': arq()}).status_code == 302
  and recarregar(r1).status == R.PAGAMENTO)
c_cp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'pagar', 'pago_em': hoje.isoformat()})
t('sem comprovante: não registra', recarregar(r1).status == R.PAGAMENTO and not recarregar(r1).pago_em)
c_cp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'pagar', 'pago_em': hoje.isoformat(), 'valor_pago': '8100,00',
                                        'comprovante': arq('comprovante.pdf')})
r1 = recarregar(r1)
t('pago com comprovante: vai para os documentos finais do DP', r1.status == R.FINALIZACAO and r1.pago_em == hoje
  and r1.valor_pago == Decimal('8100.00') and r1.documentos.filter(tipo=T.COMPROVANTE).exists())
t('dentro do prazo: sem multa do 477', not prazos.calcular(r1, ConfigRescisoes.atual())['multa_477'])

print('Encerramento')
resp = c_dp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'encerrar'}, follow=True)
html = resp.content.decode()
t('não encerra sem TRCT assinado, eSocial e guia do FGTS (sem justa causa)', recarregar(r1).status == R.FINALIZACAO
  and 'TRCT assinado' in html and 'eSocial' in html and 'FGTS' in html)
t('o comprovante não pode ser tirado pelo DP', c_dp.post(f'/rescisoes/{r1.pk}/acao/', {
    'acao': 'remover_doc', 'documento': r1.documentos.get(tipo=T.COMPROVANTE).pk}).status_code == 302
  and not r1.documentos.get(tipo=T.COMPROVANTE).removido)
for tipo in (T.TRCT_ASSINADO, T.ESOCIAL, T.FGTS):
    c_dp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'anexar', 'tipo': tipo, 'arquivo': arq(f'{tipo}.pdf')})
c_dp.post(f'/rescisoes/{r1.pk}/acao/', {'acao': 'encerrar'})
r1 = recarregar(r1)
t('com os documentos finais: encerrada', r1.status == R.ENCERRADA and r1.encerrada_em)
acoes = list(r1.eventos.values_list('acao', flat=True))
t('linha do tempo completa', all(a in acoes for a in (Evento.CRIOU, Evento.EDITOU, Evento.ANEXOU, Evento.ENVIOU,
                                                      Evento.DEVOLVEU, Evento.APROVOU, Evento.PAGOU,
                                                      Evento.ENCERROU)), acoes)
t('eSocial cumprido depois do recibo anexado', prazos.calcular(r1, ConfigRescisoes.atual())['por_chave']['esocial'].cumprido)
doc = r1.documentos.get(tipo=T.TRCT_ASSINADO)
t('documento: abre para quem vê a rescisão', c_cp.get(f'/rescisoes/{r1.pk}/documento/{doc.pk}/').status_code == 200)
t('documento: 404 para gestor de outra loja e para quem não foi escolhido',
  c_gb.get(f'/rescisoes/{r1.pk}/documento/{doc.pk}/').status_code == 404
  and c_cur.get(f'/rescisoes/{r1.pk}/documento/{doc.pk}/').status_code == 404)
t('encerrada: DP não anexa mais', c_dp.post(f'/rescisoes/{r1.pk}/acao/', {
    'acao': 'anexar', 'tipo': T.OUTRO, 'arquivo': arq()}).status_code == 302
  and not r1.documentos.filter(tipo=T.OUTRO).exists())

print('Contas a Pagar devolve; encerra sozinha; multa; cancelar e reabrir')
base = dict(colaborador=colab, nome='Maria Saída', filial=loja_b, cargo='Consultora', admissao=date(2022, 1, 5),
            cnpj_filial='33', valor_liquido=Decimal('1000'), dados_pagamento='PIX: x', motivo=R.PEDIDO_DEMISSAO,
            tipo_aviso=R.DISPENSADO, data_desligamento=hoje - timedelta(days=3))
r2 = servicos.criar(dp, base)
servicos.anexar(r2, dp, T.TRCT, arq())
try:
    servicos.enviar(r2, dp)
    t('pedido de demissão exige a carta assinada', False)
except servicos.Regra as e:
    t('pedido de demissão exige a carta assinada', 'pedido de demissão assinado' in str(e))
servicos.anexar(r2, dp, T.AVISO, arq())
servicos.enviar(r2, dp)
t('SUPERADMIN aprova sozinho', servicos.aprovar(r2, superadmin) and r2.status == R.PAGAMENTO)
c_cp.post(f'/rescisoes/{r2.pk}/acao/', {'acao': 'devolver', 'motivo': 'Chave PIX não confere com o CPF.'})
r2 = recarregar(r2)
t('Contas a Pagar devolve ao DP com motivo', r2.status == R.DEVOLVIDA and 'PIX' in r2.ultima_devolucao)
t('Contas a Pagar deixa de ver a devolvida', c_cp.get(f'/rescisoes/{r2.pk}/').status_code == 404)
servicos.enviar(r2, dp)
servicos.aprovar(r2, gestor_b)
servicos.anexar(r2, dp, T.TRCT_ASSINADO, arq())
servicos.anexar(r2, dp, T.ESOCIAL, arq())
servicos.pagar(r2, cp, hoje, '1000', arq())
r2 = recarregar(r2)
t('pedido de demissão com documentos finais já anexados: encerra ao pagar (sem guia do FGTS)',
  r2.status == R.ENCERRADA, r2.status)

atrasada = servicos.criar(dp, dict(base, filial=loja_a, motivo=R.SEM_JUSTA_CAUSA, tipo_aviso=R.INDENIZADO,
                                   data_desligamento=hoje - timedelta(days=20)))
calc = prazos.calcular(atrasada, ConfigRescisoes.atual())
t('rascunho com 20 dias: pagamento vencido e cartão vermelho', calc['pior'] == 'vencido'
  and calc['por_chave']['pagamento'].situacao == 'vencido')
painel = c_dp.get('/rescisoes/', {'situacao': 'vencido'}).content.decode()
t('painel filtra as vencidas', 'border-l-red-500' in painel and f'/rescisoes/{atrasada.pk}/' in painel)
servicos.anexar(atrasada, dp, T.TRCT, arq())
servicos.anexar(atrasada, dp, T.AVISO, arq())
servicos.enviar(atrasada, dp)
servicos.aprovar(atrasada, superadmin)
servicos.pagar(atrasada, cp, hoje, '', arq())
atrasada = recarregar(atrasada)
t('pago fora do prazo: multa do art. 477 §8º sinalizada', prazos.calcular(atrasada, ConfigRescisoes.atual())['multa_477']
  and 'multa do art. 477' in atrasada.eventos.get(acao=Evento.PAGOU).texto)
t('valor pago em branco = valor líquido', atrasada.valor_pago == Decimal('1000'))

r3 = servicos.criar(dp, dict(base, filial=loja_a))
c_dp.post(f'/rescisoes/{r3.pk}/acao/', {'acao': 'cancelar', 'motivo': 'x'})
t('cancelar exige motivo', recarregar(r3).status == R.RASCUNHO)
c_dp.post(f'/rescisoes/{r3.pk}/acao/', {'acao': 'cancelar', 'motivo': 'Colaboradora reconsiderou e ficou.'})
t('DP cancela com motivo', recarregar(r3).status == R.CANCELADA)
c_dp.post(f'/rescisoes/{r3.pk}/acao/', {'acao': 'reabrir', 'motivo': 'voltar'})
t('DP não reabre', recarregar(r3).status == R.CANCELADA)
c_super.post(f'/rescisoes/{r3.pk}/acao/', {'acao': 'reabrir', 'motivo': 'Cancelada por engano.'})
t('SUPERADMIN reabre (volta ao DP)', recarregar(r3).status == R.RASCUNHO)

print('Pedido de desligamento do Acess')
ficha = Colaborador.objects.create(user=colab, nome='Maria Saída', loja_vinculo=loja_b)
pedido = PedidoDesligamento.objects.create(colaborador=ficha, saida_empresa=hoje + timedelta(days=5),
                                           execucao_sugerida=hoje + timedelta(days=5), observacao='Pedido do RH',
                                           solicitante=dp, status=PedidoDesligamento.AGENDADO)
t('desligamento agendado no Acess aparece para o DP', pedido in servicos.desligamentos_sem_rescisao()
  and 'Abrir rescisão' in c_dp.get('/rescisoes/').content.decode())
t('gestor não vê a lista do Acess', 'sem rescisão' not in c_ga.get('/rescisoes/').content.decode())
form = c_dp.get('/rescisoes/nova/', {'pedido': pedido.pk}).content.decode()
t('"Abrir rescisão" já preenche colaborador, loja e data de saída', 'Maria Saída' in form
  and f'value="{(hoje + timedelta(days=5)).isoformat()}"' in form and f'value="{pedido.pk}"' in form
  and 'Pedido do RH' in form)
c_dp.post('/rescisoes/nova/', {'colaborador': colab.pk, 'filial': loja_b.pk, 'motivo': R.SEM_JUSTA_CAUSA,
                               'tipo_aviso': R.INDENIZADO, 'data_desligamento': pedido.saida_empresa.isoformat(),
                               'pedido_acess': pedido.pk})
t('depois de lançada, sai da lista do Acess', R.objects.filter(pedido_acess=pedido).exists()
  and pedido not in servicos.desligamentos_sem_rescisao())

print('Painel, histórico e configurações')
kanban = c_dp.get('/rescisoes/').content.decode()
t('painel por etapas com as colunas', all(x in kanban for x in ('Com o DP', 'Conferência dos gestores',
                                                                 'Contas a Pagar', 'Documentos finais')))
lista = c_dp.get('/rescisoes/', {'modo': 'lista'}).content.decode()
t('histórico lista encerradas e canceladas também', f'/rescisoes/{r1.pk}/' in lista)
t('gestor da loja B vê só a loja B no painel', f'/rescisoes/{r1.pk}/' not in c_gb.get('/rescisoes/', {'modo': 'lista'})
  .content.decode())
c_super.post('/rescisoes/configuracoes/', {'o_que': 'prazos', 'dias_envio_dp': '4', 'antecedencia_contas_pagar': '2',
                                           'dias_alerta': '3', 'aprovacoes_necessarias': '1',
                                           'antecipar_dia_util': '1', 'docs_envio': [T.TRCT, T.CALCULO],
                                           'docs_encerramento': [T.TRCT_ASSINADO, T.ASO]})
cfg = ConfigRescisoes.atual()
t('SUPERADMIN muda prazos internos e documentos exigidos', cfg.dias_envio_dp == 4 and cfg.antecedencia_contas_pagar == 2
  and cfg.docs_envio == [T.TRCT, T.CALCULO] and cfg.docs_encerramento == [T.TRCT_ASSINADO, T.ASO])
novo = User.objects.create_user(username='zz.r.novo', email='zz.r.novo@exemplo-teste.local', password='x')
c_super.post('/rescisoes/configuracoes/', {'o_que': 'acesso', 'user': novo.pk, 'papel': 'GESTOR', 'lojas': [loja_b.pk]})
a = AcessoRescisoes.objects.get(user=novo)
t('SUPERADMIN libera gestor com alçada', a.papel == 'GESTOR' and list(a.lojas.all()) == [loja_b])
c_dp.post('/rescisoes/configuracoes/', {'o_que': 'remover', 'acesso': a.pk})
t('DP não mexe nos acessos', AcessoRescisoes.objects.filter(pk=a.pk).exists())
t('nada saiu de verdade (push/WhatsApp)', SAIU == [], SAIU)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
