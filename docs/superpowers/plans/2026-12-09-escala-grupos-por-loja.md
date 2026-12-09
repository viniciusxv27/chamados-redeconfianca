# Escala: grupos por loja, carga variável e acessos — Plano

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Os modelos de escala viram grupos de cada loja com carga própria (40h, 42h…), a meta da semana passa a ser a do grupo, e o SUPERADMIN libera cada parte da escala por pessoa e alcance; gerente e coordenador entram sozinhos nas lojas deles.

**Architecture:** Evolui o que existe em `tangerino` (`ModeloEscala*`, `escala.py`, `modelos_escala.py`, views da escala). Uma função de regra única, `escala.lojas_permitidas(user, area, acao)`, decide tudo; as funções antigas (`pode_gerenciar`, `colaboradores_geridos`, `setores_alvo`, `setores_para_filtro`) passam a chamá-la sem mudar de assinatura, então web, app (`api_mobile/modulos/ponto_gestao.py`, `ponto_relogio.py`) e assistente (`assistente/ferramentas_ponto.py`) seguem funcionando.

**Tech Stack:** Django 5.2, Postgres compartilhado, templates Django + Tailwind (classes `tg-card` de `tangerino/base_tangerino.html`).

**Spec:** `docs/superpowers/specs/2026-12-09-escala-grupos-por-loja-design.md`

## Global Constraints

- Coluna NOT NULL nova sempre com `db_default`; migrar com `PGOPTIONS='-c lock_timeout=8000' venv/bin/python manage.py migrate tangerino` e **sem teste rodando**.
- Testes: `teste_*.py` na raiz, rodados com `venv/bin/python -u teste_x.py`; cache LocMem antes do `django.setup()`; tudo dentro de `transaction.atomic()` com `transaction.set_rollback(True)`; Sólides (`tangerino.client`) e avisos simulados com `mock`. Nunca `cache.clear()` no Redis real.
- Linha de base antes de começar: `teste_escala_feriado_replicar.py` 16 OK; `teste_escala_modelos.py` 53 OK; `teste_escala_sem_cadastro.py` 35 OK; `teste_escala_horas.py` 28 OK / 1 falha ("avisa que ficou abaixo de 44h" — já falhava). Nenhum pode piorar.
- Nada de `git stash`/`checkout`/`reset`; commit só dos arquivos da tarefa (nunca `-A`, nunca `.claude/launch.json`); mensagem termina com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Telas em pt-BR; comentário de template de várias linhas com `{% comment %}`; tema escuro com regras `html.dark`; funciona no celular.
- Ninguém perde acesso no dia da subida (gerentes, gestores globais, ADMINISTRAÇÃO, DP).
- Gravação na Sólides continua atrás de `modelos_escala.pode_gravar` (chave + DP). Nada chama a API real fora de mock.

## Review Focus

1. **Liberação "LOJAS" sem nenhuma loja marcada** → não vê nada (nunca vira "rede"). Teste na Tarefa 2.
2. **Pessoa com várias fontes de acesso** (gerente que também é coordenador e tem liberação manual) → soma das lojas de todas. Teste na Tarefa 2.
3. **POST forjado por quem só tem `semana.ver`** ou para colaborador fora das lojas dele → nada é gravado. Teste na Tarefa 4.
4. **Grupo inativo, ou pessoa sem grupo, ou pessoa sem cadastro (avulsa)** → meta = `EscalaConfig.horas_padrao`. Teste na Tarefa 3.
5. **Mudar só o nome ou as pessoas de um grupo ligado à Sólides** → continua ligado; mudar um horário desliga só ele. Teste na Tarefa 6.

---

### Task 1: Dados novos (migração)

**Files:**
- Modify: `tangerino/models.py` (`EscalaConfig`, `Escala`, `ModeloEscala`; novo `AcessoEscala` depois de `EnvioEscalaSolides`)
- Create: `tangerino/migrations/00xx_escala_grupos_acessos.py` (via `makemigrations tangerino -n escala_grupos_acessos`)

