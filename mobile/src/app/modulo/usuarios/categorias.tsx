/**
 * Empresa de contratação e Cargo (11/12/2026): as opções que se criam digitando no cadastro. Renomear troca o texto
 * em todos os cadastros que o usam; excluir pede para onde mover os cadastros ou deixa o campo vazio.
 * Só SUPERADMIN e ADMINISTRAÇÃO editam (a API confere); quem gere usuários vê a lista.
 */
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { AvisoErro, AvisoOk, Folha } from '@/components/chamados/folha';
import { TelaModulo } from '@/components/modulos/comum';
import { BotaoIcone, Campo, Cartao, EstadoVazio, Segmentado, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useCategoriasCadastro, useExcluirCategoria, useRenomearCategoria } from '@/hooks/modulos/usuarios';
import { mensagemDoErro } from '@/services/api';
import type { ItemCategoria, TipoCategoria } from '@/services/modulos/usuarios';

const simples = (t: string) =>
  t
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase();

const cadastros = (n: number) => `${n} cadastro${n === 1 ? '' : 's'}`;

export default function CategoriasCadastro() {
  const p = useLocalSearchParams<{ tipo?: string }>();
  const [tipo, setTipo] = useState<TipoCategoria>(p.tipo === 'cargo' ? 'cargo' : 'empresa');
  const [busca, setBusca] = useState('');
  const [aviso, setAviso] = useState<string | null>(null);
  const [renomeando, setRenomeando] = useState<ItemCategoria | null>(null);
  const [excluindo, setExcluindo] = useState<ItemCategoria | null>(null);
  const { data, isPending, error, refetch, isRefetching } = useCategoriasCadastro(tipo);
  const lista = (data?.itens ?? []).filter((i) => simples(i.nome).includes(simples(busca.trim())));

  return (
    <TelaModulo titulo="Empresa e cargo" subtitulo="Opções do cadastro" aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      <Segmentado
        opcoes={[
          { valor: 'empresa' as TipoCategoria, rotulo: 'Empresa de contratação' },
          { valor: 'cargo' as TipoCategoria, rotulo: 'Cargo' },
        ]}
        valor={tipo}
        aoMudar={(v) => {
          setTipo(v);
          setBusca('');
          setAviso(null);
        }}
      />
      <AvisoOk mensagem={aviso} />
      <Campo icone="search" placeholder="Buscar" value={busca} onChangeText={setBusca} autoCorrect={false} />
      {isPending ? <Texto tom="fraco">Carregando…</Texto> : null}
      {error ? <AvisoErro mensagem={mensagemDoErro(error)} /> : null}
      {data && !data.pode_editar ? (
        <Texto variante="legenda" tom="fraco">
          Só SUPERADMIN e ADMINISTRAÇÃO editam ou excluem estas opções.
        </Texto>
      ) : null}
      {data && !lista.length ? <EstadoVazio icone="pricetags-outline" titulo="Nada encontrado" texto="As opções aparecem conforme são usadas nos cadastros." /> : null}
      {lista.map((i) => (
        <Cartao key={i.chave} style={{ paddingLeft: 16, paddingRight: 6, paddingVertical: 8, flexDirection: 'row', alignItems: 'center', gap: 4 }}>
          <View className="flex-1">
            <Texto variante="corpoForte">{i.nome}</Texto>
            <Texto variante="legenda" tom="fraco">
              {i.so_sugestao ? 'Só sugestão (nenhum cadastro usa)' : cadastros(i.usos)}
            </Texto>
          </View>
          {data?.pode_editar && i.usos ? <BotaoIcone icone="create-outline" rotulo={`Renomear ${i.nome}`} onPress={() => setRenomeando(i)} /> : null}
          {data?.pode_editar ? <BotaoIcone icone="trash-outline" cor={estado.perigo} rotulo={`Excluir ${i.nome}`} onPress={() => setExcluindo(i)} /> : null}
        </Cartao>
      ))}
      <FolhaRenomear key={`r${renomeando?.chave ?? ''}`} tipo={tipo} item={renomeando} itens={data?.itens ?? []} aoFechar={() => setRenomeando(null)} aoFeito={setAviso} />
      <FolhaExcluir key={`e${excluindo?.chave ?? ''}`} tipo={tipo} item={excluindo} itens={data?.itens ?? []} aoFechar={() => setExcluindo(null)} aoFeito={setAviso} />
    </TelaModulo>
  );
}

