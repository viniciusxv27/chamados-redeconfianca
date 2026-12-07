/**
 * Pessoa no Quadro de HC: função no quadro (e de onde veio), situação, admissão,
 * experiência, férias/afastado, marcas, movimentações agendadas e histórico.
 * Quem gerencia o quadro abre o ajuste manual, movimenta, escreve a observação e escolhe a meta
 * do consultor (100/80/60%, Proporcional por dias úteis ou Sem meta) daqui — as mesmas ações da linha da pessoa na web.
 */
import { useQueryClient } from '@tanstack/react-query';
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, Linking, ScrollView, View } from 'react-native';

import { LinhaValor } from '@/components/modulos/comum';
import { Folha } from '@/components/modulos/quadro_hc/formulario';
import { abrirAjuste, abrirMovimentacoes, abrirMovimentar } from '@/components/modulos/quadro_hc/navegar';
import { SelosPessoa, corDoGrupo, dataCurta } from '@/components/modulos/quadro_hc/pecas';
import { Avatar, BarraDetalhe, Botao, Campo, Cartao, Chip, EsqueletoLista, EstadoErro, Icone, Pressionavel, Tela, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { usePessoaHC, useSalvarMeta, useSalvarObservacao } from '@/hooks/modulos/quadro_hc';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { AjustePessoa, EscolhaMeta, PessoaDetalhe } from '@/services/modulos/quadro_hc';

const ORIGEM = { cargo: 'Pelo cargo do cadastro', grupo: 'Pelo grupo GERENTES (lotado na loja)', manual: 'Por ajuste manual' } as const;
const SITUACAO_AJUSTE = { AUTO: 'Pelo cadastro', INCLUIR: 'Contar no quadro', EXCLUIR: 'Não contar no quadro' } as const;

export default function PessoaHC() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data, isPending, isError, error, refetch } = usePessoaHC(Number(id));

  return (
    <Tela>
      <BarraDetalhe titulo="Quadro de HC" />
      {isPending ? (
        <View className="px-5 pt-2">
          <EsqueletoLista quantos={4} />
        </View>
      ) : isError || !data ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
      ) : (
        <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 16, paddingBottom: 40 }}>
          {data.fora ? <Fora pessoa={data} /> : <Dentro pessoa={data} />}
          {data.pode_gerenciar ? (
            <View className="gap-2">
              {!data.fora ? <Botao titulo="Movimentar (loja, cargo, desligar)" icone="swap-horizontal" onPress={() => abrirMovimentar(data.id)} /> : null}
              <Botao titulo="Ajuste manual no quadro" variante="secundario" icone="options-outline" onPress={() => abrirAjuste(data.id)} />
            </View>
          ) : null}
        </ScrollView>
      )}
    </Tela>
  );
}

function Cabeca({ nome, linha, cor }: { nome: string; linha: string; cor?: string }) {
  return (
    <View className="flex-row items-center gap-4">
      <Avatar nome={nome} tamanho={60} borda={cor} />
      <View className="flex-1 gap-1">
        <Texto variante="titulo2">{nome}</Texto>
        <Texto variante="legenda" tom="suave">
          {linha}
        </Texto>
      </View>
    </View>
  );
}

function CartaoAjuste({ ajuste }: { ajuste: NonNullable<AjustePessoa> }) {
  return (
    <Cartao style={{ padding: 16, gap: 4, borderLeftWidth: 4, borderLeftColor: '#6B7280' }}>
      <Texto variante="corpoForte">Ajuste manual</Texto>
      {ajuste.funcao ? <LinhaValor rotulo="Função no quadro" valor={ajuste.funcao} /> : null}
      {ajuste.setor_nome ? <LinhaValor rotulo="Conta na loja" valor={ajuste.setor_nome} /> : null}
      <LinhaValor rotulo="Situação" valor={SITUACAO_AJUSTE[ajuste.situacao] ?? ajuste.situacao} />
      {ajuste.afastamento ? <LinhaValor rotulo="Afastado" valor={ajuste.afastamento_nome || ajuste.afastamento} /> : null}
      {ajuste.motivo ? (
        <Texto variante="legenda" tom="suave" className="pt-1">
          Motivo: {ajuste.motivo}
        </Texto>
      ) : null}
    </Cartao>
  );
}

