# Escala: grupos por loja, carga variável e acessos — desenho

Data: 09/12/2026 · Tela: `/ponto/escala/` (app `tangerino`)

## Por que

A carga semanal vai deixar de ser 44h para todo mundo: vão existir jornadas de 40h, 42h (e outras que vierem).
Hoje o portal compara toda escala com 44h fixas (`HORAS_SEMANAIS = 44` em `tangerino/models.py`) e só uma pessoa por vez
monta a semana de cada colaborador. O pedido do usuário (SUPERADMIN):

> "deve ser dinâmico eu poder criar esses modelos [...] criar grupos, colocar os usuários dentro desses grupos e fazer as
> escalas com esses grupos, definindo os horários e os dias de folga [...] definir quem vai poder ver o quê, de todas as
> partes [...] os coordenadores das carteiras possam definir as escalas das suas lojas, assim como os gerentes".

Sucesso = o SUPERADMIN monta "6x1 – 42h – folga domingo" para uma loja, põe as pessoas, e a semana delas já aparece
preenchida, com a meta de 42h; gerente e coordenador ajustam a semana das suas lojas; o SUPERADMIN decide quem mais vê
e mexe em cada parte.

## Decidido com o usuário

1. **Grupo = modelo de escala evoluído.** Os "Modelos de escala" que já existem (`ModeloEscala`, `ModeloEscalaDia`,
   `ModeloEscalaPessoa`, criados hoje, 0 registros no banco) passam a se chamar **Grupos de escala** na tela.
   Não se cria um módulo novo, nem se usam os grupos de comunicação (`CommunicationGroup`).
2. **A folga é do grupo inteiro**: todos do grupo folgam nos mesmos dias. A folga fica nos dias do grupo
   (`ModeloEscalaDia.folga` / dia sem linha), não na pessoa. Rodízio de folga por pessoa **não** faz parte.
3. **O grupo é de uma loja** (`users.Sector`). Cada loja tem os seus grupos.
4. **A meta de horas de cada pessoa é a carga do grupo dela.** Quem não está em grupo continua com 44h até o
   SUPERADMIN mudar o padrão.
5. **Gerente** monta a escala da semana das lojas dele; **coordenador** monta a das lojas da carteira dele
   (carteiras do Quadro de HC, `quadro_hc.Carteira.coordenador` → `lojas`).
6. **SUPERADMIN tem uma tela de acessos** e libera cada parte do módulo para quem quiser, escolhendo o alcance.
7. Grupos de lojas diferentes **com os mesmos horários usam a mesma escala na Sólides** (não criar 30 escalas iguais lá).

## Metas, não-metas, anti-metas

**Metas**
- Criar, editar, desativar grupos por loja: nome, horários de cada dia (até 3 turnos, como já é), folgas, carga
  calculada sozinha e mostrada em destaque (40h/42h/44h…).
- Pôr e tirar pessoas do grupo na própria tela do grupo (busca por nome, só gente ativa).
- **Copiar grupo para outras lojas** (escolhe as lojas; cria um grupo igual, sem as pessoas, em cada uma).
- Escala da semana: quem está num grupo já vem preenchido pelo grupo (isso já existe: `do_modelo` em `_montar_grade`);
  a meta da linha passa a ser a carga do grupo.
- Tela de acessos do SUPERADMIN com áreas, ação (ver/editar) e alcance.
- Gerente e coordenador entram automaticamente nas lojas deles, sem precisar de liberação.
- Visual moderno e coerente com as telas do ponto (`tangerino/base_tangerino.html`, classes `tg-card`), funcionando no
  celular e no tema escuro.

**Não-metas**
- Rodízio de folga por pessoa dentro do grupo.
- Gerar escalas de meses inteiros automaticamente (a semana continua sendo a unidade; "Replicar semana passada" segue).
- Mudar como as pendências do ponto leem a escala (`tangerino/pendencias.py`).
- Mudar o fluxo de "pedido ao DP" quando a semana sai do grupo (continua como está: `modelos_escala.registrar_pedido`).

**Anti-metas (seria fracasso mesmo funcionando)**
- Alguém que hoje monta escala perder o acesso no dia da subida (gerentes, gestores globais Mayani/Paula/Rayra,
  ADMINISTRAÇÃO, DP).
- Mexer nas 173 escalas semanais já gravadas, ou a semana já salva mudar sozinha quando o grupo muda.
- Gravar na Sólides sem o DP pedir (a gravação continua atrás da chave e do botão que já existem).
- Quebrar os outros servidores que rodam o código commitado no mesmo banco (coluna nova NOT NULL sem `db_default`).

## Caminhos considerados

1. **Evoluir os modelos (escolhido).** Aproveita modelo, dias, pessoas, pré-preenchimento da semana, pedido ao DP e
   envio para a Sólides, tudo feito hoje. Custo: a tela de modelos muda de cara.
