/**
 * Uma advertência (/advertencias/<id>/ da web): os dados, a reincidência, os documentos (abrir e anexar),
 * editar, cancelar com motivo (ela continua, como cancelada) e reativar, as "Advertências do colaborador" e o
 * "Histórico desta advertência" (quem fez, quando e, na edição, cada campo com o antes e o depois).
 */
import * as DocumentPicker from 'expo-document-picker';
import { router, useLocalSearchParams, type Href } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { CartaoAdvertencia, dataBR, irPara, SeloAdv, SeloReincidencia, VERMELHO_ADV } from '@/components/modulos/advertencias/pecas';
import { abrirArquivo, LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { NomeColaborador } from '@/components/modulos/usuarios/nome-colaborador';
import { Folha } from '@/components/modulos/ponto/folha';
import { Botao, Campo, Cartao, Icone, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAdvertencia, useAnexarAdvertencia, useCancelarAdvertencia, useExcluirAdvertencia, useReativarAdvertencia } from '@/hooks/modulos/advertencias';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { AdvertenciaDetalhe, ArquivoAdv } from '@/services/modulos/advertencias';
import { dataHora } from '@/utils/formatar';

const TITULO_FOLHA = { cancelar: 'Cancelar advertência', reativar: 'Reativar advertência', excluir: 'Excluir de vez' };

export default function DetalheAdvertencia() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const pk = Number(id) || 0;
  const { data, isPending, isError, error, refetch, isRefetching } = useAdvertencia(pk);
  const anexar = useAnexarAdvertencia(pk);
  const cancelar = useCancelarAdvertencia(pk);
  const reativar = useReativarAdvertencia(pk);
  const excluir = useExcluirAdvertencia(pk);
  const [folha, setFolha] = useState<'' | 'cancelar' | 'reativar' | 'excluir'>('');
  const [motivo, setMotivo] = useState('');

  async function escolherEAnexar(tipo: 'documento' | 'assinado') {
    const r = await DocumentPicker.getDocumentAsync({
      copyToCacheDirectory: true,
      type: ['application/pdf', 'image/jpeg', 'image/png', 'application/msword', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'],
    });
    if (r.canceled || !r.assets[0]) return;
    const a = r.assets[0];
    anexar.mutate(
      { tipo, arquivo: { uri: a.uri, name: a.name, mimeType: a.mimeType } },
      { onSuccess: (resp) => Alert.alert('Advertências', resp.mensagem), onError: (e) => Alert.alert('Não deu para anexar', mensagemDoErro(e)) },
    );
  }

  function confirmar() {
    const texto = motivo.trim();
    if (folha === 'cancelar') {
      if (texto.length < 5) {
        Alert.alert('Diga o motivo', 'O cancelamento precisa de um motivo (fica no histórico).');
        return;
      }
      cancelar.mutate(texto, {
        onSuccess: (r) => (setFolha(''), setMotivo(''), Alert.alert('Advertência cancelada', r.mensagem)),
        onError: (e) => Alert.alert('Não deu para cancelar', mensagemDoErro(e)),
      });
    } else if (folha === 'excluir') {
      if (texto.length < 5) {
        Alert.alert('Diga o motivo', 'A exclusão precisa de um motivo (fica no registro de exclusões).');
        return;
      }
      Alert.alert(`Excluir de vez a advertência nº ${pk}?`, 'Ela some do módulo, com o histórico e os arquivos enviados aqui. Não dá para desfazer.', [
        { text: 'Voltar', style: 'cancel' },
        {
          text: 'Excluir de vez',
          style: 'destructive',
          onPress: () =>
            excluir.mutate(texto, {
              onSuccess: (r) => {
                setFolha('');
                Alert.alert('Advertência excluída', r.mensagem, [{ text: 'OK', onPress: () => (router.canGoBack() ? router.back() : router.replace('/modulo/advertencias' as Href)) }]);
              },
              onError: (e) => Alert.alert('Não deu para excluir', mensagemDoErro(e)),
            }),
        },
      ]);
    } else if (folha === 'reativar') {
      reativar.mutate(texto, {
        onSuccess: (r) => (setFolha(''), setMotivo(''), Alert.alert('Advertências', r.mensagem)),
        onError: (e) => Alert.alert('Não deu para reativar', mensagemDoErro(e)),
      });
    }
  }

  return (
    <TelaModulo titulo={data ? data.nome : 'Advertência'} subtitulo={data ? `Advertência nº ${data.id}` : undefined} carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching} esqueleto="detalhe">
      {data ? (
        <>
          <View className="flex-row flex-wrap gap-2">
            <SeloAdv status={data.status} nome={data.status_nome} />
            <SeloReincidencia a={data} />
            {!data.reincidente ? <Texto variante="legenda" tom="suave">Primeira advertência</Texto> : null}
          </View>

          {data.status === 'CANCELADA' ? (
            <Cartao style={{ padding: 14, gap: 4, borderLeftWidth: 4, borderLeftColor: '#6B7280' }}>
              <Texto variante="corpoForte">Cancelada</Texto>
              <Texto variante="legenda" tom="suave">
                {`${data.cancelada_por ?? '—'} · ${data.cancelada_em ? dataHora(data.cancelada_em) : ''}`}
              </Texto>
              {data.motivo_cancelamento ? <Texto variante="corpo">{data.motivo_cancelamento}</Texto> : null}
              <Texto variante="legenda" tom="fraco">
                Continua no módulo, mas não conta na reincidência nem na Conduta.
              </Texto>
            </Cartao>
          ) : null}

          <Dados d={data} />
          <Documentos d={data} carregando={anexar.isPending} aoAnexar={(t) => void escolherEAnexar(t)} />

          <View className="gap-2">
            <Botao titulo="Editar" icone="create-outline" variante="secundario" onPress={() => irPara('/modulo/advertencias/form', { id: String(data.id) })} />
            {data.pode_cancelar ? (
              <Botao titulo="Cancelar advertência" icone="close-circle-outline" variante="fantasma" onPress={() => (setMotivo(''), setFolha('cancelar'))} />
            ) : null}
            {data.pode_reativar ? <Botao titulo="Reativar advertência" icone="refresh-outline" variante="secundario" onPress={() => (setMotivo(''), setFolha('reativar'))} /> : null}
            {data.pode_excluir ? <Botao titulo="Excluir de vez" icone="trash-outline" variante="perigo" onPress={() => (setMotivo(''), setFolha('excluir'))} /> : null}
          </View>

          <View className="gap-3">
            <Texto variante="titulo3">Advertências do colaborador</Texto>
            {data.historico_colaborador.map((h) =>
              h.id === data.id ? (
                <Cartao key={h.id} style={{ padding: 12, borderLeftWidth: 4, borderLeftColor: VERMELHO_ADV }}>
                  <Texto variante="legenda" tom="suave">
                    {`Esta · ${h.motivo_texto} · ${dataBR(h.data_prevista ?? h.solicitada_em)} · ${h.status_nome}`}
                  </Texto>
                </Cartao>
              ) : (
                <CartaoAdvertencia key={h.id} a={h} aoAbrir={() => router.push(`/modulo/advertencias/${h.id}` as Href)} />
              ),
            )}
          </View>

          <Historico d={data} />
        </>
      ) : null}

      <Folha aberta={!!folha} titulo={TITULO_FOLHA[folha || 'reativar']} aoFechar={() => setFolha('')}>
        <Texto variante="legenda" tom="suave">
          {folha === 'cancelar'
            ? 'Ela continua no módulo, como cancelada, com quem cancelou, quando e por quê. Não conta na reincidência nem na Conduta.'
            : folha === 'excluir'
              ? `Apaga a advertência, o histórico e os arquivos enviados pelo módulo. Deixa de contar em tudo e não volta pelo chamado${data?.chamado ? ` #${data.chamado} (que continua como está)` : ''}.`
              : 'O status volta pelo que ela já tem (documento enviado ou assinado).'}
        </Texto>
        <Campo rotulo={folha === 'cancelar' ? 'Motivo do cancelamento' : folha === 'excluir' ? 'Motivo da exclusão' : 'Motivo (opcional)'} value={motivo} onChangeText={setMotivo} multiline />
        <Botao
          titulo={folha === 'cancelar' ? 'Cancelar advertência' : folha === 'excluir' ? 'Excluir de vez' : 'Reativar'}
          variante={folha === 'reativar' ? 'primario' : 'perigo'}
          carregando={cancelar.isPending || reativar.isPending || excluir.isPending}
          onPress={confirmar}
        />
      </Folha>
    </TelaModulo>
  );
}