function Fora({ pessoa }: { pessoa: Extract<PessoaDetalhe, { fora: true }> }) {
  return (
    <>
      <Cabeca nome={pessoa.nome} linha={[pessoa.cargo || 'Sem cargo', pessoa.loja_cadastro].join(' · ')} />
      <Cartao style={{ padding: 14, flexDirection: 'row', gap: 10, alignItems: 'center', borderLeftWidth: 4, borderLeftColor: estado.alerta }}>
        <Icone nome="remove-circle-outline" tamanho={20} cor={estado.alerta} />
        <Texto variante="legenda" className="flex-1">
          Fora do quadro por ajuste manual: não entra na conta da loja.
        </Texto>
      </Cartao>
      {pessoa.ajuste ? <CartaoAjuste ajuste={pessoa.ajuste} /> : null}
    </>
  );
}

function corAlerta(alerta: string) {
  return alerta === 'proxima' ? estado.alerta : undefined;
}

function Dentro({ pessoa: p }: { pessoa: Extract<PessoaDetalhe, { fora: false }> }) {
  const cores = useCores();
  const local = p.loja ? [p.loja.nome, p.carteira].filter(Boolean).join(' · ') : 'Sem loja no cadastro';
  return (
    <>
      <Cabeca nome={p.nome} linha={[p.cargo || 'Sem cargo', local].join(' · ')} cor={corDoGrupo(p.grupo)} />
      <SelosPessoa pessoa={p} />

      <Cartao style={{ padding: 16, gap: 2 }}>
        <LinhaValor rotulo="Função no quadro" valor={p.grupo} destaque cor={corDoGrupo(p.grupo)} />
        <LinhaValor rotulo="De onde veio" valor={ORIGEM[p.origem_funcao]} />
        {p.origem_funcao !== 'cargo' ? <LinhaValor rotulo="Pelo cargo seria" valor={p.cargo_grupo} /> : null}
        {p.e_consultor && !p.pode_gerenciar ? <LinhaValor rotulo="Meta do consultor" valor={p.meta_rotulo || `Meta de ${p.meta_pct ?? 100}%`} /> : null}
      </Cartao>

      {p.e_consultor && p.pode_gerenciar ? (
        <MetaConsultor
          pessoa={p.id}
          atual={p.meta_escolha ?? (String(p.meta_pct ?? 100) as EscolhaMeta)}
          pct={p.meta_pct}
          du={p.meta_du ?? null}
          duMes={p.meta_du_mes ?? p.du_do_mes ?? null}
        />
      ) : null}

      {p.ajuste ? <CartaoAjuste ajuste={p.ajuste} /> : null}

      <Cartao style={{ padding: 16, gap: 2 }}>
        <LinhaValor rotulo="Situação" valor={p.status || 'Ativo'} />
        {p.ferias_inicio || p.ferias_fim ? <LinhaValor rotulo="Férias" valor={`${dataCurta(p.ferias_inicio) ?? '?'} a ${dataCurta(p.ferias_fim) ?? '?'}`} /> : null}
        {p.retorno ? <LinhaValor rotulo="Volta do afastamento" valor={dataCurta(p.retorno) ?? ''} /> : null}
        <LinhaValor rotulo="Contratação" valor={dataCurta(p.contratacao) ?? '—'} />
        <LinhaValor rotulo="Experiência 1ª (45 dias)" valor={dataCurta(p.exp1) ?? '—'} cor={corAlerta(p.exp1_alerta)} destaque={p.exp1_alerta === 'proxima'} />
        <LinhaValor rotulo="Experiência 2ª (90 dias)" valor={dataCurta(p.exp2) ?? '—'} cor={corAlerta(p.exp2_alerta)} destaque={p.exp2_alerta === 'proxima'} />
        {p.sai_em ? <LinhaValor rotulo="Saída marcada" valor={dataCurta(p.sai_em) ?? ''} cor={estado.perigo} destaque /> : null}
        {p.demissao_antiga ? <LinhaValor rotulo="Demissão no cadastro" valor={dataCurta(p.demissao_antiga) ?? ''} cor={estado.perigo} destaque /> : null}
      </Cartao>

      <Cartao style={{ padding: 16, gap: 2 }}>
        <LinhaValor rotulo="Login" valor={p.login || '—'} />
        <LinhaValor rotulo="Cidade onde reside" valor={p.cidade || '—'} />
        <LinhaValor rotulo="Nascimento" valor={dataCurta(p.nascimento) ?? '—'} />
        {p.telefone ? (
          <Pressionavel onPress={() => void Linking.openURL(`tel:${p.telefone.replace(/[^\d+]/g, '')}`)} accessibilityRole="link" accessibilityLabel={`Ligar para ${p.telefone}`}>
            <View className="flex-row items-center justify-between gap-3 py-2">
              <Texto variante="legenda" tom="suave">
                Telefone
              </Texto>
              <View className="flex-row items-center gap-1.5">
                <Icone nome="call-outline" tamanho={15} cor={cores.texto2} />
                <Texto variante="legenda" tom="marca">
                  {p.telefone}
                </Texto>
              </View>
            </View>
          </Pressionavel>
        ) : (
          <LinhaValor rotulo="Telefone" valor="—" />
        )}
      </Cartao>

      {p.observacao || p.pode_gerenciar ? <Observacao pessoa={p.id} texto={p.observacao} podeEditar={p.pode_gerenciar} /> : null}

      {p.agendadas.length ? (
        <Cartao onPress={abrirMovimentacoes} acessibilidade="Ver as movimentações agendadas" style={{ padding: 16, gap: 8 }}>
          <Texto variante="corpoForte">Movimentações agendadas</Texto>
          {p.agendadas.map((a) => (
            <View key={a.id} className="flex-row gap-2">
              <Icone nome="calendar-outline" tamanho={16} cor={estado.alerta} />
              <Texto variante="legenda" className="flex-1">
                {dataCurta(a.data)}: {a.resumo}
              </Texto>
            </View>
          ))}
        </Cartao>
      ) : null}

      {p.historico.length ? (
        <Cartao style={{ padding: 16, gap: 10 }}>
          <Texto variante="corpoForte">Histórico</Texto>
          {p.historico.map((h, i) => (
            <View key={i} className="flex-row gap-2.5">
              <View style={{ width: 8, height: 8, borderRadius: 4, marginTop: 5, backgroundColor: h.origem === 'quadro' ? estado.sucesso : cores.texto3 }} />
              <View className="flex-1 gap-0.5">
                <Texto variante="legenda">{h.frase}</Texto>
                <Texto variante="legenda" tom="fraco">
                  {h.quando}
                </Texto>
              </View>
            </View>
          ))}
        </Cartao>
      ) : null}
    </>
  );
}