type PropsFolha = { tipo: TipoCategoria; item: ItemCategoria | null; itens: ItemCategoria[]; aoFechar: () => void; aoFeito: (m: string) => void };

function FolhaRenomear({ tipo, item, itens, aoFechar, aoFeito }: PropsFolha) {
  const renomear = useRenomearCategoria(tipo);
  const [nome, setNome] = useState(item?.nome ?? '');
  const junta = itens.find((i) => i.chave !== item?.chave && simples(i.nome) === simples(nome.trim()));
  return (
    <Folha
      aberta={!!item}
      aoFechar={aoFechar}
      titulo="Renomear"
      subtitulo={item ? `Troca o nome em ${cadastros(item.usos)}. Fica no histórico de cada colaborador.` : undefined}
      acao={{
        titulo: 'Salvar',
        carregando: renomear.isPending,
        desativado: nome.trim().length < 2 || nome.trim() === item?.nome,
        onPress: () => item && renomear.mutate({ chave: item.chave, nome: nome.trim() }, { onSuccess: (r) => (aoFechar(), aoFeito(r.mensagem)) }),
      }}>
      <Campo rotulo="Novo nome" value={nome} onChangeText={setNome} autoCapitalize="characters" maxLength={tipo === 'empresa' ? 150 : 100} />
      {junta ? (
        <Texto variante="legenda" tom="fraco">
          {`"${junta.nome}" já existe: as duas viram uma só.`}
        </Texto>
      ) : null}
      <AvisoErro mensagem={renomear.isError ? mensagemDoErro(renomear.error) : null} />
    </Folha>
  );
}

function FolhaExcluir({ tipo, item, itens, aoFechar, aoFeito }: PropsFolha) {
  const excluir = useExcluirCategoria(tipo);
  const [acao, setAcao] = useState<'mover' | 'limpar'>('mover');
  const [destino, setDestino] = useState<number | null>(null);
  const opcoes = itens.map((i, n) => ({ id: n + 1, nome: i.nome, chave: i.chave })).filter((i) => i.chave !== item?.chave);
  const emUso = !!item?.usos;
  const nomeDestino = opcoes.find((o) => o.id === destino)?.nome ?? '';

  function confirmar() {
    if (!item) return;
    const detalhe = !emUso ? 'Ela deixa de ser sugerida.' : acao === 'mover' ? `${cadastros(item.usos)} passa(m) para "${nomeDestino}".` : `O campo fica vazio em ${cadastros(item.usos)}.`;
    Alert.alert(`Excluir "${item.nome}"?`, detalhe, [
      { text: 'Cancelar', style: 'cancel' },
      {
        text: 'Excluir',
        style: 'destructive',
        onPress: () => excluir.mutate({ chave: item.chave, acao: emUso ? acao : '', destino: emUso && acao === 'mover' ? nomeDestino : '' }, { onSuccess: (r) => (aoFechar(), aoFeito(r.mensagem)) }),
      },
    ]);
  }

  return (
    <Folha
      aberta={!!item}
      aoFechar={aoFechar}
      titulo={item ? `Excluir "${item.nome}"` : 'Excluir'}
      subtitulo={emUso && item ? `Está em ${cadastros(item.usos)}: diga o que fazer com eles.` : 'Nenhum cadastro usa: ela só deixa de ser sugerida.'}
      acao={{ titulo: 'Excluir', variante: 'perigo', carregando: excluir.isPending, desativado: emUso && acao === 'mover' && !nomeDestino, onPress: confirmar }}>
      {emUso ? (
        <>
          <Segmentado
            opcoes={[
              { valor: 'mover' as const, rotulo: 'Mover para outra' },
              { valor: 'limpar' as const, rotulo: 'Deixar vazio' },
            ]}
            valor={acao}
            aoMudar={setAcao}
          />
          {acao === 'mover' ? <Seletor rotulo="Mover os cadastros para" placeholder="Escolha" itens={opcoes} valor={destino} aoEscolher={setDestino} /> : null}
        </>
      ) : null}
      <AvisoErro mensagem={excluir.isError ? mensagemDoErro(excluir.error) : null} />
    </Folha>
  );
}
