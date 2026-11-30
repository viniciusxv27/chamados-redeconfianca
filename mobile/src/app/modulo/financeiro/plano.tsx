import { useMemo, useState } from 'react';
import { Pressable, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { avisarResultado, Folha } from '@/components/modulos/financeiro/pecas';
import { Botao, Campo, Cartao, Chip, Segmentado, Selo, Texto } from '@/components/ui';
import { useAcaoFinanceiro, usePlano } from '@/hooks/modulos/financeiro';
import { useCores } from '@/providers/tema';
import { type ContaPlano, financeiro } from '@/services/modulos/financeiro';

/** Plano de contas (/financeiro/plano/): as contas de receita e despesa; criar, editar e desativar. */
export default function PlanoDeContas() {
  const { data, isPending, error, refetch, isRefetching } = usePlano();
  const cores = useCores();
  const [inativas, setInativas] = useState(false);
  const [busca, setBusca] = useState('');
  const [editando, setEditando] = useState<ContaPlano | 'nova' | null>(null);
  const contas = useMemo(() => {
    const q = busca.trim().toLowerCase();
    return (data?.contas ?? []).filter((c) => (inativas || c.ativa) && (!q || `${c.codigo} ${c.nome}`.toLowerCase().includes(q)));
  }, [data, inativas, busca]);

  return (
    <TelaModulo titulo="Plano de contas" subtitulo={data ? `${data.contas.length} contas` : undefined} carregando={isPending} erro={error} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          {data.pode_editar ? <Botao titulo="Nova conta" icone="add" variante="secundario" onPress={() => setEditando('nova')} /> : null}
          <Campo icone="search" placeholder="Código ou nome" value={busca} onChangeText={setBusca} autoCorrect={false} />
          <Chip rotulo="Mostrar inativas" ativo={inativas} onPress={() => setInativas((v) => !v)} />
          <Cartao style={{ paddingHorizontal: 14, paddingVertical: 4 }}>
            {contas.map((c) => (
              <Pressable
                key={c.id}
                disabled={!data.pode_editar}
                onPress={() => setEditando(c)}
                style={{ paddingVertical: 10, paddingLeft: Math.min(c.nivel, 4) * 14, flexDirection: 'row', alignItems: 'center', gap: 8, borderBottomWidth: 1, borderBottomColor: cores.bordaSuave, opacity: c.ativa ? 1 : 0.5 }}>
                <View className="flex-1">
                  <Texto variante={c.analitica ? 'legenda' : 'corpoForte'}>{`${c.codigo} ${c.nome}`}</Texto>
                  {c.descricao ? (
                    <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                      {c.descricao}
                    </Texto>
                  ) : null}
                </View>
                {!c.analitica ? <Selo texto="grupo" cor="#6B7280" ponto={false} /> : null}
                {c.titulos ? <Texto variante="legenda" tom="fraco">{`${c.titulos}`}</Texto> : null}
              </Pressable>
            ))}
          </Cartao>
          <FolhaConta conta={editando} aoFechar={() => setEditando(null)} />
        </>
      ) : null}
    </TelaModulo>
  );
}

function FolhaConta({ conta, aoFechar }: { conta: ContaPlano | 'nova' | null; aoFechar: () => void }) {
  const existente = conta && conta !== 'nova' ? conta : null;
  return (
    <Folha aberta={!!conta} titulo={conta === 'nova' ? 'Nova conta' : `Conta ${existente?.codigo ?? ''}`} aoFechar={aoFechar}>
      {conta ? <CorpoConta key={existente?.id ?? 'nova'} existente={existente} aoFechar={aoFechar} /> : null}
    </Folha>
  );
}

function CorpoConta({ existente, aoFechar }: { existente: ContaPlano | null; aoFechar: () => void }) {
  const nova = !existente;
  const [codigo, setCodigo] = useState(existente?.codigo ?? '');
  const [nome, setNome] = useState(existente?.nome ?? '');
  const [tipo, setTipo] = useState<'DESPESA' | 'RECEITA'>(existente?.tipo === 'RECEITA' ? 'RECEITA' : 'DESPESA');
  const [descricao, setDescricao] = useState(existente?.descricao ?? '');
  const salvar = useAcaoFinanceiro(({ id, corpo }: { id: number | null; corpo: Record<string, string> }) => financeiro.salvarPlano(id, corpo));
  const ativar = useAcaoFinanceiro((id: number) => financeiro.ativarPlano(id));
  return (
    <>
      {nova ? (
        <Campo rotulo="Código" placeholder="ex.: 2.2.07" value={codigo} onChangeText={setCodigo} keyboardType="numbers-and-punctuation" ajuda="Números separados por ponto; a conta superior tem de existir." />
      ) : null}
      <Campo rotulo="Nome" value={nome} onChangeText={setNome} maxLength={120} />
      {nova || existente?.nivel === 0 ? (
        <Segmentado
          opcoes={[
            { valor: 'DESPESA', rotulo: 'Despesa' },
            { valor: 'RECEITA', rotulo: 'Receita' },
          ]}
          valor={tipo}
          aoMudar={setTipo}
        />
      ) : null}
      <Campo rotulo="Descrição" value={descricao} onChangeText={setDescricao} maxLength={255} />
      <Botao
        titulo="Salvar"
        icone="checkmark"
        desativado={!nome.trim() || (nova && !codigo.trim())}
        carregando={salvar.isPending}
        onPress={() =>
          void avisarResultado(salvar.mutateAsync({ id: existente?.id ?? null, corpo: { codigo: existente?.codigo ?? codigo.trim(), nome: nome.trim(), tipo, descricao: descricao.trim() } }), aoFechar)
        }
      />
      {existente ? (
        <Botao
          titulo={existente.ativa ? 'Desativar (some dos formulários)' : 'Reativar'}
          variante="secundario"
          carregando={ativar.isPending}
          onPress={() => void avisarResultado(ativar.mutateAsync(existente.id), aoFechar)}
        />
      ) : null}
    </>
  );
}