const METAS: { valor: EscolhaMeta; rotulo: string }[] = [
  { valor: '100', rotulo: 'Meta de 100%' },
  { valor: '80', rotulo: 'Meta de 80%' },
  { valor: '60', rotulo: 'Meta de 60%' },
  { valor: 'PROPORCIONAL', rotulo: 'Proporcional' },
  { valor: 'SEM_META', rotulo: 'Sem meta' },
];

/**
 * O select "Meta" do consultor (templates/quadro_hc/_meta_pct.html, quadro_hc/views.py:190): 100/80/60% da meta
 * cheia, Proporcional (meta cheia ÷ dias úteis do mês × dias úteis que vai trabalhar) ou Sem meta (fica fora da
 * divisão da loja). Usada ao dividir a meta da loja no Gerenciamento de metas.
 */
function MetaConsultor({ pessoa, atual, pct, du, duMes }: { pessoa: number; atual: EscolhaMeta; pct: number | null; du: number | null; duMes: number | null }) {
  const salvar = useSalvarMeta();
  const cliente = useQueryClient();
  const [valor, setValor] = useState<EscolhaMeta>(atual);
  const [dias, setDias] = useState(du ? String(du) : '');
  const [diasMes, setDiasMes] = useState(duMes ? String(duMes) : '');
  const [fator, setFator] = useState<number | null>(atual === 'PROPORCIONAL' ? pct : null);

  function gravar(escolha: EscolhaMeta, anterior: EscolhaMeta) {
    salvar.mutate(
      escolha === 'PROPORCIONAL'
        ? { colaborador: pessoa, escolha, dias_uteis: Number(dias) || undefined, dias_uteis_mes: Number(diasMes) || undefined }
        : { colaborador: pessoa, escolha },
      {
        onSuccess: (r) => {
          setFator(escolha === 'PROPORCIONAL' ? r.fator : null);
          // 03/12/2026: a divisão da meta foi refeita pela regra nova — avisa onde (como a mensagem da web) e
          // recarrega o Gerenciamento de metas e as Metas do Power BI abertas no app.
          if (r.metas_mes) {
            void cliente.invalidateQueries({ queryKey: ['m', 'gestao_metas'] });
            void cliente.invalidateQueries({ queryKey: ['m', 'power_bi_metas'] });
            if (r.msg) Alert.alert('Meta dividida de novo', r.msg);
          }
        },
        onError: (e) => {
          setValor(anterior);
          Alert.alert('Quadro de HC', mensagemDoErro(e));
        },
      },
    );
  }

  return (
    <Cartao style={{ padding: 16, gap: 10 }}>
      <Texto variante="corpoForte">Meta do consultor</Texto>
      <View className="flex-row flex-wrap gap-2">
        {METAS.map((m) => (
          <Chip
            key={m.valor}
            rotulo={m.rotulo}
            ativo={valor === m.valor}
            onPress={() => {
              if (m.valor === valor) return;
              const anterior = valor;
              setValor(m.valor);
              // Proporcional só grava com os dias úteis (botão OK), como o "de __ de __ DU" da web.
              if (m.valor !== 'PROPORCIONAL') gravar(m.valor, anterior);
            }}
          />
        ))}
      </View>
      {valor === 'PROPORCIONAL' ? (
        <View className="gap-2">
          <View className="flex-row gap-2">
            <View className="flex-1">
              <Campo rotulo="Proporcional de (DU)" placeholder="Dias úteis" keyboardType="number-pad" value={dias} onChangeText={(t) => setDias(t.replace(/\D/g, ''))} maxLength={2} />
            </View>
            <View className="flex-1">
              <Campo
                rotulo="de (DU do mês)"
                placeholder="Dias úteis do mês"
                keyboardType="number-pad"
                value={diasMes}
                onChangeText={(t) => setDiasMes(t.replace(/\D/g, ''))}
                maxLength={2}
                ajuda="Segunda a sábado, sem feriado nacional: mude se a loja tiver feriado local."
              />
            </View>
          </View>
          <Botao titulo="OK" tamanho="sm" icone="checkmark" desativado={!dias} carregando={salvar.isPending} onPress={() => gravar('PROPORCIONAL', 'PROPORCIONAL')} />
        </View>
      ) : null}
      <Texto variante="legenda" tom="fraco">
        {salvar.isPending
          ? 'Salvando…'
          : valor === 'PROPORCIONAL' && fator != null
            ? `= ${fator}% da meta. Usada ao dividir a meta da loja no Gerenciamento de metas.`
            : 'Usada ao dividir a meta da loja no Gerenciamento de metas.'}
      </Texto>
    </Cartao>
  );
}

