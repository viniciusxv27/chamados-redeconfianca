/**
 * Nova movimentação do Quadro de HC — a gaveta "Movimentar" da web: escolhe a pessoa (ou só um lembrete),
 * a data e o que muda (loja, cargo, nome, desligamento); simula (antes × depois, efeito nas lojas e avisos)
 * e confirma. Data de hoje ou passada aplica no cadastro; data futura agenda (lembrete 2 dias antes).
 * Mudança de loja vira pedido de transferência no Acess. Regra: servicos.ler_movimentacao/simular/
 * registrar_movimentacao (quadro_hc/servicos.py:444-651).
 */
import * as Haptics from 'expo-haptics';
import { router, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { CampoData, dataDoIso, Interruptor, isoDaData } from '@/components/modulos/quadro_hc/formulario';
import { BarraDetalhe, Botao, Campo, Cartao, EsqueletoLista, EstadoErro, Icone, Segmentado, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useMovimentar, useOpcoesMovimentacao, useSimular } from '@/hooks/modulos/quadro_hc';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { NovaMovimentacao, OpcoesMovimentacao, Simulacao } from '@/services/modulos/quadro_hc';

export default function Movimentar() {
  const { colaborador } = useLocalSearchParams<{ colaborador?: string }>();
  const opcoes = useOpcoesMovimentacao();
  return (
    <Tela>
      <BarraDetalhe titulo="Movimentar" />
      {opcoes.isPending ? (
        <View className="px-5 pt-2">
          <EsqueletoLista quantos={5} />
        </View>
      ) : opcoes.isError || !opcoes.data ? (
        <EstadoErro mensagem={mensagemDoErro(opcoes.error)} aoTentar={() => void opcoes.refetch()} />
      ) : (
        <Formulario opcoes={opcoes.data} inicial={Number(colaborador) || 0} />
      )}
    </Tela>
  );
}

function Formulario({ opcoes, inicial }: { opcoes: OpcoesMovimentacao; inicial: number }) {
  const [tipo, setTipo] = useState<'pessoa' | 'lembrete'>('pessoa');
  const [pessoa, setPessoa] = useState(inicial);
  const [data, setData] = useState(dataDoIso(opcoes.hoje));
  const [setor, setSetor] = useState(0);
  const [cargoLista, setCargoLista] = useState(0);
  const [cargoNovo, setCargoNovo] = useState('');
  const [nome, setNome] = useState('');
  const [desligar, setDesligar] = useState(false);
  const [lembrete, setLembrete] = useState('');
  const [observacao, setObservacao] = useState('');
  const [simulacao, setSimulacao] = useState<Simulacao | null>(null);
  const simular = useSimular();
  const movimentar = useMovimentar();

  const pessoas = useMemo(() => opcoes.pessoas.map((p) => ({ id: p.id, nome: p.nome, detalhe: [p.cargo || 'Sem cargo', p.loja || 'sem loja'].join(' · ') })), [opcoes.pessoas]);
  const setores = useMemo(() => [{ id: 0, nome: 'Não muda' }, ...opcoes.setores], [opcoes.setores]);
  const cargos = useMemo(() => [{ id: 0, nome: 'Não muda' }, ...opcoes.cargos.map((c, i) => ({ id: i + 1, nome: c }))], [opcoes.cargos]);
  const escolhida = opcoes.pessoas.find((p) => p.id === pessoa);
  const iso = isoDaData(data);
  const futura = iso > opcoes.hoje;

  // Mudou qualquer coisa: a simulação anterior não vale mais.
  function mudar<T>(fn: (v: T) => void) {
    return (v: T) => {
      fn(v);
      setSimulacao(null);
    };
  }

  function corpo(): NovaMovimentacao {
    const cargo = cargoNovo.trim() || (cargoLista ? (opcoes.cargos[cargoLista - 1] ?? '') : '');
    if (tipo === 'lembrete') return { data: iso, lembrete: lembrete.trim(), observacao: observacao.trim() };
    return {
      colaborador: pessoa || null,
      data: iso,
      novo_setor: desligar ? null : setor || null,
      novo_cargo: desligar ? '' : cargo,
      novo_nome: nome.trim(),
      desligar,
      lembrete: lembrete.trim(),
      observacao: observacao.trim(),
    };
  }

  function fazerSimulacao() {
    if (!iso) {
      Alert.alert('Movimentar', 'Confira a data (DD/MM/AAAA).');
      return;
    }
    simular.mutate(corpo(), { onSuccess: setSimulacao });
  }

  function confirmar() {
    movimentar.mutate(corpo(), {
      onSuccess: (r) => {
        if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
        Alert.alert('Quadro de HC', r.msg ?? 'Movimentação registrada.');
        router.back();
      },
    });
  }

  return (
    <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 16, paddingBottom: 60 }} keyboardShouldPersistTaps="handled">
        <Segmentado
          opcoes={[
            { valor: 'pessoa', rotulo: 'Colaborador' },
            { valor: 'lembrete', rotulo: 'Só lembrete' },
          ]}
          valor={tipo}
          aoMudar={mudar(setTipo)}
        />
        {tipo === 'pessoa' ? <Seletor rotulo="Colaborador" placeholder="Escolha a pessoa" itens={pessoas} valor={pessoa || null} aoEscolher={mudar(setPessoa)} /> : null}
        <CampoData rotulo="Data da movimentação" valor={data} aoMudar={mudar(setData)} hoje={opcoes.hoje} erro={data.length === 10 && !iso ? 'Data inválida' : null} />
        <Texto variante="legenda" tom="suave">
          {iso && futura
            ? `Data futura: fica agendada e o portal lembra ${opcoes.lembrete_dias_antes} dias antes e no dia.`
            : 'Hoje ou data passada: grava direto no cadastro (com o histórico de alterações).'}
        </Texto>

        {tipo === 'pessoa' ? (
          <>
            {escolhida ? (
              <Cartao style={{ padding: 12 }}>
                <Texto variante="legenda" tom="suave">
                  Hoje: {escolhida.cargo || 'sem cargo'} · {escolhida.loja || 'sem loja'}
                </Texto>
              </Cartao>
            ) : null}
            <Interruptor rotulo="Desligar" ajuda="Inativa o cadastro na data. Não combina com mudança de loja ou cargo." valor={desligar} aoMudar={mudar(setDesligar)} />
            {!desligar ? (
              <>
                <Seletor rotulo="Nova loja" placeholder="Não muda" itens={setores} valor={setor} aoEscolher={mudar(setSetor)} />
                <Seletor rotulo="Novo cargo" placeholder="Não muda" itens={cargos} valor={cargoLista} aoEscolher={mudar(setCargoLista)} />
                <Campo rotulo="Ou um cargo que ainda não existe" placeholder="Ex.: CONSULTOR DE VENDAS PL" value={cargoNovo} onChangeText={mudar(setCargoNovo)} autoCapitalize="characters" maxLength={100} />
              </>
            ) : null}
            <Campo rotulo="Corrigir o nome (opcional)" placeholder="Nome completo" value={nome} onChangeText={mudar(setNome)} maxLength={150} />
          </>
        ) : null}
        <Campo rotulo={tipo === 'lembrete' ? 'Lembrete' : 'Lembrete (opcional)'} placeholder="Ex.: conversar sobre a volta das férias" value={lembrete} onChangeText={mudar(setLembrete)} maxLength={200} />
        <Campo rotulo="Observação" placeholder="Opcional" value={observacao} onChangeText={mudar(setObservacao)} maxLength={500} multiline />

        {simular.isError ? (
          <Texto variante="legenda" tom="perigo">
            {mensagemDoErro(simular.error)}
          </Texto>
        ) : null}
        {simulacao ? <ResultadoSimulacao s={simulacao} /> : null}
        {movimentar.isError ? (
          <Texto variante="legenda" tom="perigo">
            {mensagemDoErro(movimentar.error)}
          </Texto>
        ) : null}
        {simulacao ? (
          <Botao titulo={simulacao.agendar ? 'Confirmar e agendar' : 'Confirmar e aplicar agora'} icone="checkmark" carregando={movimentar.isPending} onPress={confirmar} />
        ) : (
          <Botao titulo="Simular" icone="eye-outline" carregando={simular.isPending} onPress={fazerSimulacao} />
        )}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

function ResultadoSimulacao({ s }: { s: Simulacao }) {
  const cores = useCores();
  return (
    <Cartao style={{ padding: 16, gap: 12, borderLeftWidth: 4, borderLeftColor: s.agendar ? estado.alerta : estado.sucesso }}>
      <Texto variante="corpoForte">{s.resumo}</Texto>
      <Texto variante="legenda" tom="suave">
        {s.quando}
      </Texto>
      {s.mudancas.length ? (
        <View className="gap-1.5">
          {s.mudancas.map((m) => (
            <View key={m.campo} className="flex-row flex-wrap items-center gap-1.5">
              <Texto variante="legenda" tom="suave">
                {m.campo}:
              </Texto>
              <Texto variante="legenda" style={{ textDecorationLine: 'line-through', color: cores.texto3 }}>
                {m.antes}
              </Texto>
              <Icone nome="arrow-forward" tamanho={12} cor={cores.texto3} />
              <Texto variante="legenda" style={{ fontWeight: '700' }}>
                {m.depois}
              </Texto>
            </View>
          ))}
        </View>
      ) : null}
      {s.impacto.map((i) => (
        <View key={i.loja} className="gap-1">
          <Texto variante="legenda" style={{ fontWeight: '700' }}>
            {i.loja}: {i.total_antes} → {i.total_depois}
          </Texto>
          {i.linhas.map((l) => (
            <Texto key={l.grupo} variante="legenda" tom={l.antes === l.depois ? 'fraco' : 'padrao'}>
              {l.grupo}: {l.antes} → {l.depois}
            </Texto>
          ))}
        </View>
      ))}
      {s.avisos.map((a) => (
        <View key={a} className="flex-row gap-2">
          <Icone nome="warning-outline" tamanho={15} cor={estado.alerta} />
          <Texto variante="legenda" className="flex-1">
            {a}
          </Texto>
        </View>
      ))}
    </Cartao>
  );
}
