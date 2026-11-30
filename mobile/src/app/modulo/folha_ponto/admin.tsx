/**
 * Gestão da Folha de Ponto (/folha-ponto/admin/ do portal): todas as folhas com os filtros da web
 * (busca, ano, mês, loja, periodicidade), o relatório de assinaturas do mês e excluir o mês inteiro.
 */
import { router, type Href } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { CartaoFolha } from '@/components/modulos/folha_ponto/pecas';
import { SeletorTexto, Numero } from '@/components/modulos/ponto/gestao';
import { abrirArquivo, TelaModulo } from '@/components/modulos/comum';
import { Botao, Campo, Cartao, Entrada, EstadoVazio, Segmentado } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAdminFolhas, useExcluirMes } from '@/hooks/modulos/folha_ponto';
import { mensagemDoErro } from '@/services/api';
import type { FiltrosAdmin } from '@/services/modulos/folha_ponto';

export default function GestaoFolhas() {
  const [busca, setBusca] = useState('');
  const [filtros, setFiltros] = useState<FiltrosAdmin>({ ano: String(new Date().getFullYear()) });
  const consulta = useAdminFolhas(filtros);
  const excluirMes = useExcluirMes();
  const paginas = consulta.data?.pages ?? [];
  const primeira = paginas[0];
  const folhas = paginas.flatMap((p) => p.resultados);

  function mudar(parcial: Partial<FiltrosAdmin>) {
    setFiltros((f) => ({ ...f, ...parcial }));
  }

  function apagarMes() {
    if (!filtros.ano || !filtros.mes || !primeira) return;
    const nome = primeira.meses.find((m) => String(m.valor) === filtros.mes)?.rotulo ?? filtros.mes;
    Alert.alert(
      `Excluir TODAS as folhas de ${nome}/${filtros.ano}?`,
      'Apaga as folhas de todo mundo nesse mês (não só as da lista filtrada) e os PDFs. Não dá para desfazer.',
      [
        { text: 'Voltar', style: 'cancel' },
        {
          text: 'Excluir o mês',
          style: 'destructive',
          onPress: () =>
            excluirMes.mutate(
              { mes: Number(filtros.mes), ano: Number(filtros.ano) },
              { onSuccess: (r) => Alert.alert('Folhas excluídas', r.message), onError: (e) => Alert.alert('Não deu para excluir', mensagemDoErro(e)) },
            ),
        },
      ],
    );
  }

  return (
    <TelaModulo
      titulo="Gestão das folhas"
      subtitulo={primeira ? `${primeira.total} folha(s)` : 'Folha de Ponto'}
      carregando={consulta.isPending}
      erro={consulta.isError ? consulta.error : undefined}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}>
      {primeira ? (
        <>
          <Cartao style={{ padding: 16, gap: 12 }}>
            <Campo icone="search" placeholder="Nome, nome na folha ou CPF" value={busca} onChangeText={setBusca} returnKeyType="search" onSubmitEditing={() => mudar({ q: busca.trim() })} />
            <View className="flex-row gap-3">
              <View className="flex-1">
                <SeletorTexto rotulo="Ano" opcoes={primeira.anos.map((a) => ({ valor: String(a), nome: String(a) }))} valor={filtros.ano ?? ''} aoEscolher={(v) => mudar({ ano: v })} />
              </View>
              <View className="flex-1">
                <SeletorTexto rotulo="Mês" opcoes={primeira.meses.map((m) => ({ valor: String(m.valor), nome: m.rotulo }))} valor={filtros.mes ?? ''} aoEscolher={(v) => mudar({ mes: v })} />
              </View>
            </View>
            <SeletorTexto rotulo="Loja" opcoes={primeira.lojas.map((l) => ({ valor: String(l.id), nome: l.nome }))} valor={filtros.loja ?? ''} aoEscolher={(v) => mudar({ loja: v })} todos="Todas as lojas" />
            <Segmentado
              opcoes={[
                { valor: '', rotulo: 'Todas' },
                { valor: 'mensal', rotulo: 'Mensais' },
                { valor: 'semanal', rotulo: 'Semanais' },
              ]}
              valor={filtros.periodicidade ?? ''}
              aoMudar={(v) => mudar({ periodicidade: v as FiltrosAdmin['periodicidade'] })}
            />
            <Segmentado
              opcoes={[
                { valor: '', rotulo: 'Qualquer' },
                { valor: 'pendentes', rotulo: 'A assinar' },
                { valor: 'assinadas', rotulo: 'Assinadas' },
              ]}
              valor={filtros.status ?? ''}
              aoMudar={(v) => mudar({ status: v as FiltrosAdmin['status'] })}
            />
            {filtros.q ? <Botao titulo={`Limpar busca "${filtros.q}"`} variante="fantasma" tamanho="sm" onPress={() => { setBusca(''); mudar({ q: '' }); }} /> : null}
          </Cartao>
          <View className="flex-row flex-wrap gap-3">
            <Numero rotulo="Mensais" valor={primeira.contagem.mensais} />
            <Numero rotulo="Semanais" valor={primeira.contagem.semanais} />
            <Numero rotulo="Assinadas" valor={primeira.contagem.assinadas} cor={estado.sucesso} />
            <Numero rotulo="A assinar" valor={primeira.contagem.pendentes} cor={primeira.contagem.pendentes ? estado.alerta : undefined} />
          </View>
          <View className="gap-2">
            <Botao titulo="Importar folhas" icone="cloud-upload-outline" variante="secundario" onPress={() => router.push('/modulo/folha_ponto/importar' as Href)} />
            {primeira.relatorio ? (
              <Botao titulo="Relatório de assinaturas do mês (CSV)" icone="download-outline" variante="secundario" onPress={() => void abrirArquivo(primeira.relatorio as string, `assinaturas_${filtros.ano}_${filtros.mes}.csv`)} />
            ) : null}
            {filtros.ano && filtros.mes ? (
              <Botao titulo="Excluir todas as folhas do mês" icone="trash-outline" variante="perigo" carregando={excluirMes.isPending} onPress={apagarMes} />
            ) : null}
          </View>
          {folhas.length ? (
            folhas.map((f, i) => (
              <Entrada key={f.id} indice={i < 8 ? i : 0}>
                <CartaoFolha folha={f} mostrarPessoa />
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="finger-print-outline" titulo="Nenhuma folha com esses filtros" />
          )}
          {consulta.hasNextPage ? (
            <Botao titulo="Carregar mais" variante="fantasma" carregando={consulta.isFetchingNextPage} onPress={() => void consulta.fetchNextPage()} />
          ) : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