/** Observação da pessoa no quadro (quadro_hc/views.py:124); vazia apaga. */
function Observacao({ pessoa, texto, podeEditar }: { pessoa: number; texto: string; podeEditar: boolean }) {
  const [aberta, setAberta] = useState(false);
  const [rascunho, setRascunho] = useState(texto);
  const salvar = useSalvarObservacao();
  return (
    <>
    <Cartao
      onPress={
        podeEditar
          ? () => {
              setRascunho(texto);
              setAberta(true);
            }
          : undefined
      }
      acessibilidade="Observação"
      style={{ padding: 16, gap: 6 }}>
      <View className="flex-row items-center justify-between">
        <Texto variante="corpoForte">Observação</Texto>
        {podeEditar ? (
          <Texto variante="legenda" tom="marca">
            {texto ? 'Editar' : 'Escrever'}
          </Texto>
        ) : null}
      </View>
      <Texto variante="legenda" tom="suave">
        {texto || 'Sem observação.'}
      </Texto>
    </Cartao>
      <Folha aberta={aberta} titulo="Observação no quadro" aoFechar={() => setAberta(false)}>
        <View style={{ padding: 20, gap: 14 }}>
          <Campo placeholder="Ex.: volta de licença em março" value={rascunho} onChangeText={setRascunho} maxLength={500} multiline />
          {salvar.isError ? (
            <Texto variante="legenda" tom="perigo">
              {mensagemDoErro(salvar.error)}
            </Texto>
          ) : null}
          <Botao titulo="Salvar" icone="checkmark" carregando={salvar.isPending} onPress={() => salvar.mutate({ colaborador: pessoa, texto: rascunho.trim() }, { onSuccess: () => setAberta(false) })} />
        </View>
      </Folha>
    </>
  );
}
