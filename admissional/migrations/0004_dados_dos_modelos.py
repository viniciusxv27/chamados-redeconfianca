"""As 4 clínicas passam a usar o modelo Word do convênio, com os dados que estão escritos nele (14/12/2026).

Só preenche o que ainda está vazio: clínica que o RH já completou fica como está, e ganha o modelo.
"""
from django.db import migrations

DADOS = {
    'Serra': ('serra', 'PROSED Clínica do Trabalho da Serra', 'Rua Humberto de Campos, 25, Parque Residencial Laranjeiras, Serra/ES',
              '(27) 3070-1211 / 99521-7733', '07:00 às 11:30, por ordem de chegada'),
    'Vitória': ('vitoria', 'PROSED Clínica do Trabalho de Vitória',
                'Rua Neves Armond, 535, Sala 302, Ed. Dakar, Bento Ferreira, Vitória/ES',
                '(27) 99582-6416', '07:30 às 11:30, por ordem de chegada'),
    'Cariacica': ('cariacica', 'PROSED Engenharia, Segurança e Medicina do Trabalho',
                  'R. José Barros da Silva, 17, Campo Grande, Cariacica/ES',
                  '(27) 3043-0297 / 9747-6896', '07:30 às 11:30, por ordem de chegada'),
    'Vila Velha': ('vila_velha', 'PROSED Engenharia, Segurança e Medicina do Trabalho',
                   'Avenida Professora Francelina Carneiro Setúbal, 168, Divino Espírito Santo, Vila Velha/ES',
                   '(27) 3043-0297 / 99640-5527', '07:30 às 11:30 e 13:00 às 16:30, por ordem de chegada'),
}


def preencher(apps, schema_editor):
    Clinica = apps.get_model('admissional', 'ClinicaConveniada')
    for cidade, (modelo, nome, endereco, telefone, horario) in DADOS.items():
        c = Clinica.objects.filter(cidade=cidade).order_by('ordem', 'pk').first()
        if c is None or c.modelo:
            continue
        c.modelo = modelo
        if c.nome == f'Clínica conveniada - {cidade}':
            c.nome = nome
        c.endereco = c.endereco or endereco
        c.telefone = c.telefone or telefone
        c.horario = c.horario or horario
        c.save()


class Migration(migrations.Migration):

    dependencies = [('admissional', '0003_modelo_da_guia')]

    operations = [migrations.RunPython(preencher, migrations.RunPython.noop)]