**Interfaces — Produces:**
- `EscalaConfig.horas_padrao = PositiveSmallIntegerField(default=44, db_default=44, verbose_name='Carga padrão (h/semana) de quem não está em grupo')`
- `Escala.meta_minutos = PositiveIntegerField(null=True, blank=True)` — meta gravada quando a semana é salva.
- `ModeloEscala.setor = ForeignKey('users.Sector', on_delete=SET_NULL, null=True, blank=True, related_name='grupos_escala', db_index=True)`; `Meta.verbose_name = 'Grupo de escala'`, plural `'Grupos de escala'`; `ordering = ['inativo', 'setor__name', 'nome']`.
- `AcessoEscala`: `user` OneToOne (`related_name='acesso_escala'`), `ativo` (default True, db_default True), `permissoes` JSON list de `"area.acao"`, `alcance` CharField choices `LOJAS`/`REDE` (default `LOJAS`, db_default `'LOJAS'`), `lojas` M2M `users.Sector` (`related_name='+'`), `observacao` CharField(200), `concedido_por` FK null, `criado_em`, `atualizado_em`. Constantes de classe: `AREAS = [('semana','Escala da semana'), ('grupos','Grupos de escala'), ('pedidos','Pedidos ao DP'), ('solides','Envio para a Sólides')]`, `ACOES = [('ver','Ver'), ('editar','Editar')]`, `LOJAS, REDE = 'LOJAS', 'REDE'`.

- [ ] **Step 1:** Adicionar os campos/modelo acima.
- [ ] **Step 2:** `venv/bin/python manage.py makemigrations tangerino -n escala_grupos_acessos` → cria 1 arquivo; `venv/bin/python manage.py makemigrations --check --dry-run` → "No changes detected".
- [ ] **Step 3:** Conferir que nenhum `teste_*.py` está rodando (`ps aux | grep teste_`), aplicar com `PGOPTIONS='-c lock_timeout=8000' venv/bin/python manage.py migrate tangerino` → "OK".
- [ ] **Step 4:** `venv/bin/python -u teste_escala_modelos.py` → 53 ok, 0 falha(s).
- [ ] **Step 5:** Commit (`tangerino/models.py` + migração): `add: escala - dados de grupos por loja, carga padrão e acessos`.

---

### Task 2: Regra única de acesso

**Files:**
- Modify: `tangerino/escala.py`
- Create: `teste_escala_acessos.py`

**Interfaces:**
- Consumes: `AcessoEscala`, `quadro_hc.models.Carteira` (`coordenador`, `lojas`), `modelos_escala.e_dp`, `e_gestor_global`, `e_gerente`, `setores_do_gerente` (já existem).
- Produces (em `tangerino/escala.py`):
  - `TODAS = 'TODAS'`
  - `lojas_do_coordenador(user) -> set[int]` — lojas das `Carteira` com `coordenador=user`.
  - `lojas_permitidas(user, area: str, acao: str = 'ver') -> set[int] | str` — `TODAS` ou ids de `Sector`. `editar` implica `ver`. Fontes somadas:
    - SUPERADMIN (`is_superuser` ou `hierarchy == 'SUPERADMIN'`) → `TODAS` em tudo.
    - `e_gestor_global` → `TODAS` em `semana.*`, `grupos.*`, `pedidos.ver`.
    - `modelos_escala.e_dp` → `TODAS` em `grupos.*`, `pedidos.*`, `solides.*`.
    - `e_gerente` → `setores_do_gerente(user)` em `semana.*`.
    - coordenador → `lojas_do_coordenador(user)` em `semana.*`.
    - `AcessoEscala` ativo com `f'{area}.{acao}'` (ou `f'{area}.editar'` quando acao='ver') → `TODAS` se `alcance == REDE`, senão os ids de `lojas` (vazio = nenhum).
    Memorizar por requisição em `user._escala_lojas_cache` (dict por `(area, acao)`).
  - `pode(user, area, acao='ver', setor_id=None) -> bool` — sem `setor_id`: tem alguma loja (ou TODAS); com `setor_id`: ela está no conjunto.
  - Reescrever sobre `lojas_permitidas(user, 'semana', ...)`, mantendo assinaturas: `pode_gerenciar(user)` (= `pode(user,'semana','editar')`), `colaboradores_geridos(user, setor_id=None, acao='editar')`, `setores_para_filtro(user, acao='ver')`, `setores_alvo(user, setor_id=None, acao='ver')`. `e_gestor_global` **não** muda (outros lugares usam). Novo `pode_ver_semana(user)` = `pode(user,'semana','ver')`.