function Dados({ d }: { d: AdvertenciaDetalhe }) {
  const verbal = d.verbal_anterior ? `Sim${d.verbal_data ? ` (${dataBR(d.verbal_data)})` : ''}${d.verbal_obs ? ` — ${d.verbal_obs}` : ''}` : 'Não';
  return (
    <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
      {d.colaborador ? (
        <View className="flex-row items-center justify-between gap-3" style={{ paddingVertical: 10 }}>
          <Texto variante="legenda" tom="suave" className="flex-1">
            Colaborador
          </Texto>
          <NomeColaborador id={d.colaborador.id} nome={d.colaborador.nome} variante="corpoForte" tom="marca" />
        </View>
      ) : null}
      <LinhaValor rotulo="Loja" valor={d.loja ?? '—'} />
      {d.filial ? <LinhaValor rotulo="Filial (CNPJ)" valor={d.filial} /> : null}
      <LinhaValor rotulo="Motivo" valor={d.motivo_texto} destaque />
      <LinhaValor rotulo="Tipo da medida" valor={d.tipo_nome} />
      <LinhaValor rotulo="Data da ocorrência" valor={dataBR(d.data_ocorrencia)} />
      <LinhaValor rotulo="Data prevista de aplicação" valor={dataBR(d.data_prevista)} />
      <LinhaValor rotulo="Advertência verbal anterior" valor={verbal} />
      <LinhaValor rotulo="Solicitada em" valor={dataHora(d.solicitada_em)} />
      <LinhaValor rotulo="Solicitada por" valor={d.solicitante ?? '—'} />
      <LinhaValor rotulo="Origem" valor={d.origem_nome} />
      {d.chamado ? (
        <Botao titulo={`Abrir o chamado #${d.chamado}`} icone="chatbubbles-outline" variante="fantasma" tamanho="sm" onPress={() => router.push(`/chamado/${d.chamado}` as Href)} />
      ) : null}
      {d.relato ? (
        <View style={{ paddingVertical: 10, gap: 4 }}>
          <Texto variante="legenda" tom="suave">
            Relato
          </Texto>
          <Texto variante="corpo">{d.relato}</Texto>
        </View>
      ) : null}
      {d.observacao ? (
        <View style={{ paddingVertical: 10, gap: 4 }}>
          <Texto variante="legenda" tom="suave">
            Observação do DP
          </Texto>
          <Texto variante="corpo">{d.observacao}</Texto>
        </View>
      ) : null}
    </Cartao>
  );
}

