/**
 * Uma folha de ponto: totais, marcações do dia, o PDF (dentro do app), a assinatura digital (a view
 * da web: só o dono, uma vez, nunca a semanal) e, para quem gere, periodicidade, reenviar PDF e excluir.
 */
import * as DocumentPicker from 'expo-document-picker';
import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { useAbrirPdf } from '@/components/modulos/contracheque/abrir-pdf';
import { QuadroAssinatura } from '@/components/modulos/contracheque/quadro-assinatura';
import { RegistroAssinatura } from '@/components/modulos/contracheque/registro-assinatura';
import { Secao, TelaDetalhe } from '@/components/modulos/contracheque/tela-detalhe';
import { SeloFolha } from '@/components/modulos/folha_ponto/pecas';
import { Faixa } from '@/components/modulos/ponto/pecas';
import { LinhaValor } from '@/components/modulos/comum';
import { Botao, Cartao, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAssinarFolha, useExcluirFolha, useFolha, usePeriodicidade, useReenviarPdf } from '@/hooks/modulos/folha_ponto';
import { mensagemDoErro } from '@/services/api';
import type { FolhaDetalhe } from '@/services/modulos/folha_ponto';
import { dataHora } from '@/utils/formatar';

export default function DetalheFolha() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const consulta = useFolha(numero);
  const { data } = consulta;
  const assinar = useAssinarFolha(numero);
  const pdf = useAbrirPdf<FolhaDetalhe>(consulta.refetch);
  const [desenhando, setDesenhando] = useState(false);
  const [verDias, setVerDias] = useState(false);

  return (
    <TelaDetalhe
      titulo={data ? `Folha ${data.competencia}` : 'Folha de Ponto'}
      caminhoWeb={data?.caminho_web}
      carregando={consulta.isPending}
      erro={consulta.error}
      aoAtualizar={consulta.refetch}
      atualizando={consulta.isRefetching}
      rolagemTravada={desenhando}>
      {data ? (
        <>
          <Cartao style={{ padding: 18, gap: 10 }}>
            <View className="flex-row items-center justify-between gap-3">
              <Texto variante="rotulo" tom="fraco" className="flex-1">
                {data.periodicidade ?? 'Folha de ponto'}
                {data.periodo ? ` · ${data.periodo}` : ''}
              </Texto>
              <SeloFolha folha={data} />
            </View>
            <Texto variante="titulo2">{data.competencia}</Texto>
            {!data.proprio && data.pessoa ? (
              <Texto variante="legenda" tom="suave">
                {data.pessoa.nome}
                {data.pessoa.setor ? ` · ${data.pessoa.setor}` : ''}
              </Texto>
            ) : null}
            {data.pdf ? (
              <Botao
                titulo={data.pode_assinar ? 'Ler o PDF antes de assinar' : 'Ver o PDF'}
                icone="document-text-outline"
                variante={data.pode_assinar ? 'secundario' : 'primario'}
                carregando={pdf.abrindo === 'pdf'}
                onPress={() => pdf.abrir('pdf', (d) => d.pdf)}
              />
            ) : null}
            {pdf.erro ? (
              <Texto variante="legenda" tom="perigo">
                {pdf.erro}
              </Texto>
            ) : null}
          </Cartao>

          {data.totais.length ? (
            <Secao icone="stopwatch-outline" titulo="Totais do período" indice={1}>
              {data.totais.map((t) => (
                <LinhaValor key={t.rotulo} rotulo={t.rotulo} valor={t.valor} destaque={t.rotulo.startsWith('Saldo do')} />
              ))}
              {data.dias_faltosos ? <LinhaValor rotulo="Dias faltosos" valor={String(data.dias_faltosos)} cor={estado.perigo} /> : null}
            </Secao>
          ) : null}

          {data.marcacoes.length ? (
            <Secao icone="calendar-outline" titulo={`Marcações (${data.marcacoes.length} dias)`} indice={2}>
              {(verDias ? data.marcacoes : data.marcacoes.slice(0, 7)).map((m) => {
                const falta = m.registro.toUpperCase().includes('FALTA');
                const feriado = m.registro.toUpperCase().includes('FERIADO');
                return (
                  <View key={`${m.dia}-${m.semana}`} className="flex-row gap-3 py-1">
                    <Texto variante="corpoForte" style={{ width: 48, fontVariant: ['tabular-nums'] }}>
                      {m.dia}
                    </Texto>
                    <Texto variante="legenda" tom="fraco" style={{ width: 62, textTransform: 'capitalize' }}>
                      {m.semana.replace('-feira', '')}
                    </Texto>
                    <Texto variante="legenda" className="flex-1" tom={falta ? 'perigo' : 'suave'} style={feriado ? { color: estado.info } : undefined}>
                      {m.registro || '—'}
                    </Texto>
                  </View>
                );
              })}
              {data.marcacoes.length > 7 ? (
                <Botao titulo={verDias ? 'Mostrar menos' : `Ver os ${data.marcacoes.length} dias`} variante="fantasma" tamanho="sm" onPress={() => setVerDias(!verDias)} />
              ) : null}
            </Secao>
          ) : null}

          {data.assinatura ? (
            <Secao icone="shield-checkmark-outline" titulo="Assinatura digital registrada" cor={estado.sucesso} indice={3}>
              <RegistroAssinatura
                titulo="Folha de ponto assinada"
                {...data.assinatura}
                aoAbrirAssinado={data.pdf_assinado ? () => pdf.abrir('assinado', (d) => d.pdf_assinado) : undefined}
                abrindo={pdf.abrindo === 'assinado'}
              />
            </Secao>
          ) : data.pode_assinar ? (
            <Secao icone="create-outline" titulo="Assinatura digital" cor={estado.info} indice={3}>
              <QuadroAssinatura
                aviso="Confira o PDF e os totais antes. Ao confirmar, ficam registrados data, hora, IP e um hash de verificação, e o certificado de assinatura é anexado ao documento."
                rotulo="Assinar folha de ponto"
                enviando={assinar.isPending}
                erro={assinar.isError ? mensagemDoErro(assinar.error) : null}
                aoAssinar={(png) => assinar.mutate(png)}
                aoDesenhar={setDesenhando}
              />
            </Secao>
          ) : data.semanal && data.proprio ? (
            <Faixa icone="information-circle-outline" texto="Folha semanal (período em aberto): é uma prévia e não se assina. A assinatura libera quando o período fechar." cor={estado.info} />
          ) : null}

          {data.gestor ? <Gestao folha={data} /> : null}
        </>
      ) : null}
    </TelaDetalhe>
  );
}

