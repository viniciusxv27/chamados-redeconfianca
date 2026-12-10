/**
 * Advertências (/advertencias/ da web): SUPERADMIN e os gestores que ele escolher. A lista traz sozinha os
 * chamados novos de "Medidas Disciplinares" (servicos.sincronizar), com o resumo do topo, a busca e os filtros
 * da web (status, motivo, loja, período, só reincidentes) e o Excel com o mesmo filtro.
 */
import { useEffect, useState } from 'react';
import { ScrollView, View } from 'react-native';

import { CartaoAdvertencia, irPara, SeletorTextoAdv, VERMELHO_ADV } from '@/components/modulos/advertencias/pecas';
import { abrirArquivo, Indicador, TelaModulo } from '@/components/modulos/comum';
import { CampoData, isoDaData } from '@/components/modulos/ponto/campos';
import { Botao, Campo, Chip, Entrada, EstadoVazio, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useListaAdvertencias } from '@/hooks/modulos/advertencias';
import type { FiltrosAdv } from '@/services/modulos/advertencias';

const VAZIO: FiltrosAdv = { q: '', status: '', motivo: '', de: '', ate: '', loja: '', reincidente: '' };

export default function Advertencias() {
  const [filtros, setFiltros] = useState<FiltrosAdv>(VAZIO);
  const [texto, setTexto] = useState('');
  const [mais, setMais] = useState(false);
  const [de, setDe] = useState('');
  const [ate, setAte] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setFiltros((f) => (f.q === texto.trim() ? f : { ...f, q: texto.trim() })), 350);
    return () => clearTimeout(t);
  }, [texto]);
  const { data, isPending, isError, error, refetch, isRefetching } = useListaAdvertencias(filtros);
  const mudar = (campo: keyof FiltrosAdv, valor: string) => setFiltros((f) => ({ ...f, [campo]: valor }));
  const filtrando = Object.entries(filtros).some(([k, v]) => k !== 'q' && v);

  function aplicarPeriodo() {
    setFiltros((f) => ({ ...f, de: isoDaData(de), ate: isoDaData(ate) }));
  }

  function limpar() {
    setFiltros({ ...VAZIO, q: filtros.q });
    setDe('');
    setAte('');
  }

  const r = data?.resumo;
  return (
    <TelaModulo titulo="Advertências" subtitulo="Gestão Corporativa · medidas disciplinares" carregando={isPending} erro={isError && !data ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data && r ? (
        <>
          {data.novos_do_chamado ? (
            <Texto variante="legenda" tom="suave">
              {`${data.novos_do_chamado} chamado(s) de advertência trazido(s) para o módulo.`}
            </Texto>
          ) : null}
          <View className="flex-row flex-wrap gap-3">
            <Indicador rotulo="Total" valor={String(r.total)} icone="documents-outline" cor={VERMELHO_ADV} />
            <Indicador rotulo="Solicitadas" valor={String(r.solicitadas)} icone="time-outline" cor={estado.alerta} />
            <Indicador rotulo="Documento enviado" valor={String(r.enviadas)} icone="send-outline" cor={estado.info} />
            <Indicador rotulo="Assinadas" valor={String(r.assinadas)} icone="checkmark-done-outline" cor={estado.sucesso} />
            <Indicador rotulo="Reincidentes" valor={String(r.reincidentes)} icone="repeat-outline" cor={VERMELHO_ADV} />
            <Indicador rotulo="Canceladas" valor={String(r.canceladas)} icone="close-circle-outline" cor="#6B7280" />
          </View>

          <View className="gap-2">
            <Botao titulo="Nova advertência" icone="add-circle-outline" onPress={() => irPara('/modulo/advertencias/form')} />
            <View className="flex-row gap-2">
              <View className="flex-1">
                <Botao titulo="Importar planilha" icone="cloud-upload-outline" variante="secundario" tamanho="sm" onPress={() => irPara('/modulo/advertencias/importar')} />
              </View>
              <View className="flex-1">
                <Botao titulo="Excel" icone="download-outline" variante="secundario" tamanho="sm" onPress={() => void abrirArquivo(data.excel, 'advertencias.xlsx')} />
              </View>
            </View>
            {data.pode_gestores ? <Botao titulo="Gestores das advertências" icone="people-outline" variante="fantasma" tamanho="sm" onPress={() => irPara('/modulo/advertencias/gestores')} /> : null}
          </View>

          <Campo icone="search" placeholder="Nome, loja, filial, motivo ou nº do chamado" value={texto} onChangeText={setTexto} autoCorrect={false} returnKeyType="search" />
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
            <Chip rotulo="Todos" ativo={!filtros.status} onPress={() => mudar('status', '')} />
            {data.status.map((s) => (
              <Chip key={s.valor} rotulo={s.rotulo} ativo={filtros.status === s.valor} onPress={() => mudar('status', filtros.status === s.valor ? '' : s.valor)} />
            ))}
            <Chip rotulo="Só reincidentes" ativo={filtros.reincidente === '1'} onPress={() => mudar('reincidente', filtros.reincidente === '1' ? '' : '1')} />
          </ScrollView>
          <Botao titulo={mais ? 'Menos filtros' : 'Mais filtros (motivo, loja, período)'} icone="options-outline" variante="fantasma" tamanho="sm" onPress={() => setMais(!mais)} />
          {mais ? (
            <View className="gap-3">
              <SeletorTextoAdv rotulo="Motivo" opcoes={data.motivos.map((m) => ({ valor: m.valor, nome: m.rotulo }))} valor={filtros.motivo} aoEscolher={(v) => mudar('motivo', v)} />
              <SeletorTextoAdv rotulo="Loja" opcoes={data.lojas.map((l) => ({ valor: l, nome: l }))} valor={filtros.loja} aoEscolher={(v) => mudar('loja', v)} todos="Todas as lojas" />
              <CampoData rotulo="Solicitada de" valor={de} aoMudar={setDe} atalhos={false} />
              <CampoData rotulo="Até" valor={ate} aoMudar={setAte} atalhos={false} />
              <View className="flex-row gap-2">
                <View className="flex-1">
                  <Botao titulo="Aplicar período" tamanho="sm" variante="secundario" onPress={aplicarPeriodo} />
                </View>
                <View className="flex-1">
                  <Botao titulo="Limpar filtros" tamanho="sm" variante="fantasma" desativado={!filtrando} onPress={limpar} />
                </View>
              </View>
            </View>
          ) : null}

          <Texto variante="rotulo" tom="fraco">
            {`${data.total_filtrado} ADVERTÊNCIA(S)${data.limitado ? ` · MOSTRANDO AS ${data.resultados.length} MAIS RECENTES (O EXCEL TEM TODAS)` : ''}`}
          </Texto>
          {data.resultados.length ? (
            data.resultados.map((a, i) => (
              <Entrada key={a.id} indice={i < 8 ? i : 0}>
                <CartaoAdvertencia a={a} />
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="shield-checkmark-outline" titulo="Nenhuma advertência" texto={filtros.q || filtrando ? 'Nada com este filtro.' : 'As advertências lançadas aqui ou abertas por chamado aparecem nesta lista.'} />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}
