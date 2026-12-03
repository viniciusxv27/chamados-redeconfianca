"""Quem faz o quê no Quiz.

- Jogar: só quem foi selecionado para a sala — e só nas salas dele.
- Criar e administrar (quizzes, perguntas, salas, resultados e relatórios):
  SUPERADMIN e quem ele liberar na tela do usuário (/users/manage/users/<id>/edit/),
  com a chave ``quiz.gestao``.
- Conduzir a partida (iniciar, avançar, encerrar): o responsável pela sala, quem
  criou a sala e o SUPERADMIN. O responsável é escolhido na tela da sala e não
  precisa da chave ``quiz.gestao``: o escritório cria e indica o regional ou o
  gerente da loja, que conduz de lá (só a sala dele — o resto da gestão segue
  fechado para ele).
"""


def e_superadmin(user):
    return bool(user and getattr(user, 'is_authenticated', False)
                and (user.is_superuser or getattr(user, 'hierarchy', '') == 'SUPERADMIN'))


def pode_gerenciar(user):
    """Cria quizzes e salas, vê resultados e relatórios."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    if e_superadmin(user):
        return True
    from users.module_access import user_has_module
    return user_has_module(user, 'quiz.gestao')


def pode_conduzir(user, sala):
    """Aperta os botões da partida desta sala."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return False
    if e_superadmin(user) or sala.responsavel_id == user.id:
        return True
    # Quem criou e passou a sala para outra pessoa continua conduzindo
    # (enquanto tiver a liberação de criar quiz).
    return bool(sala.criada_por_id) and sala.criada_por_id == user.id and pode_gerenciar(user)


def pode_acompanhar(user, sala):
    """Abre o painel e os resultados desta sala: a gestão toda e quem conduz."""
    return pode_gerenciar(user) or pode_conduzir(user, sala)


def participacao(user, sala):
    """A vaga desta pessoa na sala, ou None se ela não foi chamada."""
    if not (user and getattr(user, 'is_authenticated', False)):
        return None
    return sala.participantes.filter(user=user).first()