- [ ] **Step 1: Teste que falha** — `teste_escala_acessos.py` (padrão de `teste_escala_modelos.py`: setores ZZ, usuários ZZ, rollback). Asserções:
  - SUPERADMIN: `lojas_permitidas(s,'grupos','editar') == TODAS`.
  - gerente (no grupo GERENTES, setor A): `lojas_permitidas(g,'semana','editar') == {A}`; `pode(g,'grupos')` é False.
  - coordenador (Carteira ZZ com lojas B, C): `lojas_permitidas(c,'semana','editar') == {B, C}`; `colaboradores_geridos(c)` traz o PADRÃO da loja B e não o da A.
  - gerente da A que também coordena B,C → `{A, B, C}` (Review Focus 2).
  - liberação manual `permissoes=['semana.ver'], alcance=LOJAS, lojas=[]` → `lojas_permitidas(x,'semana','ver') == set()` e `pode_ver_semana(x)` False (Review Focus 1); com `lojas=[A]` → `{A}` e `pode_gerenciar(x)` False.
  - liberação `['grupos.editar'], alcance=REDE` → `lojas_permitidas(x,'grupos','ver') == TODAS`.
  - liberação inativa (`ativo=False`) → nada.
  - DP (setor = `ConfiguracaoTangerino.ajustes_setor`) → `TODAS` em `grupos.editar` e `solides.editar`; gestor global → `TODAS` em `pedidos.ver` e não em `pedidos.editar`.
  - PADRÃO comum → `pode_ver_semana` False.
- [ ] **Step 2:** `venv/bin/python -u teste_escala_acessos.py` → falha (`lojas_permitidas` não existe).
- [ ] **Step 3:** Implementar as funções acima.
- [ ] **Step 4:** `teste_escala_acessos.py` → 0 falha(s); `teste_escala_sem_cadastro.py` 35 OK; `teste_escala_feriado_replicar.py` 16 OK; `teste_acesso_administracao.py` sem falha nova.
- [ ] **Step 5:** Commit: `add: escala - regra única de acesso (SUPERADMIN, gestor global, DP, gerente, coordenador, liberação)`.

---

### Task 3: Meta de horas pela carga do grupo

**Files:**
- Modify: `tangerino/modelos_escala.py`, `tangerino/views.py` (`_montar_grade`, `escala`, `escala_salvar`, `escala_replicar`), `templates/tangerino/escala.html` (linhas ~117-167 e ~338-341), `api_mobile/modulos/ponto_gestao.py` (~480-512), `api_mobile/modulos/ponto_relogio.py` (~242-278), `assistente/ferramentas_ponto.py` (~488-524), `teste_escala_horas.py` (só o texto que já falhava)
- Create: `teste_escala_grupos.py` (as Tarefas 3, 5 e 6 acrescentam blocos a ele)

**Interfaces — Produces (em `modelos_escala.py`):**
- `minutos_padrao() -> int` = `EscalaConfig.get().horas_padrao * 60`.
- `metas_por_pessoa(ids) -> dict[int, int]` — minutos da semana do grupo **ativo** de cada id (em lote, via `modelos_das_pessoas`); quem não tem grupo fica fora do dict.
- `meta_da_escala(escala, metas: dict) -> int` — `escala.meta_minutos` se gravada; senão `metas.get(colaborador_id, minutos_padrao())`.
- Linha da grade ganha `meta_minutos` e `meta_horas`; `abaixo = minutos < meta_minutos`. Contexto ganha `horas_padrao`.
- `escala_salvar` e `escala_replicar` gravam `Escala.meta_minutos` (meta atual da pessoa; avulsa = padrão) em toda semana salva.