2. **Módulo novo do zero.** Liberdade de visual, mas duplica o que já funciona e deixa duas versões convivendo
   (risco de a escala de uma pessoa aparecer diferente em cada lugar). Descartado.
3. **Usar os grupos de comunicação.** A tela de membros já existe, mas esses grupos são para avisos, não têm loja e não
   são exclusivos (uma pessoa está em vários). Descartado.

O usuário escolheu o 1.

## Como fica

### Dados (migração `tangerino/00xx`)

- `ModeloEscala.setor` — FK `users.Sector`, `null=True` (on_delete PROTECT ou SET_NULL: escolha do construtor; grupo sem
  loja = importado da Sólides, usado só como molde). Índice por setor.
- `EscalaConfig.horas_padrao` — `PositiveSmallIntegerField(default=44, db_default=44)`: a meta de quem não está em grupo.
  `HORAS_SEMANAIS` fica como fallback no código, mas toda leitura de meta passa por uma função nova (abaixo).
- `AcessoEscala` (novo), no padrão do `financeiro.AcessoFinanceiro`:
  - `user` (OneToOne), `ativo`, `permissoes` (JSON: lista de `"área.ação"`), `alcance` (`LOJAS` | `REDE`),
    `lojas` (M2M `Sector`, usado quando alcance = LOJAS), `observacao`, `concedido_por`, datas.
  - Áreas: `semana` (escala da semana), `grupos` (criar/editar grupos e pôr pessoas), `pedidos` (pedidos ao DP),
    `solides` (criar/trocar escala na Sólides), cada uma com `ver` e `editar` (editar inclui ver).
  - A tela de acessos em si é só do SUPERADMIN (não é área liberável).
- `Escala.meta_minutos` — `PositiveIntegerField(null=True)`: a meta da semana, gravada quando a semana é salva
  (carga do grupo naquele momento). Semana antiga sem o valor usa a meta atual da pessoa. *(Decisão do construtor-revisor:
  assim mudar alguém de 44h para 40h não muda o "abaixo da carga" das semanas passadas.)* Fora isso, nada muda em
  `Escala`/`EscalaDia`.

### Regras (um lugar só: `tangerino/escala.py`, que já é "regras de acesso e consultas da Escala")

- `lojas_permitidas(user, area, acao)` → conjunto de ids de `Sector`, ou `TODAS`. Soma:
  - SUPERADMIN → TODAS em todas as áreas.
  - Gestor global atual (`e_gestor_global`: ADMINISTRAÇÃO + `EscalaConfig.gestores`) → TODAS em `semana.editar`,
    `grupos.editar` e `pedidos.ver` (é o que têm hoje).
  - DP (`modelos_escala.e_dp`) → TODAS em `grupos.editar`, `pedidos.editar` e `solides.editar` (hoje o DP passa por
    `_so_gestor_global` e edita modelos e pessoas; não pode perder isso).
  - "Importar da Sólides" e "Ligar pessoas pela Sólides" ficam em `grupos.editar` com alcance TODAS (mexem na rede
    inteira); quem tem `grupos.editar` só em algumas lojas não vê esses botões.
  - Gerente (grupo GERENTES) → `semana.editar` nas lojas de `setores_do_gerente` (mesma regra de hoje).
  - Coordenador → `semana.editar` nas lojas das `Carteira` em que é `coordenador`.
  - `AcessoEscala` ativo → as permissões marcadas, no alcance marcado.
- `pode_gerenciar`, `colaboradores_geridos`, `setores_para_filtro`, `avulsas_da_semana` passam a usar
  `lojas_permitidas(user, 'semana', ...)`. Os chamadores (web, `api_mobile/modulos/ponto_gestao.py`,
  `api_mobile/modulos/ponto_relogio.py`, `assistente/ferramentas_ponto.py`) não mudam de assinatura.
- Quem só tem `semana.ver` vê a grade das lojas, sem os campos editáveis e sem salvar.
- `meta_minutos(colaborador)` → carga do grupo ativo da pessoa, senão `EscalaConfig.horas_padrao * 60`.
  Usada na grade web, no app (`ponto_gestao`, `ponto_relogio`) e no assistente no lugar de `HORAS_SEMANAIS`.
  Na grade, carregar em lote (já existe `modelos_das_pessoas(ids)`), nunca uma consulta por pessoa.

### Grupo e pessoas

- Uma pessoa está em um grupo só (`ModeloEscalaPessoa.colaborador` já é OneToOne). Pôr num grupo tira do anterior,
  com aviso na tela.
- Só entra no grupo quem tem a loja do grupo como setor principal (`user.sector`; ver memória "Loja = setor principal").
  Se a pessoa mudar de loja depois, ela continua no grupo, mas aparece com o selo "mudou de loja" na tela do grupo e na
  grade, para alguém trocar.
