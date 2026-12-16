"""A lista inicial, como foi passada em 16/12/2026. Só entra com o módulo vazio; depois vale o que for editado."""
import unicodedata

# (nome, cor, ícone, [(nome, cargo, supervisor, responde por, região, o que resolve)])
LISTA = [
    ('Compras', 'orange', 'fa-cart-shopping', [
        ('Kleison Mapelli', 'Auxiliar de compras', False, [], '', ['Compras', 'Orçamentos']),
    ]),
    ('Departamento Pessoal', 'blue', 'fa-id-card', [
        ('Larissa Soares', 'Auxiliar de DP', False, [], '',
         ['Férias', 'Advertências', 'Demissional', 'Admissional', 'Promoções (plano de carreira)']),
        ('Mayani da Silva', 'Auxiliar de DP', False, [], '',
         ['Controle de ponto', 'Adiantamento salarial', 'Plano de saúde e odontológico', 'Ticket alimentação',
          'Vale-transporte']),
    ]),
    ('Recursos Humanos', 'pink', 'fa-user-plus', [
        ('Jéssica Sutil', 'Auxiliar de RH', False, [], 'Espírito Santo',
         ['Abertura de vaga', 'Entrevistas', 'Admissão']),
        ('Gustavo Torozze', 'Auxiliar de RH', False, [], 'Rio de Janeiro e São Paulo',
         ['Abertura de vaga', 'Entrevistas', 'Admissão']),
    ]),
    ('Financeiro', 'green', 'fa-coins', [
        ('Maicon de Miranda', 'Supervisor financeiro', True, ['Compras', 'Financeiro'], '', []),
        ('Rayra Pianesola', 'Supervisor financeiro', True, ['Departamento Pessoal', 'Recursos Humanos'], '', []),
        ('Julia Gambarini', 'Auxiliar financeiro', False, [], '',
         ['Contas a receber', 'Abertura e fechamento de caixa', 'Renova e Renova Vini']),
        ('Gabriella Silva', 'Auxiliar financeiro', False, [], '', ['Contas a pagar (geral)']),
    ]),
    ('Gestão de Riscos', 'red', 'fa-shield-alt', [
        ('Gabriel Faro', 'Analista de gestão de risco', False, [], '',
         ['Execução de auditorias operacionais nas lojas', 'Monitoramento e controle da saúde dos estoques',
          'Inovação e desenvolvimento de soluções para gestão de riscos', 'Suporte técnico e operacional SAP']),
        ('Luiz Fritoli', 'Auxiliar de gestão de risco', False, [], '',
         ['Gestão e regularização de pendências fiscais', 'Suporte técnico e operacional SAP',
          'Planejamento e execução de auditorias', 'Monitoramento da saúde e integridade dos estoques']),
    ]),
    ('Ilha de Qualidade', 'purple', 'fa-award', [
        ('Djalma Neto', 'Supervisor de operações', True, [], '',
         ['Gestão de operações', 'Suporte às lojas', 'Riscos e conformidade',
          'Automação de processos da Ilha de Qualidade']),
        ('Agatha Tarabal', 'Auxiliar de BKO', False, [], '',
         ['Suporte às demandas administrativas e operacionais', 'Gestão e controle de acessos lógicos',
          'Dúvidas relacionadas a logins']),
        ('Rebeca Wolf', 'Auxiliar de BKO', False, [], '',
         ['Acompanhamento das atividades da Ilha de Qualidade', 'Suporte às demandas administrativas e operacionais',
          'Conferência e validação das vendas de Fixa', 'Conferência e validação das operações D-1']),
        ('Débora Nascimento', 'Analista de BKO', False, [], '',
         ['Conferência e validação das vendas de Fixa', 'Conferência e validação das operações D-1']),
        ('Myrella Siqueira', '', False, [], '',
         ['Conferência e validação das vendas de Fixa', 'Suporte às instalações de fibra',
          'Dúvidas relacionadas a fibra']),
        ('Henrique Cardoso', 'Analista de treinamento JR', False, [], '',
         ['Gestão de treinamentos e capacitação operacional']),
    ]),
    ('Inteligência', 'indigo', 'fa-chart-line', [
        ('Alcides Mergulhão', 'Coordenador de melhoria e inovação', False,
         ['Inteligência', 'Ilha de Qualidade', 'Marketing'], '', []),
        ('João Pigatti', 'Analista de dados PL', False, [], '',
         ['Atualização, manutenção e criação de dashboards (Power BI)', 'Suporte ao portal da rede']),
        ('Matheus Barboza', 'Analista de dados JR', False, [], '',
         ['Atualização, manutenção e criação de dashboards e painéis (Power BI)']),
        ('Kaio Pacheco', 'Estagiário de análise de dados', False, [], '',
         ['Suporte aos sistemas', 'Abastecimento de loja']),
    ]),
    ('Marketing', 'teal', 'fa-bullhorn', [
        ('Léo Teixeira', 'Supervisor de operações', True, [], '',
         ['Marketing externo', 'Trade', 'Tráfego pago', 'Design', 'Redes sociais', 'Experiência Vivo']),
        ('Breno da Silva', 'Analista de marketing JR', False, [], '',
         ['Marketing externo', 'Trade', 'Tráfego pago', 'Design', 'Redes sociais']),
    ]),
]


def norm(texto):
    texto = unicodedata.normalize('NFKD', str(texto or '').lower())
    return ' '.join(''.join(c for c in texto if not unicodedata.combining(c)).split())


def semear(apps):
    """``apps`` é o registro da migração (ou ``django.apps.apps``). Liga ao cadastro só quando há um único nome igual."""
    Setor, Contato = apps.get_model('contatos_adm', 'SetorContato'), apps.get_model('contatos_adm', 'Contato')
    User = apps.get_model('users', 'User')
    if Setor.objects.exists():
        return
    ativos = [(pk, set(norm(f'{a} {b}').split()))
              for pk, a, b in User.objects.filter(is_active=True).values_list('pk', 'first_name', 'last_name')]
    setores = {nome: Setor.objects.create(nome=nome, cor=cor, icone=icone, ordem=i)
               for i, (nome, cor, icone, _) in enumerate(LISTA)}
    ordem = 0
    for nome_setor, _cor, _icone, pessoas in LISTA:
        for nome, cargo, supervisor, lidera, regiao, itens in pessoas:
            palavras = set(norm(nome).split())
            achados = [pk for pk, partes in ativos if palavras <= partes]
            contato = Contato.objects.create(
                nome=nome, cargo=cargo, setor=setores[nome_setor], supervisor=supervisor, regiao=regiao, ordem=ordem,
                responsabilidades='\n'.join(itens), user_id=achados[0] if len(achados) == 1 else None)
            contato.lidera.set([setores[s] for s in lidera])
            ordem += 1