- [ ] **Step 1: Teste que falha** — bloco "Meta" em `teste_escala_grupos.py`: grupo ZZ na loja A com seg–sex 08:00–12:00/13:00–17:00 e sáb 08:00–10:00 (= 42h); pessoa P nele, pessoa Q sem grupo, `horas_padrao=44`.
  - `metas_por_pessoa([P.id, Q.id]) == {P.id: 42*60}`.
  - grade do gerente da loja A (`c.get('/ponto/escala/')`, `r.context['grade']`): linha de P tem `meta_minutos == 2520`, linha de Q `2640`; HTML contém `"/ 42h"`.
  - grupo `inativo=True` → linha de P volta a `2640` (Review Focus 4); avulsa da loja A → `2640`.
  - salvar a semana de P (POST em `/ponto/escala/salvar/`) → `Escala.meta_minutos == 2520`; depois mudar o grupo para 40h → a semana já salva continua `2520` na grade.
  - `EscalaConfig.horas_padrao = 40` → linha de Q `2400`.
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar; no template, "abaixo de {{ horas_meta }}h" vira "abaixo da carga" no resumo e "abaixo das {{ linha.meta_horas|floatformat:0 }}h" na linha; coluna de horas mostra `38h / 42h`; visão do colaborador usa a meta dele. App e assistente: trocar `HORAS_SEMANAIS` por `metas_por_pessoa`/`minutos_padrao()` (campo `horas_meta` do JSON continua existindo, agora por pessoa onde houver lista). Em `teste_escala_horas.py`, atualizar só a asserção que procura o texto antigo para o texto novo.
- [ ] **Step 4:** `teste_escala_grupos.py` 0 falha; `teste_escala_horas.py` 29 OK / 0 falha; `teste_escala_modelos.py`, `teste_escala_feriado_replicar.py`, `teste_escala_sem_cadastro.py` como na linha de base; `ls teste_api_mobile_ponto*.py` e rodar os que existirem → sem falha nova.
- [ ] **Step 5:** Commit: `add: /ponto/escala/ - meta da semana pela carga do grupo (padrão configurável)`.

---

### Task 4: Ver × editar na escala da semana

**Files:**
- Modify: `tangerino/views.py` (`escala`, `escala_salvar`, `escala_replicar`, `escala_avulsa_*`), `templates/tangerino/escala.html`
- Test: `teste_escala_acessos.py` (bloco "Tela")

**Interfaces:**
- Consumes: `pode_ver_semana`, `pode_gerenciar`, `colaboradores_geridos(user, setor_id, acao)`, `setores_para_filtro(user, acao)`.
- Produces: contexto `pode_editar` (bool); a grade aparece para `pode_ver_semana`; inputs `disabled` e sem botões Salvar/Replicar/sem cadastro quando `not pode_editar`.

- [ ] **Step 1: Teste que falha:** liberação `semana.ver` na loja A → GET `/ponto/escala/` mostra a grade da loja A com `r.context['pode_editar'] is False` e sem `name="entrada_`; POST `/ponto/escala/salvar/` com horários para alguém da loja A → nenhuma `Escala` criada (Review Focus 3); gerente da loja A postando horário para PADRÃO da loja B → nada gravado para ele; filtro de setores do coordenador lista só B e C.
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar (salvar/replicar/avulsas exigem `pode_gerenciar`; leitura usa `acao='ver'`).
- [ ] **Step 4:** `teste_escala_acessos.py` 0 falha; `teste_escala_sem_cadastro.py` 35 OK.
- [ ] **Step 5:** Commit: `add: /ponto/escala/ - quem só vê enxerga a grade sem editar`.

---

### Task 5: Tela de grupos por loja

**Files:**
- Modify: `tangerino/views.py` (`_so_gestor_global` → `_exige(area, acao)`; `escala_modelos`, `escala_modelo_form`; nova `escala_grupos_copiar`), `tangerino/urls.py`, `tangerino/modelos_escala.py`, `templates/tangerino/escala_modelos.html`, `templates/tangerino/escala_modelo_form.html`, link na `templates/tangerino/escala.html`
- Test: `teste_escala_grupos.py` (bloco "Grupos"); `teste_escala_modelos.py` só se uma URL/texto antigo mudar