function Gestao({ folha }: { folha: FolhaDetalhe }) {
  const periodicidade = usePeriodicidade(folha.id);
  const reenviar = useReenviarPdf(folha.id);
  const excluir = useExcluirFolha();

  function mudar(acao: 'mensal' | 'semanal' | 'auto') {
    const texto = {
      mensal: 'Definir como mensal? Isso libera a assinatura pelo colaborador.',
      semanal: 'Definir como semanal? Ela vira prévia e não poderá ser assinada.',
      auto: 'Voltar à classificação automática?',
    }[acao];
    Alert.alert('Periodicidade', texto, [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Confirmar', onPress: () => periodicidade.mutate(acao, { onError: (e) => Alert.alert('Não deu', mensagemDoErro(e)) }) },
    ]);
  }

  async function novoPdf() {
    const r = await DocumentPicker.getDocumentAsync({ copyToCacheDirectory: true, type: 'application/pdf' });
    if (r.canceled || !r.assets[0]) return;
    const a = r.assets[0];
    Alert.alert('Trocar o PDF?', `${a.name}${folha.assinada ? '\n\nA assinatura atual será desfeita: o colaborador assina de novo.' : ''}`, [
      { text: 'Voltar', style: 'cancel' },
      {
        text: 'Enviar',
        onPress: () =>
          reenviar.mutate(
            { uri: a.uri, nome: a.name, tipo: a.mimeType ?? 'application/pdf' },
            { onSuccess: (x) => Alert.alert('PDF reenviado', x.mensagem), onError: (e) => Alert.alert('Não deu para enviar', mensagemDoErro(e)) },
          ),
      },
    ]);
  }

  function apagar() {
    Alert.alert('Excluir esta folha?', `${folha.pessoa?.nome ?? ''} · ${folha.competencia}. A folha e o PDF somem do portal e não dá para desfazer.`, [
      { text: 'Voltar', style: 'cancel' },
      {
        text: 'Excluir',
        style: 'destructive',
        onPress: () =>
          excluir.mutate(folha.id, {
            onSuccess: () => {
              Alert.alert('Folha excluída', `${folha.competencia} removida.`);
              router.back();
            },
            onError: (e) => Alert.alert('Não deu para excluir', mensagemDoErro(e)),
          }),
      },
    ]);
  }

  return (
    <Secao icone="settings-outline" titulo="Gestão" indice={4}>
      <Texto variante="legenda" tom="suave">
        Periodicidade: {folha.periodicidade}
        {folha.periodicidade_manual ? ' (definida à mão)' : ' (automática)'}
        {folha.importada_por ? ` · importada por ${folha.importada_por.nome}` : ''}
        {folha.importada_em ? ` em ${dataHora(folha.importada_em)}` : ''}
      </Texto>
      <View className="flex-row flex-wrap gap-2">
        {folha.periodicidade_manual !== 'mensal' && !folha.assinada ? (
          <Botao titulo="Definir mensal" tamanho="sm" variante="secundario" larguraTotal={false} carregando={periodicidade.isPending} onPress={() => mudar('mensal')} />
        ) : null}
        {folha.periodicidade_manual !== 'semanal' && !folha.assinada ? (
          <Botao titulo="Definir semanal" tamanho="sm" variante="secundario" larguraTotal={false} carregando={periodicidade.isPending} onPress={() => mudar('semanal')} />
        ) : null}
        {folha.periodicidade_manual ? <Botao titulo="Automático" tamanho="sm" variante="fantasma" larguraTotal={false} onPress={() => mudar('auto')} /> : null}
      </View>
      <Botao titulo="Reenviar o PDF" icone="cloud-upload-outline" variante="secundario" carregando={reenviar.isPending} onPress={() => void novoPdf()} />
      <Botao titulo="Excluir a folha" icone="trash-outline" variante="perigo" carregando={excluir.isPending} onPress={apagar} />
    </Secao>
  );
}