- Mudar os horários do grupo ou as pessoas vale para as semanas **ainda não salvas**. Semana já salva não muda sozinha.
- Desativar grupo (`inativo`) solta as pessoas do pré-preenchimento (como já acontece em `modelos_das_pessoas`).
- Copiar para outras lojas: cria `ModeloEscala` + `ModeloEscalaDia` iguais em cada loja escolhida (nome igual), sem
  pessoas e sem `tangerino_id`; pula loja que já tem grupo com o mesmo nome.

### Sólides

- Importar da Sólides continua criando grupos **sem loja** (moldes). "Ligar pessoas pela Sólides" passa a criar (ou
  reaproveitar) um grupo por loja a partir do molde, com o mesmo `tangerino_id`, e põe cada pessoa no grupo da loja dela.
- "Criar na Sólides" de um grupo: se já existe outro grupo com os mesmos horários e opções ligado a uma escala da
  Sólides, liga a esse id em vez de criar outra (decisão 7). Comparar por `corpo_da_escala(modelo)` sem o nome.
- Grupo ligado à Sólides sempre espelha a escala de lá. Por isso, **mudar horários, folgas ou opções de um grupo ligado
  desliga ele** (`tangerino_id = None`), com aviso na tela antes de salvar ("vai precisar criar ou religar na Sólides");
  os outros grupos com o mesmo id não mudam. Mudar só nome ou pessoas não desliga.
- Reimportar da Sólides atualiza o molde (sem loja) **e** todos os grupos de loja ainda ligados àquele id (eles são, por
  definição, iguais à Sólides). `importar_da_solides` deixa de usar `.first()` por `tangerino_id`.
- "Trocar na Sólides" só aparece para grupo ligado.

### Telas

- `/ponto/escala/grupos/` (substitui `/ponto/escala/modelos/`; a URL antiga redireciona): filtro por loja (as que a
  pessoa pode ver), cartões por grupo:

  ```
  Loja Serra Sede ▾                                    [+ Novo grupo] [Copiar para lojas]
  ┌──────────────────────────────────────────────┐
  │ 6x1 – folga domingo                    42h ● │
  │ Seg  Ter  Qua  Qui  Sex  Sáb  Dom            │
  │ 9–18 9–18 9–18 9–18 9–18 9–13 folga          │
  │ 👤 Ana  👤 Bruno  👤 Carla  +2    [Pessoas]  │
  └──────────────────────────────────────────────┘
  ```
  Editar grupo = a tela de modelo atual (dias, turnos, intervalo, opções Sólides) + bloco "Pessoas" (buscar e adicionar,
  remover, selo "mudou de loja").
- `/ponto/escala/`: igual a hoje, mas a coluna de horas mostra "38h / 42h" com a meta do grupo; o aviso "abaixo das 44h"
  vira "abaixo da carga do grupo"; filtro de loja mostra só as lojas permitidas; quem só vê não tem campos.
- `/ponto/escala/acessos/` (SUPERADMIN): lista de quem tem acesso automático (gerentes, coordenadores, gestores globais,
  DP, só leitura, para conferir) e a lista de liberações manuais com o editor: pessoa, áreas × ver/editar, alcance
  (lojas escolhidas ou rede), observação. Inclui o campo "Carga padrão de quem não está em grupo" (`horas_padrao`).
- A tela "Gestores globais" (`/ponto/escala/gestores/`) **continua separada** (a ADMINISTRAÇÃO a usa hoje; a de
  acessos é só do SUPERADMIN). A tela de acessos mostra os gestores globais na lista de acesso automático, com link.

## Restrições do projeto

- Banco Postgres compartilhado com dados reais e outros servidores rodando o código commitado: toda coluna NOT NULL nova
  com `db_default`; migrar com `PGOPTIONS='-c lock_timeout=8000'` e sem teste rodando.
- Testes `teste_*.py` na raiz, em `transaction.atomic()` com rollback, cache LocMem antes do `django.setup()`; Sólides e
  avisos simulados. `teste_escala_horas.py` já falhava antes (procura "abaixo das 44h semanais").
- Integrações externas (Sólides, WhatsApp, push) são reais no dev: nunca disparar fora de teste simulado.
- Comentário de template de várias linhas com `{% comment %}`; tema escuro com regras `html.dark`.
- Responder e escrever tela em pt-BR.

## Decisões tomadas na revisão (conferir)

- Ninguém perde acesso: DP mantém edição de grupos e pessoas; gestores globais mantêm leitura dos pedidos ao DP;
  ADMINISTRAÇÃO mantém a tela de gestores globais.
- Importar e ligar pessoas pela Sólides exigem `grupos.editar` na rede toda.
- Editar horário de grupo ligado à Sólides desliga o grupo; reimportar atualiza o molde e os grupos ainda ligados.
- A meta da semana fica gravada quando a semana é salva.

## Fica com o construtor

- Nome e ordem das migrações; `on_delete` de `ModeloEscala.setor`.
- Se funde "Gestores globais" na tela de acessos ou mantém as duas.
- Detalhes do visual (cores da carga, ícones), desde que siga as telas do ponto e funcione no celular e no escuro.
- Quantas consultas a grade faz, desde que em lote.