**Interfaces:**
- URLs novas: `ponto/escala/grupos/` (name `escala_grupos`), `ponto/escala/grupos/novo/` (`escala_grupo_novo`), `ponto/escala/grupos/<int:pk>/` (`escala_grupo_editar`), `ponto/escala/grupos/<int:pk>/copiar/` (`escala_grupo_copiar`, POST). As `escala_modelos*` antigas continuam resolvendo (lista e form redirecionam 301 para as novas; as de POST seguem funcionando).
- `modelos_escala.copiar_para_lojas(modelo, setor_ids: list[int], autor) -> tuple[list[ModeloEscala], list[str]]` — cria cópia (dias + opções, sem pessoas, sem `tangerino_id`) em cada loja; pula a loja que já tem grupo com o mesmo nome (devolve os nomes das lojas puladas).
- `modelos_escala.pessoas_elegiveis(modelo) -> QuerySet[User]` — PADRÃO, ativos, fora do GERENTES, `sector_id == modelo.setor_id`.
- `modelos_escala.mudou_de_loja(modelo) -> set[int]` — ids de pessoas do grupo cujo `sector_id != modelo.setor_id`.
- Lista: filtro `?loja=`; só grupos das lojas em `lojas_permitidas(user,'grupos','ver')`; grupos sem loja (moldes da Sólides) só para quem tem `TODAS`. Cartão: nome, carga em destaque, faixa seg–dom com horário/folga, até 5 nomes + "+N", selo "mudou de loja".
- Form: campo **Loja** obrigatório para grupo novo (opções = lojas com `grupos.editar`); pessoas = `pessoas_elegiveis` + quem já está no grupo; pôr alguém que está em outro grupo mostra "sai de <grupo>"; salvar exige `pode(user,'grupos','editar', setor_id)`.
- Botões "Importar da Sólides" e "Ligar pessoas pela Sólides" só com `lojas_permitidas(user,'grupos','editar') == TODAS`.

- [ ] **Step 1: Teste que falha:** liberação `grupos.editar` na loja A → cria grupo "ZZ 6x1" na A pela tela (POST com `setor`, dias e `pessoas=[P]`) → `ModeloEscala.setor_id == A` e P no grupo; tentar criar na loja B → 403/redirect sem gravar; PADRÃO da loja B não aparece nas pessoas; lista com `?loja=A` mostra o cartão com "42h"; copiar para [B, C] cria 2 grupos iguais sem pessoas, e copiar de novo para [B] pula B; P muda de setor para B → `mudou_de_loja` contém P e o cartão mostra "mudou de loja"; `/ponto/escala/modelos/` responde 301 para `/ponto/escala/grupos/`; usuário com `grupos.editar` só na loja A não vê "Importar da Sólides".
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar telas e funções. Visual: `tg-card`, carga como selo grande, faixa da semana em 7 colunas que vira lista no celular, `html.dark`.
- [ ] **Step 4:** `teste_escala_grupos.py` 0 falha; `teste_escala_modelos.py` 53 ok (ajustar só URLs/textos renomeados, nunca regra).
- [ ] **Step 5:** Commit: `add: /ponto/escala/grupos/ - grupos de escala por loja, pessoas e copiar para lojas`.

---

### Task 6: Sólides com grupos por loja

**Files:**
- Modify: `tangerino/modelos_escala.py` (`importar_da_solides`, `pessoas_pela_solides`, `criar_na_solides`; novos abaixo), `tangerino/views.py` (`escala_modelo_form` ao salvar), `templates/tangerino/escala_modelo_form.html` (aviso e "Trocar na Sólides" só se ligado)
- Test: `teste_escala_grupos.py` (bloco "Sólides"), Sólides em `mock`

**Interfaces — Produces:**
- `assinatura(modelo) -> tuple` — `corpo_da_escala(modelo)` sem o nome, em forma comparável (horários de cada dia + opções).
- `salvar_grupo` (no form): guarda `assinatura` antes; se mudou e `tangerino_id` existia → `tangerino_id = None` e mensagem "Os horários mudaram: este grupo deixou de estar ligado à escala da Sólides. Crie ou religue." Mudar só nome/pessoas não desliga.
- `importar_da_solides(escala, autor)` — atualiza o molde (`setor=None`, `tangerino_id=id`; cria se não houver) **e** reescreve os dias/opções de todo grupo de loja com o mesmo `tangerino_id`. Sem `.first()` solto.
- `pessoas_pela_solides(autor, so_sem_modelo=True)` — para cada pessoa com escala importada: grupo da loja dela (`setor=user.sector`) com aquele `tangerino_id`; se não existir, cria copiando o molde (nome do molde). Pessoa sem `sector` é pulada.
- `criar_na_solides(modelo, autor)` — antes de criar, se outro grupo ligado tem a mesma `assinatura`, só liga a esse id (registra `EnvioEscalaSolides` com `ok=True` e `resposta='reaproveitada'`) e devolve `(True, 'Ligado à escala "<nome>" da Sólides (#id), que já tem estes horários.')`.