function Documentos({ d, carregando, aoAnexar }: { d: AdvertenciaDetalhe; carregando: boolean; aoAnexar: (tipo: 'documento' | 'assinado') => void }) {
  const itens: { tipo: 'documento' | 'assinado'; titulo: string; arquivo: ArquivoAdv | null }[] = [
    { tipo: 'documento', titulo: 'Documento para assinatura', arquivo: d.documento },
    { tipo: 'assinado', titulo: 'Advertência assinada', arquivo: d.assinado },
  ];
  return (
    <Cartao style={{ padding: 16, gap: 12 }}>
      <Texto variante="titulo3">Documentos</Texto>
      {d.chamado ? (
        <Texto variante="legenda" tom="fraco">
          {`Com chamado, o arquivo vira anexo do chamado #${d.chamado} e o status anda sozinho.`}
        </Texto>
      ) : null}
      {itens.map((i) => (
        <View key={i.tipo} className="gap-2">
          <Texto variante="corpoForte">{i.titulo}</Texto>
          {i.arquivo ? (
            <Botao titulo={i.arquivo.nome} icone="document-attach-outline" variante="secundario" tamanho="sm" onPress={() => void abrirArquivo(i.arquivo!.url, i.arquivo!.nome)} />
          ) : (
            <Texto variante="legenda" tom="fraco">
              Ainda não anexado.
            </Texto>
          )}
          {d.pode_anexar ? (
            <Botao titulo={i.arquivo ? 'Trocar o arquivo' : 'Anexar'} icone="attach-outline" variante="fantasma" tamanho="sm" carregando={carregando} onPress={() => aoAnexar(i.tipo)} />
          ) : null}
        </View>
      ))}
      {!d.pode_anexar ? (
        <Texto variante="legenda" tom="fraco">
          Cancelada: reative antes de anexar.
        </Texto>
      ) : null}
    </Cartao>
  );
}

function Historico({ d }: { d: AdvertenciaDetalhe }) {
  const cores = useCores();
  return (
    <View className="gap-3">
      <Texto variante="titulo3">Histórico desta advertência</Texto>
      {d.eventos.length ? (
        d.eventos.map((e) => (
          <Cartao key={e.id} style={{ padding: 14, gap: 6 }}>
            <View className="flex-row items-center gap-2">
              <Icone nome={e.acao === 'CANCELADA' ? 'close-circle-outline' : e.acao === 'ANEXO' ? 'attach-outline' : e.acao === 'EDITADA' ? 'create-outline' : 'ellipse-outline'} tamanho={16} cor={e.acao === 'CANCELADA' ? estado.perigo : cores.texto2} />
              <Texto variante="corpoForte" className="flex-1">
                {e.acao_nome}
              </Texto>
              <Texto variante="legenda" tom="fraco">
                {dataHora(e.em)}
              </Texto>
            </View>
            <Texto variante="legenda" tom="suave">
              {e.autor ?? 'Sistema'}
            </Texto>
            {e.texto ? <Texto variante="corpo">{e.texto}</Texto> : null}
            {e.alteracoes.map((x, i) => (
              <Texto key={`${x.campo}-${i}`} variante="legenda">
                <Texto variante="legenda" style={{ color: cores.texto }}>
                  {`${x.campo}: `}
                </Texto>
                <Texto variante="legenda" tom="fraco" style={{ textDecorationLine: 'line-through' }}>
                  {x.antes}
                </Texto>
                {' → '}
                {x.depois}
              </Texto>
            ))}
          </Cartao>
        ))
      ) : (
        <Texto variante="legenda" tom="fraco">
          Sem registros.
        </Texto>
      )}
    </View>
  );
}