- [ ] **Step 1: Teste que falha:**
  - Grupo A ligado ao id 990001 → mudar só o nome → continua 990001; mudar a saída de segunda → `tangerino_id is None`, e o grupo B com 990001 continua ligado (Review Focus 5).
  - Reimportar 990001 com horários novos → molde e grupo B atualizados; grupo A (desligado) não muda.
  - `pessoas_pela_solides` com funcionários simulados de lojas A e C → cria grupo na C a partir do molde e liga cada pessoa ao grupo da sua loja.
  - `criar_na_solides` num grupo com a mesma assinatura de B → `client.criar_escala` **não** é chamado e o grupo fica com 990001.
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** `teste_escala_grupos.py` 0 falha; `teste_escala_modelos.py` 53 ok.
- [ ] **Step 5:** Commit: `add: /ponto/escala/grupos/ - Sólides com grupos por loja (molde, reaproveitar escala, desligar ao mudar horário)`.

---

### Task 7: Tela de acessos do SUPERADMIN

**Files:**
- Modify: `tangerino/views.py` (nova `escala_acessos`; `escala_pedidos` passa a usar `pode(user,'pedidos','ver'/'editar')`), `tangerino/urls.py` (`ponto/escala/acessos/`, name `escala_acessos`), link no cabeçalho de `templates/tangerino/escala.html` só para SUPERADMIN
- Create: `templates/tangerino/escala_acessos.html`
- Test: `teste_escala_acessos.py` (bloco "Tela de acessos")

**Interfaces:**
- GET: lista "Acesso automático" (só leitura): gerentes e suas lojas, coordenadores e carteiras, gestores globais (link para `/ponto/escala/gestores/`, que continua como está), DP; e "Liberações" (`AcessoEscala`). Campo "Carga padrão de quem não está em grupo" (`horas_padrao`, 1–60).
- POST `acao=salvar`: `user`, `permissoes` (checkboxes `area.acao` válidos de `AcessoEscala.AREAS × ACOES`), `alcance`, `lojas`, `observacao` → `update_or_create` por user; `acao=remover`: apaga a liberação; `acao=padrao`: grava `horas_padrao`.
- Só SUPERADMIN (outros: 404).

- [ ] **Step 1: Teste que falha:** gerente e gestor global recebem 404 em `/ponto/escala/acessos/`; SUPERADMIN libera `semana.ver` + `grupos.editar` na loja A para X → `AcessoEscala` gravado e `pode(X,'grupos','editar',A)`; permissão inválida (`'foo.bar'`) é descartada; remover → `pode_ver_semana(X)` False; `padrao=40` → `EscalaConfig.horas_padrao == 40`; gestor global continua abrindo `/ponto/escala/pedidos/` (200) e não consegue marcar pedido como feito.
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar (visual `tg-card`, matriz áreas × ver/editar, escolha de lojas com busca; `html.dark`).
- [ ] **Step 4:** `teste_escala_acessos.py` 0 falha.
- [ ] **Step 5:** Commit: `add: /ponto/escala/acessos/ - SUPERADMIN libera cada parte da escala por pessoa e alcance`.

---

### Task 8: Conferência final, tela e push

- [ ] **Step 1:** Rodar em sequência: `teste_escala_acessos.py`, `teste_escala_grupos.py`, `teste_escala_modelos.py`, `teste_escala_horas.py`, `teste_escala_feriado_replicar.py`, `teste_escala_sem_cadastro.py`, `teste_acesso_administracao.py` e os `teste_api_mobile_ponto*.py` → só a falha antiga conhecida de cada um (nenhuma nova).
- [ ] **Step 2:** `venv/bin/python manage.py check` → "no issues"; `makemigrations --check --dry-run` → "No changes detected".
- [ ] **Step 3:** Ver no navegador (harness do scratchpad, entrada temporária no `.claude/launch.json`, removida no fim): `/ponto/escala/grupos/`, form do grupo, `/ponto/escala/` com "38h / 42h", `/ponto/escala/acessos/`, no claro, escuro e celular (375px). Print para o usuário.
- [ ] **Step 4:** `git diff --stat .claude/launch.json` igual ao de antes; `git push origin main`.
- [ ] **Step 5:** Nota de memória `escala-grupos-por-loja.md` (regra única `lojas_permitidas`, meta gravada por semana, grupo ligado à Sólides desliga ao mudar horário) + linha curta no `MEMORY.md`.
